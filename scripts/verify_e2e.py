"""Live HTTP end-to-end smoke verifier against a running Promise Ledger server."""
from __future__ import annotations

import json
import sys
import urllib.request


def check(url: str) -> None:
    base = url.rstrip("/")
    with urllib.request.urlopen(f"{base}/api/health", timeout=10) as r:
        assert r.status == 200
        health = json.loads(r.read().decode("utf-8"))
        assert health["ok"] is True

    with urllib.request.urlopen(f"{base}/api/cases", timeout=10) as r:
        cases = json.loads(r.read().decode("utf-8"))["cases"]
        assert len(cases) >= 4, f"Expected 4 seeded cases, got {len(cases)}"
        verdicts = {c["id"]: c["verdict"] for c in cases}
        assert verdicts.get("case-kitchen-01") == "CONTRADICTION", verdicts
        assert verdicts.get("case-heater-02") == "CONTRADICTION", verdicts
        assert verdicts.get("case-hostile-03") == "QUARANTINE", verdicts
        assert verdicts.get("case-clean-04") == "VERIFIED_MATCH", verdicts

    # Confirm cross-case memory caught the repeat Harborline Plumbing vendor
    kitchen = next(c for c in cases if c["id"] == "case-kitchen-01")
    assert kitchen["pinecone_hits"], "Expected cross-case vendor hit on case-kitchen-01"

    # Confirm real audio clip is playable via Range request
    clip_url = kitchen["findings"][0]["clip_url"]
    assert clip_url, "Expected sliced WAV clip URL on first finding"
    req = urllib.request.Request(f"{base}{clip_url}", headers={"Range": "bytes=0-63"})
    with urllib.request.urlopen(req, timeout=10) as r:
        assert r.status == 206
        assert len(r.read()) == 64

    # Confirm sandbox drill succeeds with 0 bytes exfiltrated
    drill_req = urllib.request.Request(
        f"{base}/api/drill",
        data=b"{}",
        headers={"Content-Type": "application/json", "X-Promise-Ledger": "1"},
        method="POST",
    )
    with urllib.request.urlopen(drill_req, timeout=15) as r:
        drill = json.loads(r.read().decode("utf-8"))["drill"]
        assert drill["alarm"] == "RED"
        assert drill["bytes_exfiltrated"] == 0
        assert drill["checkpoint_restored"] is True

    print(f"E2E PASS: {len(cases)} cases, verdicts verified, cross-case hit active, Range clip 206 OK, drill contained.")


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8090"
    check(target)
