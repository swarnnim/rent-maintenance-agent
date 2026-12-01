# Pitch pack — Infer-a-Thon X SWOC (submission 7 Dec, finals 20 Dec)

Project: **Rent & Maintenance Collection Agent** — Track 1, Agentic
Businesses in India. Solo: Swarnnim Agnihotri.

## Submission checklist (deadline 7 Dec 2026)

- [ ] Public GitHub repo (MIT LICENSE present; README opens with
      Workflow/Input/Action/Proof + republication-permission line —
      done in this repo).
- [ ] Live SIE run: set `SIE_API_KEY` (event $20 Serverless credits
      via console.superlinked.com), re-run `./demo.sh`, confirm
      `"backend": "sie"` in `out/results.json`; screenshot the SIE
      console usage for the submission.
- [ ] Demo video (≤3 min): the 6 cases below, narrated from real
      terminal output; show the JSON and the held duplicate.
- [ ] Submission form: repo link, video link, 4-line summary
      (Workflow/Input/Action/Proof), closest-product note (MyGate).
- [ ] Kiro $20 credits RSVP (form opens after 3 Dec, closes 5 Dec) —
      optional build help, not required by the project.
- [ ] Shortlist → mentoring 12 Dec; finalists 14–15 Dec; finals
      20 Dec live pitch (5 teams/track).

## 3-minute live pitch (20 Dec finals)

**0:00–0:30 — The pain.** "Every month, lakhs of landlords and society
managers collect rent on WhatsApp. Tenants don't fill forms — they
send 'bhaiya paise bhej diye', a voice note, or a photo of a receipt.
Someone reads each one, guesses which flat it belongs to, and updates
a notebook. Duplicates get credited twice. Partials get lost."

**0:30–1:00 — The agent.** "Our agent runs that loop. It reads three
formats — text, voice-note transcripts, receipt and screenshot text —
in English, Hinglish and Hindi. It extracts a structured record,
matches it to the tenant ledger showing its evidence, applies the
collection rules, and replies in the tenant's language — with a guard
that holds risky replies for a human."

**1:00–2:15 — Live demo, 6 cases.** (Run `./demo.sh`; narrate.)
1. Priya's UPI text with UTR → credited, English confirmation.
2. Ramesh's voice note — "204 wale flat se, barah hazar paanch sau" →
   matched to Ramesh Gupta, A-204; show the evidence line.
3. Sunita's Hindi paper receipt, ₹8,000 of ₹9,000 → partial, ₹1,000
   carried, Hindi reply.
4. "bhaiya paise bhej diye hain, dekh lena" → the agent asks for flat
   and amount. It does not guess with people's money.
5. Priya's screenshot with the same UTR → duplicate caught, reply
   held for human review, ledger untouched. Show the JSON.

**2:15–2:45 — Why SIE + why now.** "The messy part — names, aliases,
spoken amounts — is semantic. SIE's extraction and embedding/rerank
matching do that work; deterministic rules do the money. MyGate and
ADDA assume tenants pay inside an app. Ours works where collection
actually happens: WhatsApp, in the tenant's language."

**2:45–3:00 — Close.** "Five cases, three formats, three languages,
zero wrong credits. Next: live voice transcription and receipt OCR
through SIE, and a WhatsApp webhook so a real society can run it this
month. Thank you."

## Judge Q&A prep

- **"Why not just use MyGate?"** — MyGate needs resident app adoption
  and structured in-app payment. Small landlords/PGs/societies collect
  over WhatsApp with voice notes and paper receipts; that's the gap.
- **"What if the match is wrong?"** — Confidence threshold + ambiguity
  margin; below it the agent asks. Every match shows evidence; money
  rules are deterministic and unit-tested (23 tests).
- **"Where is SIE actually used?"** — Extraction entities + embedding/
  rerank ledger matching, behind `SIE_API_KEY`; the repo labels the
  backend in every output and the fallback is never passed off as SIE.
- **"Does it handle late/partial/duplicate?"** — Yes: grace + ₹200
  late fee, partial carry-forward, UTR duplicate hold, overpayment
  credit — each covered by a test.
- **"Languages?"** — English, Hinglish (incl. Hindi number words),
  Hindi Devanagari today; SIE's multilingual models extend it.
