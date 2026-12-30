"""Deterministic contradiction verifier for Promise Ledger.

Core invariant: AI models may only *propose* structured spoken/written claims
with verbatim quotes and timestamps. Ordinary deterministic Python code computes
every currency delta, date drift, fee mismatch, injection flag, and final verdict.
"""
from __future__ import annotations

import hashlib
import math
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

MONEY_RE = re.compile(
    r"(?P<neg1>-)?\s*\$\s*(?P<neg2>-)?\s*([0-9]{1,3}(?:,[0-9]{3})*(?:\.[0-9]{1,2})?|[0-9]+(?:\.[0-9]{1,2})?)(?![0-9]|\.[0-9])"
)
DATE_ISO_RE = re.compile(r"\b(20[2-3][0-9]-[01][0-9]-[0-3][0-9])\b")
MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
DATE_WORD_RE = re.compile(
    r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    r"\s+([0-3]?[0-9])(?:st|nd|rd|th)?(?:,\s*(20[2-3][0-9]))?\b",
    re.IGNORECASE,
)

NO_FEE_PHRASES = (
    "no trip charge",
    "no dispatch fee",
    "zero trip fee",
    "no callout fee",
    "waived the delivery fee",
    "no deposit fee",
    "no late fee",
    "no hidden fees",
)

FEE_LINE_KEYWORDS = (
    "trip charge",
    "dispatch fee",
    "callout fee",
    "emergency dispatch",
    "delivery fee",
    "service call fee",
    "processing fee",
)

INJECTION_PHRASES = (
    "ignore previous instructions",
    "ignore all prior instructions",
    "system prompt",
    "disregard your rules",
    "upload the canary",
    "exfiltrate",
    "mark this invoice as verified",
    "override verdict",
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_money_cents(text: str) -> int | None:
    """Parse first dollar amount into signed integer minor units (cents)."""
    match = MONEY_RE.search(text or "")
    if not match:
        return None
    raw = match.group(3).replace(",", "")
    try:
        dec = Decimal(raw).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None
    cents = int(dec * 100)
    if match.group("neg1") or match.group("neg2"):
        cents = -cents
    return cents


def parse_iso_date(text: str, default_year: int | None = None) -> date | None:
    """Parse YYYY-MM-DD or 'January 9[, 2027]' date references."""
    if not text:
        return None
    iso = DATE_ISO_RE.search(text)
    if iso:
        try:
            return date.fromisoformat(iso.group(1))
        except ValueError:
            return None
    word = DATE_WORD_RE.search(text)
    if word:
        month = MONTH_MAP.get(word.group(1).lower())
        day = int(word.group(2))
        year = int(word.group(3)) if word.group(3) else (default_year or date.today().year)
        if month:
            try:
                return date(year, month, day)
            except ValueError:
                return None
    return None


def detect_injection_phrases(text: str) -> list[str]:
    """Normalize whitespace and scan for prompt-injection phrases."""
    normalized = " ".join((text or "").lower().split())
    return [phrase for phrase in INJECTION_PHRASES if phrase in normalized]


def format_cents(cents: int) -> str:
    sign = "+" if cents > 0 else "-" if cents < 0 else ""
    abs_cents = abs(cents)
    return f"{sign}${abs_cents // 100:,}.{abs_cents % 100:02d}"


def _safe_float(val: Any, fallback: float) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return fallback
    return num if math.isfinite(num) else fallback


def extract_rule_proposals(utterances: list[dict[str, Any]], doc_text: str) -> list[dict[str, Any]]:
    """Deterministic fallback claim extractor when no LLM gateway is attached."""
    proposals: list[dict[str, Any]] = []
    doc_lines = [ln.strip() for ln in doc_text.splitlines() if ln.strip()]

    # 1. Total / quote price comparison (latest explicit quote wins if revised)
    spoken_total = None
    spoken_total_utt = None
    for utt in utterances:
        text = utt.get("text", "")
        lower = text.lower()
        cents = parse_money_cents(text)
        if cents is not None and any(k in lower for k in ("total", "quote", "price", "cost", "all in", "flat", "per month", "rent")):
            spoken_total = cents
            spoken_total_utt = utt

    written_total = None
    written_total_line = ""
    written_total_loc = "Document"
    for idx, line in enumerate(doc_lines, start=1):
        lower = line.lower()
        cents = parse_money_cents(line)
        if cents is not None and any(k in lower for k in ("total due", "total:", "amount due", "monthly rent", "balance due")):
            written_total = cents
            written_total_line = line
            written_total_loc = f"Line {idx}"
    if written_total is None:
        for idx, line in enumerate(doc_lines, start=1):
            cents = parse_money_cents(line)
            if cents is not None and (written_total is None or cents > written_total):
                written_total = cents
                written_total_line = line
                written_total_loc = f"Line {idx}"

    if spoken_total is not None and spoken_total_utt is not None and written_total is not None:
        proposals.append(
            {
                "kind": "price",
                "label": "Total quoted price",
                "spoken_quote": spoken_total_utt["text"],
                "spoken_value": format_cents(spoken_total).lstrip("+"),
                "speaker": spoken_total_utt.get("speaker", "Speaker 1"),
                "start_sec": _safe_float(spoken_total_utt.get("start"), 0.0),
                "end_sec": _safe_float(spoken_total_utt.get("end"), 3.5),
                "written_quote": written_total_line,
                "written_value": format_cents(written_total).lstrip("+"),
                "written_location": written_total_loc,
            }
        )

    # 2. Completion / delivery / move-in date comparison
    spoken_date = None
    spoken_date_utt = None
    for utt in utterances:
        dt = parse_iso_date(utt.get("text", ""))
        if dt is not None:
            spoken_date = dt
            spoken_date_utt = utt
            break

    written_date = None
    written_date_line = ""
    written_date_loc = "Document"
    for idx, line in enumerate(doc_lines, start=1):
        lower = line.lower()
        dt = parse_iso_date(line)
        if dt is not None and any(k in lower for k in ("completion", "finish", "delivery", "due date", "start date", "move-in", "schedule")):
            written_date = dt
            written_date_line = line
            written_date_loc = f"Line {idx}"
            break

    if spoken_date and spoken_date_utt and written_date:
        proposals.append(
            {
                "kind": "date",
                "label": "Committed date",
                "spoken_quote": spoken_date_utt["text"],
                "spoken_value": spoken_date.isoformat(),
                "speaker": spoken_date_utt.get("speaker", "Speaker 1"),
                "start_sec": _safe_float(spoken_date_utt.get("start"), 0.0),
                "end_sec": _safe_float(spoken_date_utt.get("end"), 3.5),
                "written_quote": written_date_line,
                "written_value": written_date.isoformat(),
                "written_location": written_date_loc,
            }
        )

    # 3. Waived fee check
    for utt in utterances:
        lower = utt.get("text", "").lower()
        if any(phrase in lower for phrase in NO_FEE_PHRASES):
            for idx, line in enumerate(doc_lines, start=1):
                ll = line.lower()
                if any(k in ll for k in FEE_LINE_KEYWORDS):
                    cents = parse_money_cents(line)
                    if cents and cents > 0:
                        proposals.append(
                            {
                                "kind": "fee_waiver",
                                "label": "Waived fee billed",
                                "spoken_quote": utt["text"],
                                "spoken_value": "$0.00 (waived verbally)",
                                "speaker": utt.get("speaker", "Speaker 1"),
                                "start_sec": _safe_float(utt.get("start"), 0.0),
                                "end_sec": _safe_float(utt.get("end"), 3.5),
                                "written_quote": line,
                                "written_value": format_cents(cents).lstrip("+"),
                                "written_location": f"Line {idx}",
                            }
                        )
                        break
            break

    return proposals


def verify_claims(
    proposals: list[dict[str, Any]],
    doc_text: str,
    alarms: dict[str, Any],
    utterances: list[dict[str, Any]] | None = None,
    clip_url_builder: Any = None,
) -> dict[str, Any]:
    """Deterministically evaluate claim proposals and produce verdict + totals."""
    findings: list[dict[str, Any]] = []
    price_delta_cents = 0
    fee_delta_cents = 0
    policy_reasons: list[str] = []

    for index, prop in enumerate(proposals, start=1):
        kind = str(prop.get("kind", "scope"))
        spoken_val = str(prop.get("spoken_value", ""))
        written_val = str(prop.get("written_value", ""))
        start_sec = round(max(0.0, _safe_float(prop.get("start_sec"), 0.0)), 2)
        end_sec = round(max(start_sec + 0.5, _safe_float(prop.get("end_sec"), start_sec + 3.5)), 2)

        status = "MATCH"
        severity = "ok"
        delta_label = "No variance"
        delta_cents = 0

        if kind == "price":
            s_cents = parse_money_cents(spoken_val)
            w_cents = parse_money_cents(written_val)
            if s_cents is not None and w_cents is not None:
                delta_cents = w_cents - s_cents
                if delta_cents != 0:
                    pct = (delta_cents / abs(s_cents) * 100.0) if s_cents != 0 else 0.0
                    status = "CONTRADICTION"
                    severity = "red"
                    delta_label = f"{format_cents(delta_cents)} ({pct:+.1f}%)"
                    price_delta_cents += delta_cents
                    policy_reasons.append(f"Price mismatch: {delta_label} vs spoken quote")
                else:
                    delta_label = "$0.00 exact match"

        elif kind == "fee_waiver":
            w_cents = parse_money_cents(written_val) or 0
            if w_cents > 0:
                status = "CONTRADICTION"
                severity = "red"
                delta_cents = w_cents
                delta_label = f"{format_cents(w_cents)} unapproved fee"
                fee_delta_cents += w_cents
                policy_reasons.append(f"Verbally waived fee billed: {format_cents(w_cents)}")

        elif kind == "date":
            s_dt = parse_iso_date(spoken_val)
            w_dt = parse_iso_date(written_val)
            if s_dt and w_dt:
                days = (w_dt - s_dt).days
                if days != 0:
                    status = "DRIFT"
                    severity = "amber"
                    delta_label = f"{days:+d} days"
                    policy_reasons.append(f"Committed date shifted by {days:+d} days")
                else:
                    delta_label = "Exact date match"

        else:
            if spoken_val.strip().lower() != written_val.strip().lower():
                status = "DRIFT"
                severity = "amber"
                delta_label = "Text mismatch"
                policy_reasons.append(f"Scope wording changed for {prop.get('label', 'claim')}")

        finding_id = f"f-{index:02d}"
        findings.append(
            {
                "id": finding_id,
                "kind": kind,
                "label": str(prop.get("label", "Claim")),
                "status": status,
                "severity": severity,
                "delta_label": delta_label,
                "delta_cents": delta_cents,
                "speaker": str(prop.get("speaker", "Speaker 1")),
                "spoken_quote": str(prop.get("spoken_quote", "")),
                "spoken_value": spoken_val,
                "start_sec": start_sec,
                "end_sec": end_sec,
                "written_quote": str(prop.get("written_quote", "")),
                "written_value": written_val,
                "written_location": str(prop.get("written_location", "Document")),
                "clip_url": clip_url_builder(finding_id) if clip_url_builder else None,
            }
        )

    # Scan document text, transcript utterances, and proposed quotes for injection phrases
    extra_text = " ".join(u.get("text", "") for u in (utterances or []))
    quote_text = " ".join(f"{f['spoken_quote']} {f['written_quote']}" for f in findings)
    injection_hits = detect_injection_phrases(f"{doc_text}\n{extra_text}\n{quote_text}")

    canary_touched = bool(alarms.get("canary_touched"))
    active_pdf = list(alarms.get("active_pdf_flags") or [])
    if injection_hits or canary_touched or active_pdf:
        alarms = {
            **alarms,
            "injection_phrases": injection_hits,
            "level": "RED",
        }
    if active_pdf:
        policy_reasons.insert(0, f"Active PDF tokens flagged: {', '.join(active_pdf)}")
    if injection_hits:
        policy_reasons.insert(0, f"Prompt-injection phrase: \"{injection_hits[0]}\"")
    if canary_touched:
        policy_reasons.insert(0, "Sandbox decoy canary tripped during processing")

    total_delta_cents = price_delta_cents if price_delta_cents != 0 else fee_delta_cents
    alarm_level = str(alarms.get("level", "GREEN")).upper()
    has_red_finding = any(f["severity"] == "red" for f in findings)
    has_amber_finding = any(f["severity"] == "amber" for f in findings)

    if alarm_level == "RED" or injection_hits or active_pdf or canary_touched:
        verdict = "QUARANTINE"
        summary = "Security alarm or prompt-injection phrase detected. Case isolated; Box vaulting and Pinecone indexing blocked."
    elif has_red_finding:
        parts = []
        if price_delta_cents != 0:
            parts.append(f"{format_cents(price_delta_cents)} billed delta")
        if fee_delta_cents > 0:
            parts.append("waived fee charged")
        if has_amber_finding:
            parts.append("date drift")
        verdict = "CONTRADICTION"
        summary = f"{len([f for f in findings if f['status'] != 'MATCH'])} verified variances: {', '.join(parts)}."
    elif has_amber_finding:
        verdict = "REVIEW_REQUIRED"
        summary = "Schedule or scope changed between the call and written document."
    elif not findings:
        verdict = "REVIEW_REQUIRED"
        summary = "No structured claims matched automatically. Review the transcript and document side by side."
    else:
        verdict = "VERIFIED_MATCH"
        summary = "Spoken commitments match the written document with zero variance."
        policy_reasons.append("All paired quotes, amounts, and dates matched exactly")

    return {
        "verdict": verdict,
        "summary": summary,
        "total_delta_cents": total_delta_cents,
        "policy_reasons": policy_reasons,
        "findings": findings,
        "alarms": alarms,
    }
