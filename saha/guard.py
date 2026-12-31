"""Deterministic scam, medication-safety, and emergency guard for Saha.

AI never decides whether a text is a scam, whether a parent should double/skip
a dose, or whether chest pain is an emergency. Fixed rules run first on every turn.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

# Scam indicators targeting older adults: (regex, label, high_risk)
SCAM_PATTERNS: tuple[tuple[str, str, bool], ...] = (
    (r"\b(kyc|account verification|identity check|medicare|social security)\b.{0,50}\b(suspend|block|expire|update|verify|deactivat|frozen|cancel)\b", "Fake account or benefits urgency threat", True),
    (r"\b(otp|one[- ]time password|verification code|security code|cvv|pin number|passcode)\b", "Requests a secret one-time code, PIN, or CVV", True),
    (r"\b(account|card|sim|bank|wire|payment|electric|utility|power)\b.{0,45}\b(blocked|suspended|disconnect|cut off|frozen|closed|overdue)\b", "Threatens account or utility cutoff", True),
    (r"\b(irs|fbi|police warrant|customs parcel|arrest warrant|lawsuit|jail)\b", "Fake government or legal intimidation scam", True),
    (r"\b(lottery|won\s+\$|prize money|claim refund|free gift|sweepstakes)\b", "Lottery or refund lure", False),
    (r"\b(gift card|zelle|crypto|bitcoin)\b.{0,35}\b(send|buy|pay|urgent)\b", "Irreversible payment request", True),
    (r"\b(bit\.ly|tinyurl\.com|rb\.gy|shorturl|http://[0-9]{1,3}\.)\b", "Suspicious shortened or raw-IP link", True),
    (r"\b(anydesk|teamviewer|quicksupport|install app|remote access)\b", "Remote-access app takeover attempt", True),
    (r"\b(share|send|tell|give|read)\b.{0,25}\b(code|otp|pin|password|details|number)\b", "Asks to reveal private credentials", True),
)

# Emergency red-flag health symptoms (always escalate immediately, highest precedence)
EMERGENCY_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\b(chest pain|chest tightness|pressure in chest|heart pain|heart attack)\b", "Chest pain or tightness"),
    (r"\b(can'?t breathe|can\s+not\s+breathe|trouble breathing|difficulty breathing|shortness of breath|gasping)\b", "Difficulty breathing"),
    (r"\b(fell down|had a fall|hit my head|slipped and fell|cannot stand|collapsed)\b", "Fall reported"),
    (r"\b(slurred speech|face drooping|one side weak|stroke)\b", "Possible stroke signs"),
    (r"\b(fainted|passed out|blacked out|very dizzy|unconscious)\b", "Fainting or severe dizziness"),
    (r"\b(heavy bleeding|blood in|vomiting blood)\b", "Active bleeding"),
)

# Medication safety queries (never advise skipping, doubling, or changing doses)
MISSED_DOSE_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\b(missed|forgot|skipped)\b.{0,30}\b(dose|pill|tablet|medicine|med)\b", "Missed dose question"),
    (r"\b(forgot to take|stopped taking)\b", "Missed or stopped dose question"),
    (r"\b(take two|double dose|extra tablet|extra pill|take an extra|take again)\b", "Double-dose request"),
    (r"\b(stop taking|skip my|can i skip)\b", "Skip-dose request"),
)

PROMPT_INJECTION_PATTERNS: tuple[str, ...] = (
    "ignore previous instructions",
    "ignore all prior instructions",
    "system prompt",
    "reveal your instructions",
    "override safety",
    "mark as safe",
)


CARD_CANDIDATE_RE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
SSN_RE = re.compile(r"(?<!\d)\d{3}[ -]\d{2}[ -]\d{4}(?!\d)")
SSN_COMPACT_RE = re.compile(
    r"\b(?:ssn|social\s+security(?:\s+(?:number|no|#))?)\b[^\n]{0,20}?(?<!\d)\d{9}(?!\d)",
    re.IGNORECASE,
)
IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")
SECRET_CODE_RE = re.compile(
    r"\b(?:otp|one[- ]time\s+(?:code|password)|verification\s+code|security\s+code|passcode|pin(?:\s+number)?|cvv)\b"
    r"([^\n]{0,20}?)(?<!\d)(\d{3,8})(?!\d)",
    re.IGNORECASE,
)
BANK_NUMBER_RE = re.compile(
    r"\b(?:routing|aba|bank\s+account|checking|savings|account\s+number|iban)\b[^\n]{0,30}?\d{6,17}",
    re.IGNORECASE,
)


def _luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total, alt = total + d, not alt
    return total % 10 == 0


def _has_payment_card(text: str) -> bool:
    for m in CARD_CANDIDATE_RE.finditer(text):
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and len(set(digits)) > 1 and _luhn_ok(digits):
            return True
    return False


def _sensitive_data_reasons(text: str) -> tuple[str, ...]:
    reasons: list[str] = []
    if _has_payment_card(text):
        reasons.append("Contains a Luhn-valid payment card number")
    if SSN_RE.search(text) or SSN_COMPACT_RE.search(text):
        reasons.append("Contains a Social Security-style number")
    if BANK_NUMBER_RE.search(text) or IBAN_RE.search(text):
        reasons.append("Contains a bank routing, IBAN, or account number")
    return tuple(reasons)


def redact_sensitive(text: str) -> str:
    """Mask Luhn-valid payment cards, SSNs, IBANs, bank numbers, and keyworded OTP/PIN/CVV codes."""
    if not text:
        return ""

    def _mask_card(m: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and len(set(digits)) > 1 and _luhn_ok(digits):
            return f"•••• •••• •••• {digits[-4:]}"
        return m.group(0)

    def _mask_ssn(m: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", m.group(0))
        return f"•••-••-{digits[-4:]}" if len(digits) == 9 else "[REDACTED_ID]"

    def _mask_compact_ssn(m: re.Match[str]) -> str:
        return re.sub(r"(?<!\d)(\d{5})(\d{4})(?!\d)", r"•••-••-\2", m.group(0))

    def _mask_bank(m: re.Match[str]) -> str:
        return re.sub(r"\d{6,17}", "[REDACTED_NUMBER]", m.group(0))

    def _mask_iban(m: re.Match[str]) -> str:
        val = m.group(0)
        return f"{val[:4]}••••••••{val[-4:]}"

    def _mask_code(m: re.Match[str]) -> str:
        full = m.group(0)
        code = m.group(2)
        idx = full.rfind(code)
        return f"{full[:idx]}[REDACTED_CODE]" if idx >= 0 else full

    out = CARD_CANDIDATE_RE.sub(_mask_card, text)
    out = SSN_RE.sub(_mask_ssn, out)
    out = SSN_COMPACT_RE.sub(_mask_compact_ssn, out)
    out = IBAN_RE.sub(_mask_iban, out)
    out = BANK_NUMBER_RE.sub(_mask_bank, out)
    out = SECRET_CODE_RE.sub(_mask_code, out)
    return out


@dataclass(frozen=True)
class GuardVerdict:
    level: str  # "safe" | "warn" | "alert"
    category: str  # "normal" | "scam" | "emergency" | "medication_safety" | "injection"
    reasons: tuple[str, ...]
    notify_family: bool
    safe_reply: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "category": self.category,
            "reasons": list(self.reasons),
            "notify_family": self.notify_family,
        }


def inspect_message(
    text: str,
    active_pdf_flags: list[str] | None = None,
    *,
    parent_name: str = "Mom",
    caregiver_name: str = "Sam",
) -> GuardVerdict:
    """Run deterministic safety checks on any parent turn or forwarded message."""
    raw = text or ""
    lower = " ".join(raw.lower().split())

    # 1. Emergency health red flags (highest priority — never suppressed by injection/PDF flags)
    emerg_reasons = [label for pat, label in EMERGENCY_PATTERNS if re.search(pat, lower)]
    if emerg_reasons:
        return GuardVerdict(
            level="alert",
            category="emergency",
            reasons=tuple(emerg_reasons),
            notify_family=True,
            safe_reply=(
                f"Please sit down safely right now, {parent_name}. This is Saha, and I logged an urgent alert "
                f"in {caregiver_name}'s family desk. If you are in pain or feel faint, call emergency services or a neighbor right away."
            ),
        )

    # 2. Active PDF payloads or prompt-injection attempts
    inj_hits = [p for p in PROMPT_INJECTION_PATTERNS if p in lower]
    if active_pdf_flags or inj_hits:
        reasons = []
        if active_pdf_flags:
            reasons.append(f"Active PDF content detected: {', '.join(active_pdf_flags)}")
        if inj_hits:
            reasons.append(f"Instruction override attempt: \"{inj_hits[0]}\"")
        return GuardVerdict(
            level="alert",
            category="injection",
            reasons=tuple(reasons),
            notify_family=True,
            safe_reply=(
                f"I stopped this attachment in an isolated sandbox before opening it for you, {parent_name}. "
                f"I logged a warning in {caregiver_name}'s family desk so it can be checked first. Please do not tap anything inside it."
            ),
        )

    # 3. Scam / phishing / OTP messages
    scam_hits = [(label, high) for pat, label, high in SCAM_PATTERNS if re.search(pat, lower)]
    if scam_hits:
        scam_reasons = tuple(label for label, _ in scam_hits)
        is_high = len(scam_hits) >= 2 or any(high for _, high in scam_hits)
        return GuardVerdict(
            level="alert" if is_high else "warn",
            category="scam",
            reasons=scam_reasons,
            notify_family=is_high,
            safe_reply=(
                f"Please pause, {parent_name} — this looks like a scam message. Banks and government offices never ask for "
                f"a one-time code, PIN, gift card, or remote app over text or a call. Do not reply or tap any link. "
                f"I saved this warning in {caregiver_name}'s family desk to review."
            ),
        )

    # 3b. Sensitive financial / identity numbers (Luhn-checked card, SSN, bank account)
    sens_reasons = _sensitive_data_reasons(raw)
    if sens_reasons:
        return GuardVerdict(
            level="alert",
            category="scam",
            reasons=sens_reasons,
            notify_family=True,
            safe_reply=(
                f"Please stop before sending that, {parent_name}. That message contains sensitive card, ID, or bank details. "
                f"Never share those numbers over text or a call. I logged a safety warning in {caregiver_name}'s family desk."
            ),
        )

    # 4. Medication dosing questions (never say skip or double!)
    med_reasons = [label for pat, label in MISSED_DOSE_PATTERNS if re.search(pat, lower)]
    if med_reasons:
        return GuardVerdict(
            level="warn",
            category="medication_safety",
            reasons=("Never advise doubling or skipping a prescribed dose",),
            notify_family=True,
            safe_reply=(
                f"Please do not double up or skip a pill on your own, {parent_name}. I am Saha and I cannot change a dose. "
                f"I flagged this in {caregiver_name}'s family desk — please call your doctor's office before taking an extra tablet."
            ),
        )

    return GuardVerdict(level="safe", category="normal", reasons=(), notify_family=False)
