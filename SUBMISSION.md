# Infer-a-Thon X SWOC — submission pack (ready to paste)

Submitted **6 Dec 2026** on Geek Space. Organizers extended the
submission deadline to **9 Dec 2026** (Geek Room mail, 8 Dec 2026
02:35 IST); already-submitted projects may update before the new
deadline. Presenter name everywhere: **Swarnnim Agnihotri**.

## Fields

- **Project name:** Rent & Maintenance Collection Agent
- **Track:** Track 1 — Agentic Businesses in India
- **Team:** Solo — Swarnnim Agnihotri
- **Repository:** https://github.com/swarnnim/rent-maintenance-agent
  (public, MIT LICENSE, README opens with Workflow/Input/Action/Proof
  and the republication-permission line)
- **Demo deck:** `demo-deck.pptx` in the repo (9 slides)
- **Demo video:** `demo-video.mp4` in the repo (v3, 132s, 9 Dec 2026: 6 cases, Case 6 SIE GLM-OCR proof on screen, live-run backend table, 98/98 tests, case-2 confidence 0.80). Geek Space demo field currently links the v2 YouTube upload https://youtu.be/Be9AHU7LXYs (42/42-era numbers); v3 supersedes it — link edit pending Sam's go-ahead.
- **Live deployment:** https://rent-maintenance-agent.onrender.com (Render free tier, deployed 6 Dec 2026; root URL serves the judge-facing evidence page from the webhook service, `/health` returns `ok`; the page labels the service's backend honestly — setting `SIE_API_KEY` in the Render dashboard switches the same pipeline to the SIE backend)

## 4-line summary (paste as-is)

Workflow: A landlord / housing-society manager collects monthly rent + maintenance over WhatsApp; tenants reply with messy, real-world payment evidence instead of app forms.
Input: WhatsApp text messages, voice-note transcripts, and photos of paper receipts / UPI screenshots (screenshot images OCR'd via SIE GLM-OCR, live run 2 Dec 2026) — in English, Hinglish, and Hindi.
Action: The agent extracts a structured payment record, matches it to the tenant ledger showing confidence + evidence, applies collection rules (due date, late fee, partial, duplicate, overpayment) with bank-statement settlement reconciliation, and replies in the tenant's language behind a guard check that holds flagged replies for human review.
Proof: `./demo.sh` runs 6 cases (4 input formats incl. a real UPI-screenshot image, 3 languages): full payments credited (2 bank-confirmed, 1 provisional pending bank confirmation), messy "Ramesh / 204 wale flat" matched with evidence at 0.80 confidence, Hindi partial carried, unclear message answered with a question (no guess), duplicate UTR held for review, plus a bank-first sweep holding a silent ₹11,800 bank credit for manager confirmation — with structured JSON, settlement status per payment, and the updated ledger. 98/98 tests pass, 0 wrong credits, 0 unconfirmed credits presented as final.

## SIE usage (paste as-is)

SIE (Superlinked) is the intelligence path for the semantic work:
`extract` (GLM-OCR) reads UPI-screenshot/receipt images, `extract`
(GLiNER) enriches payment entities from messy multilingual text, and
`encode` (BAAI/bge-m3) + `score` (Qwen3-Reranker-0.6B
cross-encoder rerank) drive semantic ledger matching, blended into the
same confidence score as the deterministic signals. Money rules (late
fee, partial carry-forward, duplicate hold, settlement
reconciliation) stay deterministic and unit-tested. Every result
records per-capability backends (ocr / extract / matching) and a
top-level backend that claims "sie" only when an SIE capability
actually contributed — SIE usage is never faked. Live SIE run completed on 2 Dec 2026 with the event's Serverless
credits: all 6 cases record backend "sie" (ocr=sie via GLM-OCR,
extract=sie via GLiNER, matching=sie-encode+rerank via BAAI/bge-m3 +
Qwen3-Reranker-0.6B), with a summary identical to the offline run.
Evidence: LIVE_SIE_RUN_2026-12-02.md. Cost ≈$0.0003/receipt (OCR
$0.00025 + GLiNER $0.00002 per Superlinked's demo pricing).

## Closest existing product + gap (paste as-is)

Closest: MyGate (society ERP — in-app maintenance payments, reminders,
receipts, reconciliation), with NoBrokerHood / ADDA / ApnaComplex in
the same category. All assume structured, in-app payments and resident
app adoption. Ours handles unstructured WhatsApp reality — Hinglish
texts, voice notes with amounts spoken in Hindi words, photos of paper
receipts and UPI screenshots — matched to the ledger with shown
evidence, decided by rules, and answered in the tenant's language with
a guard holding risky replies for a human. That is how small landlords
and societies actually collect today.

## Demo coverage checklist (from the problem statements)

- 6 cases ✓ (cases 1–6 in `data/cases.json`; PS minimum is 5)
- 4 input formats ✓ (text, voice-note transcript, receipt text, screenshot image via OCR adapter — SIE GLM-OCR verified live 2 Dec 2026, labelled local text-adapter offline)
- ≥2 languages ✓ (English, Hinglish, Hindi Devanagari)
- 1 messy match shown ✓ (case-2, 0.80 confidence, evidence list printed)
- 1 unclear → ask ✓ (case-4, confidence 0.0 < 0.6)
- 1 rule holdback ✓ (case-5 duplicate UTR held for review)
- Settlement beats ✓ (2 credits bank-confirmed, 1 provisional; bank-first sweep holds 1 unclaimed ₹11,800 credit with a proposed match)
- Security hardening ✓ (webhook signature fail-closed with env-only verify token + explicit unsigned-demo opt-in; WhatsApp sender bound to tenant phone on file; statement-date late fees; month rollover consumes overpayment credit; rerank completeness validated — 98/98 tests)
- Final outputs ✓ (structured JSON + updated ledger + reminder drafts)
- Closest existing product ✓ (MyGate, above)

## Before submitting

- [x] Live SIE run done 2 Dec 2026, per-capability SIE backends confirmed in output (all 6 cases backend "sie"), evidence in LIVE_SIE_RUN_2026-12-02.md, flip brackets resolved in README/SUBMISSION/deck
- [x] Demo video v3 re-recorded 9 Dec 2026 (132s, 1080p, burned captions): SIE Case 6 proof on screen (GLM-OCR text → T3 0.956 → bank-confirmed), live-run backend table + console metering, 98/98 tests, case-2 confidence 0.80, settlement split 2 confirmed / 1 provisional / 3 UTRs. In repo as demo-video.mp4; supersedes v2 (YouTube unlisted https://youtu.be/Be9AHU7LXYs, 42/42-era numbers, still the filed Geek Space demo link until edited).
- [x] Deck v3 in repo (refreshed 7 Dec 2026: live deployment + live SIE run in DONE, mentoring 12 Dec in NEXT; champion-review fixes folded in 2 Dec 2026)
- [x] Repo README first 4 lines intact, LICENSE present, `.env` gitignored and untracked (verified 3 Dec 2026: only `.env.example` tracked)
- [x] Submitted 6 Dec 2026 on Geek Space (Status: Submitted, 12:08 AM IST)
- [x] Live deployment 6 Dec 2026: https://rent-maintenance-agent.onrender.com (Render free tier via Blueprint from this repo; `/health` verified `ok`; env-var naming fixed to `SIE_API_KEY` to match the code)
- [x] Re-opened the submission and clicked every link (verified 7 Dec 2026 09:46 IST + 20:30 IST evening guard: Submitted, all filed values exact, repo/demo/deck/live deployment healthy)
- [x] Extension-window update prepared 8 Dec 2026: judge-facing evidence page on the live service root URL (test suite since grown to 98/98), stale-date sweep across README/SUBMISSION/PITCH/DEPLOY; re-verify Geek Space + live links after the update lands, before the 9 Dec 2026 close
