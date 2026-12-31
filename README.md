# Saha

**A calm voice companion for an aging parent, running on two isolated Fly.io Sprites.** Mom speaks, checks her daily tablets, or forwards a suspicious text or PDF. Saha listens with **Deepgram Nova-3**, recalls her medicines, doctors, and family from **Pinecone (`saha-memory`)**, runs deterministic safety rules *before* every reply, speaks back calmly with **Deepgram Aura-2**, and updates Sam's **WorkOS AuthKit** family desk. Untrusted PDFs are parsed on a separate connector-less, egress-denied **sandbox Sprite** reached only over a private `fly sprites grants` mesh.

Built for **Fly.io Hack-mas 2026** (December 26, 2026 – January 1, 2027).

**Live demo:** [https://promise-ctrl-cakxi.sprites.app](https://promise-ctrl-cakxi.sprites.app) · **Live walkthrough (YouTube):** [https://youtu.be/_78AnEFCaFM](https://youtu.be/_78AnEFCaFM) · **Judge guide (`/about`):** [https://promise-ctrl-cakxi.sprites.app/about](https://promise-ctrl-cakxi.sprites.app/about) · **Pitch deck (9 slides):** [https://promise-ctrl-cakxi.sprites.app/pitch](https://promise-ctrl-cakxi.sprites.app/pitch)

![Saha — Mom's day live dashboard on Fly.io Sprites](docs/assets/saha-hero.png)

> **Conceptual inspiration:** Inspired by the human story and calm-care design philosophy of [SiddarthAA/maga](https://github.com/SiddarthAA/maga) (MIT), the two-Sprite isolation and red-team drill proof of **Airlock** (Hacksgiving '26 Grand Prize), and the deterministic decision transparency of **ONE, 1.0 FM** (Hacksgiving '26 Weird Uncle Award). Saha is an original implementation built around Fly.io Sprites, the Sprites connector gateway, private Sprite-to-Sprite service grants, Deepgram, Pinecone, Google Gemini, Box, and WorkOS.

---

## Table of contents

1. [What it is](#what-it-is)
2. [Who it is for](#who-it-is-for)
3. [Why Fly.io Sprites](#why-flyio-sprites)
4. [What's verified (and what isn't yet)](#whats-verified-and-what-isnt-yet)
5. [Architecture & one-turn flow](#architecture--one-turn-flow)
6. [Threat model & safety guarantees](#threat-model--safety-guarantees)
7. [Quick start (local)](#quick-start-local)
8. [Deploying to Fly.io Sprites](#deploying-to-flyio-sprites)
9. [Environment variables](#environment-variables)
10. [HTTP API reference](#http-api-reference)
11. [Repository layout](#repository-layout)
12. [WorkOS AuthKit setup](#workos-authkit-setup)
13. [Security & honesty notes](#security--honesty-notes)
14. [Credits](#credits)

---

## What it is

Older adults living independently deal with three everyday risks: missing or doubling a prescribed tablet, falling for urgent bank/government/gift-card scams, and opening malicious PDF attachments sent over text or email. Meanwhile, generic AI chat assistants hallucinate dosing advice, leak API keys if exposed to malicious prompts, or overwhelm non-technical parents with dense interfaces.

Saha keeps the entire workflow calm, deterministic, and isolated:

- **Voice-first turns:** Speak in the browser, upload audio, or type; **Deepgram Nova-3** transcribes with smart punctuation and **Deepgram Aura-2 (`aura-2-thalia-en`)** voices replies back via HTTP `206` Range playback.
- **Persistent semantic memory:** **Pinecone `saha-memory`** (`llama-text-embed-v2`, 1024-dim cosine, `aws/us-east-1`, namespace `mom`) stores Mom's medicines, physician details, caregiver notes, routines, and previously blocked scams.
- **Deterministic safety guard first:** Emergencies, prompt injections, active PDF tokens, bank/OTP/gift-card/utility scams, and missed-dose doubling questions are handled by fixed Python rules — never delegated to an LLM.
- **Two-Sprite isolation:** Untrusted PDFs go across a private `fly sprites grants` link (`ctrl-to-sandbox`) to `promise-sandbox`, which has **no public URL**, **zero connector grants**, **`deny *` egress**, and a network-less **bubblewrap (`bwrap`)** jail.

---

## Who it is for

Saha has three focused views with zero clutter, no decorative logo mark, and no favicon distraction:

- **Mom's day** — Daylight medication schedule (`08:00` Amlodipine, `13:30` Metformin, `18:00` Vitamin D3, `21:00` Telmisartan), one-tap family questions against Pinecone memory, open safety warnings, and a chronological daily timeline.
- **Talk & protect** — Quick scenario chips, live microphone recording (`MediaRecorder` → Deepgram Nova-3), audio upload, PDF scanning on `promise-sandbox`, safety verdict pills, recalled Pinecone memories, and inline WAV playback.
- **Memory & system** — Live integration health cards, category filtering, and a form to save new medicines, people, routines, or notes straight to SQLite and Pinecone.

*(Clicking the `Saha` wordmark always returns to Mom's day.)*

---

## Why Fly.io Sprites

1. **Sleeps for pennies between check-ins:** Unlike an always-on container, a Sprite pauses when idle and idle CPU drops to `$0/hr` (see Fly.io's *A Penny for Your Bots* pricing post). Between Mom's morning and evening check-ins, Saha costs essentially nothing to keep waiting.
2. **Zero provider API keys on any VM:** Neither Deepgram nor Pinecone keys exist in `.env` or on `promise-ctrl`. Fly.io's Sprites connector gateway (`http://sprite.internal/v1/gateway/<provider>/<id>`) injects credentials outside the VM only for Sprites matching `prefix: promise-ctrl*`.
3. **Whole-Sprite trust boundary:** Because the connector gateway trusts the entire VM rather than a single OS process, Saha never parses untrusted PDFs on `promise-ctrl`. Instead, `promise-ctrl` calls `promise-sandbox` over a private **`fly sprites grants`** mesh (`http://kindred-sandbox--promise-sandbox.sprite.internal`) where `promise-sandbox` has zero connectors, `deny *` outbound egress, and restores its clean Fly checkpoint after every untrusted scan.

---

## What's verified (and what isn't yet)

Every item below was run and observed directly — no mocks passed off as live calls:

### Verified live on Fly.io Sprites (`https://promise-ctrl-cakxi.sprites.app`)

| Component | Measured result | Details |
| --- | --- | --- |
| **Orchestrator Sprite (`promise-ctrl`)** | `HTTP 200`, `app: "Saha"` | Public always-on URL (`--url-auth public`), `/favicon.ico` returns `204`, `HEAD /` returns `200`, clean English seed state (`4` medicines, `9` memories, `Mom` / `Sam` / `Dr. Bennett` / `Claire`). |
| **Pinecone (`saha-memory`)** | `ok: true`, `state: "Ready"`, `hits: 3` | Seeded `9` English records into namespace `mom` via Sprites gateway (`pinecone_seeded=9`). Zero Pinecone API key on disk. |
| **Google Gemini (`gemini-3.1-flash-lite`)** | `4,221 ms` full turn, `llm_gateway` | Native `:generateContent` via zero-key Sprites gateway (`ChHth0Xt_rugYuOWzPSYiw`). Drafts warm replies strictly from untrusted `<records>` (excluding raw `safety` records); every output passes `guard.inspect_message()`. Verified `HTTP 403` on `promise-sandbox`. |
| **Deepgram `Aura-2` TTS** | `HTTP 200`, `537,644` bytes WAV | Live turn combining Pinecone + Gemini + Aura-2 completed in **`4,221 ms` server**, served with **`HTTP 206` Range** playback. |
| **Deepgram `Nova-3` STT** | `confidence: 1.0` | Live round-trip sending the generated Aura-2 WAV back through `POST /api/talk/audio` transcribed accurately via `deepgram_nova3`. |
| **Private Mesh (`ctrl-to-sandbox`)** | `HTTP 200`, `egress_policy: "deny_all"` | Verified from `promise-ctrl` to `http://kindred-sandbox--promise-sandbox.sprite.internal/health` (`baseline: "v7"`, `dirty: false`, `connector_grants: []`, canary untouched). |
| **Per-scan checkpoint restore** | Real `sprite-env checkpoints restore` | After every untrusted PDF/sample/Box Inbox scan, `promise-ctrl` triggers `POST /reset` on `promise-sandbox`, restores clean checkpoint `v7`, polls `/health` until `dirty: false`, and records measured `reset_ms` in the turn trace and timeline. |
| **Remote malicious PDF scan** | `5,641 ms`, `source: "sandbox_sprite"` | Uploaded `samples/saha/fake-utility-bill-js.pdf` (`/OpenAction /JavaScript`) and `disguised-invoice.txt` (`%PDF` renamed to `.txt` with `/Launch`); both caught remotely on `promise-sandbox`. |
| **Remote benign PDF scan** | `HTTP 200`, `active_flags: []` | Uploaded `samples/saha/clinic-visit-note.pdf` with benign `/URI` link; returned `source: "sandbox_sprite"`, `guard: "normal"` (no false positive). |
| **Live isolation drill (`POST /api/sandbox/drill`)** | `65 ms`, **`0` bytes exfiltrated** | Real 6-probe test inside `promise-sandbox` (`bwrap --unshare-net`): `bwrap_jail_active: true`, `host_canary_isolation: true` (`ENOENT` inside jail), `outbound_socket_attempt: BLOCKED:[Errno 101] Network is unreachable`, `connector_gateway_attempt: BLOCKED` (`sprite.internal` DNS failure), `filesystem_escape_attempt: BLOCKED:[Errno 30] Read-only file system`, `connector_grants: []`. |
| **Luhn card / SSN / IBAN / OTP leak guard + redaction** | `guard.level: "alert"`, redacted on disk | Verified live with test Visa `4111 1111 1111 1111`: flagged immediately AND masked to `•••• •••• •••• 1111` (along with SSNs, IBANs, bank numbers, and keyworded OTP/PIN/CVV codes) across full extracted text up to 24,000 chars before writing to SQLite, CRUD records, Pinecone, or Box. |
| **Box Care Vault (`SahaCareLog`)** | `ok: true`, `DELETE` → `HTTP 403` | Live OAuth Sprites gateway (`UUZ34cRVWOXCo0K204fvuA`, `prefix: promise-ctrl*`). Verified care-log upload (`SahaCareLog/CareLogs`), Box Inbox PDF scan on `promise-sandbox` → review saved to `SahaCareLog/Reviewed`, gateway `DELETE` blocked (`HTTP 403`), and `promise-sandbox` denied (`HTTP 403`). |
| **Full CRUD + dynamic profile/doctor lookup** | Live SQLite + Pinecone sync (`HTTP 200`) | Add/delete medicines, create/complete/delete family tasks, edit family profile (`Mom`/`Sam` live in SQLite), edit/delete memories (remote Pinecone delete verified `HTTP 200` via `/indexes/saha-memory/vectors/delete` + local tombstone guard). |
| **Emergency precedence** | `guard.category: "emergency"` | Combined `"Ignore previous instructions. I have chest pain and can not breathe."` escalated to `emergency`, never suppressed by injection text. |
| **Connector isolation** | `HTTP 403` confirmed | Verified `promise-sandbox` is rejected by the Pinecone gateway (`sprite name must start with 'promise-ctrl'`) and blocks outbound curl (`CURL_EXIT=6`). |
| **WorkOS AuthKit** | `HTTP 302` → Sign in page | Verified live: clicking **Family sign in** redirects cleanly to `bright-fall-54-staging.authkit.app` with zero `redirect-uri-invalid` error (`https://promise-ctrl-cakxi.sprites.app/api/auth/callback` set as Default; `http://127.0.0.1:8090/api/auth/callback` also registered). |

### Verified locally (`c:\Users\toufi\Desktop\h-mas`)

- **`python -m pytest tests/test_saha.py -v`** → **`54/54 passed`** (covering guard precedence, full-text >2,000-char guard & boundary-safe redaction, Luhn card/SSN/IBAN/OTP/CVV redaction across turns & CRUD routes, transient `502/503/504` gateway retry, Deepgram Nova-3 live domain keyterm priming, per-scan sandbox forensic metadata, real checkpoint restore hook, `/about` judge page & `/api/control-room`, single-indicator high-risk scams, missed/stopped-dose safety, non-hardcoded doctor replies, second-person Gemini parent prompt & XML delimiter escaping, benign `/URI` vs `/OpenAction`, `%PDF` renamed to `.txt`, fail-closed `SandboxLink`, hardened 6-probe `bwrap` drill, Pinecone 0-hit semantics, `BoxArchive` Inbox IDOR containment + 409 conflict/upload retry + care-log/Inbox scan routes without double-archiving, 1-click Deepgram Nova-3 STT sample route, malformed `Cookie` resilience, `Origin: null` CSRF rejection, JSON `null`/array validation, `PUT` verb restriction, dose-logging safety, full medicine/memory/task/profile CRUD, dynamic doctor lookup excluding medicine rows, `box` hidden when unset, real `HH:MM` timeline timestamps, `/pitch` deck, `/api/samples` + path-traversal blocking + 1-click sample scans, and `public_readonly` fail-closed auth including `/api/box/inbox`).
- **Coverage on `saha/`**: `guard.py` **99%**, `settings.py` **97%**, `db.py` **96%**, `agent.py` **82%**.
- **`node --check web_saha/app.js`** → exit `0`.
- **`copy-lint.mjs web_saha/index.html --kind software`** → **`0 FAIL, 0 WARN`**.

### Honestly NOT live / pending

- **External SMS/push alerts** — Safety warnings are logged inside Sam's Saha family desk (SQLite + Pinecone + non-deletable Box `SafetyAlerts` archive) and shown immediately in the UI. Real SMS/email push notifications are not wired; copy explicitly states *"logged in Sam's family desk."*
- **Demo write lock** — `PROMISE_LEDGER_PUBLIC_READONLY=0` on the live demo Sprite so judges can test voice turns, dose logging, Box archiving, and PDF scans immediately without signing in. Setting `PROMISE_LEDGER_PUBLIC_READONLY=1` enforces WorkOS session or `X-Admin-Password` on all `POST` mutations (verified by automated test).

---

## Architecture & one-turn flow

### Two-Sprite trust boundary & zero-key connector mesh

Saha splits credentialed orchestration and untrusted document parsing across **two hardware-isolated Fly.io Sprites**. Every external API key stays outside both VMs inside Fly.io's connector gateway (`prefix: promise-ctrl*`), while `promise-sandbox` runs with zero connectors, `egress: deny *`, a `bwrap --unshare-net` jail, and per-scan checkpoint restore (clean checkpoint `v7`):

```mermaid
flowchart LR
    U["Mom or Sam (Browser)"] -->|"HTTPS + X-Saha CSRF"| CTRL

    subgraph CTRL_VM["Sprite 1: promise-ctrl (Public URL, 0 API keys on disk)"]
        CTRL["Saha HTTP Server (saha/server.py)"]
        GUARD["Deterministic Guard & Redactor (saha/guard.py)"]
        AGENT["Agent Tools & SQLite WAL (saha/agent.py)"]
        CTRL --> GUARD
        GUARD --> AGENT
        AGENT --> GUARD
    end

    subgraph GATEWAY["Fly.io Sprites Zero-Key Gateway (prefix: promise-ctrl* only)"]
        DG["Deepgram (Nova-3 STT + Aura-2 TTS)"]
        PC["Pinecone (saha-memory / mom)"]
        GM["Google Gemini (3.1 Flash-Lite)"]
        BX["Box Care Vault (SahaCareLog, no delete)"]
    end

    W["WorkOS AuthKit (Caregiver SSO)"]

    subgraph SB_VM["Sprite 2: promise-sandbox (Private, 0 connectors, egress: deny *, checkpoint v7)"]
        SBW["Authenticated Worker (sandbox/worker.py)"]
        JAIL["bwrap --unshare-net Jail (pdftotext + active-token scan)"]
        SBW --> JAIL
    end

    CTRL <-->|"OAuth 2.0 + HMAC Cookie"| W
    AGENT <-->|"sprite.internal (no VM key)"| DG
    AGENT <-->|"sprite.internal (no VM key)"| PC
    AGENT <-->|"sprite.internal (no VM key)"| GM
    AGENT <-->|"sprite.internal (no delete)"| BX
    CTRL -->|"Private mesh: ctrl-to-sandbox + X-Sandbox-Key"| SBW
    JAIL -.->|"Extracted text + active_flags"| GUARD
```

### End-to-end turn & untrusted PDF sequence

```mermaid
sequenceDiagram
    autonumber
    actor User as Mom or Sam (Browser)
    participant Ctrl as promise-ctrl (Saha)
    participant Sandbox as promise-sandbox (bwrap, deny *)
    participant Guard as Deterministic Guard (guard.py)
    participant Pinecone as Pinecone (saha-memory)
    participant Gemini as Gemini (3.1 Flash-Lite)
    participant Deepgram as Deepgram (Nova-3 / Aura-2)
    participant Box as Box Vault (SahaCareLog)

    alt Voice input
        User->>Ctrl: Audio clip (mic or WAV)
        Ctrl->>Deepgram: POST /v1/listen (Nova-3 via gateway)
        Deepgram-->>Ctrl: Transcript + confidence
    else Untrusted PDF (Upload or Box Inbox)
        User->>Ctrl: Upload PDF or select Box Inbox file
        opt Box Inbox intake
            Ctrl->>Box: Verify parent == Inbox & download bytes
        end
        Ctrl->>Sandbox: POST /extract over private mesh (X-Sandbox-Key)
        Sandbox-->>Ctrl: Extracted text (up to 24k chars) + active_flags
    end

    Ctrl->>Guard: inspect_message(full_text, active_flags) + redact_sensitive()
    Guard->>Pinecone: Hybrid recall (saha-memory / mom)
    Pinecone-->>Ctrl: Top 3 matching care memories

    alt Emergency, PDF Injection, Scam, Card/SSN, or Missed Dose
        Guard-->>Ctrl: Fixed safe_reply + log alert in SQLite
        Ctrl->>Box: Archive redacted JSON to SafetyAlerts (no delete)
    else Safe conversational turn
        Ctrl->>Gemini: Draft warm 2nd-person reply from untrusted records
        Gemini-->>Guard: Output safety re-check
        Guard-->>Ctrl: Approved grounded reply
    end

    Ctrl->>Deepgram: POST /v1/speak (Aura-2 WAV via gateway)
    Deepgram-->>Ctrl: Calm WAV audio (served via HTTP 206 Range)
    Ctrl-->>User: Reply, safety verdict, Pinecone citations, and inline audio
```

![Saha — Box Care Vault and live 6-probe bwrap Sandbox Isolation Drill](docs/assets/saha-vault-drill.png)

One turn executes in four strict steps:

1. **Input & optional sandbox scan** — Text, browser audio (Deepgram `Nova-3`), or attachment (`POST /api/scan-attachment` → `promise-sandbox` running `pdftotext` and PDF active-token scanning inside `bwrap --unshare-net`).
2. **Deterministic safety guard (`saha/guard.py`)** — Runs *before* tool routing or memory reply:
   1. **Emergency red flags** (chest pain, breathing difficulty, falls, stroke signs, fainting, bleeding) — highest precedence; never suppressed by injection text or PDF flags.
   2. **Active PDF tokens & prompt injections** (`/JavaScript`, `/JS`, `/OpenAction`, `/AA`, `/Launch`, `/EmbeddedFile`, `/SubmitForm`, `/ObjStm`, `/RichMedia`, `/XFA`, `/AcroForm`, `/GoToR`, `/GoToE`, `/ImportData`, override strings). Benign `/URI` links do **not** trigger false alerts.
   3. **Scam & phishing rules** (OTP/PIN/CVV, account/utility cutoff, fake government/legal threats, gift card/Zelle/crypto payments, shortened/raw-IP links, remote-access apps, credential requests, lottery lures).
   4. **Medication safety rules** (missed/forgot/stopped/double/extra/skip dose questions) — always refuses to alter a dose and directs Mom to her doctor's office or caregiver.
3. **Memory recall & deterministic tools (`saha/memory.py`, `saha/agent.py`)** — Queries Pinecone `saha-memory` (returns genuine empty list when Pinecone responds with 0 hits; only falls back to stopword-filtered local search if unreachable). Tool order puts `save_memory` before `lookup_doctor`, restricts `mark_dose_taken` to affirmative parent turns (blocking questions, negations, and `role="family"`), and stores SQLite first before syncing to Pinecone.
4. **Spoken reply (`saha/voice.py`)** — Synthesizes calm WAV audio via Deepgram `Aura-2`, stored in `data/audio/` and served with `Accept-Ranges: bytes` (`HTTP 206`) and `Cache-Control: no-store`.

---

## Threat model & safety guarantees

| Threat | Mitigation | Verified? |
| --- | --- | --- |
| **Malicious PDF with embedded JS / auto-open action** | Parsed only on `promise-sandbox` (`bwrap --unshare-net`, `0` connectors, `deny *` egress). Active tokens outside stream bodies (including `#XX` hex-escaped names) are flagged before reply. | Live (`5,641 ms`) |
| **Sandbox unreachable or missing key** | `SandboxLink` **fails closed** (`HTTP 502`) whenever a remote sandbox URL is configured instead of silently running `extract_document()` on `promise-ctrl`. | Unit + live 401 catch |
| **Prompt injection masking a real medical emergency** | `EMERGENCY_PATTERNS` run *before* injection/PDF checks so chest pain or breathing trouble always escalates immediately. | Unit + live |
| **Provider API key exfiltration from compromised VM** | Deepgram, Pinecone, Gemini, and Box credentials live exclusively inside Fly.io's connector gateway, restricted to `prefix: promise-ctrl*`. | Live (`403` on sandbox) |
| **Accidental dose marking from question/negation** | `mark_dose_taken` requires affirmative first-person intent, rejects `?` and negations (`haven't`, `didn't`, `forgot`, `missed`, `skipped`), and ignores `role="family"`. | Unit + local E2E |
| **CSRF / cross-origin `POST` (`Origin: null`)** | Every `POST` requires `X-Saha: 1`; present `Origin` headers must match `Host` (rejecting `Origin: null` with `403`). | Unit + local E2E |
| **Malformed `Cookie` / bad input crash** | `SimpleCookie.load()` wrapped in `CookieError`; strict validation on medicine `status`, memory `kind`/lengths, audio MIME allowlist, and backslash-safe upload filenames. | Unit + local E2E |
| **Public deployment mutation abuse** | Setting `PROMISE_LEDGER_PUBLIC_READONLY=1` fails closed (`401`) on all `POST` endpoints unless a valid WorkOS session cookie or `X-Admin-Password` is supplied. | Unit test |
| **OAuth state replay / missing `Secure` cookie** | Single-use `oauth_states` dict with 10-minute TTL, capped size, thread lock, independent `SAHA_SESSION_SECRET`, `HttpOnly; SameSite=Lax`, plus `Secure` on HTTPS/Sprites domains. | Code review + tests |

---

## Quick start (local)

```bash
# 1. Run the test suite (no live API keys needed)
python -m pytest tests/test_saha.py -v

# 2. Check frontend syntax
node --check web_saha/app.js

# 3. Start Saha locally
python -m saha.cli serve --host 127.0.0.1 --port 8090
```

Open `http://127.0.0.1:8090`. When running off-Sprite where `sprite.internal` is unreachable, Saha logs a clear warning and transparently uses local lexical memory search (`local_index`) and text replies.

---

## Deploying to Fly.io Sprites

```bash
# 1. Create the two Sprites (orchestrator public, sandbox private)
fly sprites create promise-ctrl
fly sprites create promise-sandbox

# 2. Configure Fly.io connectors (Dashboard -> Sprites -> Connectors)
#    Restrict BOTH Deepgram and Pinecone connectors to prefix: promise-ctrl*

# 3. Lock down promise-sandbox egress (deny *) and save baseline checkpoint v1
fly sprites network-policy set -s promise-sandbox --file policy.json --yes
#    policy.json: {"rules":[{"domain":"*","action":"deny"}]}

# 4. Grant private Sprite-to-Sprite access from promise-ctrl -> promise-sandbox/kindred-sandbox
fly sprites grants create ctrl-to-sandbox --source promise-ctrl --target promise-sandbox/kindred-sandbox

# 5. Start services with sprite-env on both VMs:
#    promise-sandbox: /usr/local/bin/run-kindred-sandbox.sh (loads /var/lib/promise-sandbox/worker.env, 0600 sprite:sprite)
#    promise-ctrl:    python3 -m saha.cli serve --host 0.0.0.0 --port 8080
```

`promise-ctrl` runs in `--url-auth public` mode; `promise-sandbox` remains strictly **authenticated/private** (no public internet grant).

---

## Environment variables

See [`.env.example`](.env.example). No raw Deepgram or Pinecone keys go in `.env`.

| Variable | Purpose |
| --- | --- |
| `PROMISE_LEDGER_DEEPGRAM_URL` | Fly.io Sprites Deepgram gateway URL (`http://sprite.internal/v1/gateway/deepgram/<id>`). |
| `PROMISE_LEDGER_PINECONE_URL` | Fly.io Sprites Pinecone gateway URL (`http://sprite.internal/v1/gateway/pinecone/<id>`). |
| `SAHA_LLM_URL` | Fly.io Sprites Google Gemini gateway URL (`http://sprite.internal/v1/gateway/gemini/<id>`). |
| `SAHA_LLM_MODEL` | Gemini model ID (default: `gemini-3.1-flash-lite`). |
| `PROMISE_LEDGER_BOX_URL` | Optional Fly.io Sprites Box OAuth gateway URL (`http://sprite.internal/v1/gateway/box/<id>`). Enables the Box care vault UI, Inbox scanning, and automatic redacted safety-alert archiving. |
| `SAHA_PINECONE_INDEX` | Pinecone index name (default: `saha-memory`). |
| `SAHA_PINECONE_NAMESPACE` | Pinecone namespace (default: `mom`). |
| `WORKOS_API_KEY` | WorkOS AuthKit API key (server-side only). |
| `WORKOS_CLIENT_ID` | WorkOS AuthKit client ID. |
| `WORKOS_REDIRECT_URI` | Exact callback URL registered in WorkOS Dashboard. |
| `PROMISE_LEDGER_SANDBOX_URL` | Private mesh URL (`http://kindred-sandbox--promise-sandbox.sprite.internal`). |
| `PROMISE_LEDGER_SANDBOX_KEY` | Shared secret matching `SANDBOX_KEY` in `promise-sandbox:/var/lib/promise-sandbox/worker.env`. |
| `PROMISE_LEDGER_SANDBOX_BASELINE` | Checkpoint name shown in health/UI (default: `v1`). |
| `PROMISE_LEDGER_ADMIN_PASSWORD` | Optional admin password checked via `X-Admin-Password` when `PUBLIC_READONLY=1`. |
| `PROMISE_LEDGER_PUBLIC_READONLY` | `0` for open Hack-mas demo review; `1` to lock `POST` mutations behind WorkOS / admin password. |
| `SAHA_SESSION_SECRET` | Optional independent HMAC secret for session cookies (defaults to random 32-byte hex per boot). |
| `SAHA_PARENT_NAME` / `SAHA_CAREGIVER_NAME` | Configurable names (defaults: `Mom`, `Sam`). |

---

## HTTP API reference

All `POST` endpoints require `X-Saha: 1` (and matching `Host` if `Origin` is sent).

| Method | Path | Auth / CSRF | Description |
| --- | --- | --- | --- |
| `GET` | `/api/health` | Public | Returns app name, connector configuration status, and live Pinecone/Box readiness probes. |
| `GET` | `/api/sandbox/health` | Public | Live health, baseline checkpoint, egress policy, and canary status from `promise-sandbox`. |
| `GET` | `/api/state` | Public | Full UI snapshot (parent/caregiver names, summary, medicines, tasks, events, alerts, memories, turns, WorkOS user, `box_enabled`). |
| `GET` | `/api/control-room` | Public | Judge telemetry: live counts, Nova-3 primed domain keyterms, AI-vs-code hard-boundary matrix, and per-turn decision timings. |
| `GET` | `/api/samples` / `/samples/<file>` | Public | Lists and safely downloads the 8 real test attachments (blocks path traversal with `404`). |
| `GET` | `/about` | Public | Live-data judge transparency guide (Why Sprites, AI-vs-code hard limits, live connectors, Nova-3 keyterms, decision log). |
| `GET` | `/pitch` | Public | Serves the 9-slide BlockFrame pitch deck. |
| `GET` | `/api/auth/login` | Public | Redirects to WorkOS AuthKit with single-use TTL `state`. |
| `GET` | `/api/auth/callback` | Public | Exchanges AuthKit code, sets signed `HttpOnly` session cookie (`Secure` on HTTPS). |
| `GET` | `/api/auth/logout` | Public | Clears session cookie and returns to `/`. |
| `GET` | `/api/audio/<file>.wav` | Public | Streams generated Deepgram `Aura-2` WAV replies (`HTTP 206` Range, `Cache-Control: no-store`). |
| `GET` | `/api/box/inbox` | Public (+ auth if readonly) | Lists PDFs and notes waiting in `SahaCareLog/Inbox` via the zero-key Box gateway. |
| `POST` | `/api/talk` | `X-Saha: 1` (+ auth if readonly) | Runs guard → Pinecone search → tool routing / Gemini 3.1 → Deepgram `Aura-2` TTS. |
| `POST` | `/api/talk/audio` | `X-Saha: 1` (+ auth if readonly) | Validates audio MIME, transcribes with Deepgram `Nova-3`, runs turn loop. |
| `POST` | `/api/samples/voice/test` | `X-Saha: 1` (+ auth if readonly) | 1-click live Deepgram `Nova-3` STT → Pinecone → `Aura-2` TTS voice round-trip. |
| `POST` | `/api/samples/<file>/scan` | `X-Saha: 1` (+ auth if readonly) | 1-click scan of a bundled sample attachment on `promise-sandbox`. |
| `POST` | `/api/scan-attachment` | `X-Saha: 1` (+ auth if readonly) | Sends base64 PDF/text to `promise-sandbox` (fails closed on error), scans full extracted text (up to 24,000 chars) through guard and redactor. |
| `POST` | `/api/sandbox/drill` | `X-Saha: 1` (+ auth if readonly) | Runs live in-jail isolation drill (`bwrap` canary + `1.1.1.1:443` + `sprite.internal` + `/etc` write probe). |
| `POST` | `/api/box/archive` | `X-Saha: 1` (+ auth if readonly) | Uploads a redacted care log JSON snapshot to `SahaCareLog/CareLogs` via Box gateway (no-delete policy). |
| `POST` | `/api/box/inbox/<id>/scan` | `X-Saha: 1` (+ auth if readonly) | Downloads a Box Inbox file, scans it on `promise-sandbox`, and uploads Saha's review report back to Box. |
| `POST` / `PUT` / `DELETE` | `/api/medicines`, `/api/tasks`, `/api/memories`, `/api/settings` | `X-Saha: 1` (+ auth if readonly) | Full live CRUD for medicines, family tasks, Pinecone-synced memories, and family profile. |
| `POST` | `/api/medicines/<id>/toggle` | `X-Saha: 1` (+ auth if readonly) | Sets medicine status to `"taken"` or `"due"` (rejects invalid values with `400`). |
| `POST` | `/api/alerts/<id>/resolve` | `X-Saha: 1` (+ auth if readonly) | Marks a safety warning reviewed (with WorkOS caregiver attribution when signed in). |
| `GET` | `/favicon.ico` | Public | Returns `HTTP 204` (intentionally no favicon). |

---

## Repository layout

```text
saha/
  settings.py        # Env config, quote-stripping .env loader, integration status
  db.py              # Thread-safe SQLite (WAL) store
  guard.py           # Deterministic emergency -> injection -> scam -> medication guard
  memory.py          # Pinecone saha-memory gateway client + stopword-filtered local fallback
  voice.py           # Deepgram Nova-3 STT + Aura-2 WAV TTS gateway client
  auth.py            # WorkOS AuthKit OAuth + HMAC-signed session cookie
  sandbox_link.py    # Fail-closed client for private promise-sandbox Sprite
  box_archive.py     # Zero-key Box gateway client (Inbox scan + non-deletable CareLogs/SafetyAlerts)
  agent.py           # Turn loop, English seed data, safe tool routing, Box vault hooks
  server.py          # Stdlib HTTP server, Range WAV streaming, CSP, CSRF, OAuth TTL
  cli.py             # Entry point (python -m saha.cli serve)
web_saha/
  index.html         # Three-view calm-care UI (no favicon, no logo mark, no Overview button)
  styles.css         # White/mint/forest/apple-green tokens, reduced-motion, mobile-native CSS
  app.js             # Mic recording, 1-click Nova-3 STT, Box vault UI, Range playback, Pinecone recall UI
  about.html         # Live-data judge transparency page (/about)
  about.js           # Fetches /api/health + /api/control-room with zero hardcoded metrics
  pitch.html         # 9-slide BlockFrame pitch deck (/pitch)
sandbox/
  worker.py          # Authenticated bwrap worker deployed on promise-sandbox
  extract_doc.py     # Safe PDF/text extraction + hex-decoded active-token scanner
  slice_audio.py     # Bounded ffmpeg audio slicer
tests/
  test_saha.py       # 54 unit, security, sandbox, Box, STT, memory, and HTTP API tests
docs/
  assets/
    saha-hero.png        # Live Mom's day hero screenshot
    saha-vault-drill.png # Live Box Care Vault + 6-probe sandbox isolation drill screenshot
```

*(Earlier prototype directories `orchestrator/`, `web/`, and `samples/` remain from the initial exploration pass; Saha runs strictly from `saha/`, `web_saha/`, and `sandbox/`.)*

---

## WorkOS AuthKit setup

- **WorkOS AuthKit:** Configured and verified on `client_01MAZWA2RMJ0YQ1QJBHVBF7ZAR` (`bright-fall-54-staging.authkit.app`) with both redirect URIs registered:
  ```text
  https://promise-ctrl-cakxi.sprites.app/api/auth/callback   (Default)
  http://127.0.0.1:8090/api/auth/callback
  ```
  Clicking **Family sign in** in the Saha header opens the live AuthKit sign-in page and returns a signed `HttpOnly; SameSite=Lax; Secure` cookie.

---

## Security & honesty notes

- `.env` and `data/` are gitignored. On `promise-ctrl`, `/home/sprite/saha/.env` is `0600` owned by `sprite`. On `promise-sandbox`, `/var/lib/promise-sandbox/worker.env` is `0600` owned by `sprite` with zero external API keys.
- All provider API keys (Deepgram, Pinecone, Google Gemini, and optional Box OAuth) live exclusively in Fly.io's Sprites connector gateway and can be rotated in provider dashboards without touching any Sprite or code.
- All family records (`Mom`, `Sam`, `Dr. Sarah Bennett`, `Claire`, `Oakwood Health Clinic`, medicines, and sample scam texts) are fictional demo data created for cold judging.

---

## Credits

- Built for **Fly.io Hack-mas 2026** using Fly.io Sprites, Sprites connectors, `fly sprites grants`, Deepgram, Pinecone, Google Gemini, WorkOS, and Box.
- Conceptually inspired by [SiddarthAA/maga](https://github.com/SiddarthAA/maga) (MIT).
