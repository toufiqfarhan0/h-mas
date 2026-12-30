"""Deepgram Sprites gateway client (prerecorded STT + HTTP TTS)."""
from __future__ import annotations

import urllib.parse
from typing import Any

from .http_client import http_bytes, http_json


class DeepgramConnector:
    def __init__(self, gateway_base: str = "") -> None:
        self.base = gateway_base.rstrip("/")

    @property
    def is_live(self) -> bool:
        return bool(self.base)

    def transcribe_prerecorded(self, audio_bytes: bytes, content_type: str = "audio/wav") -> list[dict[str, Any]]:
        if not self.base:
            raise RuntimeError("Deepgram gateway URL is not configured.")
        url = (
            f"{self.base}/v1/listen"
            "?model=nova-3&smart_format=true&punctuate=true&diarize=true&utterances=true"
        )
        data = http_json("POST", url, payload=audio_bytes, headers={"Content-Type": content_type}, timeout=120)
        return parse_deepgram_utterances(data)

    def synthesize_briefing(self, text: str, model: str = "aura-2-thalia-en") -> bytes:
        if not self.base:
            raise RuntimeError("Deepgram gateway URL is not configured.")
        query = urllib.parse.urlencode({"model": model})
        url = f"{self.base}/v1/speak?{query}"
        return http_bytes("POST", url, payload={"text": text[:1500]}, timeout=60)


def parse_deepgram_utterances(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize Deepgram Nova-3 utterance objects into compact speaker segments."""
    raw_utterances = payload.get("results", {}).get("utterances") or []
    segments: list[dict[str, Any]] = []
    for item in raw_utterances:
        raw_speaker = item.get("speaker")
        speaker_idx = int(raw_speaker) if raw_speaker is not None else 0
        transcript = str(item.get("transcript") or "").strip()
        if not transcript:
            continue
        segments.append(
            {
                "speaker": f"Speaker {speaker_idx + 1}",
                "start": round(float(item.get("start") or 0.0), 2),
                "end": round(float(item.get("end") or 0.0), 2),
                "text": transcript,
                "confidence": round(float(item.get("confidence") or 0.0), 3),
            }
        )
    if segments:
        return segments

    channels = payload.get("results", {}).get("channels") or []
    if channels:
        alts = channels[0].get("alternatives") or []
        if alts and alts[0].get("transcript"):
            words = alts[0].get("words") or []
            start = float(words[0].get("start", 0.0)) if words else 0.0
            end = float(words[-1].get("end", max(start + 1.0, 2.0))) if words else max(start + 1.0, 2.0)
            return [
                {
                    "speaker": "Speaker 1",
                    "start": round(start, 2),
                    "end": round(end, 2),
                    "text": str(alts[0]["transcript"]).strip(),
                    "confidence": round(float(alts[0].get("confidence") or 0.0), 3),
                }
            ]
    return []
