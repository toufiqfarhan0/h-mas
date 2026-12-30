"""Unit tests for sandbox extraction, active PDF detection, and audio bounds."""
from __future__ import annotations

import math
from pathlib import Path

import pytest

from sandbox.extract_doc import extract_document, scan_pdf_active_content
from sandbox.slice_audio import validate_slice_window
from scripts.build_samples import write_text_pdf


def test_scan_pdf_detects_openaction_outside_streams() -> None:
    raw = b"%PDF-1.4\n1 0 obj << /OpenAction << /S /JavaScript >> >> endobj\n"
    flags = scan_pdf_active_content(raw)
    assert "OpenAction" in flags
    assert "JavaScript" in flags


def test_scan_pdf_ignores_tokens_inside_stream_body() -> None:
    raw = (
        b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n"
        b"2 0 obj << /Length 20 >>\nstream\n/JavaScript /OpenAction\nendstream\nendobj\n"
    )
    assert scan_pdf_active_content(raw) == ()


def test_extract_document_reads_generated_pdf_text(tmp_path: Path) -> None:
    pdf_path = tmp_path / "test_invoice.pdf"
    write_text_pdf(pdf_path, ["ACME REPAIR", "Total Due: $512.00"], include_js_marker=True)
    res = extract_document(pdf_path)
    assert "ACME REPAIR" in res.text
    assert "$512.00" in res.text
    assert "OpenAction" in res.active_flags
    assert "JavaScript" in res.active_flags


def test_validate_slice_window_rejects_bad_ranges() -> None:
    assert validate_slice_window(2.0, 5.5) == (2.0, 5.5)
    with pytest.raises(ValueError):
        validate_slice_window(-1.0, 2.0)
    with pytest.raises(ValueError):
        validate_slice_window(5.0, 4.0)
    with pytest.raises(ValueError):
        validate_slice_window(0.0, 30.0)
    with pytest.raises(ValueError):
        validate_slice_window(math.nan, 2.0)
