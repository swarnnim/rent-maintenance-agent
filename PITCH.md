# Pitch pack — Infer-a-Thon X SWOC (submitted 6 Dec, deadline extended to 9 Dec, finals 20 Dec)

Project: **Rent & Maintenance Collection Agent** — Track 1, Agentic
Businesses in India. Solo: Swarnnim Agnihotri.

## Submission checklist (submitted 6 Dec 2026; deadline extended to 9 Dec 2026)

- [x] Public GitHub repo (MIT LICENSE present; README opens with Workflow/Input/Action/Proof + republication-permission line).
- [x] Live SIE run completed 2 Dec 2026: all 6 cases backend “sie” (GLM-OCR + GLiNER + bge-m3/Qwen3 rerank); evidence in LIVE_SIE_RUN_2026-12-02.md. Optional: add SIE console usage screenshot if the form asks for proof images.
- [x] Demo video v3 (132s ≤3 min, 9 Dec 2026 extension update): 6 cases, Case 6 SIE OCR proof on screen, live-run backend table, 98/98 tests, case-2 confidence 0.80. In repo as demo-video.mp4; Geek Space demo link still serves v2 on YouTube until the link edit is approved.
- [x] Submission form: SUBMITTED 6 Dec 2026 00:08 IST on Geek Space (spaces.geekroom.co.in/hackathons/infer-a-thon-superlinked — "Response submitted. Thanks for taking part."; team Sam10, Track Agentic Businesses in India, repo + demo v2 https://youtu.be/Be9AHU7LXYs + demo-deck.pdf; editable while submissions open; organizers extended the deadline to 9 Dec 2026, already-submitted projects may update)
      (Workflow/Input/Action/Proof), closest-product note (MyGate).
- [x] Kiro credits: 1,000 bonus credits redeemed 6 Dec 2026 via the
      organizer email link (valid to 31 Jan 2027; do not upgrade the
      Kiro plan — upgrading deactivates credits).
- [ ] Shortlist → mentoring 12 Dec; finalists 14–15 Dec; finals
      20 Dec live pitch (5 teams/track; pitch-ready by 17 Dec).

## 3-minute live pitch (20 Dec finals)

**0:00–0:30 — The pain.** "Every month, lakhs of landlords and society
managers collect rent on WhatsApp. Tenants don't fill forms — they
send 'bhaiya paise bhej diye', a voice note, or a photo of a receipt.
Someone reads each one, guesses which flat it belongs to, and updates
a notebook. Duplicates get credited twice. Partials get lost."

**0:30–1:00 — The agent.** "Our agent runs that loop. It reads four
formats — text, voice-note transcripts, receipt text, and screenshot
images — in English, Hinglish and Hindi. It extracts a structured
record, matches it to the tenant ledger showing its evidence, applies
the collection rules, reconciles every UTR against the bank
statement, and replies in the tenant's language — with a guard that
holds risky replies for a human."

**1:00–2:15 — Live demo, 6 cases.** (Run `./demo.sh`; narrate.)
1. Priya's UPI text with UTR → credited, bank-confirmed, English
   confirmation.
2. Ramesh's voice note — "204 wale flat se, barah hazar paanch sau" →
   matched to Ramesh Gupta, A-204 at 0.80; show the evidence line.
   Credited but provisional — "a UTR is only money when the bank says
   so."
3. Sunita's Hindi paper receipt, ₹8,000 of ₹9,000 → partial, ₹1,000
   carried, Hindi reply.
4. "bhaiya paise bhej diye hain, dekh lena" → the agent asks for flat
   and amount. It does not guess with people's money.
5. Priya's screenshot with the same UTR → duplicate caught, reply
   held for human review, ledger untouched. Show the JSON.
6. Amit's UPI screenshot image → OCR → ₹14,500 credited,
   bank-confirmed. Then the bonus beat: the bank-first sweep finds
   Rahul's silent ₹11,800 credit, proposes the match, and holds it
   for the manager — never auto-credits.

**2:15–2:45 — Why SIE + why now.** "The messy part — names, aliases,
spoken amounts, screenshot reading — is semantic. SIE's GLM-OCR,
GLiNER extraction and bge-m3 embedding/rerank matching do that work
at ≈$0.0003 a receipt; deterministic rules do the money. MyGate and
ADDA assume tenants pay inside an app. Ours works where collection
actually happens: WhatsApp, in the tenant's language."

**2:45–3:00 — Close.** "Six cases, four formats, three languages,
98 tests, zero wrong credits. Next: one pilot society running
January collections with us. Swarnnim Agnihotri, solo — the repo is
public; run the demo and check every number. Thank you."

## Judge Q&A prep

- **"Why not just use MyGate?"** — MyGate needs resident app adoption
  and structured in-app payment. Small landlords/PGs/societies collect
  over WhatsApp with voice notes and paper receipts; that's the gap.
- **"What if the match is wrong?"** — Confidence threshold + ambiguity
  margin; below it the agent asks. Every match shows evidence; money
  rules are deterministic and unit-tested (98 tests).
- **"Where is SIE actually used?"** — GLM-OCR image reading + GLiNER
  extraction entities + bge-m3 embedding/rerank ledger matching,
  behind `SIE_API_KEY`; the repo labels per-capability backends in
  every output and the fallback is never passed off as SIE.
- **"Does it handle late/partial/duplicate?"** — Yes: grace + ₹200
  late fee (once per billing month; bank statement date decides when
  confirmed, claimed dates only within ±3 days), partial
  carry-forward, UTR duplicate hold (a second payment with its own
  distinct reference still credits), overpayment credit consumed at
  month rollover, bank-amount mismatch hold — each covered by a test.
- **"Can anyone fake a tenant's payment?"** — The webhook signature
  fails closed (env-only verify token; unsigned POSTs rejected
  unless an explicit demo opt-in is set), and the WhatsApp sender is
  bound to the tenant's phone on file: a mismatched sender is held
  for human review, never auto-credited.
- **"Tenant pays silently, no message?"** — The bank-first sweep
  surfaces the unclaimed statement credit with a proposed match and
  holds it for the manager; unpaid tenants get reminder drafts held
  for the manager to send.
- **"Languages?"** — English, Hinglish (incl. Hindi number words),
  Hindi Devanagari today; SIE's multilingual models extend it.
