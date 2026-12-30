"""Stdlib HTTP server for Promise Ledger API, Range audio streaming, and UI."""
from __future__ import annotations

import base64
import binascii
import hmac
import json
import mimetypes
import re
import shutil
import threading
import time
import uuid
from collections import defaultdict, deque
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .pipeline import PromisePipeline
from .settings import Settings
from .storage import Storage

SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
CLIP_NAME_RE = re.compile(r"^(f-\d{2})\.wav$")
REQUIRED_CSRF_HEADER = "X-Promise-Ledger"
ALLOWED_DOC_EXTS = {".pdf", ".txt", ".md", ".csv"}
ALLOWED_AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".ogg", ".flac"}
DRILL_RATE_LIMIT = 15
DRILL_WINDOW_SEC = 60.0
ANALYSIS_LOCK = threading.Lock()
DRILL_LOCK = threading.Lock()
DRILL_HITS: dict[str, deque[float]] = defaultdict(deque)


def _guess_mime(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".wav":
        return "audio/wav"
    if ext == ".css":
        return "text/css; charset=utf-8"
    if ext == ".js":
        return "application/javascript; charset=utf-8"
    if ext == ".html":
        return "text/html; charset=utf-8"
    if ext == ".png":
        return "image/png"
    if ext in (".jpg", ".jpeg"):
        return "image/jpeg"
    return mimetypes.guess_type(str(path))[0] or "application/octet-stream"


def _strip_internal_paths(case: dict[str, Any]) -> dict[str, Any]:
    """Never leak absolute host filesystem paths in JSON responses."""
    has_audio = bool(case.get("audio_path"))
    return {
        **{k: v for k, v in case.items() if k not in {"audio_path", "doc_path"}},
        "audio_url": f"/api/cases/{case['id']}/audio" if has_audio else None,
        "has_audio": has_audio,
        "packet_download_url": (
            f"/api/cases/{case['id']}/packet"
            if case.get("box_vault", {}).get("transport") == "local_vault"
            else None
        ),
    }


def _allow_drill(client_ip: str) -> bool:
    now = time.monotonic()
    with DRILL_LOCK:
        bucket = DRILL_HITS[client_ip]
        while bucket and now - bucket[0] > DRILL_WINDOW_SEC:
            bucket.popleft()
        if len(bucket) >= DRILL_RATE_LIMIT:
            return False
        bucket.append(now)
        return True


def make_handler(settings: Settings, storage: Storage, pipeline: PromisePipeline):
    class PromiseHandler(BaseHTTPRequestHandler):
        server_version = "PromiseLedger/1.0"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _security_headers(self) -> None:
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "same-origin")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data:; media-src 'self'; "
                "style-src 'self' https://fonts.googleapis.com 'unsafe-inline'; "
                "font-src 'self' https://fonts.gstatic.com; script-src 'self'; "
                "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'",
            )

        def _send_json(self, status: int, data: Any) -> None:
            raw = json.dumps(data).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self._security_headers()
            self.end_headers()
            self.wfile.write(raw)

        def _send_file(self, path: Path, content_type: str | None = None, allow_range: bool = False) -> None:
            if not path.exists() or not path.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "File not found."})
                return
            size = path.stat().st_size
            mime = content_type or _guess_mime(path)
            range_hdr = self.headers.get("Range") if allow_range else None

            if range_hdr and range_hdr.startswith("bytes="):
                spec = range_hdr.replace("bytes=", "", 1).split(",", 1)[0].strip()
                parts = spec.split("-", 1)
                try:
                    start = int(parts[0]) if parts[0] else 0
                    end = int(parts[1]) if parts[1] else size - 1
                except ValueError:
                    self._send_json(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE, {"error": "Invalid Range header."})
                    return
                if start < 0 or end >= size or start > end:
                    self._send_json(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE, {"error": "Range out of bounds."})
                    return
                length = end - start + 1
                with path.open("rb") as fh:
                    fh.seek(start)
                    chunk = fh.read(length)
                self.send_response(HTTPStatus.PARTIAL_CONTENT)
                self.send_header("Content-Type", mime)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.send_header("Content-Length", str(len(chunk)))
                self._security_headers()
                self.end_headers()
                self.wfile.write(chunk)
                return

            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime)
            if allow_range:
                self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(size))
            self._security_headers()
            self.end_headers()
            with path.open("rb") as fh:
                shutil.copyfileobj(fh, self.wfile, length=65536)

        def _read_json(self, max_bytes: int = 38 * 1024 * 1024) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > max_bytes:
                raise ValueError("Request body is empty or exceeds size limit.")
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def _check_csrf(self) -> bool:
            if self.headers.get(REQUIRED_CSRF_HEADER) != "1":
                return False
            origin = self.headers.get("Origin")
            if origin:
                host = self.headers.get("Host", "")
                parsed_origin = urlparse(origin)
                if host and parsed_origin.netloc and parsed_origin.netloc != host:
                    return False
            return True

        def _check_admin_if_locked(self) -> bool:
            if not settings.public_readonly:
                return True
            if not settings.admin_password:
                return False  # Fail closed when public_readonly=1 without configured password
            supplied = self.headers.get("X-Admin-Password", "")
            return hmac.compare_digest(supplied.encode("utf-8"), settings.admin_password.encode("utf-8"))

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            # Explicitly return 204 for favicon requests (no favicon / no 404 console noise)
            if path == "/favicon.ico":
                self.send_response(HTTPStatus.NO_CONTENT)
                self._security_headers()
                self.end_headers()
                return

            if path == "/api/health":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "mode": settings.mode,
                        "connectors": settings.connector_status(),
                        "sandbox": pipeline.sandbox.health(),
                        "case_count": storage.count_cases(),
                    },
                )
                return

            if path == "/api/cases":
                cases = [_strip_internal_paths(c) for c in storage.list_cases()]
                self._send_json(HTTPStatus.OK, {"cases": cases})
                return

            if path == "/api/control-room":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "connectors": settings.connector_status(),
                        "sandbox": pipeline.sandbox.health(),
                        "events": storage.list_events(limit=100),
                        "drills": storage.list_drills(limit=12),
                        "analyses_today": storage.count_analyses_today(),
                        "daily_cap": settings.daily_analysis_cap,
                    },
                )
                return

            m_case = re.fullmatch(r"/api/cases/([^/]+)", path)
            if m_case and SAFE_ID_RE.match(m_case.group(1)):
                case = storage.get_case(m_case.group(1))
                if not case:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Case not found."})
                    return
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "case": _strip_internal_paths(case),
                        "events": storage.list_events(case_id=case["id"], limit=40),
                    },
                )
                return

            m_audio = re.fullmatch(r"/api/cases/([^/]+)/audio", path)
            if m_audio and SAFE_ID_RE.match(m_audio.group(1)):
                case = storage.get_case(m_audio.group(1))
                if not case or not case.get("audio_path"):
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "No audio recording attached to this case."})
                    return
                self._send_file(Path(case["audio_path"]), allow_range=True)
                return

            m_clip = re.fullmatch(r"/api/cases/([^/]+)/clips/([^/]+)", path)
            if m_clip and SAFE_ID_RE.match(m_clip.group(1)) and CLIP_NAME_RE.match(m_clip.group(2)):
                clip_path = (settings.clips_dir / m_clip.group(1) / m_clip.group(2)).resolve()
                if settings.clips_dir.resolve() not in clip_path.parents:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden."})
                    return
                self._send_file(clip_path, content_type="audio/wav", allow_range=True)
                return

            m_packet = re.fullmatch(r"/api/cases/([^/]+)/packet", path)
            if m_packet and SAFE_ID_RE.match(m_packet.group(1)):
                case = storage.get_case(m_packet.group(1))
                if not case:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Case not found."})
                    return
                file_name = case.get("box_vault", {}).get("file_name", "")
                if not file_name:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Evidence packet not vaulted yet."})
                    return
                packet_path = (settings.packets_dir / case["id"] / Path(file_name).name).resolve()
                if settings.packets_dir.resolve() not in packet_path.parents:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden."})
                    return
                self._send_file(packet_path, content_type="application/zip", allow_range=False)
                return

            if path in ("/", "/index.html"):
                self._send_file(settings.web_dir / "index.html")
                return
            rel = path.lstrip("/")
            candidate = (settings.web_dir / rel).resolve()
            if settings.web_dir.resolve() in candidate.parents and candidate.is_file():
                self._send_file(candidate)
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if not self._check_csrf():
                self._send_json(HTTPStatus.FORBIDDEN, {"error": f"Missing or invalid {REQUIRED_CSRF_HEADER} header."})
                return

            if path == "/api/drill":
                client_ip = self.client_address[0] if self.client_address else "unknown"
                if not _allow_drill(client_ip):
                    self._send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "Sandbox drill rate limit reached."})
                    return
                drill = pipeline.run_sandbox_drill()
                self._send_json(HTTPStatus.OK, {"drill": drill})
                return

            if not self._check_admin_if_locked():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Action requires administrator password."})
                return

            if path == "/api/cases/analyze":
                self._handle_analyze()
                return

            m_vault = re.fullmatch(r"/api/cases/([^/]+)/vault", path)
            if m_vault and SAFE_ID_RE.match(m_vault.group(1)):
                try:
                    info = pipeline.vault_case(m_vault.group(1))
                    self._send_json(HTTPStatus.OK, {"box_vault": info})
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                except ValueError as exc:
                    self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
                return

            m_review = re.fullmatch(r"/api/cases/([^/]+)/review", path)
            if m_review and SAFE_ID_RE.match(m_review.group(1)):
                try:
                    body = self._read_json(max_bytes=16_384)
                    result = pipeline.record_counterparty_decision(
                        case_id=m_review.group(1),
                        action=str(body.get("action", "")),
                        note=str(body.get("note", "")),
                        actor=str(body.get("actor", "Reviewer")),
                    )
                    self._send_json(HTTPStatus.OK, {"counterparty": result})
                except KeyError as exc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})

        def _handle_analyze(self) -> None:
            upload_dir: Path | None = None
            with ANALYSIS_LOCK:
                if storage.count_analyses_today() >= settings.daily_analysis_cap:
                    self._send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "Daily analysis cap reached."})
                    return
                storage.add_event("case_pipeline_start", "orchestrator", "started", 0, "Reserved daily budget slot")
            try:
                body = self._read_json()
                title = str(body.get("title", "")).strip()
                vendor = str(body.get("vendor", "")).strip()
                category = str(body.get("category", "General")).strip()
                raw_doc_name = str(body.get("doc_filename", "invoice.txt"))
                doc_name = Path(raw_doc_name).name
                if doc_name in {"", ".", ".."}:
                    raise ValueError("Invalid document filename.")
                doc_text = str(body.get("doc_text", ""))
                doc_b64 = str(body.get("doc_b64", ""))
                transcript_raw = str(body.get("transcript_text", "")).strip()
                audio_b64 = str(body.get("audio_b64", ""))
                audio_name = Path(str(body.get("audio_filename", "call.wav"))).name

                if not title or not vendor:
                    raise ValueError("Case title and vendor name are required.")
                if not transcript_raw and not (pipeline.deepgram.is_live and audio_b64):
                    raise ValueError("Provide a transcript or attach an audio recording with Deepgram configured.")

                upload_dir = settings.uploads_dir / uuid.uuid4().hex[:10]
                upload_dir.mkdir(parents=True, exist_ok=True)
                if doc_b64:
                    ext = Path(doc_name).suffix.lower()
                    if ext not in ALLOWED_DOC_EXTS:
                        raise ValueError("Unsupported document extension.")
                    doc_bytes = base64.b64decode(doc_b64, validate=True)
                    if len(doc_bytes) > settings.max_doc_bytes:
                        raise ValueError("Document exceeds maximum allowed size.")
                    doc_path = upload_dir / doc_name
                    doc_path.write_bytes(doc_bytes)
                elif doc_text.strip():
                    safe_doc = doc_name if doc_name.lower().endswith(".txt") else f"{doc_name}.txt"
                    doc_path = upload_dir / safe_doc
                    doc_path.write_text(doc_text, encoding="utf-8")
                else:
                    raise ValueError("Provide document text or upload a PDF/TXT file.")

                audio_path: Path | None = None
                if audio_b64:
                    if audio_name in {"", ".", ".."}:
                        raise ValueError("Invalid audio filename.")
                    a_ext = Path(audio_name).suffix.lower()
                    if a_ext not in ALLOWED_AUDIO_EXTS:
                        raise ValueError("Unsupported audio extension.")
                    audio_bytes = base64.b64decode(audio_b64, validate=True)
                    if len(audio_bytes) > settings.max_audio_bytes:
                        raise ValueError("Audio file exceeds maximum allowed size.")
                    audio_path = upload_dir / audio_name
                    audio_path.write_bytes(audio_bytes)

                utterances = _parse_manual_transcript(transcript_raw) if transcript_raw else None
                record = pipeline.process_case(
                    title=title,
                    vendor=vendor,
                    category=category,
                    audio_path=audio_path,
                    doc_path=doc_path,
                    preset_utterances=utterances,
                    is_sample=False,
                    auto_vault=True,
                )
                self._send_json(HTTPStatus.CREATED, {"case": _strip_internal_paths(record)})
            except (ValueError, binascii.Error) as exc:
                if upload_dir and upload_dir.exists():
                    shutil.rmtree(upload_dir, ignore_errors=True)
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception:  # noqa: BLE001
                if upload_dir and upload_dir.exists():
                    shutil.rmtree(upload_dir, ignore_errors=True)
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Analysis failed."})

    return PromiseHandler


def _parse_manual_transcript(raw: str) -> list[dict[str, Any]]:
    """Parse newline-separated 'Speaker: quote' lines into timed segments."""
    segments: list[dict[str, Any]] = []
    cursor = 0.4
    for idx, line in enumerate(raw.splitlines()):
        cleaned = line.strip()
        if not cleaned:
            continue
        if ":" in cleaned:
            speaker, text = cleaned.split(":", 1)
            speaker = speaker.strip()[:40] or f"Speaker {(idx % 2) + 1}"
            text = text.strip()
        else:
            speaker = f"Speaker {(idx % 2) + 1}"
            text = cleaned
        dur = max(2.2, min(8.0, round(len(text.split()) * 0.42, 2)))
        segments.append(
            {
                "speaker": speaker,
                "start": round(cursor, 2),
                "end": round(cursor + dur, 2),
                "text": text,
                "confidence": 1.0,
            }
        )
        cursor += dur + 0.35
    return segments


def run_server(settings: Settings) -> None:
    storage = Storage(settings.db_path)
    pipeline = PromisePipeline(settings, storage)
    seeded = pipeline.ensure_seeded()
    handler = make_handler(settings, storage, pipeline)
    server = ThreadingHTTPServer((settings.host, settings.port), handler)
    print(
        f"Promise Ledger listening at http://{settings.host}:{settings.port} "
        f"(mode={settings.mode}, seeded={seeded}, cases={storage.count_cases()})",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        storage.close()
