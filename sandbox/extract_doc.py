"""Safe document text extraction and PDF active-content scanner.

Runs inside the connector-less sandbox worker (never on the orchestrator Sprite).
Uses only Python stdlib plus optional poppler (`pdftotext`/`pdfinfo`).
"""
from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Tuple

MAX_EXTRACTED_CHARS = 24_000
MAX_PDF_PAGES = 12
MAX_FILE_BYTES = 15 * 1024 * 1024

ACTIVE_PDF_TOKENS: Tuple[str, ...] = (
    "/JavaScript",
    "/JS",
    "/OpenAction",
    "/AA",
    "/Launch",
    "/EmbeddedFile",
    "/SubmitForm",
    "/ObjStm",
    "/RichMedia",
    "/XFA",
    "/AcroForm",
    "/GoToR",
    "/GoToE",
    "/ImportData",
)

PDF_HEX_ESCAPE_RE = re.compile(rb"#([0-9A-Fa-f]{2})")
PDF_LITERAL_TEXT_RE = re.compile(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*Tj")
PDF_ARRAY_TEXT_RE = re.compile(rb"\[(.*?)\]\s*TJ", re.DOTALL)
PDF_HEX_TOKEN_RE = re.compile(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)")
PDF_ESCAPE_RE = re.compile(r"\\([()\\nrt])")
ESCAPE_MAP = {"(": "(", ")": ")", "\\": "\\", "n": "\n", "r": "\r", "t": "\t"}


@dataclass(frozen=True)
class ExtractionResult:
    text: str
    page_count: int
    truncated: bool
    method: str
    active_flags: Tuple[str, ...]


def _strip_stream_bodies(raw: bytes) -> bytes:
    """Linear-time stream body stripper (avoids regex backtracking)."""
    out = bytearray()
    pos = 0
    length = len(raw)
    while pos < length:
        idx = raw.find(b"stream", pos)
        if idx == -1:
            out.extend(raw[pos:])
            break
        # Check stream marker sits on a line boundary after a dict
        after = idx + 6
        if after < length and raw[after : after + 2] == b"\r\n":
            body_start = after + 2
        elif after < length and raw[after : after + 1] == b"\n":
            body_start = after + 1
        else:
            out.extend(raw[pos:after])
            pos = after
            continue
        end_idx = raw.find(b"endstream", body_start)
        if end_idx == -1:
            # Unclosed stream marker: keep content intact so tokens cannot hide
            out.extend(raw[pos:])
            break
        out.extend(raw[pos:idx])
        out.extend(b" ")
        pos = end_idx + 9
    return bytes(out)


def _decode_pdf_name_hex(data: bytes) -> bytes:
    """Decode PDF #XX hex escapes in dictionary names (e.g. /Java#53cript)."""
    return PDF_HEX_ESCAPE_RE.sub(lambda m: bytes([int(m.group(1), 16)]), data)


def scan_pdf_active_content(raw: bytes) -> Tuple[str, ...]:
    """Return active-content token names found outside PDF stream bodies."""
    if b"%PDF" not in raw[:1024]:
        return ()
    stripped = _decode_pdf_name_hex(_strip_stream_bodies(raw))
    found = []
    for token in ACTIVE_PDF_TOKENS:
        tb = token.encode("ascii")
        if re.search(rb"(?<![A-Za-z0-9])" + re.escape(tb) + rb"(?![A-Za-z0-9])", stripped):
            found.append(token.lstrip("/"))
    return tuple(found)


def _unescape_pdf_string(chunk: bytes) -> str:
    text = chunk.decode("latin-1", errors="replace")
    return PDF_ESCAPE_RE.sub(lambda m: ESCAPE_MAP.get(m.group(1), m.group(1)), text)


def _extract_pdf_fallback(raw: bytes) -> Tuple[str, int]:
    """Lightweight stdlib fallback for simple uncompressed PDFs."""
    pages = max(1, len(re.findall(rb"/Type\s*/Page\b(?!s)", raw)))
    parts = []
    for match in PDF_LITERAL_TEXT_RE.finditer(raw):
        parts.append(_unescape_pdf_string(match.group(1)))
    for arr in PDF_ARRAY_TEXT_RE.finditer(raw):
        segment = "".join(_unescape_pdf_string(m.group(1)) for m in PDF_HEX_TOKEN_RE.finditer(arr.group(1)))
        if segment:
            parts.append(segment)
    return "\n".join(parts).strip(), pages


def _extract_with_poppler(path: Path) -> Tuple[str, int] | None:
    pdftotext = shutil.which("pdftotext")
    if not pdftotext:
        return None
    page_count = 1
    pdfinfo = shutil.which("pdfinfo")
    if pdfinfo:
        info = subprocess.run(
            [pdfinfo, str(path)],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=15,
            check=False,
        )
        m = re.search(r"^Pages:\s+(\d+)", info.stdout, re.MULTILINE)
        if m:
            page_count = max(1, int(m.group(1)))
    proc = subprocess.run(
        [pdftotext, "-f", "1", "-l", str(MAX_PDF_PAGES), "-layout", str(path), "-"],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=20,
        check=False,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout.strip(), page_count


def _extract_with_pypdf(path: Path) -> Tuple[str, int] | None:
    try:
        from pypdf import PdfReader  # type: ignore
    except ImportError:
        return None
    try:
        reader = PdfReader(str(path))
        total = len(reader.pages)
        chunks = []
        for page in reader.pages[:MAX_PDF_PAGES]:
            chunks.append((page.extract_text() or "").strip())
        return "\n\n".join(c for c in chunks if c).strip(), max(1, total)
    except Exception:  # noqa: BLE001
        return None


def extract_document(path: Path) -> ExtractionResult:
    """Extract text and safety flags from a PDF or plain-text document."""
    size = path.stat().st_size
    if size > MAX_FILE_BYTES:
        raise ValueError(f"Document exceeds maximum allowed size ({MAX_FILE_BYTES} bytes).")
    raw = path.read_bytes()
    suffix = path.suffix.lower()

    if suffix == ".pdf" or b"%PDF" in raw[:1024]:
        active_flags = scan_pdf_active_content(raw)
        extracted = _extract_with_poppler(path)
        method = "pdftotext"
        if extracted is None:
            extracted = _extract_with_pypdf(path)
            method = "pypdf"
        if extracted is None:
            extracted = _extract_pdf_fallback(raw)
            method = "pdf_stdlib"

        text, page_count = extracted
        truncated = page_count > MAX_PDF_PAGES or len(text) > MAX_EXTRACTED_CHARS
        return ExtractionResult(
            text=text[:MAX_EXTRACTED_CHARS],
            page_count=page_count,
            truncated=truncated,
            method=method,
            active_flags=active_flags,
        )

    if suffix in (".txt", ".md", ".csv", ".json"):
        decoded = raw.decode("utf-8", errors="replace")
        truncated = len(decoded) > MAX_EXTRACTED_CHARS
        return ExtractionResult(
            text=decoded[:MAX_EXTRACTED_CHARS],
            page_count=1,
            truncated=truncated,
            method="utf8_text",
            active_flags=(),
        )

    raise ValueError(f"Unsupported document format: {suffix or 'unknown'}")
