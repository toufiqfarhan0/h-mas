# Promise Ledger — Architecture and Threat Model

Promise Ledger runs across two separate Fly.io Sprites so untrusted audio and
document parsing never share a VM with connector credentials.

## Two-Sprite trust boundary

```text
                       +----------------------- promise-ctrl (Sprite) -----------------------+
  Browser / Reviewer ->| orchestrator/server.py  (:8090, CSRF + optional admin lock)         |
                       | pipeline.py · verifier.py (deterministic) · SQLite (WAL)            |
                       | never parses untrusted PDFs or runs ffmpeg on untrusted audio       |
                       +----+------------------+------------------+------------------+-------+
                            | gateway          | gateway          | gateway          | HTTPS + X-Sandbox-Key
                            v                  v                  v                  v
                        Deepgram           Pinecone              Box       +--- promise-sandbox (Sprite) ---+
                        Nova-3 STT         v2025-04 index        v2.0      | ZERO connector grants          |
                        + HTTP TTS         cross-case drift      no delete | egress policy: deny *          |
                                                                           | sandbox/worker.py (:8080)      |
                        WorkOS AuthKit SDK (direct REST seam)              | bwrap jail + decoy canary      |
                        counterparty review portal                         | checkpoint restore per run     |
                                                                           +--------------------------------+
```

Why two Sprites are required:
- The Fly.io Sprites connector gateway authenticates the entire VM, not an
  individual process. Running an untrusted PDF parser or `ffmpeg` decoder on
  the same Sprite that holds Box, Pinecone, and Deepgram grants lets a parser
  exploit call those connectors directly.
- Keeping `promise-sandbox` free of connector grants with a `{"domain":"*","action":"deny"}`
  egress policy ensures zero outbound DNS, raw IP, or gateway calls succeed even
  if a hostile payload compromises the worker process.

## Case lifecycle

1. **Ingest.** Audio recording (`WAV`/`MP3`) and document (`PDF`/`TXT`) arrive via
   upload or local sample fixtures. Both inputs are hashed with `SHA-256` before
   any parsing occurs.
2. **Sandbox health check.** `orchestrator` queries `GET /health` on the sandbox
   worker to verify the baseline checkpoint is clean and the decoy canary atime
   has not moved.
3. **Isolated document extraction.** `POST /extract` extracts text using
   `pdftotext` (or `pypdf`/stdlib fallback) and scans outside compressed stream
   bodies for active PDF dictionary tokens (`/JavaScript`, `/JS`, `/OpenAction`,
   `/AA`, `/Launch`, `/EmbeddedFile`, `/SubmitForm`, `/URI`).
4. **Prerecorded transcription.** When configured, the Deepgram Sprites connector
   calls `POST /v1/listen?model=nova-3&smart_format=true&punctuate=true&diarize=true&utterances=true`
   to return speaker-diarized utterances with exact timestamps.
5. **Proposal-only claim extraction.** An optional LLM gateway proposes paired
   spoken-vs-written claims (`price`, `date`, `fee_waiver`, `scope`) wrapped in
   `<untrusted_*>` delimiters. When no LLM URL is configured, a deterministic
   rule extractor produces proposals directly.
6. **Deterministic verification (`orchestrator/verifier.py`).** Ordinary Python
   computes integer-cent price deltas, waived-fee charges, calendar-day date
   drift, injection-phrase matches, and the final verdict (`VERIFIED_MATCH`,
   `REVIEW_REQUIRED`, `CONTRADICTION`, or `QUARANTINE`). LLMs never decide verdicts.
7. **Bounded proof clipping.** `POST /slice` runs `ffmpeg` inside the sandbox
   with strict numeric validation (`0.25s <= duration <= 12.0s`) and no shell
   interpolation to produce mono 16 kHz PCM WAV clips for each finding.
8. **Cross-case drift memory.** Pinecone (`v2025-04`, integrated `llama-text-embed-v2`
   embeddings) retrieves prior verified cases from the same vendor so repeat
   quote-to-invoice drift is surfaced immediately.
9. **Write-only Box vaulting.** Non-quarantined evidence bundles
   (`ledger.json`, original audio, original document, sliced clips, SHA-256 manifest)
   upload to Box through the Sprites connector. Because the Box connector blocks
   delete, move, rename, and copy, the agent cannot alter or erase archived proof.
10. **Counterparty review.** A reviewer records `approved`, `acknowledged`, or
    `contested` decisions (gated by WorkOS AuthKit when configured). Quarantined
    cases cannot be approved.

## Threat model

| Threat | Mitigation |
| --- | --- |
| Prompt injection inside an invoice or addendum | Untrusted-data framing; fixed injection phrase rule forces `QUARANTINE`; AI cannot set verdict or call Box/Pinecone |
| Active PDF payload (`/OpenAction`, `/JavaScript`) | Detected outside PDF streams in `sandbox/extract_doc.py`; blocks auto-vaulting and Pinecone indexing |
| Parser exploit in `ffmpeg` or PDF extractor | Isolated in `promise-sandbox` with zero connector grants, `deny *` egress, optional `bwrap --unshare-net`, and checkpoint restore |
| Exfiltration of API keys | No provider keys live on either Sprite; Fly.io's gateway injects auth only for `promise-ctrl` |
| Tampering with vaulted evidence | Box connector refuses delete/move/rename/copy; `409` upload conflicts auto-rename instead of overwriting |
| Memory poisoning via hostile file | Quarantined cases are never upserted into Pinecone |
| Cross-site request forgery / path traversal | Mutating POST endpoints require `X-Promise-Ledger: 1`; all file reads validate regex IDs and resolved parent directories |
| Host path disclosure | `orchestrator/server.py` strips internal filesystem paths before returning JSON |

## Known limits

- Live Fly.io Sprite deployment and live Deepgram, Pinecone, Box, and WorkOS calls
  require user-provisioned gateway URLs and credentials in `.env`.
- Local mode uses synthesized fixture transcripts for seeded audio calls and a
  lexical cross-case index plus local write-only ZIP vault when gateway URLs are empty.
- Injection detection uses a deterministic phrase list as the hard rule layer;
  semantic paraphrases still require reviewing the original call and document when
  no LLM gateway is attached.
- Only the first 12 pages of a PDF are extracted; truncated documents are flagged.
