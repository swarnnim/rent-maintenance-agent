# Infer-a-Thon X SWOC — submission pack (ready to paste)

Deadline **7 Dec 2026**. Form arrives by mail blast (Akshay, WhatsApp
2 Dec 00:03 IST) — check Gmail (samrock9589@gmail.com), WhatsApp group
and Luma. Presenter name everywhere: **Swarnnim Agnihotri**.

## Fields

- **Project name:** Rent & Maintenance Collection Agent
- **Track:** Track 1 — Agentic Businesses in India
- **Team:** Solo — Swarnnim Agnihotri
- **Repository:** https://github.com/swarnnim/rent-maintenance-agent
  (public, MIT LICENSE, README opens with Workflow/Input/Action/Proof
  and the republication-permission line)
- **Demo deck:** `demo-deck.pptx` in the repo (9 slides)
- **Demo video:** ≤3 min, `demo-video.mp4 (179s, 1080p — 6 cases incl. screenshot-image OCR + bank reconciliation beats)

## 4-line summary (paste as-is)

Workflow: A landlord / housing-society manager collects monthly rent + maintenance over WhatsApp; tenants reply with messy, real-world payment evidence instead of app forms.
Input: WhatsApp text messages, voice-note transcripts, and photos of paper receipts / UPI screenshots (OCR text) — in English, Hinglish, and Hindi.
Action: The agent extracts a structured payment record, matches it to the tenant ledger showing confidence + evidence, applies collection rules (due date, late fee, partial, duplicate, overpayment), and replies in the tenant's language behind a guard check that holds flagged replies for human review.
Proof: `./demo.sh` runs 6 cases (4 input formats incl. a real UPI-screenshot image OCR’d by SIE GLM-OCR, 3 languages): full payments credited and bank-confirmed, messy "Ramesh / 204 wale flat" matched with evidence (bank confirmation pending → provisional), Hindi partial carried, unclear message answered with a question (no guess), duplicate UTR held for review — with structured JSON, settlement status per payment, and the updated ledger. 23/23 tests pass, 0 wrong credits, 0 unconfirmed credits presented as final.

## SIE usage (paste as-is, update after live run)

SIE (Superlinked) is the intelligence path for the semantic work:
`extract` (GLiNER) enriches payment entities from messy text,
`encode` (MiniLM) + `score` (cross-encoder rerank) drive semantic
ledger matching, blended into the same confidence score as the
deterministic signals. Money rules (late fee, partial carry-forward,
duplicate hold) stay deterministic and unit-tested. Every result
records its backend (`"backend": "sie"` or `"local-fallback"`) — SIE
usage is never faked. [After the live run, replace this bracket with:
"Live SIE run completed on <date> with the event's Serverless credits;
console screenshot attached."]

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
- 4 input formats ✓ (text, voice-note transcript, receipt text, screenshot image via SIE GLM-OCR) (text, voice transcript, receipt/screenshot text)
- ≥2 languages ✓ (English, Hinglish, Hindi Devanagari)
- 1 messy match shown ✓ (case-2, evidence list printed)
- 1 unclear → ask ✓ (case-4, confidence 0.0 < 0.6)
- 1 rule holdback ✓ (case-5 duplicate UTR held for review)
- Final outputs ✓ (structured JSON + updated ledger)
- Closest existing product ✓ (MyGate, above)

## Before submitting

- [ ] Live SIE run done, `"backend": "sie"` confirmed, console screenshot saved
- [ ] Demo video public link (YouTube unlisted/public) — check it plays signed-out
- [ ] Deck final version in repo (NotebookLM/Gemini review folded in)
- [ ] Repo README first 4 lines intact, LICENSE present
- [ ] Submit, then re-open the submission and click every link
