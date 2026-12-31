"""Deepgram Nova-3 STT and Aura-2 HTTP TTS through Fly.io Sprites gateway."""
from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

logger = logging.getLogger(__name__)
MAX_STT_JSON_BYTES = 1_000_000
MAX_TTS_AUDIO_BYTES = 10 * 1024 * 1024
TRANSIENT_HTTP = frozenset({502, 503, 504})


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


class VoiceClient:
    def __init__(self, gateway_base: str = "", tts_model: str = "aura-2-thalia-en") -> None:
        self.base = gateway_base.rstrip("/")
        self.tts_model = tts_model

    @property
    def is_configured(self) -> bool:
        return bool(self.base)

    def transcribe(
        self,
        audio_bytes: bytes,
        content_type: str = "audio/wav",
        keyterms: list[str] | None = None,
    ) -> dict[str, Any]:
        """Transcribe prerecorded parent speech using Deepgram Nova-3 with live domain keyterm priming."""
        if not self.base:
            raise RuntimeError("Deepgram gateway is not configured.")
        params: list[tuple[str, str]] = [
            ("model", "nova-3"),
            ("smart_format", "true"),
            ("punctuate", "true"),
            ("detect_language", "true"),
        ]
        clean_terms: list[str] = []
        seen: set[str] = set()
        for raw_term in keyterms or []:
            term = " ".join(str(raw_term or "").split()).strip()[:48]
            low = term.lower()
            if term and low not in seen:
                seen.add(low)
                clean_terms.append(term)
                params.append(("keyterm", term))
            if len(clean_terms) >= 25:
                break
        url = f"{self.base}/v1/listen?{urllib.parse.urlencode(params)}"
        data: dict[str, Any] = {}
        for attempt in range(2):
            req = urllib.request.Request(
                url,
                data=audio_bytes,
                headers={"Content-Type": content_type},
                method="POST",
            )
            try:
                with _OPENER.open(req, timeout=60) as resp:
                    raw = resp.read(MAX_STT_JSON_BYTES + 1)
                    if len(raw) > MAX_STT_JSON_BYTES:
                        raise RuntimeError("Deepgram STT response exceeded limit.")
                    data = json.loads(raw.decode("utf-8"))
                break
            except urllib.error.HTTPError as exc:
                if exc.code in TRANSIENT_HTTP and attempt == 0:
                    _ = exc.read(4096)
                    time.sleep(0.5)
                    continue
                raise
        channel = (data.get("results", {}).get("channels") or [{}])[0]
        alt = (channel.get("alternatives") or [{}])[0]
        transcript = str(alt.get("transcript", "")).strip()
        language = str(channel.get("detected_language") or "en")
        confidence = round(float(alt.get("confidence") or 0.0), 3)
        return {
            "text": transcript,
            "language": language,
            "confidence": confidence,
            "source": "deepgram_nova3",
            "keyterms_used": len(clean_terms),
            "keyterms": clean_terms[:8],
        }

    def speak(self, text: str) -> bytes | None:
        """Synthesize a calm WAV reply via Deepgram Aura-2 HTTP TTS."""
        if not self.base or not text.strip():
            return None
        query = urllib.parse.urlencode(
            {"model": self.tts_model, "encoding": "linear16", "container": "wav"}
        )
        url = f"{self.base}/v1/speak?{query}"
        payload = json.dumps({"text": text[:1200]}).encode("utf-8")
        for attempt in range(2):
            req = urllib.request.Request(
                url,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with _OPENER.open(req, timeout=30) as resp:
                    audio = resp.read(MAX_TTS_AUDIO_BYTES + 1)
                    if len(audio) > MAX_TTS_AUDIO_BYTES:
                        logger.warning("Deepgram Aura-2 audio exceeded limit")
                        return None
                    return audio if len(audio) > 44 else None
            except urllib.error.HTTPError as exc:
                if exc.code in TRANSIENT_HTTP and attempt == 0:
                    _ = exc.read(4096)
                    time.sleep(0.5)
                    continue
                logger.warning("Deepgram Aura-2 synthesis failed: %s", exc)
                return None
            except Exception as exc:  # noqa: BLE001
                logger.warning("Deepgram Aura-2 synthesis failed: %s", exc)
                return None
        return None
