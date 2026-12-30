"""Unit tests for connector parsing, local cross-case search, and evidence zips."""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from orchestrator.connectors.box import BoxConnector, build_evidence_zip
from orchestrator.connectors.deepgram import parse_deepgram_utterances
from orchestrator.connectors.pinecone import search_local_cases
from orchestrator.connectors.workos import WorkOSAuthSeam


def test_parse_deepgram_utterances_normalizes_speakers() -> None:
    sample = {
        "results": {
            "utterances": [
                {"speaker": 0, "start": 0.25, "end": 3.1, "transcript": "Total quote is $420.", "confidence": 0.98},
                {"speaker": 1, "start": 3.5, "end": 5.0, "transcript": "Sounds good.", "confidence": 0.95},
            ]
        }
    }
    parsed = parse_deepgram_utterances(sample)
    assert len(parsed) == 2
    assert parsed[0]["speaker"] == "Speaker 1"
    assert parsed[1]["speaker"] == "Speaker 2"
    assert parsed[0]["start"] == 0.25


def test_search_local_cases_boosts_matching_vendor() -> None:
    cases = [
        {"id": "c1", "title": "Sink repair", "vendor": "Harborline Plumbing", "category": "Repair", "summary": "Price jump", "verdict": "CONTRADICTION"},
        {"id": "c2", "title": "Heater flush", "vendor": "Harborline Plumbing", "category": "Repair", "summary": "Fee added", "verdict": "CONTRADICTION"},
        {"id": "c3", "title": "Cleaning", "vendor": "Brightway", "category": "Cleaning", "summary": "Exact match", "verdict": "VERIFIED_MATCH"},
    ]
    hits = search_local_cases(cases, vendor="Harborline Plumbing", query_text="repair price", exclude_id="c1")
    assert hits
    assert hits[0]["case_id"] == "c2"
    assert hits[0]["source"] == "local_index"


def test_build_evidence_zip_contains_manifest_and_hashes(tmp_path: Path) -> None:
    case = {
        "id": "case-test",
        "title": "Test",
        "vendor": "Vendor A",
        "verdict": "CONTRADICTION",
        "summary": "Delta found",
        "total_delta_cents": 5000,
        "audio_filename": "call.wav",
        "audio_sha256": "abc123",
        "doc_filename": "inv.pdf",
        "doc_sha256": "def456",
        "findings": [],
        "alarms": {"level": "GREEN"},
        "counterparty": {"state": "pending"},
        "created_at": "2026-12-29T00:00:00Z",
    }
    raw, digest = build_evidence_zip(case, [], audio_bytes=b"WAVDATA", doc_bytes=b"%PDFDATA")
    assert len(digest) == 64
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        names = set(zf.namelist())
        assert "ledger.json" in names
        assert "original/call.wav" in names
        assert "original/inv.pdf" in names
        manifest = json.loads(zf.read("ledger.json").decode("utf-8"))
        assert manifest["audio_sha256"] == "abc123"

    vault = BoxConnector(gateway_base="", local_vault_dir=tmp_path / "vault")
    res = vault.vault_packet("case-test", "case-test.zip", raw, digest)
    assert res["vaulted"] is True
    assert res["immutable_policy"] == "write_only_no_delete"


def test_workos_auth_url_contains_required_params() -> None:
    seam = WorkOSAuthSeam(api_key="sk_test", client_id="client_123", redirect_uri="http://127.0.0.1:8090/cb")
    url = seam.authorization_url("state-xyz")
    assert "client_id=client_123" in url
    assert "provider=authkit" in url
    assert "state=state-xyz" in url
