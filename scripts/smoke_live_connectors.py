"""Live connector smoke check executed inside promise-ctrl Sprite.

Tests Deepgram (prerecorded Nova-3 STT + HTTP TTS) and Pinecone through the
Sprites connector gateway (`http://sprite.internal/v1/gateway/...`).
Zero API keys touch this script or the Sprite filesystem.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

DEEPGRAM = "http://sprite.internal/v1/gateway/deepgram/vQOdGcVoWircmDboqo-r6Q"
PINECONE = "http://sprite.internal/v1/gateway/pinecone/hN73IlKlGu418qtPr7nUXQ"


def run_check() -> None:
    # 1. Pinecone live index list
    req = urllib.request.Request(f"{PINECONE}/indexes")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body = json.loads(r.read().decode("utf-8"))
            print(f"[PINECONE] HTTP {r.status} | indexes={[i.get('name') for i in body.get('indexes', [])]}")
    except urllib.error.HTTPError as e:
        print(f"[PINECONE] FAIL HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:200]}")

    # 2. Deepgram live HTTP TTS
    tts_req = urllib.request.Request(
        f"{DEEPGRAM}/v1/speak?model=aura-2-thalia-en&encoding=linear16&container=wav",
        data=json.dumps({"text": "Promise Ledger live check."}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(tts_req, timeout=30) as r:
            audio = r.read()
            print(f"[DEEPGRAM TTS] HTTP {r.status} | bytes={len(audio)} | type={r.headers.get('Content-Type')}")
    except urllib.error.HTTPError as e:
        print(f"[DEEPGRAM TTS] FAIL HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:200]}")

    # 3. Deepgram live Nova-3 prerecorded STT + diarization on real kitchen_call.wav
    wav_path = Path("/tmp/kitchen_call.wav")
    if wav_path.exists():
        stt_req = urllib.request.Request(
            f"{DEEPGRAM}/v1/listen?model=nova-3&smart_format=true&punctuate=true&diarize=true&utterances=true",
            data=wav_path.read_bytes(),
            headers={"Content-Type": "audio/wav"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(stt_req, timeout=60) as r:
                res = json.loads(r.read().decode("utf-8"))
                utts = res.get("results", {}).get("utterances") or []
                print(f"[DEEPGRAM STT] HTTP {r.status} | utterances={len(utts)}")
                for u in utts[:4]:
                    print(f"  Speaker {u.get('speaker')}: [{u.get('start'):.2f}-{u.get('end'):.2f}s] {u.get('transcript')}")
        except urllib.error.HTTPError as e:
            print(f"[DEEPGRAM STT] FAIL HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:200]}")
    else:
        print("[DEEPGRAM STT] skipped (no /tmp/kitchen_call.wav)")


if __name__ == "__main__":
    run_check()
