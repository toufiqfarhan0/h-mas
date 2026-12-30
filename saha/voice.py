"""Deepgram Nova-3 STT and Aura-2 HTTP TTS through Fly.io Sprites gateway."""
from __future__ import annotations

import json
import logging
import urllib.parse
import urllib.request
from typing import Any

logger = logging.getLogger(__name__)


class VoiceClient:
    def __init__(self, gateway_base: str = "", tts_model: str = "aura-2-thalia-en") -> None:
        self.base = gateway_base.rstrip("/")
        self.tts_model = tts_model

    @property
    def is_configured(self) -> bool:
        return bool(self.base)

    def transcribe(self, audio_bytes: bytes, content_type: str = "audio/wav") -> dict[str, Any]:
        """Transcribe prerecorded parent speech using Deepgram Nova-3."""
        if not self.base:
            raise RuntimeError("Deepgram gateway is not configured.")
        url = f"{self.base}/v1/listen?model=nova-3&smart_format=true&punctuate=true&detect_language=true"
        req = urllib.request.Request(
            url,
            data=audio_bytes,
            headers={"Content-Type": content_type},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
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
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                audio = resp.read()
                return audio if len(audio) > 44 else None
        except Exception as exc:  # noqa: BLE001
            logger.warning("Deepgram Aura-2 synthesis failed: %s", exc)
            return None
