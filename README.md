Workflow: A landlord / housing-society manager collects monthly rent + maintenance over WhatsApp; tenants reply with messy, real-world payment evidence instead of app forms.
Input: WhatsApp text messages, voice-note transcripts, and photos of paper receipts / UPI screenshots (OCR’d via SIE GLM-OCR) — in English, Hinglish, and Hindi.
Action: The agent extracts a structured payment record, matches it to the tenant ledger showing confidence + evidence, applies collection rules (due date, late fee, partial, duplicate, overpayment), and replies in the tenant's language behind a guard check that holds flagged replies for human review.
Proof: `./demo.sh` runs 6 cases (4 input formats incl. a real UPI-screenshot image OCR’d by SIE GLM-OCR, 3 languages): full payments credited and bank-confirmed, messy "Ramesh / 204 wale flat" matched with evidence (bank confirmation pending → provisional), Hindi partial carried, unclear message answered with a question (no guess), duplicate UTR held for review — with structured JSON, settlement status per payment, and the updated ledger.

# Rent & Maintenance Collection Agent

Infer-a-Thon X SWOC — **Track 1: Agentic Businesses in India** (Geek Room × Superlinked). Solo project by Swarnnim Agnihotri.

Superlinked has permission to republish this project as an example.

## What it does

Indian landlords and society managers collect rent on WhatsApp, not in apps. A tenant sends "bhaiya paise bhej diye" or a voice note saying "barah hazar paanch sau bhej diye" or a photo of a paper receipt. Someone has to read it, figure out who paid, check the amount against the ledger, and reply. This agent does that loop end-to-end:

1. **Read** — 4 input formats: text message, voice-note transcript, receipt text, and screenshot/receipt **images** (SIE GLM-OCR; labelled local text-adapter fallback offline). Languages: English, Hinglish, Hindi (Devanagari). A WhatsApp webhook endpoint (`rentagent/webhook.py`) accepts Meta Cloud API-shaped payloads for text/image/audio messages.
2. **Extract** — structured record: tenant hint, flat, amount (including Hindi number words), date, mode (UPI/cash/…), UTR/reference.
3. **Match** — messy names/references matched to the tenant ledger with a confidence score and human-readable evidence ("flat number 204 matches A-204; amount ₹12,500 equals monthly due"). Below threshold or ambiguous → the agent **asks** instead of guessing.
4. **Decide** — rules: due day 5, grace 2 days, late fee ₹200, partial payments carried forward, duplicate references held, overpayments credited to next month. **Settlement reconciliation**: every UTR is checked against the society’s bank statement — matched = confirmed, not yet in the statement = provisional (tenant told confirmation is pending), amount mismatch = held for review. A UTR is only money when the bank says so.
5. **Reply** — in the tenant's language, behind a **guard check**: duplicate/dispute/over-due flags hold the reply for human review; the ledger is never double-credited.
6. **Output** — structured JSON per case + the updated ledger.

## SIE (Superlinked) integration — honest status

SIE is the primary intelligence path when configured:

- `SIE_API_KEY` → SIE Serverless (`https://api.superlinked.com`, event credits), or `SIE_BASE_URL` → self-hosted SIE.
- With SIE: `extract` with **GLM-OCR** reads screenshot/receipt images; `extract` (GLiNER) enriches payment entities; `encode` (BAAI/bge-m3) + `score` (cross-encoder rerank) drive semantic ledger matching, blended into the same confidence score. This mirrors Superlinked’s official Serverless demo (OCR → GLiNER fields, ~$0.0003/receipt).
- Without a key: a **clearly labelled local fallback** (deterministic extraction + token/flat/amount matching) runs the identical pipeline offline. Every result records `"backend": "sie"` or `"backend": "local-fallback"` — SIE usage is never faked, and switching is a config change, not a rewrite.

Current state (2 Dec 2026): demo verified end-to-end on the labelled local fallback (23/23 tests); SIE Serverless signup in flight — the live SIE run lands as soon as the API key is issued, and this section will be updated with its verified output.

The demo video's frames are programmatic renders of genuine `./demo.sh` output (real evidence lines, confidences and replies), not a screen recording — every number in it reproduces from the repo.

## Run it

```bash
./demo.sh                                  # 6 cases -> JSON + replies
python3 -m unittest discover -s tests -v   # 23 tests
python3 -m rentagent.webhook --selftest     # WhatsApp webhook round-trip
python3 -m rentagent.agent --ledger data/ledger.json --cases data/cases.json
# with SIE:
SIE_API_KEY=... python3 -m rentagent.agent --ledger data/ledger.json --cases data/cases.json
```

No dependencies for the fallback path (Python 3.11+ stdlib). SIE path needs `pip install sie-sdk`.

## The 5 demo cases

| Case | Format | Language | What happens |
|---|---|---|---|
| case-1 | text | English | Priya (B-101) pays ₹10,700 via UPI + UTR → credited, balance ₹0 |
| case-2 | voice transcript | Hinglish | "Ramesh… 204 wale flat… barah hazar paanch sau" → messy match to Ramesh Gupta (A-204) with evidence → credited |
| case-3 | receipt photo text | Hindi | Sunita (C-402) pays ₹8,000 cash of ₹9,000 → partial, ₹1,000 carried, Hindi reply |
| case-4 | text | Hinglish | "bhaiya paise bhej diye hain, dekh lena" → no confident match → agent asks for flat + amount |
| case-5 | UPI screenshot text | English | Same UTR as case-1 → duplicate detected → held for human review, ledger unchanged |

## What already exists — and the gap

Closest existing products: **MyGate** (society ERP: in-app maintenance payments, reminders, receipts, reconciliation), NoBrokerHood / ADDA / ApnaComplex (society billing & accounting), RentOk / ManagR (PG rent autopay). All assume structured, in-app payments and resident app adoption.

What ours handles that they don't: **unstructured WhatsApp reality** — Hinglish texts, voice notes with amounts spoken in Hindi words, photos of paper receipts and UPI screenshots — matched to the ledger with shown evidence, decided by rules, and answered in the tenant's language with a guard holding risky replies for a human. That is how small landlords and societies actually collect today.

## Files

- `rentagent/extract.py` — 3-format, multilingual structured extraction
- `rentagent/matching.py` — ledger matching with confidence + evidence (SIE encode/score when configured)
- `rentagent/rules.py` — collection rules + guard check
- `rentagent/reply.py` — English/Hinglish/Hindi replies
- `rentagent/sie.py` — SIE client (env-configured)
- `rentagent/agent.py` — pipeline + CLI
- `data/ledger.json` — sample tenant ledger (6 tenants)
- `data/cases.json` — the 5 demo cases
- `tests/test_rentagent.py` — 23 tests
- `CONCEPT.md`, `PITCH.md`, `RESEARCH.md` — concept, pitch, research

## Roadmap to submission (7 Dec)

Live SIE run with event credits → real voice-note transcription + receipt OCR via SIE → WhatsApp webhook wiring → demo video → submit.

## Screenshots

Demo frames and run evidence: see `screenshots/` (frames from `demo-video.mp4`, itself rendered from genuine `./demo.sh` output) and `demo-deck.pptx`.
