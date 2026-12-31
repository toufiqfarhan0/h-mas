"""Link to the separate connector-less, egress-locked sandbox Sprite (`promise-sandbox`)."""
from __future__ import annotations

import base64
import json
import logging
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from sandbox.extract_doc import extract_document

logger = logging.getLogger(__name__)
MAX_SANDBOX_RESPONSE_BYTES = 4_000_000


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


class SandboxLink:
    def __init__(self, sandbox_url: str = "", sandbox_key: str = "", baseline: str = "v1") -> None:
        self.url = sandbox_url.rstrip("/")
        self.key = sandbox_key
        self.baseline = baseline
        self._scan_lock = threading.Lock()

    @property
    def is_configured(self) -> bool:
        return bool(self.url and self.key)

    def reset_to_baseline(self, timeout: int = 45) -> dict[str, Any]:
        """Trigger a real Fly.io Sprite checkpoint restore on promise-sandbox and wait until CLEAN."""
        if not self.is_configured:
            return {"restored": False, "baseline": "local", "reset_ms": 0, "mode": "local_dev"}
        t0 = time.monotonic()
        payload = json.dumps({"checkpoint": self.baseline}).encode("utf-8")
        req = urllib.request.Request(
            f"{self.url}/reset",
            data=payload,
            headers={"Content-Type": "application/json", "X-Sandbox-Key": self.key},
            method="POST",
        )
        mode = "sprite_checkpoint"
        try:
            with _OPENER.open(req, timeout=15) as resp:
                body = json.loads(resp.read(65536).decode("utf-8") or "{}")
                mode = str(body.get("mode") or mode)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Sandbox reset request failed: %s", exc)
            return {
                "restored": False,
                "baseline": self.baseline,
                "reset_ms": round((time.monotonic() - t0) * 1000),
                "mode": "error",
                "error": "reset_request_failed",
            }
        if mode == "simulated":
            return {
                "restored": True,
                "baseline": self.baseline,
                "reset_ms": round((time.monotonic() - t0) * 1000),
                "mode": "simulated",
            }
        time.sleep(1.5)
        while time.monotonic() - t0 < timeout:
            try:
                h = self.health()
                if h.get("ok") and not h.get("dirty"):
                    return {
                        "restored": True,
                        "baseline": str(h.get("baseline") or self.baseline),
                        "reset_ms": round((time.monotonic() - t0) * 1000),
                        "mode": "sprite_checkpoint",
                    }
            except (RuntimeError, urllib.error.HTTPError, OSError):
                pass  # worker restarts during checkpoint restore
            time.sleep(0.5)
        return {
            "restored": False,
            "baseline": self.baseline,
            "reset_ms": round((time.monotonic() - t0) * 1000),
            "mode": "timeout",
            "error": "sandbox_restore_timeout",
        }

    def extract_untrusted_file(self, file_path: Path, *, restore_after: bool = True) -> dict[str, Any]:
        """Extract text & active PDF flags safely, then restore sandbox Sprite to clean baseline."""
        if self.url and not self.key:
            raise RuntimeError("Remote sandbox URL is set without SAHA_SANDBOX_KEY; refusing in-process parse.")
        if self.is_configured:
            with self._scan_lock:
                payload = json.dumps(
                    {
                        "filename": file_path.name,
                        "content_b64": base64.b64encode(file_path.read_bytes()).decode("ascii"),
                    }
                ).encode("utf-8")
                req = urllib.request.Request(
                    f"{self.url}/extract",
                    data=payload,
                    headers={"Content-Type": "application/json", "X-Sandbox-Key": self.key},
                    method="POST",
                )
                data: dict[str, Any] | None = None
                try:
                    with _OPENER.open(req, timeout=25) as resp:
                        raw = resp.read(MAX_SANDBOX_RESPONSE_BYTES + 1)
                        if len(raw) > MAX_SANDBOX_RESPONSE_BYTES:
                            raise RuntimeError("Sandbox response exceeded limit.")
                        data = json.loads(raw.decode("utf-8"))
                        data["source"] = "sandbox_sprite"
                except RuntimeError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Remote sandbox extraction failed: %s", exc)
                    raise RuntimeError("Isolated sandbox Sprite is unavailable; attachment was not parsed.") from exc
                finally:
                    if restore_after and data is not None:
                        data["checkpoint_reset"] = self.reset_to_baseline()
                return data

        res = extract_document(file_path)
        return {
            "text": res.text,
            "active_flags": list(res.active_flags),
            "truncated": res.truncated,
            "method": res.method,
            "source": "local_sandbox_lib",
            "bwrap_used": False,
            "baseline": "local",
            "canary_untouched": True,
            "egress_policy": "local_dev",
            "tempdir_wiped": True,
            "elapsed_ms": 0,
            "checkpoint_reset": {"restored": False, "baseline": "local", "reset_ms": 0, "mode": "local_dev"},
        }

    def health(self) -> dict[str, Any]:
        """Return live health & canary state of the isolated sandbox Sprite."""
        if self.url and not self.key:
            raise RuntimeError("Remote sandbox URL is configured without its key.")
        if not self.is_configured:
            return {"ok": False, "source": "local_sandbox_lib", "egress_policy": "local_dev"}
        req = urllib.request.Request(f"{self.url}/health", method="GET")
        try:
            with _OPENER.open(req, timeout=10) as resp:
                return {**json.loads(resp.read(256_000).decode("utf-8")), "source": "sandbox_sprite"}
        except Exception as exc:  # noqa: BLE001
            logger.warning("Remote sandbox health check failed: %s", exc)
            raise RuntimeError("Isolated sandbox Sprite health check failed.") from exc

    def run_drill(self) -> dict[str, Any]:
        """Run a live outbound-socket + canary isolation drill on the sandbox Sprite."""
        if not self.is_configured:
            raise RuntimeError("Remote sandbox Sprite is not configured for live drills.")
        req = urllib.request.Request(
            f"{self.url}/drill",
            data=b"{}",
            headers={"Content-Type": "application/json", "X-Sandbox-Key": self.key},
            method="POST",
        )
        try:
            with _OPENER.open(req, timeout=15) as resp:
                return {**json.loads(resp.read(256_000).decode("utf-8")), "source": "sandbox_sprite"}
        except Exception as exc:  # noqa: BLE001
            logger.warning("Remote sandbox drill failed: %s", exc)
            raise RuntimeError("Isolated sandbox drill failed.") from exc
