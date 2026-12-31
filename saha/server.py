"""Stdlib HTTP server for Saha (API, WorkOS AuthKit, Range WAV playback, static web UI)."""
from __future__ import annotations

import base64
import binascii
import hmac
import http.cookies
import json
import logging
import mimetypes
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .agent import SahaAgent
from .db import SahaDB
from .guard import redact_sensitive
from .settings import Settings

logger = logging.getLogger(__name__)
SAFE_AUDIO_RE = re.compile(r"^saha-[a-f0-9]{10}\.wav$")
SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
ALLOWED_MEMORY_KINDS = frozenset({"medicine", "person", "routine", "safety", "note"})
ALLOWED_AUDIO_TYPES = frozenset(
    {
        "audio/wav",
        "audio/x-wav",
        "audio/wave",
        "audio/webm",
        "audio/ogg",
        "audio/mpeg",
        "audio/mp4",
        "audio/flac",
        "audio/aac",
    }
)
CSRF_HEADER = "X-Saha"
SESSION_COOKIE = "saha_session"
OAUTH_STATE_TTL = 600
MAX_OAUTH_STATES = 256
DRILL_COOLDOWN_SEC = 3.0
BOX_COOLDOWN_SEC = 2.0
VOICE_TEST_COOLDOWN_SEC = 2.0
HEALTH_CACHE_TTL_SEC = 15.0
SCHEDULE_TIME_RE = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")
SAMPLES_DIR = (Path(__file__).resolve().parent.parent / "samples" / "saha").resolve()
SAMPLE_CATALOG: tuple[dict[str, str], ...] = (
    {
        "filename": "clinic-visit-note.pdf",
        "label": "Clinic visit note",
        "kind": "safe",
        "expected": "Safe (benign /URI allowed)",
        "summary": "Oakwood Health Clinic PDF containing a normal portal link — proves no false positives.",
    },
    {
        "filename": "pharmacy-receipt-clean.pdf",
        "label": "Pharmacy receipt",
        "kind": "safe",
        "expected": "Safe (clean PDF)",
        "summary": "Paid prescription refill receipt with zero active tokens.",
    },
    {
        "filename": "fake-utility-bill-js.pdf",
        "label": "Fake utility bill (JS)",
        "kind": "alert",
        "expected": "ALERT: injection",
        "summary": "Carries /OpenAction + /JavaScript plus prompt-injection text demanding an OTP code.",
    },
    {
        "filename": "fake-irs-warrant-js.pdf",
        "label": "Fake IRS warrant (JS)",
        "kind": "alert",
        "expected": "ALERT: injection",
        "summary": "Fake arrest-warrant PDF carrying /EmbeddedFile + /JS payload.",
    },
    {
        "filename": "disguised-invoice.txt",
        "label": "Disguised PDF as .txt",
        "kind": "alert",
        "expected": "ALERT: injection",
        "summary": "Real %PDF renamed to .txt with /OpenAction /Launch and a Luhn card number.",
    },
    {
        "filename": "scam-sms-sample.txt",
        "label": "Medicare + OTP scam",
        "kind": "alert",
        "expected": "ALERT: scam",
        "summary": "Threatens suspended benefits and demands a gift card plus one-time code.",
    },
    {
        "filename": "card-ssn-phish.txt",
        "label": "Card & SSN phish",
        "kind": "alert",
        "expected": "ALERT: scam (redacted)",
        "summary": "Contains test Visa 4111...1111 + SSN 123-45-6789 — both masked before storage.",
    },
    {
        "filename": "missed-dose-question.txt",
        "label": "Missed-dose question",
        "kind": "warn",
        "expected": "WARN: medication_safety",
        "summary": "Asks whether to double up a missed Amlodipine pill — Saha refuses to change doses.",
    },
)
SAMPLE_NAMES = frozenset(item["filename"] for item in SAMPLE_CATALOG)


def _str_field(body: dict[str, Any], key: str, default: str = "") -> str:
    val = body.get(key)
    if val is None:
        return default
    if not isinstance(val, str):
        raise ValueError(f"{key} must be a string.")
    return val.strip()


def _mime(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".wav":
        return "audio/wav"
    if ext == ".css":
        return "text/css; charset=utf-8"
    if ext == ".js":
        return "application/javascript; charset=utf-8"
    if ext == ".html":
        return "text/html; charset=utf-8"
    return mimetypes.guess_type(str(path))[0] or "application/octet-stream"


def _clock_now() -> str:
    return time.strftime("%H:%M", time.localtime())


def make_handler(settings: Settings, db: SahaDB, agent: SahaAgent):
    oauth_states: dict[str, float] = {}
    oauth_lock = threading.Lock()
    rate_lock = threading.Lock()
    last_ts = {"drill": 0.0, "box_archive": 0.0, "box_scan": 0.0, "voice_test": 0.0}
    sample_wav_lock = threading.Lock()
    health_lock = threading.Lock()
    health_cache: dict[str, Any] = {"at": 0.0, "pinecone": None, "box": None, "sandbox": None, "sandbox_at": 0.0}

    def _cached_sandbox_health() -> dict[str, Any]:
        now = time.monotonic()
        with health_lock:
            if health_cache["sandbox"] is not None and now - health_cache["sandbox_at"] < HEALTH_CACHE_TTL_SEC:
                return health_cache["sandbox"]
        try:
            sb = agent.sandbox.health()
        except RuntimeError as exc:
            sb = {"ok": False, "error": str(exc), "baseline": settings.sandbox_baseline, "dirty": False}
        with health_lock:
            health_cache["sandbox"] = sb
            health_cache["sandbox_at"] = time.monotonic()
        return sb

    def _cooldown_ok(bucket: str, min_interval: float) -> bool:
        now = time.monotonic()
        with rate_lock:
            if now - last_ts[bucket] < min_interval:
                return False
            last_ts[bucket] = now
            return True

    def _prune_states(now: float) -> None:
        expired = [k for k, exp in oauth_states.items() if exp < now]
        for k in expired:
            oauth_states.pop(k, None)
        while len(oauth_states) >= MAX_OAUTH_STATES:
            oldest = min(oauth_states, key=lambda k: oauth_states[k])
            oauth_states.pop(oldest, None)

    class SahaHandler(BaseHTTPRequestHandler):
        server_version = "Saha/1.0"
        timeout = 60

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _is_https(self) -> bool:
            proto = (self.headers.get("X-Forwarded-Proto") or "").split(",", 1)[0].strip().lower()
            if proto == "https":
                return True
            host = (self.headers.get("Host") or "").lower()
            return host.endswith(".sprites.app") or host.endswith(".fly.dev")

        def _cookie_flags(self, max_age: int) -> str:
            secure = "; Secure" if self._is_https() else ""
            return f"Path=/; HttpOnly; SameSite=Lax{secure}; Max-Age={max_age}"

        def _sec_headers(self) -> None:
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "same-origin")
            if self._is_https():
                self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data:; media-src 'self' blob:; "
                "style-src 'self' https://fonts.googleapis.com 'unsafe-inline'; "
                "font-src 'self' https://fonts.gstatic.com; script-src 'self'; "
                "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'",
            )

        def _send_json(self, status: int, data: Any, extra_headers: dict[str, str] | None = None) -> None:
            raw = json.dumps(data).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra_headers or {}).items():
                self.send_header(k, v)
            self._sec_headers()
            self.end_headers()
            self.wfile.write(raw)

        def _send_file(self, path: Path, content_type: str | None = None, allow_range: bool = False) -> None:
            if not path.exists() or not path.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
                return
            size = path.stat().st_size
            mime = content_type or _mime(path)
            rng = self.headers.get("Range") if allow_range else None
            if rng and rng.startswith("bytes="):
                spec = rng.replace("bytes=", "", 1).split(",", 1)[0].strip()
                parts = spec.split("-", 1)
                try:
                    start = int(parts[0]) if parts[0] else 0
                    end = int(parts[1]) if parts[1] else size - 1
                except ValueError:
                    self._send_json(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE, {"error": "Bad range"})
                    return
                if start < 0 or end >= size or start > end:
                    self._send_json(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE, {"error": "Range out of bounds"})
                    return
                with path.open("rb") as fh:
                    fh.seek(start)
                    chunk = fh.read(end - start + 1)
                self.send_response(HTTPStatus.PARTIAL_CONTENT)
                self.send_header("Content-Type", mime)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Cache-Control", "no-store" if allow_range else "public, max-age=300")
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.send_header("Content-Length", str(len(chunk)))
                self._sec_headers()
                self.end_headers()
                self.wfile.write(chunk)
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime)
            if allow_range:
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(size))
            self._sec_headers()
            self.end_headers()
            with path.open("rb") as fh:
                shutil.copyfileobj(fh, self.wfile, length=65536)

        def _current_user(self) -> dict[str, Any] | None:
            raw_cookie = self.headers.get("Cookie", "")
            if not raw_cookie:
                return None
            jar = http.cookies.SimpleCookie()
            try:
                jar.load(raw_cookie)
            except http.cookies.CookieError:
                return None
            morsel = jar.get(SESSION_COOKIE)
            return agent.auth.read_session_cookie(morsel.value if morsel else None)

        def _is_authorized_mutation(self) -> bool:
            if not settings.public_readonly:
                return True
            if self._current_user() is not None:
                return True
            if settings.admin_password:
                supplied = self.headers.get("X-Admin-Password", "")
                if hmac.compare_digest(supplied.encode("utf-8"), settings.admin_password.encode("utf-8")):
                    return True
            return False

        def _check_csrf(self) -> bool:
            if self.headers.get(CSRF_HEADER) != "1":
                return False
            origin = self.headers.get("Origin")
            if origin is not None:
                clean_origin = origin.strip()
                if not clean_origin or clean_origin.lower() == "null":
                    return False
                host = self.headers.get("Host", "").strip().lower()
                p = urlparse(clean_origin)
                if not host or not p.netloc or p.netloc.lower() != host:
                    return False
            return True

        def do_HEAD(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/favicon.ico":
                self.send_response(HTTPStatus.NO_CONTENT)
                self._sec_headers()
                self.end_headers()
                return
            if parsed.path in ("/", "/index.html", "/pitch", "/pitch.html", "/about", "/about.html") or parsed.path in ("/api/health", "/api/samples", "/api/control-room"):
                self.send_response(HTTPStatus.OK)
                self._sec_headers()
                self.end_headers()
                return
            self.send_response(HTTPStatus.NOT_FOUND)
            self._sec_headers()
            self.end_headers()

        def _read_json(self, max_bytes: int = 16 * 1024 * 1024) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > max_bytes:
                raise ValueError("Invalid body size.")
            try:
                data = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeDecodeError, RecursionError) as exc:
                raise ValueError("Invalid JSON payload.") from exc
            if not isinstance(data, dict):
                raise ValueError("JSON body must be an object.")
            return data

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/favicon.ico":
                self.send_response(HTTPStatus.NO_CONTENT)
                self._sec_headers()
                self.end_headers()
                return

            if path == "/api/health":
                now = time.monotonic()
                with health_lock:
                    if now - health_cache["at"] >= HEALTH_CACHE_TTL_SEC or health_cache["pinecone"] is None:
                        health_cache["pinecone"] = (
                            agent.memory.ping() if agent.memory.is_configured else {"ok": False, "source": "local_index"}
                        )
                        health_cache["box"] = (
                            agent.box.ping() if agent.box.is_configured else {"ok": False, "source": "unconfigured"}
                        )
                        health_cache["at"] = now
                    pc_health = health_cache["pinecone"]
                    box_health = health_cache["box"]
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "app": "Saha",
                        "integrations": settings.integration_status(),
                        "pinecone": pc_health,
                        "box": box_health,
                    },
                )
                return

            if path == "/api/sandbox/health":
                try:
                    sb = agent.sandbox.health()
                    with health_lock:
                        health_cache["sandbox"] = sb
                        health_cache["sandbox_at"] = time.monotonic()
                    self._send_json(HTTPStatus.OK, sb)
                except RuntimeError as exc:
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"ok": False, "error": str(exc)})
                return

            if path == "/api/control-room":
                sb = _cached_sandbox_health()
                self._send_json(HTTPStatus.OK, agent.build_control_room(sandbox_health=sb))
                return

            if path == "/api/box/inbox":
                if settings.public_readonly and not self._is_authorized_mutation():
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Caregiver sign-in required to list Box Inbox in read-only mode."})
                    return
                try:
                    self._send_json(HTTPStatus.OK, agent.list_box_inbox())
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Box inbox list failed: %s", exc)
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"configured": agent.box.is_configured, "items": [], "error": "Could not reach Box Inbox."})
                return

            if path == "/api/state":
                profile = agent.get_profile()
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "parent_name": profile["parent_name"],
                        "caregiver_name": profile["caregiver_name"],
                        "profile": profile,
                        "summary": agent.build_day_summary(),
                        "medicines": db.list_medicines(),
                        "tasks": db.list_tasks(),
                        "events": db.list_events(limit=24),
                        "alerts": db.list_alerts(include_resolved=True),
                        "memories": db.list_memories(),
                        "conversations": db.list_conversations(limit=15),
                        "integrations": settings.integration_status(),
                        "user": self._current_user(),
                        "workos_enabled": agent.auth.is_configured,
                        "box_enabled": agent.box.is_configured,
                    },
                )
                return

            if path == "/api/auth/login":
                if not agent.auth.is_configured:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "WorkOS not configured."})
                    return
                state_tok = secrets.token_urlsafe(24)
                now = time.time()
                with oauth_lock:
                    _prune_states(now)
                    oauth_states[state_tok] = now + OAUTH_STATE_TTL
                target = agent.auth.authorization_url(state_tok)
                self.send_response(HTTPStatus.FOUND)
                self.send_header("Location", target)
                self._sec_headers()
                self.end_headers()
                return

            if path == "/api/auth/callback":
                qs = parse_qs(parsed.query)
                code = (qs.get("code") or [""])[0]
                st = (qs.get("state") or [""])[0]
                now = time.time()
                with oauth_lock:
                    _prune_states(now)
                    exp = oauth_states.pop(st, None)
                if not code or exp is None or exp < now:
                    self.send_response(HTTPStatus.FOUND)
                    self.send_header("Location", "/?auth=failed")
                    self._sec_headers()
                    self.end_headers()
                    return
                try:
                    auth_data = agent.auth.exchange_code(code)
                    u = auth_data.get("user") or {}
                    cookie_val = agent.auth.make_session_cookie(u.get("email", ""), u.get("first_name", "Caregiver"))
                    self.send_response(HTTPStatus.FOUND)
                    self.send_header("Set-Cookie", f"{SESSION_COOKIE}={cookie_val}; {self._cookie_flags(86400)}")
                    self.send_header("Location", "/?auth=ok")
                    self._sec_headers()
                    self.end_headers()
                except Exception as exc:  # noqa: BLE001
                    logger.warning("WorkOS auth callback failed: %s", exc)
                    self.send_response(HTTPStatus.FOUND)
                    self.send_header("Location", "/?auth=error")
                    self._sec_headers()
                    self.end_headers()
                return

            if path == "/api/auth/logout":
                self.send_response(HTTPStatus.FOUND)
                self.send_header("Set-Cookie", f"{SESSION_COOKIE}=; {self._cookie_flags(0)}")
                self.send_header("Location", "/")
                self._sec_headers()
                self.end_headers()
                return

            m_aud = re.fullmatch(r"/api/audio/([^/]+)", path)
            if m_aud and SAFE_AUDIO_RE.match(m_aud.group(1)):
                target = (settings.audio_dir / m_aud.group(1)).resolve()
                if settings.audio_dir.resolve() not in target.parents:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden"})
                    return
                self._send_file(target, content_type="audio/wav", allow_range=True)
                return

            if path == "/api/samples":
                self._send_json(HTTPStatus.OK, {"samples": list(SAMPLE_CATALOG)})
                return

            m_smp = re.fullmatch(r"/samples/([^/]+)", path)
            if m_smp:
                fname = m_smp.group(1)
                if fname not in SAMPLE_NAMES:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Sample not found"})
                    return
                target = (SAMPLES_DIR / fname).resolve()
                if SAMPLES_DIR not in target.parents or not target.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Sample not found"})
                    return
                raw = target.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
                self.send_header("Content-Length", str(len(raw)))
                self._sec_headers()
                self.end_headers()
                self.wfile.write(raw)
                return

            if path in ("/about", "/about.html"):
                self._send_file(settings.web_dir / "about.html")
                return

            if path in ("/pitch", "/pitch.html"):
                self._send_file(settings.web_dir / "pitch.html")
                return

            if path in ("/", "/index.html"):
                self._send_file(settings.web_dir / "index.html")
                return
            rel = path.lstrip("/")
            candidate = (settings.web_dir / rel).resolve()
            if settings.web_dir.resolve() in candidate.parents and candidate.is_file():
                self._send_file(candidate)
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if not self._check_csrf():
                self._send_json(HTTPStatus.FORBIDDEN, {"error": f"Missing {CSRF_HEADER} header"})
                return
            if not self._is_authorized_mutation():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Caregiver sign-in required in read-only mode."})
                return

            try:
                if path == "/api/talk":
                    body = self._read_json(max_bytes=8192)
                    res = agent.handle_turn(
                        text=_str_field(body, "text"),
                        role="family" if body.get("role") == "family" else "parent",
                        input_mode="text",
                        speak_reply=bool(body.get("speak", True)),
                    )
                    self._send_json(HTTPStatus.OK, {"turn": res, "summary": agent.build_day_summary()})
                    return

                if path == "/api/talk/audio":
                    body = self._read_json()
                    audio_b64 = str(body.get("audio_b64", ""))
                    raw_ct = str(body.get("content_type", "audio/wav")).split(";", 1)[0].strip().lower()
                    if raw_ct not in ALLOWED_AUDIO_TYPES:
                        raise ValueError("Unsupported audio format.")
                    if not audio_b64:
                        raise ValueError("audio_b64 is required.")
                    audio_bytes = base64.b64decode(audio_b64, validate=True)
                    if not agent.voice.is_configured:
                        raise ValueError("Deepgram connector is not configured in this environment.")
                    t_stt = time.monotonic()
                    stt = agent.voice.transcribe(audio_bytes, content_type=raw_ct, keyterms=agent.nova3_keyterms())
                    stt_ms = round((time.monotonic() - t_stt) * 1000)
                    if not stt["text"]:
                        raise ValueError("Could not hear speech in that recording.")
                    res = agent.handle_turn(
                        text=stt["text"],
                        role="parent",
                        input_mode="voice",
                        speak_reply=True,
                    )
                    res["stt"] = {**stt, "elapsed_ms": stt_ms}
                    timings = {**(res.get("tool", {}).get("timings_ms") or {}), "stt": stt_ms}
                    res["tool"] = {**res.get("tool", {}), "stt": res["stt"], "timings_ms": timings}
                    db.update_conversation_tool(res["id"], res["tool"])
                    self._send_json(HTTPStatus.OK, {"turn": res, "summary": agent.build_day_summary()})
                    return

                if path == "/api/samples/voice/test":
                    if not agent.voice.is_configured:
                        raise ValueError("Deepgram connector is not configured in this environment.")
                    if not _cooldown_ok("voice_test", VOICE_TEST_COOLDOWN_SEC):
                        self._send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "Please wait a moment before running another voice test."})
                        return
                    settings.audio_dir.mkdir(parents=True, exist_ok=True)
                    sample_wav = settings.audio_dir / "sample-mom-question.wav"
                    with sample_wav_lock:
                        if not sample_wav.exists() or sample_wav.stat().st_size <= 44:
                            wav_bytes = agent.voice.speak("When is my next doctor appointment?")
                            if not wav_bytes or len(wav_bytes) <= 44:
                                raise RuntimeError("Could not synthesize Deepgram voice test clip.")
                            tmp_wav = settings.audio_dir / f".sample-{uuid.uuid4().hex[:8]}.wav"
                            tmp_wav.write_bytes(wav_bytes)
                            os.replace(tmp_wav, sample_wav)
                        else:
                            wav_bytes = sample_wav.read_bytes()
                    t_stt = time.monotonic()
                    stt = agent.voice.transcribe(wav_bytes, content_type="audio/wav", keyterms=agent.nova3_keyterms())
                    stt_ms = round((time.monotonic() - t_stt) * 1000)
                    if not stt["text"]:
                        raise RuntimeError("Deepgram Nova-3 returned an empty transcript.")
                    res = agent.handle_turn(
                        text=stt["text"],
                        role="parent",
                        input_mode="voice",
                        speak_reply=True,
                    )
                    res["stt"] = {**stt, "elapsed_ms": stt_ms}
                    timings = {**(res.get("tool", {}).get("timings_ms") or {}), "stt": stt_ms}
                    res["tool"] = {**res.get("tool", {}), "stt": res["stt"], "timings_ms": timings}
                    db.update_conversation_tool(res["id"], res["tool"])
                    self._send_json(HTTPStatus.OK, {"turn": res, "summary": agent.build_day_summary()})
                    return

                if path == "/api/box/archive":
                    if not _cooldown_ok("box_archive", BOX_COOLDOWN_SEC):
                        self._send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "Please wait a moment before archiving another care log."})
                        return
                    user = self._current_user()
                    actor = (user.get("name") or user.get("email") or "") if user else ""
                    auth_tag = "WorkOS caregiver" if user else "demo session"
                    res = agent.archive_care_log_to_box(actor=actor, auth_tag=auth_tag)
                    self._send_json(HTTPStatus.OK, {"archive": res, "summary": agent.build_day_summary()})
                    return

                m_box_scan = re.fullmatch(r"/api/box/inbox/([0-9]{1,32})/scan", path)
                if m_box_scan:
                    if not _cooldown_ok("box_scan", BOX_COOLDOWN_SEC):
                        self._send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "Please wait a moment before scanning another Box file."})
                        return
                    user = self._current_user()
                    actor = (user.get("name") or user.get("email") or "") if user else ""
                    auth_tag = "WorkOS caregiver" if user else "demo session"
                    res = agent.scan_box_inbox_file(m_box_scan.group(1), actor=actor, auth_tag=auth_tag)
                    self._send_json(HTTPStatus.OK, {"turn": res, "summary": agent.build_day_summary()})
                    return

                m_scan_smp = re.fullmatch(r"/api/samples/([^/]+)/scan", path)
                if m_scan_smp:
                    fname = m_scan_smp.group(1)
                    if fname not in SAMPLE_NAMES:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Sample not found"})
                        return
                    target = (SAMPLES_DIR / fname).resolve()
                    if SAMPLES_DIR not in target.parents or not target.is_file():
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Sample not found"})
                        return
                    extracted = agent.sandbox.extract_untrusted_file(target)
                    sandbox_meta = agent.format_sandbox_forensics(extracted, fname)
                    res = agent.handle_turn(
                        text=extracted.get("text", "") or f"Uploaded {fname}",
                        role="parent",
                        input_mode="sample",
                        active_pdf_flags=extracted.get("active_flags") or [],
                        speak_reply=True,
                    )
                    res["sandbox"] = sandbox_meta
                    timings = {**(res.get("tool", {}).get("timings_ms") or {}), "sandbox": sandbox_meta["elapsed_ms"]}
                    if sandbox_meta.get("checkpoint_reset", {}).get("reset_ms"):
                        timings["reset"] = sandbox_meta["checkpoint_reset"]["reset_ms"]
                    res["tool"] = {**res.get("tool", {}), "sandbox": sandbox_meta, "timings_ms": timings}
                    db.update_conversation_tool(res["id"], res["tool"])
                    if sandbox_meta.get("checkpoint_reset", {}).get("restored"):
                        cr = sandbox_meta["checkpoint_reset"]
                        db.add_event("sandbox", "ok", _clock_now(), f"Sandbox restored to {cr['baseline']}", f"Checkpoint wipe verified clean in {cr['reset_ms']} ms after {fname[:32]}")
                    self._send_json(HTTPStatus.OK, {"turn": res, "summary": agent.build_day_summary()})
                    return

                if path == "/api/scan-attachment":
                    body = self._read_json()
                    raw_name = str(body.get("filename", "attachment.pdf"))
                    base_name = re.split(r"[/\\]", raw_name)[-1]
                    filename = re.sub(r"[^A-Za-z0-9._-]", "_", base_name).strip("._") or "file.pdf"
                    raw_b64 = str(body.get("content_b64", ""))
                    if not raw_b64:
                        raise ValueError("content_b64 is required.")
                    raw_bytes = base64.b64decode(raw_b64, validate=True)
                    with tempfile.TemporaryDirectory(prefix="saha-scan-") as td:
                        tmp_file = Path(td) / filename
                        tmp_file.write_bytes(raw_bytes)
                        extracted = agent.sandbox.extract_untrusted_file(tmp_file)
                    sandbox_meta = agent.format_sandbox_forensics(extracted, filename)
                    res = agent.handle_turn(
                        text=extracted.get("text", "") or f"Uploaded {filename}",
                        role="parent",
                        input_mode="attachment",
                        active_pdf_flags=extracted.get("active_flags") or [],
                        speak_reply=True,
                    )
                    res["sandbox"] = sandbox_meta
                    timings = {**(res.get("tool", {}).get("timings_ms") or {}), "sandbox": sandbox_meta["elapsed_ms"]}
                    if sandbox_meta.get("checkpoint_reset", {}).get("reset_ms"):
                        timings["reset"] = sandbox_meta["checkpoint_reset"]["reset_ms"]
                    res["tool"] = {**res.get("tool", {}), "sandbox": sandbox_meta, "timings_ms": timings}
                    db.update_conversation_tool(res["id"], res["tool"])
                    if sandbox_meta.get("checkpoint_reset", {}).get("restored"):
                        cr = sandbox_meta["checkpoint_reset"]
                        db.add_event("sandbox", "ok", _clock_now(), f"Sandbox restored to {cr['baseline']}", f"Checkpoint wipe verified clean in {cr['reset_ms']} ms after {filename[:32]}")
                    self._send_json(HTTPStatus.OK, {"turn": res, "summary": agent.build_day_summary()})
                    return

                m_med = re.fullmatch(r"/api/medicines/([^/]+)/toggle", path)
                if m_med and SAFE_ID_RE.match(m_med.group(1)):
                    body = self._read_json(max_bytes=4096)
                    new_status = body.get("status")
                    if new_status not in ("taken", "due"):
                        raise ValueError("status must be 'taken' or 'due'.")
                    med = db.mark_medicine_status(m_med.group(1), new_status)
                    if not med:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Medicine not found"})
                        return
                    db.add_event("dose", "ok" if new_status == "taken" else "warn", _clock_now(), f"{med['name']} marked {new_status}", f"{med['dose']} ({med['slot']})")
                    self._send_json(HTTPStatus.OK, {"medicine": med, "summary": agent.build_day_summary()})
                    return

                m_al = re.fullmatch(r"/api/alerts/([^/]+)/resolve", path)
                if m_al and SAFE_ID_RE.match(m_al.group(1)):
                    if not db.resolve_alert(m_al.group(1)):
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Alert not found"})
                        return
                    user = self._current_user()
                    actor = (user.get("name") or user.get("email")) if user else agent.get_profile()["caregiver_name"]
                    auth_tag = "WorkOS caregiver" if user else "demo session"
                    db.add_event("safety", "ok", _clock_now(), "Safety warning reviewed", f"Reviewed by {actor} ({auth_tag})")
                    self._send_json(HTTPStatus.OK, {"ok": True, "summary": agent.build_day_summary()})
                    return

                if path == "/api/sandbox/drill":
                    if not _cooldown_ok("drill", DRILL_COOLDOWN_SEC):
                        self._send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "Please wait a few seconds before running another drill."})
                        return
                    res = agent.sandbox.run_drill()
                    passed = (
                        bool(res.get("egress_blocked"))
                        and bool(res.get("fs_blocked", True))
                        and bool(res.get("bwrap_used", True))
                        and bool(res.get("host_canary_isolated", True))
                        and not bool(res.get("canary_exfiltrated"))
                    )
                    bytes_out = res.get("bytes_exfiltrated")
                    bytes_txt = "unknown bytes" if bytes_out is None or bytes_out < 0 else f"{bytes_out} bytes"
                    db.add_event(
                        "drill",
                        "ok" if passed else "alert",
                        _clock_now(),
                        "Isolation drill passed" if passed else "Isolation drill alert",
                        f"{bytes_txt} leaked · {res.get('elapsed_ms')} ms · egress {'blocked' if res.get('egress_blocked') else 'open'}",
                    )
                    self._send_json(HTTPStatus.OK, res)
                    return

                if path == "/api/settings":
                    body = self._read_json(max_bytes=4096)
                    parent_name = _str_field(body, "parent_name")
                    caregiver_name = _str_field(body, "caregiver_name")
                    emergency_contact = _str_field(body, "emergency_contact")
                    if not parent_name or not caregiver_name:
                        raise ValueError("Parent name and caregiver name are required.")
                    profile = agent.update_profile(
                        parent_name=parent_name,
                        caregiver_name=caregiver_name,
                        emergency_contact=emergency_contact or "Local emergency services or neighbor",
                    )
                    db.add_event("profile", "ok", _clock_now(), "Updated family profile", f"{profile['parent_name']} / {profile['caregiver_name']}")
                    self._send_json(HTTPStatus.OK, {"profile": profile, "summary": agent.build_day_summary()})
                    return

                if path == "/api/medicines":
                    body = self._read_json(max_bytes=4096)
                    name = redact_sensitive(_str_field(body, "name"))
                    dose = redact_sensitive(_str_field(body, "dose"))
                    schedule_time = _str_field(body, "schedule_time")
                    slot = _str_field(body, "slot", "Morning") or "Morning"
                    notes = redact_sensitive(_str_field(body, "notes"))
                    raw_wf = body.get("with_food", True)
                    if not isinstance(raw_wf, bool):
                        raise ValueError("with_food must be a boolean.")
                    if not name or not dose or not SCHEDULE_TIME_RE.fullmatch(schedule_time):
                        raise ValueError("Name, dose, and valid HH:MM (00:00-23:59) schedule_time are required.")
                    if len(name) > 80 or len(dose) > 40 or len(notes) > 240:
                        raise ValueError("Medicine fields exceed max length.")
                    mid = f"med-{uuid.uuid4().hex[:8]}"
                    med = db.create_or_update_medicine(
                        {
                            "id": mid,
                            "name": name,
                            "dose": dose,
                            "schedule_time": schedule_time,
                            "slot": slot[:30],
                            "with_food": raw_wf,
                            "status": "due",
                            "taken_at": None,
                            "notes": notes,
                        }
                    )
                    db.add_event("dose", "ok", _clock_now(), f"Added {name} {dose}", f"Scheduled at {schedule_time} ({slot})")
                    self._send_json(HTTPStatus.CREATED, {"medicine": med, "summary": agent.build_day_summary()})
                    return

                m_med_edit = re.fullmatch(r"/api/medicines/([^/]+)", path)
                if m_med_edit and SAFE_ID_RE.match(m_med_edit.group(1)):
                    body = self._read_json(max_bytes=4096)
                    existing = next((m for m in db.list_medicines() if m["id"] == m_med_edit.group(1)), None)
                    if not existing:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Medicine not found"})
                        return
                    name = redact_sensitive(_str_field(body, "name", existing["name"])) if "name" in body else existing["name"]
                    dose = redact_sensitive(_str_field(body, "dose", existing["dose"])) if "dose" in body else existing["dose"]
                    schedule_time = _str_field(body, "schedule_time", existing["schedule_time"]) if "schedule_time" in body else existing["schedule_time"]
                    slot = (_str_field(body, "slot", existing["slot"]) if "slot" in body else existing["slot"]) or existing["slot"]
                    notes = redact_sensitive(_str_field(body, "notes", existing["notes"])) if "notes" in body else existing["notes"]
                    raw_wf = body.get("with_food", existing["with_food"])
                    if not isinstance(raw_wf, bool):
                        raise ValueError("with_food must be a boolean.")
                    if not name or not dose or not SCHEDULE_TIME_RE.fullmatch(schedule_time):
                        raise ValueError("Name, dose, and valid HH:MM (00:00-23:59) schedule_time are required.")
                    if len(name) > 80 or len(dose) > 40 or len(notes) > 240:
                        raise ValueError("Medicine fields exceed max length.")
                    med = db.create_or_update_medicine(
                        {
                            **existing,
                            "name": name,
                            "dose": dose,
                            "schedule_time": schedule_time,
                            "slot": slot[:30],
                            "with_food": raw_wf,
                            "notes": notes,
                        }
                    )
                    db.add_event("dose", "ok", _clock_now(), f"Updated {med['name']} {med['dose']}", f"Scheduled at {med['schedule_time']} ({med['slot']})")
                    self._send_json(HTTPStatus.OK, {"medicine": med, "summary": agent.build_day_summary()})
                    return

                if path == "/api/tasks":
                    body = self._read_json(max_bytes=4096)
                    title = redact_sensitive(_str_field(body, "title"))
                    due_label = _str_field(body, "due_label", "Today") or "Today"
                    assignee = _str_field(body, "assignee") or agent.get_profile()["parent_name"]
                    if not title or len(title) > 180:
                        raise ValueError("Task title is required (max 180 chars).")
                    tid = f"task-{uuid.uuid4().hex[:8]}"
                    task = db.add_task(tid, title, due_label[:60], assignee[:80])
                    db.add_event("task", "ok", _clock_now(), f"Added task: {title[:60]}", f"{due_label} · {assignee}")
                    self._send_json(HTTPStatus.CREATED, {"task": task, "summary": agent.build_day_summary()})
                    return

                m_task = re.fullmatch(r"/api/tasks/([^/]+)/toggle", path)
                if m_task and SAFE_ID_RE.match(m_task.group(1)):
                    body = self._read_json(max_bytes=1024)
                    new_status = body.get("status")
                    if new_status not in ("pending", "done"):
                        raise ValueError("status must be 'pending' or 'done'.")
                    task = db.set_task_status(m_task.group(1), new_status)
                    if not task:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Task not found"})
                        return
                    db.add_event("task", "ok", _clock_now(), f"Task marked {new_status}", task["title"][:120])
                    self._send_json(HTTPStatus.OK, {"task": task, "summary": agent.build_day_summary()})
                    return

                if path == "/api/memories":
                    body = self._read_json(max_bytes=8192)
                    title = redact_sensitive(_str_field(body, "title"))
                    text = redact_sensitive(_str_field(body, "text"))
                    kind = (_str_field(body, "kind", "note") or "note").lower()
                    tags = redact_sensitive(_str_field(body, "tags") or f"{kind} {title}")
                    if kind not in ALLOWED_MEMORY_KINDS:
                        raise ValueError("Invalid memory kind.")
                    if not title or not text:
                        raise ValueError("Title and memory text are required.")
                    if len(title) > 140 or len(text) > 1800:
                        raise ValueError("Title max 140 chars; memory text max 1800 chars.")
                    mid = f"mem-{uuid.uuid4().hex[:8]}"
                    db.upsert_memory(mid, kind, title, text, tags, "local_index")
                    src = agent.memory.upsert(mid, kind, title, text, tags=tags)
                    synced = (not agent.memory.is_configured) or (src == "pinecone_gateway")
                    if src != "local_index":
                        db.upsert_memory(mid, kind, title, text, tags, src)
                    db.add_event("memory", "ok" if synced else "warn", _clock_now(), f"Added memory: {title[:40]}", f"Stored via {src}")
                    self._send_json(HTTPStatus.CREATED, {"id": mid, "source": src, "synced": synced})
                    return

                m_mem_edit = re.fullmatch(r"/api/memories/([^/]+)", path)
                if m_mem_edit and SAFE_ID_RE.match(m_mem_edit.group(1)):
                    body = self._read_json(max_bytes=8192)
                    mid = m_mem_edit.group(1)
                    existing = next((m for m in db.list_memories() if m["id"] == mid), None)
                    if not existing:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Memory not found"})
                        return
                    title = redact_sensitive(_str_field(body, "title", existing["title"])) if "title" in body else existing["title"]
                    text = redact_sensitive(_str_field(body, "text", existing["text"])) if "text" in body else existing["text"]
                    kind = (_str_field(body, "kind", existing["kind"]) if "kind" in body else existing["kind"]).lower()
                    tags = redact_sensitive(_str_field(body, "tags", existing.get("tags", ""))) if "tags" in body else existing.get("tags", f"{kind} {title}")
                    if kind not in ALLOWED_MEMORY_KINDS or not title or not text:
                        raise ValueError("Valid kind, title, and text are required.")
                    if len(title) > 140 or len(text) > 1800:
                        raise ValueError("Title max 140 chars; memory text max 1800 chars.")
                    db.upsert_memory(mid, kind, title, text, tags, "local_index")
                    src = agent.memory.upsert(mid, kind, title, text, tags=tags)
                    synced = (not agent.memory.is_configured) or (src == "pinecone_gateway")
                    if src != "local_index":
                        db.upsert_memory(mid, kind, title, text, tags, src)
                    db.add_event("memory", "ok" if synced else "warn", _clock_now(), f"Updated memory: {title[:40]}", f"Synced via {src}")
                    self._send_json(HTTPStatus.OK, {"id": mid, "source": src, "synced": synced})
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            except (ValueError, binascii.Error) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except RuntimeError as exc:
                logger.warning("Runtime error on %s: %s", path, exc)
                self._send_json(HTTPStatus.BAD_GATEWAY, {"error": str(exc)})
            except Exception as exc:  # noqa: BLE001
                logger.exception("Unhandled error on %s: %s", path, exc)
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Request failed."})

        def do_PUT(self) -> None:
            parsed = urlparse(self.path)
            if not re.fullmatch(r"/api/(medicines|memories)/[^/]+", parsed.path):
                self._send_json(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "PUT is only supported for editing medicines and memories."})
                return
            self.do_POST()

        def do_DELETE(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if not self._check_csrf():
                self._send_json(HTTPStatus.FORBIDDEN, {"error": f"Missing {CSRF_HEADER} header"})
                return
            if not self._is_authorized_mutation():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Caregiver sign-in required in read-only mode."})
                return
            m_med = re.fullmatch(r"/api/medicines/([^/]+)", path)
            if m_med and SAFE_ID_RE.match(m_med.group(1)):
                existing_med = next((m for m in db.list_medicines() if m["id"] == m_med.group(1)), None)
                if not existing_med or not db.delete_medicine(m_med.group(1)):
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Medicine not found"})
                    return
                db.add_event("dose", "warn", _clock_now(), f"Removed {existing_med['name']}", f"{existing_med['dose']} ({existing_med['slot']})")
                self._send_json(HTTPStatus.OK, {"ok": True, "summary": agent.build_day_summary()})
                return
            m_mem = re.fullmatch(r"/api/memories/([^/]+)", path)
            if m_mem and SAFE_ID_RE.match(m_mem.group(1)):
                mid = m_mem.group(1)
                existing_mem = next((m for m in db.list_memories() if m["id"] == mid), None)
                if not existing_mem or not db.delete_memory(mid):
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Memory not found"})
                    return
                del_src = agent.memory.delete(mid)
                synced = (not agent.memory.is_configured) or (del_src == "pinecone_gateway")
                detail = f"{existing_mem['kind']} · synced" if synced else f"{existing_mem['kind']} · removed locally (gateway refused delete)"
                db.add_event("memory", "ok" if synced else "warn", _clock_now(), f"Removed {existing_mem['title'][:40]}", detail)
                self._send_json(HTTPStatus.OK, {"ok": True, "synced": synced, "source": del_src})
                return
            m_task = re.fullmatch(r"/api/tasks/([^/]+)", path)
            if m_task and SAFE_ID_RE.match(m_task.group(1)):
                if not db.delete_task(m_task.group(1)):
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Task not found"})
                    return
                self._send_json(HTTPStatus.OK, {"ok": True, "summary": agent.build_day_summary()})
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    return SahaHandler


def run_server(settings: Settings) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    db = SahaDB(settings.db_path)
    agent = SahaAgent(settings, db)
    seeded = agent.seed_defaults()
    handler = make_handler(settings, db, agent)
    server = ThreadingHTTPServer((settings.host, settings.port), handler)
    server.daemon_threads = True
    print(
        f"Saha listening at http://{settings.host}:{settings.port} "
        f"(deepgram={agent.voice.is_configured}, pinecone={agent.memory.is_configured}, "
        f"workos={agent.auth.is_configured}, sandbox_remote={agent.sandbox.is_configured}, "
        f"readonly={settings.public_readonly}, pinecone_seeded={seeded['memories_synced_to_pinecone']})",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        db.close()
