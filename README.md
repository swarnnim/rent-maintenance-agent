Workflow: A landlord / housing-society manager collects monthly rent + maintenance over WhatsApp; tenants reply with messy, real-world payment evidence instead of app forms.
Input: WhatsApp text messages, voice-note transcripts, and photos of paper receipts / UPI screenshots (screenshot images OCR'd via SIE GLM-OCR, live run 2 Dec 2026) — in English, Hinglish, and Hindi.
Action: The agent extracts a structured payment record, matches it to the tenant ledger showing confidence + evidence, applies collection rules (due date, late fee, partial, duplicate, overpayment), and replies in the tenant's language behind a guard check that holds flagged replies for human review.
Proof: `./demo.sh` runs 6 cases (4 input formats incl. a real UPI-screenshot image, 3 languages): full payments credited (2 bank-confirmed, 1 provisional pending bank confirmation), messy "Ramesh / 204 wale flat" matched with evidence at 0.80 confidence, Hindi partial carried, unclear message answered with a question (no guess), duplicate UTR held for review, plus a bank-first sweep that holds a silent ₹11,800 bank credit for manager confirmation instead of auto-crediting it — with structured JSON, settlement status per payment, and the updated ledger. 98/98 tests, 0 wrong credits. Live SIE run 2 Dec 2026: backend "sie" on all 6 cases (ocr/extract/matching per-capability SIE), summary identical to the offline run — evidence in LIVE_SIE_RUN_2026-12-02.md.

# Rent & Maintenance Collection Agent

Infer-a-Thon X SWOC — **Track 1: Agentic Businesses in India** (Geek Room × Superlinked). Solo project by Swarnnim Agnihotri.

Superlinked has permission to republish this project as an example.

## What it does

Indian landlords and society managers collect rent on WhatsApp, not in apps. A tenant sends "bhaiya paise bhej diye" or a voice note saying "barah hazar paanch sau bhej diye" or a photo of a paper receipt. Someone has to read it, figure out who paid, check the amount against the ledger, and reply. This agent does that loop end-to-end:

**Why a workflow, not a free-form agent:** rent collection is a repeatable process with money at stake, so the pipeline is a mapped workflow — deterministic rules own every credit/hold decision, and each perception step is matched to the right SIE model (GLM-OCR for images, GLiNER for entities, bge-m3 + Qwen3 rerank for ledger matching). No LLM ever decides whether money moves; flagged cases stop at a human-review guard. All demo data is synthetic (fictional society ledger) — no real tenant data.

1. **Read** — 4 input formats: text message, voice-note transcript, receipt text, and screenshot/receipt **images** (SIE GLM-OCR, verified live 2 Dec 2026; labelled local text-adapter fallback offline). Languages: English, Hinglish, Hindi (Devanagari). A WhatsApp webhook endpoint (`rentagent/webhook.py`) accepts Meta Cloud API-shaped payloads for text/image/audio messages, persists ledger state to a JSON store (atomic write + fsync after every message, with WhatsApp message-ID idempotency, so duplicate protection holds across calls, crashes and redeliveries), answers Meta's verification handshake (`WHATSAPP_VERIFY_TOKEN` is env-only — no public default; unset generates a random ephemeral token whose value is never logged), and verifies `X-Hub-Signature-256` fail-closed: a mismatched signature is rejected, and with no `WHATSAPP_APP_SECRET` configured POSTs are rejected unless the operator explicitly opts into unsigned demo mode (`RENTAGENT_ALLOW_UNSIGNED=1`). The WhatsApp sender is bound to the matched tenant when a phone number is on file — a different sender is guard-held for review, never auto-credited; with no phone on file the result is flagged `sender_unbound` instead of silently trusted. Real Meta image/audio messages carry media IDs — media fetch is not configured in this prototype, so such messages are labelled and the agent asks for details instead of inventing content. Replies use the tenant's preferred language from the ledger (case-6: English screenshot, Hinglish reply).
2. **Extract** — structured record: tenant hint, flat, amount (including Hindi number words), date, mode (UPI/cash/…), UTR/reference.
3. **Match** — messy names/references matched to the tenant ledger with a confidence score and human-readable evidence ("flat number 204 matches A-204; amount ₹12,500 equals monthly due"). Below threshold or ambiguous → the agent **asks** instead of guessing.
4. **Decide** — rules: due day 5, grace 2 days, late fee ₹200 (charged once per billing month — a late partial followed by a late remainder pays it once, and a 1st-of-next-month payment for last month's dues is still late; the fee's date is the bank statement date when settlement is confirmed, else the tenant-claimed date only within ±3 days of receipt, else the received date flagged — a tenant cannot backdate out of a fee, and an impossible explicit date like 31/02 triggers a clarification ask instead of a silent fallback), partial payments carried forward, duplicate references held (a same-day/same-amount repeat with its own distinct reference is a legitimate second payment and is credited; a reference-less repeat stays held), overpayments credited to next month and actually consumed at month rollover (`--rollover-to YYYY-MM` opens the next month: carried balance + new dues, credit applied first). **Settlement reconciliation**: every UTR is checked against the society’s bank statement — matched = confirmed, not yet in the statement = provisional (tenant told confirmation is pending, in their language), amount mismatch = held for review; a duplicate UTR row in the statement keeps the first occurrence and flags the duplicate, never silently overwriting. A UTR is only money when the bank says so. **Bank-first sweep**: statement credits with no tenant message are surfaced with a proposed match and held for manager confirmation — never auto-credited — and due-reminder drafts for still-unpaid tenants are held for the manager to send.
5. **Reply** — in the tenant's language, behind a **guard check**: duplicate/dispute/over-due flags hold the reply for human review and stop the credit — a held case never mutates the ledger; a UTR recorded for any tenant can never credit another, so the ledger is never double-credited.
6. **Output** — structured JSON per case + the updated ledger.

## SIE (Superlinked) integration — honest status

SIE is the primary intelligence path when configured:

- `SIE_API_KEY` → SIE Serverless (`https://api.superlinked.com`, event credits), or `SIE_BASE_URL` → self-hosted SIE.
- With SIE: `extract` with **GLM-OCR** reads screenshot/receipt images; `extract` (GLiNER) enriches payment entities (fills fields the deterministic extractor missed; deterministic values stay primary for money/dates); `encode` (BAAI/bge-m3) + `score` (Qwen3-Reranker-0.6B cross-encoder rerank) drive semantic ledger matching, blended into the same confidence score. A rerank response that misses or duplicates candidates is discarded whole (no candidate silently scored 0) and the result labels `rerank_status: invalid_fallback` with encode-only matching. This mirrors Superlinked’s official Serverless demo (OCR → GLiNER fields, ~$0.0003/receipt).
- Without a key: a **clearly labelled local fallback** (deterministic extraction + token/flat/amount matching) runs the identical pipeline offline. Every result records per-capability backends (`ocr`, `extract`: sie/empty/fallback, `matching`: sie-encode+rerank/sie-encode/local-fallback) and a top-level `"backend"` that claims `"sie"` only when an SIE capability actually contributed data to that result — SIE usage is never faked, partial SIE failures degrade the labels honestly, and switching is a config change, not a rewrite.
- Secret hygiene: `.env` is gitignored (`.env.example` carries placeholders only). If a key is ever committed, revoke it in the SIE console immediately.

Current state (2 Dec 2026): **live SIE run completed** on SIE Serverless with the event credits. All 6 demo cases ran with top-level backend "sie": ocr=sie (zai-org/GLM-OCR read the case-6 UPI screenshot: ₹14,500, Amit Patel A-305, UTR 771204558901), extract=sie (GLiNER entities), matching=sie-encode+rerank (BAAI/bge-m3 + Qwen3-Reranker-0.6B). The summary is identical to the offline fallback run (paid 3 — 2 bank-confirmed, 1 provisional — partial 1, asked 1, held 1; test suite since grown to 98/98). Full evidence: LIVE_SIE_RUN_2026-12-02.md. Console usage screenshot (8 Dec 2026; $20 starter credits, 4.3K units metered, $500 Launch Credits application pending — no key values shown): `screenshots/sie-console-usage.png`.

The demo video's frames are programmatic renders of genuine `./demo.sh` output (real evidence lines, confidences and replies), not a screen recording — every number in it reproduces from the repo.

## Run it

```bash
./demo.sh                                  # 6 cases -> JSON + replies
python3 -m unittest discover -s tests -v   # 98 tests
python3 -m rentagent.webhook --selftest     # WhatsApp webhook round-trip
python3 -m rentagent.agent --ledger data/ledger.json --cases data/cases.json
# with SIE:
SIE_API_KEY=... python3 -m rentagent.agent --ledger data/ledger.json --cases data/cases.json
```

No dependencies for the fallback path (Python 3.11+ stdlib). SIE path needs `pip install sie-sdk`.

Note: SIE models cold-start — the first call per model can take ~5 minutes while it warms (account limit 4 req/s). The 2 Dec live run is already captured in LIVE_SIE_RUN_2026-12-02.md, so verification does not require re-running.

## Deploy it

The webhook is a deployable service, not just a demo script: `Dockerfile` +
`render.yaml` ship a zero-cost Render free-tier deployment (health check,
Meta `hub.challenge` handshake, signature verification, persistent ledger
state). Full guide with Docker and bare-Python routes: [DEPLOY.md](DEPLOY.md).
**Live now:** https://rent-maintenance-agent.onrender.com (Render free
tier, deployed 6 Dec 2026). The live URL serves a judge-facing evidence
page (6-case proof table, SIE evidence, verify-it-yourself commands)
from the webhook service itself; `/health` returns `ok`. The page labels
this service's own backend honestly: setting `SIE_API_KEY` in the
Render dashboard switches the same pipeline to the SIE backend, and the
page then says so.
Deployment is optional for judging — the pipeline verifies offline via
`./demo.sh` and the test suite.

## The 6 demo cases

| Case | Format | Language | What happens |
|---|---|---|---|
| case-1 | text | English | Priya (B-101) pays ₹10,700 via UPI + UTR → credited, bank-confirmed, balance ₹0 |
| case-2 | voice transcript | Hinglish | "Ramesh… 204 wale flat… barah hazar paanch sau" → messy match to Ramesh Gupta (A-204) with evidence (0.80) → credited, provisional (bank confirmation pending) |
| case-3 | receipt photo text | Hindi | Sunita (C-402) pays ₹8,000 cash of ₹9,000 → partial, ₹1,000 carried, Hindi reply |
| case-4 | text | Hinglish | "bhaiya paise bhej diye hain, dekh lena" → no confident match → agent asks for flat + amount |
| case-5 | UPI screenshot text | English | Same UTR as case-1 → duplicate detected → held for human review, ledger unchanged |
| case-6 | screenshot image | English record, Hinglish reply | UPI screenshot PNG → OCR (SIE GLM-OCR, live 2 Dec 2026) → Amit Patel (A-305) ₹14,500 → credited, bank-confirmed |

Demo summary: `{cases 6, paid 3, partial 1, asked 1, held 1, replies 4, credits_confirmed 2, credits_provisional 1, utrs_in_statement 3, bank_credits_unclaimed 1, reminders_drafted 2}`. The bank-first sweep proposes Rahul Mehta (B-207) for the silent ₹11,800 statement credit and holds it for manager confirmation; reminder drafts are generated for Sunita's ₹1,000 remainder and Rakesh's unpaid ₹7,900, held for the manager to send.

## What already exists — and the gap

Closest existing products: **MyGate** (society ERP: in-app maintenance payments, reminders, receipts, reconciliation), NoBrokerHood / ADDA / ApnaComplex (society billing & accounting), RentOk / ManagR (PG rent autopay). All assume structured, in-app payments and resident app adoption.

What ours handles that they don't: **unstructured WhatsApp reality** — Hinglish texts, voice notes with amounts spoken in Hindi words, photos of paper receipts and UPI screenshots — matched to the ledger with shown evidence, decided by rules, and answered in the tenant's language with a guard holding risky replies for a human. That is how small landlords and societies actually collect today.

## Files

- `rentagent/extract.py` — 4-format, multilingual structured extraction (incl. Hindi number words 1–99, invalid-date guard)
- `rentagent/matching.py` — ledger matching with confidence + evidence (SIE encode/score verified live 2 Dec 2026, per-capability backend labels)
- `rentagent/rules.py` — collection rules + guard check (month-aware late fee, charged once per billing month)
- `rentagent/reply.py` — English/Hinglish/Hindi replies (per-flag held wording, localized provisional sentence, reminder drafts)
- `rentagent/reconcile.py` — bank-statement settlement reconciliation + bank-first sweep + due reminders
- `rentagent/ocr.py` — screenshot/receipt image ingestion (SIE GLM-OCR; labelled local text-adapter fallback)
- `rentagent/webhook.py` — WhatsApp webhook endpoint (persistent JSON ledger store, verification handshake, signature check) + judge-facing evidence page at `GET /`
- `rentagent/sie.py` — SIE client (env-configured, per-capability status tracking)
- `rentagent/agent.py` — pipeline + CLI
- `data/ledger.json` — sample tenant ledger (6 tenants)
- `data/cases.json` — the 6 demo cases
- `data/bank_statement.csv` — sample bank statement (3 credits, incl. one silent credit for the sweep)
- `tests/test_rentagent.py` — 98 tests
- `build_deck_v3.py` — regenerates `demo-deck.pptx` (9 slides)
- `CONCEPT.md`, `PITCH.md`, `RESEARCH.md`, `SUBMISSION.md` — concept, pitch, research, submission pack

## Status (8 Dec 2026)

Done: 6-case demo (4 formats, 3 languages), bank reconciliation + bank-first sweep, persistent WhatsApp webhook, 98/98 tests, live SIE run completed 2 Dec 2026 (backend “sie” on all 6 cases; evidence in LIVE_SIE_RUN_2026-12-02.md), demo video v3 (132s, 1080p, 9 Dec 2026; SIE Case 6 proof on screen, 98/98 tests), 9-slide deck v4 (9 Dec 2026 extension update: 98/98, case-2 0.80), submitted 6 Dec 2026 on Geek Space, live deployment at https://rent-maintenance-agent.onrender.com (6 Dec 2026). Organizers extended the submission deadline to 9 Dec 2026 (Geek Room mail, 8 Dec 2026); already-submitted projects may update before the new deadline. Extension-window update: the live service now serves the judge-facing evidence page at its root URL. Cross-check hardening (8 Dec 2026): webhook signature fails closed (env-only verify token, explicit unsigned-demo opt-in), WhatsApp sender bound to the tenant's phone on file, statement-date late fees with a ±3-day claimed-date window, month rollover consuming overpayment credit, rerank completeness validation, statement duplicate-UTR flagging, and a distinct-reference exception to the same-day duplicate heuristic — demo summary and confidences unchanged. Next: mentoring review 12 Dec 2026.

## Screenshots

Demo frames and run evidence: see `screenshots/` (frames from `demo-video.mp4`, itself rendered from genuine `./demo.sh` output) and `demo-deck.pptx`.
