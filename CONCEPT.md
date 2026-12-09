# Concept — Rent & Maintenance Collection Agent (Track 1)

## The track brief (from the official problem statements, read 1 Dec 2026)

Track 1, Agentic Businesses in India: build an agent for a real
WhatsApp/phone/paper workflow in India where money or goods change
hands, in more than one language. The agent must read real inputs,
understand them, apply business rules, complete the transaction, and
reply in the person's language. SIE usage is mandatory (no minimum).
Deliverables: public repo, README starting with Workflow/Input/
Action/Proof, MIT/Apache licence, demo showing 6 cases / 4 formats /
2 languages, one messy match, one ask-instead-of-guess, one rule
holdback, final outputs, and a closest-existing-product note.
Submission deadline 7 Dec 2026, extended by the organizers to
9 Dec 2026 (submitted 6 Dec 2026; updates allowed before the new
deadline); finals 20 Dec.

## The workflow we automate

Monthly rent + maintenance collection by a landlord or housing-society
manager in India. The manager posts the monthly dues; tenants respond
over WhatsApp with whatever is easiest for them:

- a typed message ("paid ₹10,700 via UPI, UTR …"),
- a voice note ("bhaiya main Ramesh bol raha hu 204 wale flat se,
  barah hazar paanch sau bhej diye"),
- a photo of a paper receipt or a UPI screenshot.

Today a human reads each one, works out which tenant/flat it belongs
to, checks the amount against the dues (partial? late? duplicate?),
updates a notebook/spreadsheet, and replies. It is slow, error-prone,
and duplicates get credited twice.

## The agent loop

Read (4 formats, English/Hinglish/Hindi) → extract a typed payment
record → match to the ledger with confidence + evidence shown → apply
collection rules (due day 5, grace 2 days, ₹200 late fee charged once
per billing month, partial carry-forward, duplicate hold, overpayment
credit) → reconcile against the bank statement (confirmed /
provisional / mismatch-held) and sweep for silent bank credits →
guard-check the reply (flagged → human review, wording per flag) →
reply in the tenant's language → emit structured JSON + updated
ledger + reminder drafts held for the manager.

Two behaviours are deliberate and demo'd: when the evidence is weak
the agent **asks** rather than guessing (a wrong credit is worse than
a question), and when a rule flags a payment the reply is **held**
for a human instead of auto-sent.

## Why this fits Track 1 and a solo builder

- It is a textbook Track 1 workflow: WhatsApp + paper receipts,
  money changing hands, Hindi/Hinglish + English, real business rules.
- Every mandatory element maps to a visible demo beat (see README
  table): 6 cases, 4 formats, messy match with evidence, ask, holdback.
- The core is deterministic and testable (42 unit tests), so the demo
  cannot hallucinate a credit; SIE provides the semantic layer
  (extraction + embedding/rerank matching) where it genuinely helps —
  messy names and references — exactly the part rules can't do alone.
- It reuses proven strengths: structured extraction with distractor
  discipline (from Swarnnim's notice/deadline agents), rule engines,
  and guarded outputs.

## SIE usage plan (mandatory)

- `extract` (GLM-OCR) — reads UPI-screenshot/receipt images into text.
- `extract` (GLiNER, multilingual) — payment entities from raw text,
  enriching the deterministic record.
- `encode` (BAAI/bge-m3) + `score` (cross-encoder rerank,
  sigmoid-normalised) — semantic ledger matching for messy
  names/aliases/flats, labelled per capability in every result.
- SIE transcription / image understanding — real voice notes and
  receipt photos at the next iteration (the prototype consumes their
  text form; the swap point is the input adapter).
- Until the event API key lands, the identical pipeline runs on a
  labelled local fallback; backend is recorded in every output.

## Closest existing product

MyGate (society ERP with in-app payments, reminders, receipts,
reconciliation) — and peers NoBrokerHood, ADDA, ApnaComplex; PG-focused
RentOk/ManagR. They assume structured in-app payments and resident app
adoption. Ours handles the unstructured WhatsApp reality they don't:
Hinglish texts, spoken Hindi amounts, paper-receipt and screenshot
photos, messy-name ledger matching with shown evidence, rule-based
holds, and guarded replies in the tenant's language.

## Risks and mitigations

- **Wrong-tenant credit** — confidence threshold + ambiguity margin;
  below it the agent asks. Evidence is shown for every match.
- **Duplicate credit** — UTR/reference checks hold the payment
  (a same-day/same-amount repeat with its own distinct reference is
  a legitimate second payment; reference-less repeats stay held);
  ledger unchanged until a human clears it.
- **SIE key delay** — fallback keeps the demo runnable; SIE swap is
  config-only. Live SIE run is the first post-key task.
- **OCR/transcription quality** — SIE's image/transcription primitives
  replace the text adapters; extraction tolerances (Hindi number
  words, bare flat numbers) already handle noisy text.
