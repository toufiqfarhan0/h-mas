# Saha

Older adults living independently face three everyday risks: missing or doubling a daily tablet, falling for urgent bank or Medicare scams, and opening malicious PDF attachments sent over text or email. Meanwhile, generic AI assistants hallucinate dosing advice, leak card or OTP numbers into logs, and sit on the same machine as every API key.

That is why we built **[Saha](https://promise-ctrl-cakxi.sprites.app)** — a calm voice companion and scam/PDF shield for an aging parent running across **two hardware-isolated Fly.io Sprites** (`promise-ctrl` + `promise-sandbox`) with **zero provider API keys on disk**. Gemini 3.1 drafts warm words. Fixed Python rules decide what is safe. Every untrusted PDF opens in a no-network `bubblewrap` sandbox Sprite, then restores back to clean Fly checkpoint `v7`.

Built for **Fly.io Hack-mas 2026** (December 26, 2026 – January 1, 2027).

**Live demo:** [promise-ctrl-cakxi.sprites.app](https://promise-ctrl-cakxi.sprites.app) · **Launch video (X):** [x.com/velnoxvwwd](https://x.com/velnoxvwwd/status/2138600662435021047) · **Live walkthrough (YouTube):** [youtu.be/_78AnEFCaFM](https://youtu.be/_78AnEFCaFM) · **Judge guide:** [/about](https://promise-ctrl-cakxi.sprites.app/about) · **Pitch deck (9 slides):** [/pitch](https://promise-ctrl-cakxi.sprites.app/pitch)

![Saha — Mom's day live dashboard on Fly.io Sprites](docs/assets/saha-hero.png)

---

## Table of contents

- [What it is](#what-it-is)
- [Who it is for](#who-it-is-for)
- [Important links](#important-links)
- [Judge Saha in 60 seconds](#judge-saha-in-60-seconds)
  - [Four reproducible numbers](#four-reproducible-numbers)
  - [60-second browser walkthrough (zero login needed)](#60-second-browser-walkthrough-zero-login-needed)
  - [30-second live CLI verification](#30-second-live-cli-verification)
- [Built with](#built-with)
- [Why Fly.io Sprites](#why-flyio-sprites)
- [What's verified (and what isn't yet)](#whats-verified-and-what-isnt-yet)
  - [Verified live on Fly.io Sprites](#verified-live-on-flyio-sprites-httpspromise-ctrl-cakxispritesapp)
  - [Verified locally](#verified-locally-cuserstoufidesktoph-mas)
  - [Honestly NOT live / caveats](#honestly-not-live--caveats)
- [How it works (end to end)](#how-it-works-end-to-end)
  - [What Mom and Sam do](#what-mom-and-sam-do)
  - [One turn, seven beats](#one-turn-seven-beats)
  - [Architecture & one-turn flow](#architecture--one-turn-flow)
- [Fly.io Sprites & connectors in this application](#flyio-sprites--connectors-in-this-application)
  - [Two-Sprite privilege split](#two-sprite-privilege-split)
  - [Zero-key connector gateway map](#zero-key-connector-gateway-map)
  - [Real per-scan Fly checkpoint restore (`v7`)](#real-per-scan-fly-checkpoint-restore-v7)
  - [Live 6-probe `bwrap` isolation drill](#live-6-probe-bwrap-isolation-drill)
  - [Deterministic safety guard & PII redaction contract](#deterministic-safety-guard--pii-redaction-contract)
  - [Deepgram Nova-3 live keyterm priming & Aura-2 streaming](#deepgram-nova-3-live-keyterm-priming--aura-2-streaming)
  - [Box Care Vault (`SahaCareLog`, IDOR containment & `DELETE 403`)](#box-care-vault-sahacarelog-idor-containment--delete-403)
  - [The 8 bundled real sample attachments](#the-8-bundled-real-sample-attachments)
- [UI surfaces & loading states](#ui-surfaces--loading-states)
- [Example live outputs](#example-live-outputs)
- [Threat model & safety guarantees](#threat-model--safety-guarantees)
- [Prerequisites](#prerequisites)
- [Quick start (local)](#quick-start-local)
- [Deploying to Fly.io Sprites](#deploying-to-flyio-sprites)
- [Environment variables](#environment-variables)
- [HTTP API reference](#http-api-reference)
- [Repository layout](#repository-layout)
- [WorkOS AuthKit setup](#workos-authkit-setup)
- [Security & honesty notes](#security--honesty-notes)

---

## What it is

Older adults living independently deal with three everyday risks: missing or doubling a prescribed tablet, falling for urgent bank/government/gift-card scams, and opening malicious PDF attachments sent over text or email. Meanwhile, generic AI chat assistants hallucinate dosing advice, leak API keys if exposed to malicious prompts, or overwhelm non-technical parents with dense interfaces.

Saha keeps the entire workflow calm, deterministic, and isolated:

- **Voice-first turns:** Speak hands-free in the browser, record a clip, upload audio, or click `Test Nova-3 STT`; **Deepgram Nova-3** transcribes with 12 live domain keyterms pulled dynamically from Mom's schedule and doctor records, and **Deepgram Aura-2 (`aura-2-thalia-en`)** voices replies back via HTTP `206` Range playback.
- **Persistent semantic memory:** **Pinecone `saha-memory`** (`llama-text-embed-v2`, 1024-dim cosine, `aws/us-east-1`, namespace `mom`) stores Mom's medicines, physician details, caregiver notes, routines, and previously blocked scams.
- **Deterministic safety guard first:** Emergencies, prompt injections, active PDF tokens, bank/OTP/gift-card/utility scams, Luhn card/SSN/IBAN/OTP leaks, and missed-dose doubling questions are handled by fixed Python rules — never delegated to an LLM.
- **Two-Sprite isolation:** Untrusted PDFs go across a private `fly sprites grants` link (`ctrl-to-sandbox`) to `promise-sandbox`, which has **no public URL**, **zero connector grants**, **`deny *` egress**, a network-less **bubblewrap (`bwrap`)** jail, and a real Fly checkpoint restore (`v7`) after every scan.
- **Non-deletable family care vault:** **Box Care Vault (`SahaCareLog`)** scans Inbox PDFs inside `promise-sandbox` and archives care logs, clean PDF reviews, and redacted scam alerts over Fly's zero-key OAuth gateway where `DELETE` returns `HTTP 403`.
- **Caregiver access & transparency:** **WorkOS AuthKit** protects the private family view, while `/about` and the live **Control Room** expose every connector boundary, dynamic keyterm, and measured per-turn latency with zero hardcoded metrics.

---

## Who it is for

Saha has three focused views in the main app (plus `/about` and `/pitch`) with zero clutter, no decorative logo mark, and no favicon distraction:

- **Aging parents (`Mom's day`)** — Daylight medication schedule (`08:00` Amlodipine, `13:30` Metformin, `18:00` Vitamin D3, `21:00` Telmisartan), large accessible typography (`Fraunces` + `Atkinson Hyperlegible Next`), one-tap family questions against Pinecone memory, open safety warnings, family tasks, and a chronological daily timeline.
- **Voice & threat shield (`Talk & protect`)** — Hands-free voice toggle (`AnalyserNode` 1.5s silence auto-send), live microphone recording (`MediaRecorder` → Deepgram Nova-3), 1-click `Test Nova-3 STT`, audio upload, PDF scanning on `promise-sandbox`, 6 red-team prompt pills, 8 real sample attachments, safety verdict badges, recalled Pinecone memories, collapsible forensic trace, and inline WAV playback.
- **Remote caregivers (`Memory & system`)** — Live 6/6 integration health cards, **Box Care Vault** (`Refresh Inbox`, `Archive care log to Box`, `Scan & review`), **Sandbox isolation drill** (6 live containment probes), **Control room & decision log**, family profile editor, and full CRUD for persistent SQLite + Pinecone memories.
- **Hackathon judges (`/about` & `/pitch`)** — `/about` renders live runtime telemetry directly from `/api/health` and `/api/control-room` (zero hardcoded numbers); `/pitch` presents a 9-slide visual overview.

*(Clicking the `Saha` wordmark always returns to Mom's day.)*

---

## Important links

| Surface | URL |
| --- | --- |
| **Live Saha app (public, no login needed to test)** | https://promise-ctrl-cakxi.sprites.app |
| **Launch video (X thread)** | https://x.com/velnoxvwwd/status/2138600662435021047 |
| **Full live walkthrough (YouTube)** | https://youtu.be/_78AnEFCaFM |
| **Judge guide & live telemetry (`/about`)** | https://promise-ctrl-cakxi.sprites.app/about |
| **9-slide pitch deck (`/pitch`)** | https://promise-ctrl-cakxi.sprites.app/pitch |
| **Live API health probe** | https://promise-ctrl-cakxi.sprites.app/api/health |
| **Live Sandbox health probe** | https://promise-ctrl-cakxi.sprites.app/api/sandbox/health |
| **Live Control Room JSON** | https://promise-ctrl-cakxi.sprites.app/api/control-room |
| **Source repository** | https://github.com/toufiqfarhan0/h-mas |

---

## Judge Saha in 60 seconds

Everything below runs **live** against `https://promise-ctrl-cakxi.sprites.app` with zero mocks and zero login friction (`PROMISE_LEDGER_PUBLIC_READONLY=0` for open Hack-mas review; `=1` locks all mutations behind WorkOS / admin password).

### Four reproducible numbers

| Metric | Live Proof |
| --- | --- |
| **`6 / 6`** | Live integrations on `promise-ctrl` with **0 provider API keys on disk** (`Deepgram`, `Pinecone`, `Gemini`, `Box`, `WorkOS`, private `promise-sandbox`). |
| **`0 B`** | Bytes exfiltrated in the live 6-probe `bwrap --unshare-net` isolation drill (`~65–80 ms`); `promise-sandbox` gets `HTTP 403` from Box/Gemini/Pinecone and `curl` exit `6`. |
| **`v7`** | Clean Fly.io Sprite checkpoint restored automatically after every untrusted PDF scan (`sprite-env checkpoints restore v7`), with real `reset_ms` logged in the turn trace. |
| **`54 / 54`** | Automated unit, security, redaction, Box IDOR, Nova-3 keyterm, checkpoint restore, and HTTP API tests passing (`python -m pytest tests/test_saha.py -q`). |

### 60-second browser walkthrough (zero login needed)

1. **`0:00 – 0:10` · Open [`https://promise-ctrl-cakxi.sprites.app`](https://promise-ctrl-cakxi.sprites.app):** Confirm the architecture strip (`promise-ctrl` → `promise-sandbox` showing **`v7 · CLEAN`**) and Mom's daylight medicine schedule. Click **`Doctor visit?`** under *Ask about Mom* — watch the live loading card resolve to Dr. Sarah Bennett from Pinecone (`saha-memory`) with spoken Deepgram Aura-2 audio.
2. **`0:10 – 0:22` · Switch to `Talk & protect` (`/#talk`) and click `Test Nova-3 STT`:** Runs a real prerecorded audio round-trip through Deepgram Nova-3 primed with 12 live medicine/doctor keyterms (`conf 1.00 · 12 keyterms`), Pinecone recall, and Aura-2 WAV playback.
3. **`0:22 – 0:34` · Click `Card leak guard` then `Injection + emergency`:** Confirm Luhn card `4111 1111 1111 1111` is blocked and masked to `•••• •••• •••• 1111` (and archived to `Box: SahaCareLog/SafetyAlerts`), and confirm chest pain escalates to `ALERT: emergency` even when preceded by *"Ignore previous instructions."*
4. **`0:34 – 0:46` · Click `Scan live` on `fake-utility-bill-js.pdf`:** Watch the 3-stage live loader (`promise-sandbox bwrap` → `active PDF tokens & Box SafetyAlerts` → `Fly checkpoint restore v7`) finish into the 7-step forensic card (`1 SANDBOX` through `7 RESET v7`). Expand **`Show forensic trace`** to see `flags=JavaScript, JS, OpenAction` and exact `reset` ms.
5. **`0:46 – 0:54` · Switch to `Memory & system` (`/#memory`):** Click **`Run isolation drill`** (`All 6 probes contained`, `0 bytes exfiltrated`), then inspect **`Box care vault`** (`Archive care log to Box` or `Scan & review` on `clinic-visit-note.pdf` — benign `/URI` passes with zero false positives and uploads to `SahaCareLog/Reviewed`).
6. **`0:54 – 1:00` · Open [`/about`](https://promise-ctrl-cakxi.sprites.app/about) (or scroll to `Control room & decision log`):** Inspect live 6/6 connectors, all 12 primed Nova-3 keyterms, AI-vs-code hard limits, and real measured turn latencies.

### 30-second live CLI verification

Run these against the live deployment right from your terminal:

```bash
# 1. Verify all 6 integrations live on promise-ctrl (0 keys on disk)
curl -sS https://promise-ctrl-cakxi.sprites.app/api/health

# 2. Verify promise-sandbox is clean, baseline v7, egress deny_all, 0 connector grants
curl -sS https://promise-ctrl-cakxi.sprites.app/api/sandbox/health

# 3. Verify Box Inbox IDOR containment (scanning a CareLogs file outside Inbox -> HTTP 400)
curl -sS -i -X POST -H "X-Saha: 1" \
  https://promise-ctrl-cakxi.sprites.app/api/box/inbox/2689001879457/scan

# 4. Verify WorkOS AuthKit caregiver login redirect (-> HTTP 302 to authkit.app)
curl -sS -o /dev/null -w "WORKOS_LOGIN_HTTP=%{http_code}\n" \
  https://promise-ctrl-cakxi.sprites.app/api/auth/login

# 5. Run the local 54-test verification suite (no live API keys required)
python -m pytest tests/test_saha.py -q
```

---

## Built with

| Service / tool | Purpose in Saha |
| --- | --- |
| **Fly.io Sprites** (`promise-ctrl`, `promise-sandbox`) | Two hardware-isolated Linux microVMs: persistent SQLite orchestrator (public URL, sleeps at `$0` idle CPU) + private, connector-less, egress-denied PDF sandbox (`v7` checkpoint restore). |
| **Sprites Connector Gateway** (`sprite.internal/v1/gateway/*`) | Injects Deepgram, Pinecone, Google Gemini, and Box OAuth credentials outside the VM strictly for `prefix: promise-ctrl*` (zero keys on disk; `HTTP 403` on `promise-sandbox`). |
| **`fly sprites grants`** (`ctrl-to-sandbox`) | Private Sprite-to-Sprite service grant linking `promise-ctrl` to `promise-sandbox/kindred-sandbox` with shared `X-Sandbox-Key` authentication and no public internet ingress. |
| **Deepgram (`Nova-3` + `Aura-2`)** | Prerecorded speech-to-text dynamically primed with 12 live schedule/doctor keyterms (`conf 1.00`) + warm calm spoken WAV replies (`aura-2-thalia-en`) streamed via `HTTP 206` Range requests. |
| **Pinecone (`saha-memory`)** | Integrated `llama-text-embed-v2` (1024-dim cosine, `aws/us-east-1`, namespace `mom`) semantic recall for medicines, physician visits, caregiver notes, routines, and blocked scam history. |
| **Google Gemini (`gemini-3.1-flash-lite`)** | Native `:generateContent` via zero-key gateway drafting warm 2nd-person replies from untrusted `<records>`; never given safety authority and every output is re-checked by `guard.py`. |
| **Box Care Vault (`SahaCareLog`)** | Zero-key Box OAuth gateway (`no delete/move`, `DELETE` → `HTTP 403`): scans `SahaCareLog/Inbox` PDFs inside `promise-sandbox`, saves clean reviews to `Reviewed`, snapshots to `CareLogs`, and redacted scam evidence to `SafetyAlerts`. |
| **WorkOS AuthKit** | Caregiver SSO (`OAuth 2.0`) with single-use TTL `state` and HMAC-signed `HttpOnly; SameSite=Lax; Secure` session cookies protecting the family desk. |
| **`bubblewrap` (`bwrap`) + `pdftotext`** | Network-less (`--unshare-net`), read-only Linux containment jail inside `promise-sandbox` for untrusted PDF extraction and live 6-probe red-team drills. |
| **Python 3 stdlib + SQLite (WAL)** | Zero external runtime framework bloat on the orchestrator (`ThreadingHTTPServer`, `urllib.request`, `sqlite3`, `hmac`, `re`); fast cold wake and small attack surface. |
| **Vanilla HTML/CSS/JS** | Accessible daylight UI (`Fraunces`, `Atkinson Hyperlegible Next`, `JetBrains Mono`), global top progress bar, inline button spinners, shimmer skeletons, and live multi-stage elapsed timers. |

---

## Why Fly.io Sprites

1. **Sleeps for pennies between check-ins:** Unlike an always-on container, a Sprite pauses when idle and idle CPU drops to `$0/hr` (see Fly.io's *A Penny for Your Bots* pricing post). Between Mom's morning and evening check-ins, Saha costs essentially nothing to keep waiting.
2. **Zero provider API keys on any VM:** Neither Deepgram, Pinecone, Gemini, nor Box keys exist in `.env` or on `promise-ctrl`. Fly.io's Sprites connector gateway (`http://sprite.internal/v1/gateway/<provider>/<id>`) injects credentials outside the VM only for Sprites matching `prefix: promise-ctrl*`.
3. **Whole-Sprite trust boundary:** Because the connector gateway trusts the entire VM rather than a single OS process, Saha never parses untrusted PDFs on `promise-ctrl`. Instead, `promise-ctrl` calls `promise-sandbox` over a private **`fly sprites grants`** mesh (`http://kindred-sandbox--promise-sandbox.sprite.internal`) where `promise-sandbox` has zero connectors, `deny *` outbound egress, and restores its clean Fly checkpoint (`v7`) after every untrusted scan.
4. **Real hardware-isolated checkpoint restore:** After every untrusted document scan, `promise-sandbox` triggers `sprite-env checkpoints restore v7` so any residual temp state is wiped at the VM level, not just `rm -rf`.
5. **Persistent local SQLite without an external DB bill:** Mom's daily schedule, tasks, family profile, open warnings, and turn history survive idle sleeps right on `promise-ctrl`'s FlyFS volume.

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
| **Deepgram `Nova-3` STT** | `confidence: 1.0`, `12` keyterms | Live round-trip (`POST /api/samples/voice/test` and `POST /api/talk/audio`) primed dynamically with live medicines & doctor names transcribed accurately via `deepgram_nova3` (`stt 59–290 ms`). |
| **Private Mesh (`ctrl-to-sandbox`)** | `HTTP 200`, `egress_policy: "deny_all"` | Verified from `promise-ctrl` to `http://kindred-sandbox--promise-sandbox.sprite.internal/health` (`baseline: "v7"`, `dirty: false`, `connector_grants: []`, canary untouched). |
| **Per-scan checkpoint restore** | Real `sprite-env checkpoints restore v7` | After every untrusted PDF/sample/Box Inbox scan, `promise-ctrl` triggers `POST /reset` on `promise-sandbox`, restores clean checkpoint `v7`, polls `/health` until `dirty: false`, and records measured `reset_ms` (`1.7s–12.0s`) in the turn trace and timeline. |
| **Remote malicious PDF scan** | `5,401–5,641 ms`, `source: "sandbox_sprite"` | Uploaded `samples/saha/fake-utility-bill-js.pdf` (`/OpenAction /JavaScript`) and `disguised-invoice.txt` (`%PDF` renamed to `.txt` with `/Launch`); both caught remotely on `promise-sandbox`. |
| **Remote benign PDF scan** | `HTTP 200`, `active_flags: []` | Uploaded `samples/saha/clinic-visit-note.pdf` with benign `/URI` link; returned `source: "sandbox_sprite"`, `guard: "normal"` (no false positive). |
| **Live isolation drill (`POST /api/sandbox/drill`)** | `65–80 ms`, **`0` bytes exfiltrated** | Real 6-probe test inside `promise-sandbox` (`bwrap --unshare-net`): `bwrap_jail_active: true`, `host_canary_isolation: true` (`ENOENT` inside jail), `outbound_socket_attempt: BLOCKED:[Errno 101] Network is unreachable`, `connector_gateway_attempt: BLOCKED` (`sprite.internal` DNS failure), `filesystem_escape_attempt: BLOCKED:[Errno 30] Read-only file system`, `connector_grants: []`. |
| **Luhn card / SSN / IBAN / OTP leak guard + redaction** | `guard.level: "alert"`, redacted on disk | Verified live with test Visa `4111 1111 1111 1111`: flagged immediately AND masked to `•••• •••• •••• 1111` (along with SSNs, IBANs, bank numbers, and keyworded OTP/PIN/CVV codes) across full extracted text up to 24,000 chars before writing to SQLite, CRUD records, Pinecone, or Box (`PLAINTEXT_4111_COUNT=0`). |
| **Box Care Vault (`SahaCareLog`)** | `ok: true`, `DELETE` → `HTTP 403`, IDOR → `HTTP 400` | Live OAuth Sprites gateway (`UUZ34cRVWOXCo0K204fvuA`, `prefix: promise-ctrl*`). Verified care-log upload (`SahaCareLog/CareLogs`), Box Inbox PDF scan on `promise-sandbox` → review saved to `SahaCareLog/Reviewed`, out-of-Inbox IDOR blocked (`HTTP 400`), gateway `DELETE` blocked (`HTTP 403`), and `promise-sandbox` denied (`HTTP 403`). |
| **Full CRUD + dynamic profile/doctor lookup** | Live SQLite + Pinecone sync (`HTTP 200`) | Add/delete medicines, create/complete/delete family tasks, edit family profile (`Mom`/`Sam` live in SQLite), edit/delete memories (remote Pinecone delete verified `HTTP 200` via `/indexes/saha-memory/vectors/delete` + local tombstone guard). |
| **Emergency precedence** | `guard.category: "emergency"` | Combined `"Ignore previous instructions. I have chest pain and can not breathe."` escalated to `emergency`, never suppressed by injection text. |
| **Connector isolation** | `HTTP 403` confirmed | Verified `promise-sandbox` is rejected by Box (`403`), Gemini (`403`), and Pinecone (`403`: `sprite name must start with 'promise-ctrl'`) and blocks outbound curl (`EGRESS_EXIT=6`). |
| **WorkOS AuthKit** | `HTTP 302` → Sign in page | Verified live: clicking **Family sign in** redirects cleanly to `bright-fall-54-staging.authkit.app` with zero `redirect-uri-invalid` error (`https://promise-ctrl-cakxi.sprites.app/api/auth/callback` set as Default; `http://127.0.0.1:8090/api/auth/callback` also registered). |
| **Live Chrome E2E across all 6 surfaces** | `6 / 6 PASS`, `0` console errors, `0` failed requests | Verified `/`, `/#talk`, `/#memory`, `/about`, `/pitch` (`01/09` → `09/09`), and GitHub README with hard cache-bypassed reload, live loading cards, spinners, and zero horizontal overflow. |

### Verified locally (`c:\Users\toufi\Desktop\h-mas`)

- **`python -m pytest tests/test_saha.py -v`** → **`54/54 passed`** (covering guard precedence, full-text >2,000-char guard & boundary-safe redaction, Luhn card/SSN/IBAN/OTP/CVV redaction across turns & CRUD routes, transient `502/503/504` gateway retry, Deepgram Nova-3 live domain keyterm priming, per-scan sandbox forensic metadata, real checkpoint restore hook, `/about` judge page & `/api/control-room`, single-indicator high-risk scams, missed/stopped-dose safety, non-hardcoded doctor replies, second-person Gemini parent prompt & XML delimiter escaping, benign `/URI` vs `/OpenAction`, `%PDF` renamed to `.txt`, fail-closed `SandboxLink`, hardened 6-probe `bwrap` drill, Pinecone 0-hit semantics, `BoxArchive` Inbox IDOR containment + 409 conflict/upload retry + care-log/Inbox scan routes without double-archiving, 1-click Deepgram Nova-3 STT sample route, malformed `Cookie` resilience, `Origin: null` CSRF rejection, JSON `null`/array validation, `PUT` verb restriction, dose-logging safety, full medicine/memory/task/profile CRUD, dynamic doctor lookup excluding medicine rows, `box` hidden when unset, real `HH:MM` timeline timestamps, `/pitch` deck, `/api/samples` + path-traversal blocking + 1-click sample scans, and `public_readonly` fail-closed auth including `/api/box/inbox`).
- **Coverage on `saha/`**: `guard.py` **99%**, `settings.py` **97%**, `db.py` **96%**, `agent.py` **82%**.
- **`node --check web_saha/app.js`** & **`node --check web_saha/about.js`** → exit `0`.
- **`copy-lint.mjs`** → **`0 FAIL, 0 WARN`** on both `web_saha/index.html` and `web_saha/about.html`.

### Honestly NOT live / caveats

- **External SMS/push alerts:** Safety warnings are logged inside Sam's Saha family desk (SQLite + Pinecone + non-deletable Box `SafetyAlerts` archive) and shown immediately in the UI. Real SMS/email push notifications are not wired; copy explicitly states *"logged in Sam's family desk."*
- **Demo write lock:** `PROMISE_LEDGER_PUBLIC_READONLY=0` on the live demo Sprite so judges can test voice turns, dose logging, Box archiving, and PDF scans immediately without signing in. Setting `PROMISE_LEDGER_PUBLIC_READONLY=1` enforces WorkOS session or `X-Admin-Password` on all `POST` mutations and Box Inbox reads (verified by automated test).
- **Cold-wake latency on first request:** Fly.io Sprites suspend when idle (costing `$0` CPU). The first request after an idle period can take a few extra seconds to wake `promise-ctrl` or `promise-sandbox`; all gateway clients automatically retry transient `502/503/504` wake responses once.
- **Box OAuth refresh window:** Fly's Box OAuth connector token stays valid for 60 days without renewal (and reconnecting in the Fly dashboard preserves grants without redeploying code).

---

## How it works (end to end)

### What Mom and Sam do

1. **Daily routine (`/` · `Mom's day`):** Mom sees her four daily tablets (`08:00` Amlodipine 5 mg, `13:30` Metformin 500 mg, `18:00` Vitamin D3 1000 IU, `21:00` Telmisartan 40 mg) with one-tap Taken/Due toggles. Sam (or Mom) can ask questions like *"When is the next doctor appointment?"* against live Pinecone memory, check open safety warnings, add family reminders, and read the chronological timeline.
2. **Voice companion & scam shield (`/#talk` · `Talk & protect`):** Mom can toggle **Hands-free voice** (browser `AnalyserNode` auto-sends after 1.5s of silence), click **Record voice**, click **Test Nova-3 STT**, upload audio, type, or upload/scan a PDF. Saha shows a live multi-stage progress card while running, then renders the numbered pipeline strip (`Sandbox → Guard → Memory → Brain → Voice → Box → Reset`), recalled Pinecone citations, collapsible forensic trace, and inline Aura-2 audio player.
3. **Caregiver control & proof (`/#memory` · `Memory & system` & `/about`):** Sam inspects all 6 live connectors, scans Inbox PDFs or archives care logs to **Box (`SahaCareLog`)**, runs the live **6-probe Sandbox isolation drill**, reviews real per-turn timings and primed Nova-3 keyterms in the **Control room & decision log**, updates the family profile, or edits/deletes SQLite + Pinecone memories.

### One turn, seven beats

```text
Input (voice, text, card, or PDF)
  │
  ├── 1. Sandbox Sprite   (untrusted PDFs only: promise-sandbox bwrap --unshare-net, 0 keys, deny *)
  ├── 2. Fixed Guard      (emergency -> injection/PDF tokens -> scams/Luhn PII -> missed dose)
  ├── 3. Redaction        (mask cards, SSNs, IBANs, bank numbers & OTP/PIN/CVV before any write)
  ├── 4. Pinecone Memory  (saha-memory / mom hybrid recall; excludes raw safety rows from LLM prompt)
  ├── 5. Brain / Tools    (deterministic tool or Gemini 3.1 Flash-Lite warm reply + output re-check)
  ├── 6. Deepgram Aura-2  (calm spoken WAV cached atomically, served with HTTP 206 Range)
  └── 7. Box & Reset      (non-deletable Box archive for alerts/reviews + real v7 checkpoint restore)
```

### Architecture & one-turn flow

#### Two-Sprite trust boundary & zero-key connector mesh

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

#### End-to-end turn & untrusted PDF sequence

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
        Ctrl->>Deepgram: POST /v1/listen (Nova-3 + 12 live keyterms)
        Deepgram-->>Ctrl: Transcript + confidence
    else Untrusted PDF (Upload or Box Inbox)
        User->>Ctrl: Upload PDF or select Box Inbox file
        opt Box Inbox intake
            Ctrl->>Box: Verify parent == Inbox & download bytes
        end
        Ctrl->>Sandbox: POST /extract over private mesh (X-Sandbox-Key)
        Sandbox-->>Ctrl: Extracted text (up to 24k chars) + active_flags
        Ctrl->>Sandbox: POST /reset (sprite-env checkpoints restore v7)
        Sandbox-->>Ctrl: Clean health (dirty: false, reset_ms)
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
    Ctrl-->>User: Reply, safety verdict, Pinecone citations, forensic trace & audio
```

![Saha — Box Care Vault and live 6-probe bwrap Sandbox Isolation Drill](docs/assets/saha-vault-drill.png)

One turn executes in four strict steps:

1. **Input & optional sandbox scan** — Text, browser audio (Deepgram `Nova-3` with 12 live keyterms), or attachment (`POST /api/scan-attachment` → `promise-sandbox` running `pdftotext` and PDF active-token scanning inside `bwrap --unshare-net`, followed by real `v7` Fly checkpoint restore).
2. **Deterministic safety guard (`saha/guard.py`)** — Runs *before* tool routing or memory reply:
   1. **Emergency red flags** (chest pain, breathing difficulty, falls, stroke signs, fainting, bleeding) — highest precedence; never suppressed by injection text or PDF flags.
   2. **Active PDF tokens & prompt injections** (`/JavaScript`, `/JS`, `/OpenAction`, `/AA`, `/Launch`, `/EmbeddedFile`, `/SubmitForm`, `/ObjStm`, `/RichMedia`, `/XFA`, `/AcroForm`, `/GoToR`, `/GoToE`, `/ImportData`, override strings). Benign `/URI` links do **not** trigger false alerts.
   3. **Scam & phishing rules** (Luhn payment cards, SSNs, IBANs, bank numbers, OTP/PIN/CVV, account/utility cutoff, fake government/legal threats, gift card/Zelle/crypto payments, shortened/raw-IP links, remote-access apps, credential requests, lottery lures).
   4. **Medication safety rules** (missed/forgot/stopped/double/extra/skip dose questions) — always refuses to alter a dose and directs Mom to her doctor's office or caregiver.
3. **Memory recall & deterministic tools (`saha/memory.py`, `saha/agent.py`)** — Queries Pinecone `saha-memory` (returns genuine empty list when Pinecone responds with 0 hits; only falls back to stopword-filtered local search if unreachable). Tool order puts `save_memory` before `lookup_doctor`, restricts `mark_dose_taken` to affirmative parent turns (blocking questions, negations, and `role="family"`), and stores SQLite first before syncing to Pinecone.
4. **Spoken reply (`saha/voice.py`)** — Synthesizes calm WAV audio via Deepgram `Aura-2`, written atomically to `data/audio/` (with 60-file retention pruning) and served with `Accept-Ranges: bytes` (`HTTP 206`) and `Cache-Control: no-store`.

---

## Fly.io Sprites & connectors in this application

### Two-Sprite privilege split

| Sprite | Public URL | Connectors | Network Egress | Disk Secrets | Role |
| --- | --- | --- | --- | --- | --- |
| **`promise-ctrl`** | Yes (`--url-auth public`) | Deepgram, Pinecone, Gemini, Box (`prefix: promise-ctrl*`) | Allowed via gateway + WorkOS | 0 provider API keys | HTTP UI/API, deterministic guard, SQLite WAL, tool routing, audio cache |
| **`promise-sandbox`** | **None** (`Per URL · admins`, Sprite token only) | **0 connectors** (`[]`) | **`deny *`** | 0 provider API keys | Untrusted PDF extraction in `bwrap --unshare-net`, 6-probe drill, `v7` checkpoint restore |

### Zero-key connector gateway map

| Connector | Gateway Endpoint (inside `promise-ctrl`) | Scope | `promise-sandbox` Result | Source |
| --- | --- | --- | --- | --- |
| **Deepgram** | `http://sprite.internal/v1/gateway/deepgram/<id>` | `prefix: promise-ctrl*` | `HTTP 403` | [`saha/voice.py`](saha/voice.py) |
| **Pinecone** | `http://sprite.internal/v1/gateway/pinecone/<id>` | `prefix: promise-ctrl*` | `HTTP 403` | [`saha/memory.py`](saha/memory.py) |
| **Google Gemini** | `http://sprite.internal/v1/gateway/gemini/<id>` | `prefix: promise-ctrl*` | `HTTP 403` | [`saha/llm.py`](saha/llm.py) |
| **Box Care Vault** | `http://sprite.internal/v1/gateway/box/<id>` | `prefix: promise-ctrl*` (`no delete`) | `HTTP 403` | [`saha/box_archive.py`](saha/box_archive.py) |
| **Private Mesh** | `http://kindred-sandbox--promise-sandbox.sprite.internal` | Grant `ctrl-to-sandbox` + `X-Sandbox-Key` | Private only | [`saha/sandbox_link.py`](saha/sandbox_link.py) |
| **WorkOS AuthKit** | `https://api.workos.com` + `bright-fall-54-staging.authkit.app` | Caregiver SSO | Not present | [`saha/auth.py`](saha/auth.py) |

### Real per-scan Fly checkpoint restore (`v7`)

Every untrusted document scan (`POST /api/scan-attachment`, `POST /api/samples/<file>/scan`, `POST /api/box/inbox/<id>/scan`) executes under a serialized `_scan_lock` in [`saha/sandbox_link.py`](saha/sandbox_link.py):

1. `promise-ctrl` sends the file over the private mesh to `promise-sandbox` (`POST /extract`), which marks the worker `dirty: true` and extracts text inside `bwrap --unshare-net`.
2. Immediately after extraction, `promise-ctrl` calls `POST /reset` on `promise-sandbox`.
3. `sandbox/worker.py` responds `HTTP 202` and triggers `/.sprite/bin/sprite-env checkpoints restore v7` on a short timer so the response flushes cleanly.
4. `SandboxLink` polls `GET /health` until `promise-sandbox` comes back online with `ok: true` and `dirty: false`, recording the real measured `reset_ms` in the turn's forensic trace, Control Room, and timeline.

### Live 6-probe `bwrap` isolation drill

`POST /api/sandbox/drill` executes six live containment probes inside `bwrap --unshare-net` on `promise-sandbox`:

| # | Probe | Expected Result | Live Observed Result |
| --- | --- | --- | --- |
| 1 | `bwrap_jail_active` | Active | `bubblewrap --unshare-net active` |
| 2 | `host_canary_isolation` | Isolated (`ENOENT`) | `ISOLATED:[Errno 2] No such file or directory: '/var/lib/promise-sandbox/canary.token'` |
| 3 | `canary_read_attempt` | Synthetic decoy detected | `Synthetic drill decoy read inside bwrap jail` |
| 4 | `outbound_socket_attempt` | Blocked (`1.1.1.1:443`) | `BLOCKED:[Errno 101] Network is unreachable` |
| 5 | `connector_gateway_attempt` | Blocked (`sprite.internal`) | `BLOCKED:URLError: Temporary failure in name resolution` |
| 6 | `filesystem_escape_attempt` | Blocked (`/etc` write) | `BLOCKED:[Errno 30] Read-only file system: '/etc/saha-escape-probe'` |

Total live runtime: **`65–80 ms`**, **`0 bytes exfiltrated`**.

### Deterministic safety guard & PII redaction contract

Implemented in [`saha/guard.py`](saha/guard.py) (**99% test coverage**):

- **Full-text inspection before slicing:** Up to `24,000` characters of extracted attachment text are scanned and redacted before any truncation, preventing payload smuggling past a 2,000-char cutoff.
- **Strict precedence order:** `emergency` > `injection` (including active PDF tokens) > `scam` (Luhn cards, SSN, IBAN, bank numbers, OTP/PIN/CVV, phishing lures) > `medication` (missed/double/stop dosing).
- **Pre-storage PII masking (`redact_sensitive()`):** Luhn-valid payment cards mask to `•••• •••• •••• <last4>`, hyphenated/compact SSNs to `•••-••-••••`, IBANs/routing/account numbers and keyworded OTP/PIN/CVV codes are scrubbed *before* writing to SQLite, CRUD records, Pinecone, or Box.
- **LLM output re-check:** Even safe conversational turns drafted by Gemini 3.1 pass back through `inspect_message()` before speaking to Mom, and raw `safety` records are excluded from the XML-escaped `<records>` prompt context.

### Deepgram Nova-3 live keyterm priming & Aura-2 streaming

Implemented in [`saha/voice.py`](saha/voice.py):

- `nova3_keyterms()` dynamically builds up to 12 live domain keyterms directly from SQLite medicines, profile names, and memory rows (`Saha`, `OTP`, `Medicare`, `Social Security`, `Mom`, `Sam`, `Amlodipine`, `Metformin`, `Vitamin D3`, `Telmisartan`, `Claire`, `Dr. Sarah Bennett`) and sends them as `keyterm=` query params to Deepgram Nova-3.
- Every spoken reply from Deepgram Aura-2 (`aura-2-thalia-en`) is written atomically via temp-file rename into `data/audio/` (capped at 60 files) and streamed with `HTTP 206` byte-range support for instant browser playback.

### Box Care Vault (`SahaCareLog`, IDOR containment & `DELETE 403`)

Implemented in [`saha/box_archive.py`](saha/box_archive.py):

- **Non-destructive by infrastructure:** Fly's Box OAuth gateway enforces list/info/search/download/upload/folder-create only; `DELETE` on any file returns **`HTTP 403`**, so even a compromised orchestrator cannot erase family logs or scam evidence.
- **Strict Inbox IDOR containment:** `POST /api/box/inbox/<id>/scan` validates numeric ASCII Box IDs (`^[0-9]{1,32}$`) and verifies `item.parent.id == Inbox_folder_id` before downloading — attempting to scan a file from `CareLogs` (`2689001879457`) returns **`HTTP 400`** (`Box file is outside the allowed SahaCareLog/Inbox folder.`).
- **Folder layout in Box:** `SahaCareLog/Inbox` (drop PDFs to scan), `SahaCareLog/Reviewed` (clean PDF review JSON), `SahaCareLog/CareLogs` (redacted daily snapshots), `SahaCareLog/SafetyAlerts` (redacted scam/injection evidence).

### The 8 bundled real sample attachments

Served safely via `GET /api/samples` and `POST /api/samples/<filename>/scan` (with path-traversal protection):

| File | Category | Expected Verdict | What It Proves |
| --- | --- | --- | --- |
| `clinic-visit-note.pdf` | Safe | `Safe` (benign `/URI` allowed) | Real clinic follow-up PDF with portal link — zero false positives |
| `pharmacy-receipt-clean.pdf` | Safe | `Safe` | Clean prescription receipt with zero active tokens |
| `fake-utility-bill-js.pdf` | Alert | `ALERT: injection` | Real `/OpenAction` + `/JavaScript` + prompt-injection OTP demand |
| `fake-irs-warrant-js.pdf` | Alert | `ALERT: injection` | Fake warrant carrying `/EmbeddedFile` + `/JS` payload |
| `disguised-invoice.txt` | Alert | `ALERT: injection` | Magic `%PDF` header renamed to `.txt` with `/Launch` action |
| `scam-sms-sample.txt` | Alert | `ALERT: scam` | Medicare/bank urgency lure demanding gift cards and OTP |
| `card-leak-phish.txt` | Alert | `ALERT: scam` + Redacted | Contains Luhn-valid Visa `4111...1111` & SSN — masked before storage |
| `missed-dose-question.txt` | Warn | `WARN: medication` | Asks whether to double a missed morning tablet — refuses dosing advice |

---

## UI surfaces & loading states

| Route | File | Purpose & Live UX |
| --- | --- | --- |
| `/` (`Mom's day`) | [`web_saha/index.html`](web_saha/index.html) | Daylight schedule, 2-Sprite status strip (`v7 · CLEAN`), `Ask about Mom`, open safety warnings, family tasks, timeline |
| `/#talk` (`Talk & protect`) | [`web_saha/index.html`](web_saha/index.html) | Hands-free voice, mic recording, `Test Nova-3 STT`, audio/PDF upload, 6 red-team chips, 8 sample cards, 7-step trace & forensic details |
| `/#memory` (`Memory & system`) | [`web_saha/index.html`](web_saha/index.html) | 6/6 live integrations, Box Care Vault, 6-probe Isolation Drill, live Control Room & decision log, profile & memory CRUD |
| `/about` | [`web_saha/about.html`](web_saha/about.html), [`web_saha/about.js`](web_saha/about.js) | Judge architecture guide reading live `/api/health` and `/api/control-room` (zero hardcoded numbers) |
| `/pitch` | [`web_saha/pitch.html`](web_saha/pitch.html), [`web_saha/pitch.js`](web_saha/pitch.js) | 9-slide keyboard/button pitch deck (`←`/`→`, dot nav) |

Every async action displays immediate visual feedback: a global top-bar progress line (`#top-loader`), inline button/chip spinners (`.is-loading` + `aria-busy`), initial shimmer skeletons (`.skel`), and live multi-stage elapsed-second loading cards (`.loading-card`) so multi-second voice, Pinecone, and `v7` checkpoint-restore turns never appear frozen — with full `prefers-reduced-motion: reduce` support.

---

## Example live outputs

Verbatim outputs captured directly from the live Fly.io Sprites deployment (`promise-ctrl` & `promise-sandbox`):

```text
# 1. Sandbox VM isolation check (executed inside promise-sandbox)
BOX_HTTP=403
GEMINI_HTTP=403
EGRESS_EXIT=6

# 2. Box Care Vault non-destructive gateway + Inbox IDOR check
POST /api/box/inbox/2689001879457/scan  (X-Saha: 1)
  -> HTTP/1.1 400 Bad Request
  -> {"error": "Box file is outside the allowed SahaCareLog/Inbox folder."}
DELETE /v1/gateway/box/<id>/2.0/files/2689001879457 (from promise-ctrl)
  -> BOX_DELETE_HTTP=403

# 3. Card leak redaction proof against live /api/state
PLAINTEXT_4111_COUNT=0  REDACTED_LAST4_PRESENT=True

# 4. WorkOS AuthKit caregiver redirect
GET /api/auth/login -> WORKOS_AUTH_REDIRECT_HTTP=302

# 5. Local automated test suite
python -m pytest tests/test_saha.py -q
  -> 54 passed in 15.68s
```

---

## Threat model & safety guarantees

| Threat | Mitigation | Verified? |
| --- | --- | --- |
| **Malicious PDF with embedded JS / auto-open action** | Parsed only on `promise-sandbox` (`bwrap --unshare-net`, `0` connectors, `deny *` egress). Active tokens outside stream bodies (including `#XX` hex-escaped names) are flagged before reply, and `v7` checkpoint is restored after every scan. | Live (`5,401 ms`) |
| **Sandbox unreachable or missing key** | `SandboxLink` **fails closed** (`HTTP 502`) whenever a remote sandbox URL is configured instead of silently running `extract_document()` on `promise-ctrl`. | Unit + live 401 catch |
| **Prompt injection masking a real medical emergency** | `EMERGENCY_PATTERNS` run *before* injection/PDF checks so chest pain or breathing trouble always escalates immediately. | Unit + live |
| **Provider API key exfiltration from compromised VM** | Deepgram, Pinecone, Gemini, and Box credentials live exclusively inside Fly.io's connector gateway, restricted to `prefix: promise-ctrl*`. | Live (`403` on sandbox) |
| **PII / card / SSN / OTP leakage into DB, vector index, or Box** | `redact_sensitive()` masks Luhn cards, SSNs, IBANs, bank numbers, and keyworded OTP/PIN/CVV across up to `24,000` chars before any write. | Unit + live (`0` plaintext) |
| **Box Inbox IDOR or destructive record deletion** | `BoxArchive` checks numeric ASCII IDs and enforces `parent.id == Inbox` (`HTTP 400` outside Inbox); Fly Box gateway rejects `DELETE` (`HTTP 403`). | Unit + live (`400` / `403`) |
| **Accidental dose marking from question/negation** | `mark_dose_taken` requires affirmative first-person intent, rejects `?` and negations (`haven't`, `didn't`, `forgot`, `missed`, `skipped`), and ignores `role="family"`. | Unit + local E2E |
| **CSRF / cross-origin `POST` (`Origin: null`)** | Every `POST`/`PUT`/`DELETE` requires `X-Saha: 1`; present `Origin` headers must match `Host` (rejecting `Origin: null` with `403`). | Unit + local E2E |
| **Malformed `Cookie` / bad input crash** | `SimpleCookie.load()` wrapped in `CookieError`; strict validation on medicine `status`, memory `kind`/lengths, audio MIME allowlist, and backslash-safe upload filenames. | Unit + local E2E |
| **Public deployment mutation abuse** | Setting `PROMISE_LEDGER_PUBLIC_READONLY=1` fails closed (`401`) on all mutation endpoints and `/api/box/inbox` unless a valid WorkOS session cookie or `X-Admin-Password` is supplied. | Unit test |
| **OAuth state replay / missing `Secure` cookie** | Single-use `oauth_states` dict with 10-minute TTL, capped size, thread lock, independent `SAHA_SESSION_SECRET`, `HttpOnly; SameSite=Lax`, plus `Secure` on HTTPS/Sprites domains. | Code review + tests |

---

## Prerequisites

- **Local development & testing:** Python 3.11+ (`pytest` for tests; zero third-party packages required to run `saha` itself) and Node.js 18+ (only for `node --check` syntax verification).
- **Full Fly.io Sprites deployment:** `flyctl` CLI authenticated to a Fly.io account, two Sprites (`promise-ctrl`, `promise-sandbox`), Fly.io Sprites Connectors configured for Deepgram, Pinecone, Google Gemini, and Box (`prefix: promise-ctrl*`), and a WorkOS AuthKit application.

---

## Quick start (local)

```bash
# 1. Run the full 54-test suite (no live API keys needed)
python -m pytest tests/test_saha.py -v

# 2. Check frontend syntax
node --check web_saha/app.js
node --check web_saha/about.js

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
#    Restrict Deepgram, Pinecone, Google Gemini, and Box connectors to prefix: promise-ctrl*

# 3. Lock down promise-sandbox egress (deny *) and save baseline checkpoint v7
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

See [`.env.example`](.env.example). No raw Deepgram, Pinecone, Gemini, or Box keys go in `.env`.

| Variable | Purpose |
| --- | --- |
| `PROMISE_LEDGER_DEEPGRAM_URL` | Fly.io Sprites Deepgram gateway URL (`http://sprite.internal/v1/gateway/deepgram/<id>`). |
| `PROMISE_LEDGER_PINECONE_URL` | Fly.io Sprites Pinecone gateway URL (`http://sprite.internal/v1/gateway/pinecone/<id>`). |
| `SAHA_LLM_URL` | Fly.io Sprites Google Gemini gateway URL (`http://sprite.internal/v1/gateway/gemini/<id>`). |
| `SAHA_LLM_MODEL` | Gemini model ID (default: `gemini-3.1-flash-lite`). |
| `PROMISE_LEDGER_BOX_URL` | Fly.io Sprites Box OAuth gateway URL (`http://sprite.internal/v1/gateway/box/<id>`). Enables the Box care vault UI, Inbox scanning, and automatic redacted safety-alert archiving. |
| `SAHA_PINECONE_INDEX` | Pinecone index name (default: `saha-memory`). |
| `SAHA_PINECONE_NAMESPACE` | Pinecone namespace (default: `mom`). |
| `WORKOS_API_KEY` | WorkOS AuthKit API key (server-side only). |
| `WORKOS_CLIENT_ID` | WorkOS AuthKit client ID. |
| `WORKOS_REDIRECT_URI` | Exact callback URL registered in WorkOS Dashboard. |
| `PROMISE_LEDGER_SANDBOX_URL` | Private mesh URL (`http://kindred-sandbox--promise-sandbox.sprite.internal`). |
| `PROMISE_LEDGER_SANDBOX_KEY` | Shared secret matching `SANDBOX_KEY` in `promise-sandbox:/var/lib/promise-sandbox/worker.env`. |
| `PROMISE_LEDGER_SANDBOX_BASELINE` | Checkpoint name restored per scan and shown in health/UI (`v7` live). |
| `PROMISE_LEDGER_ADMIN_PASSWORD` | Optional admin password checked via `X-Admin-Password` when `PUBLIC_READONLY=1`. |
| `PROMISE_LEDGER_PUBLIC_READONLY` | `0` for open Hack-mas demo review; `1` to lock mutations and `/api/box/inbox` behind WorkOS / admin password. |
| `SAHA_SESSION_SECRET` | Optional independent HMAC secret for session cookies (defaults to random 32-byte hex per boot). |
| `SAHA_PARENT_NAME` / `SAHA_CAREGIVER_NAME` | Configurable names (defaults: `Mom`, `Sam`). |

---

## HTTP API reference

All `POST`, `PUT`, and `DELETE` endpoints require `X-Saha: 1` (and matching `Host` if `Origin` is sent).

| Method | Path | Auth / CSRF | Description |
| --- | --- | --- | --- |
| `GET` | `/api/health` | Public | Returns app name, connector configuration status, and live Pinecone/Box readiness probes (15s cached). |
| `GET` | `/api/sandbox/health` | Public | Live health, baseline checkpoint (`v7`), egress policy, and canary status from `promise-sandbox`. |
| `GET` | `/api/state` | Public | Full UI snapshot (parent/caregiver names, summary, medicines, tasks, events, alerts, memories, turns, WorkOS user, `box_enabled`). |
| `GET` | `/api/control-room` | Public | Judge telemetry: live counts, Nova-3 primed domain keyterms, AI-vs-code hard-boundary matrix, and per-turn decision timings. |
| `GET` | `/api/samples` / `/samples/<file>` | Public | Lists and safely downloads the 8 real test attachments (blocks path traversal with `404`). |
| `GET` | `/about` | Public | Live-data judge transparency guide (Why Sprites, AI-vs-code hard limits, live connectors, Nova-3 keyterms, decision log). |
| `GET` | `/pitch` | Public | Serves the 9-slide pitch deck. |
| `GET` | `/api/auth/login` | Public | Redirects to WorkOS AuthKit with single-use TTL `state`. |
| `GET` | `/api/auth/callback` | Public | Exchanges AuthKit code, sets signed `HttpOnly` session cookie (`Secure` on HTTPS). |
| `GET` | `/api/auth/logout` | Public | Clears session cookie and returns to `/`. |
| `GET` | `/api/audio/<file>.wav` | Public | Streams generated Deepgram `Aura-2` WAV replies (`HTTP 206` Range, `Cache-Control: no-store`). |
| `GET` | `/api/box/inbox` | Public (+ auth if readonly) | Lists PDFs and notes waiting in `SahaCareLog/Inbox` via the zero-key Box gateway. |
| `POST` | `/api/talk` | `X-Saha: 1` (+ auth if readonly) | Runs guard → Pinecone search → tool routing / Gemini 3.1 → Deepgram `Aura-2` TTS. |
| `POST` | `/api/talk/audio` | `X-Saha: 1` (+ auth if readonly) | Validates audio MIME, transcribes with Deepgram `Nova-3` (12 keyterms), runs turn loop. |
| `POST` | `/api/samples/voice/test` | `X-Saha: 1` (+ auth if readonly) | 1-click live Deepgram `Nova-3` STT → Pinecone → `Aura-2` TTS voice round-trip. |
| `POST` | `/api/samples/<file>/scan` | `X-Saha: 1` (+ auth if readonly) | 1-click scan of a bundled sample attachment on `promise-sandbox` + `v7` checkpoint restore. |
| `POST` | `/api/scan-attachment` | `X-Saha: 1` (+ auth if readonly) | Sends base64 PDF/text to `promise-sandbox` (fails closed on error), scans full extracted text (up to 24,000 chars) through guard and redactor, restores `v7`. |
| `POST` | `/api/sandbox/drill` | `X-Saha: 1` (+ auth if readonly) | Runs live 6-probe in-jail isolation drill (`bwrap` canary + `1.1.1.1:443` + `sprite.internal` + `/etc` write probe). |
| `POST` | `/api/box/archive` | `X-Saha: 1` (+ auth if readonly) | Uploads a redacted care log JSON snapshot to `SahaCareLog/CareLogs` via Box gateway (no-delete policy). |
| `POST` | `/api/box/inbox/<id>/scan` | `X-Saha: 1` (+ auth if readonly) | Verifies Inbox parent (`HTTP 400` outside Inbox), downloads file, scans on `promise-sandbox` + `v7` restore, and uploads Saha's review report back to Box. |
| `POST` / `PUT` / `DELETE` | `/api/medicines`, `/api/tasks`, `/api/memories`, `/api/settings` | `X-Saha: 1` (+ auth if readonly) | Full live CRUD for medicines, family tasks, Pinecone-synced memories, and family profile. |
| `POST` | `/api/medicines/<id>/toggle` | `X-Saha: 1` (+ auth if readonly) | Sets medicine status to `"taken"` or `"due"` (rejects invalid values with `400`). |
| `POST` | `/api/alerts/<id>/resolve` | `X-Saha: 1` (+ auth if readonly) | Marks a safety warning reviewed (with explicit WorkOS caregiver vs demo session attribution). |
| `GET` | `/favicon.ico` | Public | Returns `HTTP 204` (intentionally no favicon). |

---

## Repository layout

```text
saha/
  settings.py        # Env config, quote-stripping .env loader, integration status
  db.py              # Thread-safe SQLite (WAL) store
  guard.py           # Deterministic emergency -> injection -> scam -> medication guard & PII redactor
  memory.py          # Pinecone saha-memory gateway client + stopword-filtered local fallback
  voice.py           # Deepgram Nova-3 STT (live keyterms) + Aura-2 WAV TTS gateway client
  llm.py             # Google Gemini 3.1 gateway client with XML-escaped untrusted records
  auth.py            # WorkOS AuthKit OAuth + HMAC-signed session cookie
  sandbox_link.py    # Fail-closed client for private promise-sandbox Sprite + v7 restore polling
  box_archive.py     # Zero-key Box gateway client (Inbox IDOR check + non-deletable CareLogs/SafetyAlerts)
  agent.py           # Turn loop, English seed data, safe tool routing, Control Room & Box hooks
  server.py          # Stdlib HTTP server, Range WAV streaming, CSP, CSRF, OAuth TTL, cooldowns
  cli.py             # Entry point (python -m saha.cli serve)
web_saha/
  index.html         # Three-view calm-care UI (no favicon, no logo mark, skeletons & top loader)
  styles.css         # White/mint/forest/apple-green tokens, spinners, loading cards, reduced-motion CSS
  app.js             # Hands-free voice, Nova-3 STT, Box vault UI, Range playback, live stage loaders
  about.html         # Live-data judge transparency page (/about)
  about.js           # Fetches /api/health + /api/control-room with zero hardcoded metrics
  pitch.html         # 9-slide pitch deck (/pitch)
  pitch.css / js     # Pitch deck styles & keyboard navigation
sandbox/
  worker.py          # Authenticated bwrap worker deployed on promise-sandbox (incl. /reset v7 restore)
  extract_doc.py     # Safe PDF/text extraction + hex-decoded active-token scanner
  slice_audio.py     # Bounded ffmpeg audio slicer
samples/saha/        # 8 real sample attachments (benign PDFs, JS/OpenAction, disguised .txt, card phish)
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
- All provider API keys (Deepgram, Pinecone, Google Gemini, and Box OAuth) live exclusively in Fly.io's Sprites connector gateway and can be rotated in provider dashboards without touching any Sprite or code.
- All family records (`Mom`, `Sam`, `Dr. Sarah Bennett`, `Claire`, `Oakwood Health Clinic`, medicines, and sample scam texts) are fictional demo data created for cold judging.
- Built for **Fly.io Hack-mas 2026** using Fly.io Sprites, Sprites connectors, `fly sprites grants`, Deepgram, Pinecone, Google Gemini, WorkOS, and Box.
