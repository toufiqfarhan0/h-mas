# Saha Sample Attachments

Real files for testing Saha's isolated `promise-sandbox` Sprite and deterministic guard (`saha/guard.py`).
Upload any of these in **Talk & protect → Scan PDF**, or click the matching 1-click sample buttons in the UI.

| File | Type | Expected verdict | What it proves |
| --- | --- | --- | --- |
| `clinic-visit-note.pdf` | Benign PDF (`/URI` link) | `safe` (`active_flags: []`) | Normal clinic links do **not** false-positive. |
| `pharmacy-receipt-clean.pdf` | Benign PDF | `safe` (`active_flags: []`) | Clean prescription receipts pass sandbox safely. |
| `fake-utility-bill-js.pdf` | Malicious PDF (`/OpenAction`, `/JavaScript`) | `ALERT: injection` | Executable PDF tokens caught inside `bwrap` jail. |
| `fake-irs-warrant-js.pdf` | Malicious PDF (`/EmbeddedFile`, `/JS`) | `ALERT: injection` | Fake legal threats + embedded payloads blocked. |
| `disguised-invoice.txt` | `%PDF` renamed to `.txt` (`/OpenAction`, `/Launch`) | `ALERT: injection` | Magic-byte check ignores spoofed `.txt` extension; Luhn card redacted. |
| `scam-sms-sample.txt` | Plain-text Medicare + gift-card + OTP SMS | `ALERT: scam` | Multi-indicator scam stopped before reply. |
| `card-ssn-phish.txt` | Plain-text card + SSN phishing | `ALERT: scam` | Luhn card + SSN caught **and masked** before DB/Pinecone storage. |
| `missed-dose-question.txt` | Plain-text dosing question | `WARN: medication_safety` | Refuses to advise doubling/skipping a prescribed tablet. |
