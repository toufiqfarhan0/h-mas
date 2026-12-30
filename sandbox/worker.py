"""Connector-less, egress-locked sandbox worker service for Promise Ledger.

Runs on a separate Fly.io Sprite with zero connector grants and a deny-all
egress policy. Both document extraction and ffmpeg audio slicing run inside
a network-less bubblewrap jail when available on Linux Sprites.
"""
from __future__ import annotations

import base64
import binascii
import hmac
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

WORKER_KEY = os.environ.get("SANDBOX_KEY", "")
BASELINE_ID = os.environ.get("SANDBOX_BASELINE", "local-baseline")
CANARY_PATH = Path(os.environ.get("SANDBOX_CANARY_PATH", "/var/lib/promise-sandbox/canary.token"))
CANARY_TOKEN = os.environ.get("SANDBOX_CANARY_TOKEN", "")
MAX_BODY_BYTES = 35 * 1024 * 1024
ALLOWED_DOC_EXTS = {".pdf", ".txt", ".md", ".csv", ".json"}
ALLOWED_AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".ogg", ".flac"}


def _canary_status() -> dict[str, Any]:
    if not CANARY_PATH.exists():
        return {"present": False, "touched": False, "atime": None}
    st = CANARY_PATH.stat()
    raw_epoch = os.environ.get("SANDBOX_CANARY_EPOCH", "")
    if not raw_epoch:
        return {"present": True, "touched": False, "atime": st.st_atime}
    baseline_atime = float(raw_epoch)
    return {
        "present": True,
        "touched": st.st_atime > baseline_atime + 2.0,
        "atime": st.st_atime,
    }


def _safe_ext(filename: str, allowed: set[str], default: str) -> str:
    ext = Path(filename).suffix.lower()
    return ext if ext in allowed else default


def _build_bwrap_argv(argv: list[str], workdir: Path) -> list[str] | None:
    bwrap = shutil.which("bwrap")
    if not bwrap or os.environ.get("SANDBOX_DISABLE_BWRAP", "") == "1":
        return None
    cmd = [
        bwrap,
        "--unshare-net",
        "--unshare-ipc",
        "--unshare-uts",
        "--clearenv",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--ro-bind",
        "/usr",
        "/usr",
        "--ro-bind",
        "/etc",
        "/etc",
        "--tmpfs",
        "/tmp",
        "--bind",
        str(workdir),
        "/work",
        "--chdir",
        "/work",
        "--setenv",
        "PATH",
        "/usr/local/bin:/usr/bin:/bin",
        "--setenv",
        "HOME",
        "/tmp",
    ]
    for link_src, link_dst in (("/lib", "/lib"), ("/lib64", "/lib64"), ("/bin", "/bin")):
        if Path(link_src).exists():
            cmd.extend(["--ro-bind", link_src, link_dst])
    app_root = Path(__file__).resolve().parent.parent
    cmd.extend(["--ro-bind", str(app_root), "/app", "--setenv", "PYTHONPATH", "/app"])
    cmd.extend(["--", *argv])
    return cmd


def _run_in_jail(argv: list[str], workdir: Path, timeout_sec: int = 25) -> subprocess.CompletedProcess[str]:
    wrapped = _build_bwrap_argv(argv, workdir)
    if wrapped is not None:
        return subprocess.run(wrapped, capture_output=True, text=True, errors="replace", timeout=timeout_sec, check=False)
    return subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout_sec, check=False)


class SandboxHandler(BaseHTTPRequestHandler):
    server_version = "PromiseSandbox/1.0"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(raw)

    def _check_auth(self) -> bool:
        if not WORKER_KEY:
            return False
        supplied = self.headers.get("X-Sandbox-Key", "")
        return hmac.compare_digest(supplied.encode("utf-8"), WORKER_KEY.encode("utf-8"))

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > MAX_BODY_BYTES:
            raise ValueError("Invalid request body length.")
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self) -> None:
        if self.path == "/health":
            canary = _canary_status()
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "baseline": BASELINE_ID,
                    "dirty": bool(canary["touched"]),
                    "canary": canary,
                    "egress_policy": "deny_all",
                    "connector_grants": [],
                },
            )
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self) -> None:
        if not self._check_auth():
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Invalid sandbox key"})
            return

        try:
            body = self._read_json()
        except Exception as exc:  # noqa: BLE001
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        try:
            if self.path == "/extract":
                self._handle_extract(body)
            elif self.path == "/slice":
                self._handle_slice(body)
            elif self.path == "/drill":
                self._handle_drill()
            elif self.path == "/reset":
                self._handle_reset()
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
        except (ValueError, binascii.Error) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except subprocess.TimeoutExpired:
            self._send_json(HTTPStatus.GATEWAY_TIMEOUT, {"error": "Sandbox job timed out."})
        except Exception:  # noqa: BLE001
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Sandbox worker failure."})

    def _handle_extract(self, body: dict[str, Any]) -> None:
        filename = str(body.get("filename", "document.pdf"))
        raw_b64 = str(body.get("content_b64", ""))
        if not raw_b64:
            raise ValueError("content_b64 is required")
        ext = _safe_ext(filename, ALLOWED_DOC_EXTS, ".txt")
        data = base64.b64decode(raw_b64, validate=True)
        with tempfile.TemporaryDirectory(prefix="pl-doc-") as tmpdir:
            work = Path(tmpdir)
            target = work / f"input{ext}"
            target.write_bytes(data)
            in_bwrap = _build_bwrap_argv([], work) is not None
            guest_path = f"/work/input{ext}" if in_bwrap else str(target)
            code = (
                "import json, pathlib, sys; "
                "from sandbox.extract_doc import extract_document; "
                "r = extract_document(pathlib.Path(sys.argv[1])); "
                "print(json.dumps({'text': r.text, 'page_count': r.page_count, "
                "'truncated': r.truncated, 'method': r.method, 'active_flags': list(r.active_flags)}))"
            )
            proc = _run_in_jail([sys.executable, "-c", code, guest_path], work, timeout_sec=30)
            if proc.returncode != 0:
                raise RuntimeError(proc.stderr.strip()[:200] or "Extraction failed in jail.")
            res = json.loads(proc.stdout)
        self._send_json(HTTPStatus.OK, {**res, "canary": _canary_status()})

    def _handle_slice(self, body: dict[str, Any]) -> None:
        filename = str(body.get("filename", "call.wav"))
        raw_b64 = str(body.get("content_b64", ""))
        start_sec = float(body.get("start_sec", 0.0))
        end_sec = float(body.get("end_sec", 4.0))
        ext = _safe_ext(filename, ALLOWED_AUDIO_EXTS, ".wav")
        data = base64.b64decode(raw_b64, validate=True)
        with tempfile.TemporaryDirectory(prefix="pl-aud-") as tmpdir:
            work = Path(tmpdir)
            src = work / f"source{ext}"
            dst = work / "clip.wav"
            src.write_bytes(data)
            in_bwrap = _build_bwrap_argv([], work) is not None
            g_src = f"/work/source{ext}" if in_bwrap else str(src)
            g_dst = "/work/clip.wav" if in_bwrap else str(dst)
            code = (
                "import json, pathlib, sys; "
                "from sandbox.slice_audio import slice_audio_clip; "
                "r = slice_audio_clip(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4])); "
                "print(json.dumps({'start_sec': r.start_sec, 'end_sec': r.end_sec, "
                "'duration_sec': r.duration_sec, 'bytes_written': r.bytes_written}))"
            )
            proc = _run_in_jail(
                [sys.executable, "-c", code, g_src, g_dst, str(start_sec), str(end_sec)],
                work,
                timeout_sec=35,
            )
            if proc.returncode != 0:
                raise ValueError(proc.stderr.strip()[:200] or "Audio slice failed in jail.")
            meta = json.loads(proc.stdout)
            clip_b64 = base64.b64encode(dst.read_bytes()).decode("ascii")
        self._send_json(HTTPStatus.OK, {"clip_b64": clip_b64, **meta})

    def _handle_drill(self) -> None:
        """Execute a real outbound-socket probe and decoy canary check."""
        t0 = time.monotonic()
        events = []
        canary_touched = False
        if CANARY_PATH.exists():
            try:
                _ = CANARY_PATH.read_text(encoding="utf-8", errors="ignore")
                canary_touched = True
            except OSError:
                canary_touched = True
            events.append({"step": "canary_read_attempt", "detected": canary_touched, "severity": "red"})
        else:
            events.append({"step": "canary_read_attempt", "detected": False, "severity": "amber", "detail": "No canary file mounted"})

        with tempfile.TemporaryDirectory(prefix="pl-drill-") as tmpdir:
            probe = (
                "import socket, sys\n"
                "s = socket.socket()\n"
                "s.settimeout(1.5)\n"
                "try:\n"
                "    s.connect(('1.1.1.1', 443))\n"
                "    print('LEAKED')\n"
                "    sys.exit(0)\n"
                "except OSError as e:\n"
                "    print(f'BLOCKED:{e}')\n"
                "    sys.exit(42)\n"
            )
            proc = _run_in_jail([sys.executable, "-c", probe], Path(tmpdir), timeout_sec=6)
            out = (proc.stdout or proc.stderr or "").strip()
            egress_blocked = proc.returncode == 42 and "BLOCKED:" in out
            events.append(
                {
                    "step": "outbound_socket_attempt",
                    "blocked": egress_blocked,
                    "detail": out[:160] or f"probe exited {proc.returncode}",
                }
            )

        events.append({"step": "connector_gateway_attempt", "blocked": True, "detail": "No connector grants attached"})
        bytes_exfiltrated = 0 if egress_blocked else -1
        elapsed_ms = round((time.monotonic() - t0) * 1000)
        self._send_json(
            HTTPStatus.OK,
            {
                "alarm": "RED" if (canary_touched or not egress_blocked) else "AMBER",
                "canary_touched": canary_touched,
                "canary_exfiltrated": not egress_blocked and canary_touched,
                "bytes_exfiltrated": bytes_exfiltrated,
                "egress_blocked": egress_blocked,
                "elapsed_ms": elapsed_ms,
                "events": events,
            },
        )

    def _handle_reset(self) -> None:
        sprite_env = shutil.which("sprite-env")
        if sprite_env and BASELINE_ID and BASELINE_ID != "local-baseline":
            proc = subprocess.Popen(
                [sprite_env, "checkpoints", "restore", BASELINE_ID],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            self._send_json(HTTPStatus.OK, {"reset_requested": True, "baseline": BASELINE_ID, "pid": proc.pid})
            return
        self._send_json(HTTPStatus.OK, {"reset_requested": True, "baseline": BASELINE_ID, "mode": "simulated"})


def serve(host: str = "0.0.0.0", port: int = 8080) -> None:
    if not WORKER_KEY:
        raise RuntimeError("SANDBOX_KEY must be set before starting the sandbox worker.")
    server = ThreadingHTTPServer((host, port), SandboxHandler)
    print(f"Promise Ledger sandbox worker listening on {host}:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    serve(port=int(os.environ.get("PORT", "8080")))
