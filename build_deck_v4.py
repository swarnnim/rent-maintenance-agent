#!/usr/bin/env python3
"""Infer-a-Thon demo deck v4 — business-impact lead, 9 slides (<10 organizer guidance).

Angle: "The Financial Agent That Asks Instead of Hallucinating."
Numbers are from the real ./demo.sh run (6 cases) and the test suite (98/98).
Variant A (default): honest current state 8 Dec 2026 — evidence page live,
SIE console screenshot captured, live service on labelled local fallback.
Variant B (--variant b): use ONLY after the Render SIE_API_KEY swap verifies
(evidence-page backend label flips to SIE-configured). Moves the live SIE
backend to DONE and updates the slide 3 footnote. Numbers unchanged.
"""
import argparse

from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN

_ap = argparse.ArgumentParser()
_ap.add_argument("--variant", choices=["a", "b"], default="a")
_ap.add_argument("--out", default="demo-deck-v4a.pptx")
ARGS = _ap.parse_args()
SIE_LIVE = ARGS.variant == "b"

NAVY = RGBColor(0x0B, 0x10, 0x20)
PANEL = RGBColor(0x14, 0x1E, 0x38)
PANEL2 = RGBColor(0x1B, 0x2A, 0x4A)
WHITE = RGBColor(0xED, 0xF1, 0xF8)
AMBER = RGBColor(0xF5, 0xA6, 0x23)
GREEN = RGBColor(0x2E, 0xC4, 0x8F)
RED = RGBColor(0xE5, 0x5A, 0x5A)
TEAL = RGBColor(0x2D, 0xD4, 0xBF)
SLATE = RGBColor(0x9A, 0xA7, 0xC7)

prs = Presentation()
prs.slide_width = Inches(13.33)
prs.slide_height = Inches(7.5)
blank = prs.slide_layouts[6]


def base(title, kicker=None):
    s = prs.slides.add_slide(blank)
    bg = s.shapes.add_shape(1, 0, 0, prs.slide_width, prs.slide_height)
    bg.fill.solid(); bg.fill.fore_color.rgb = NAVY; bg.line.fill.background()
    bar = s.shapes.add_shape(1, Inches(0.55), Inches(0.5), Inches(0.09), Inches(0.8))
    bar.fill.solid(); bar.fill.fore_color.rgb = AMBER; bar.line.fill.background()
    tb = s.shapes.add_textbox(Inches(0.85), Inches(0.42), Inches(12), Inches(1.0))
    tf = tb.text_frame; tf.word_wrap = True
    p = tf.paragraphs[0]; p.text = title
    p.font.size = Pt(32); p.font.bold = True; p.font.color.rgb = WHITE
    if kicker:
        kb = s.shapes.add_textbox(Inches(0.85), Inches(1.28), Inches(12), Inches(0.4))
        p = kb.text_frame.paragraphs[0]; p.text = kicker
        p.font.size = Pt(15); p.font.color.rgb = SLATE
    return s


def box(s, x, y, w, h, fill=PANEL, line=None):
    shp = s.shapes.add_shape(5, Inches(x), Inches(y), Inches(w), Inches(h))
    shp.fill.solid(); shp.fill.fore_color.rgb = fill
    if line:
        shp.line.color.rgb = line; shp.line.width = Pt(1.25)
    else:
        shp.line.fill.background()
    return shp


def text(s, x, y, w, h, runs, size=18, color=WHITE, bold=False,
         align=PP_ALIGN.LEFT, space=8, italic=False):
    tb = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame; tf.word_wrap = True
    if isinstance(runs, str):
        runs = [runs]
    for i, r in enumerate(runs):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align; p.space_after = Pt(space)
        if isinstance(r, tuple):
            t, kw = r
        else:
            t, kw = r, {}
        run = p.add_run(); run.text = t
        run.font.size = Pt(kw.get("size", size))
        run.font.bold = kw.get("bold", bold)
        run.font.color.rgb = kw.get("color", color)
        run.font.italic = kw.get("italic", italic)
    return tb


def arrow(s, x, y):
    text(s, x, y, 0.5, 0.4, "›", size=26, color=AMBER, bold=True,
         align=PP_ALIGN.CENTER)


# 1 — Title
s = prs.slides.add_slide(blank)
bg = s.shapes.add_shape(1, 0, 0, prs.slide_width, prs.slide_height)
bg.fill.solid(); bg.fill.fore_color.rgb = NAVY; bg.line.fill.background()
text(s, 0.9, 1.15, 11.5, 1.6, "Rent & Maintenance Collection Agent", size=46, bold=True)
text(s, 0.9, 2.75, 11.5, 0.7, "The financial agent that asks instead of hallucinating.", size=27, color=AMBER, bold=True)
text(s, 0.9, 3.55, 11.5, 0.6, "Infer-a-Thon X SWOC · Track 1 — Agentic Businesses in India · Swarnnim Agnihotri (solo)", size=17, color=SLATE)
for i, (n, lab) in enumerate([("6", "demo cases"), ("4", "input formats"), ("3", "languages"), ("98/98", "tests pass"), ("0", "wrong credits")]):
    x = 0.9 + i * 2.35
    box(s, x, 4.7, 2.05, 1.35)
    text(s, x + 0.15, 4.85, 1.75, 0.6, n, size=30, bold=True, color=AMBER, align=PP_ALIGN.CENTER)
    text(s, x + 0.15, 5.55, 1.75, 0.4, lab, size=13, color=SLATE, align=PP_ALIGN.CENTER)
text(s, 0.9, 6.45, 11.5, 0.4, "Every number on these slides comes from the real ./demo.sh run in the public repo. · Updated 8 Dec 2026 (extended deadline: 9 Dec).", size=13, color=SLATE, italic=True)

# 2 — Problem, quantified
s = base("Rent runs on WhatsApp. Reconciliation doesn't.", "The problem — leakage, double credits, and hours burned every month")
bubbles = [
    ("Voice note · Hinglish", "\"204 wale flat se, barah hazar paanch sau bhej diye hain\""),
    ("UPI screenshot · image", "\"Payment Successful ₹14,500 · UTR 771204558901\""),
    ("Paper receipt · Hindi", "\"श्री हाइट्स सोसायटी रसीद · राशि: ₹8,000 नकद · दिसंबर किराया आंशिक भुगतान\""),
]
for i, (who, msg) in enumerate(bubbles):
    x = 0.85 + i * 4.15
    box(s, x, 1.95, 3.85, 1.65, fill=PANEL2)
    text(s, x + 0.25, 2.1, 3.35, 0.35, who, size=13, color=AMBER, bold=True)
    text(s, x + 0.25, 2.5, 3.35, 1.0, msg, size=16, italic=True)
stats = [
    ("10–13 hrs/mo", "a 200-flat society spends manually matching ~200 payments to a spreadsheet (3–4 min each)"),
    ("₹ lost quietly", "partial payments buried in chat scroll; duplicates credited twice; no proof trail for disputes"),
    ("Already adopted", "society platforms reach millions of households — yet tenants still pay and confirm over WhatsApp, not in apps"),
]
for i, (n, lab) in enumerate(stats):
    x = 0.85 + i * 4.15
    box(s, x, 3.95, 3.85, 1.9)
    text(s, x + 0.25, 4.1, 3.35, 0.55, n, size=24, bold=True, color=TEAL)
    text(s, x + 0.25, 4.72, 3.35, 1.0, lab, size=14, color=SLATE)
text(s, 0.85, 6.15, 11.6, 0.7, "The workflow exists. The ledger loop doesn't. That's the gap this agent closes.", size=19, bold=True, color=AMBER)

# 3 — Solution loop
s = base("One loop: WhatsApp in, correct ledger out", "Read → Extract → Match → Decide + Reconcile → Reply — behind a real WhatsApp webhook")
steps = [
    ("READ", "Text, voice transcripts, receipt text, screenshot images (SIE GLM-OCR, live 2 Dec)"),
    ("EXTRACT", "GLiNER pulls amount, flat, UTR, date — incl. Hindi number words"),
    ("MATCH", "bge-m3 + rerank finds the tenant; evidence shown, confidence scored"),
    ("DECIDE", "Deterministic rules + bank reconciliation: confirmed / provisional / held"),
    ("REPLY", "Tenant's language, guard-checked; JSON + updated ledger emitted"),
]
for i, (h, b) in enumerate(steps):
    x = 0.7 + i * 2.52
    box(s, x, 2.1, 2.25, 2.6, line=AMBER if i in (0, 1, 2) else None)
    text(s, x + 0.15, 2.3, 1.95, 0.45, h, size=19, bold=True, color=AMBER, align=PP_ALIGN.CENTER)
    text(s, x + 0.15, 2.85, 1.95, 1.7, b, size=13.5, align=PP_ALIGN.CENTER)
    if i < 4:
        arrow(s, x + 2.28, 3.15)
text(s, 0.85, 5.15, 11.6, 1.6, [
    ("Semantic understanding where language is messy. Deterministic rules where money moves.", {"bold": True, "size": 20}),
    "SIE does the reading and matching; code — not a model — decides credits. That split is the product.",
], size=17, color=SLATE)
# Live run done 2 Dec 2026 — footnote states the verified backend evidence.
_s3_note = (
    "Live SIE run 2 Dec 2026: backend sie on all 6 cases (GLM-OCR + GLiNER + bge-m3/Qwen3 rerank) — and the live service now runs the SIE backend (label verified on the evidence page)."
    if SIE_LIVE else
    "Live SIE run 2 Dec 2026: backend sie on all 6 cases (GLM-OCR + GLiNER + bge-m3/Qwen3 rerank) — every result labels its backend; the local fallback is never passed off as SIE."
)
text(s, 0.85, 6.85, 11.6, 0.4, _s3_note, size=12.5, color=SLATE, italic=True)

# 4 — Language & format breadth (real case material)
s = base("Native handling of how India actually pays", "English · Hinglish · Hindi (Devanagari) — 4 input formats, all in the demo")
cases = [
    ("CASE 2 · voice note", "\"bhaiya main Ramesh bol raha hu 204 wale flat se, maine barah hazar paanch sau bhej diye hain UPI se…\"", "→ ₹12,500 · flat A-204 · matched 0.80 with evidence", GREEN),
    ("CASE 3 · Hindi receipt", "\"श्री हाइट्स सोसायटी रसीद · नाम: सुनीता वर्मा, फ्लैट C-402 · राशि: ₹8,000 नकद\"", "→ partial ₹8,000 of ₹9,000 · ₹1,000 carried · Hindi reply", AMBER),
    ("CASE 6 · screenshot image", "UPI success screen (PNG) → OCR (SIE GLM-OCR, live 2 Dec) → structured fields", "→ ₹14,500 · Amit Patel A-305 · bank-confirmed", TEAL),
]
for i, (h, msg, out, col) in enumerate(cases):
    y = 1.95 + i * 1.62
    box(s, 0.85, y, 11.6, 1.42)
    text(s, 1.1, y + 0.12, 11.1, 0.35, h, size=13, bold=True, color=col)
    text(s, 1.1, y + 0.48, 11.1, 0.45, msg, size=16, italic=True)
    text(s, 1.1, y + 0.95, 11.1, 0.4, out, size=15, color=SLATE)

# 5 — SIE engine
s = base("SIE does the reading. Rules move the money.", "Superlinked Inference Engine — the mandatory core, used where models are strongest")
cols = [
    ("GLM-OCR · extract", "Reads UPI screenshots and paper-receipt photos into text — the same two-model pattern as Superlinked's official Serverless demo.", TEAL),
    ("GLiNER · extract", "Pulls labeled fields (person, money, flat, UTR) from messy multilingual text — Hindi number words included.", AMBER),
    ("bge-m3 + rerank · encode/score", "Semantic tenant matching when names are hints, not identities — blended into one confidence score with shown evidence.", GREEN),
]
for i, (h, b, col) in enumerate(cols):
    x = 0.85 + i * 4.15
    box(s, x, 2.0, 3.85, 2.5)
    text(s, x + 0.25, 2.2, 3.35, 0.6, h, size=18, bold=True, color=col)
    text(s, x + 0.25, 2.9, 3.35, 1.5, b, size=14.5)
box(s, 0.85, 4.85, 11.6, 1.55, fill=PANEL2)
text(s, 1.1, 5.0, 11.1, 1.3, [
    ("Cost per receipt ≈ $0.0003 — the $20 Serverless grant covers ~66,000 receipts.", {"bold": True, "size": 19, "color": TEAL}),
    "Small task models, no LLM in the money path: cheaper, faster, and auditable. Backend is labelled per capability in every result — SIE usage is never faked.",
], size=15, color=SLATE)
# Live run done 2 Dec 2026 — evidence in LIVE_SIE_RUN_2026-12-02.md.
text(s, 0.85, 6.6, 11.6, 0.4, "SIE Serverless pricing per Superlinked demo: OCR $0.00025 + GLiNER $0.00002 ≈ $0.0003/receipt. Live run verified 2 Dec 2026 (backend sie, all 6 cases); console 8 Dec: $20 balance, 4.3K units metered, <$0.01 spend.", size=12.5, color=SLATE, italic=True)

# 6 — Safety primitives
s = base("Never guessing with people's money", "Three primitives that make autonomy safe enough for finance")
prims = [
    ("ASK", "Confidence below threshold → the agent asks for flat + amount instead of guessing. Case 4: \"paise bhej diye hain\" → a question, ledger untouched.", AMBER),
    ("HOLD", "Duplicate UTR, dispute language, or bank-amount mismatch → reply drafted but held for a human. Case 5: duplicate held, zero double-credit.", RED),
    ("PROVISIONAL", "UTR not yet in the bank statement → credited provisionally, tenant told confirmation is pending. Case 2: matched, credited, honestly labelled.", TEAL),
]
for i, (h, b, col) in enumerate(prims):
    x = 0.85 + i * 4.15
    box(s, x, 2.0, 3.85, 2.9, line=col)
    text(s, x + 0.25, 2.2, 3.35, 0.5, h, size=22, bold=True, color=col)
    text(s, x + 0.25, 2.85, 3.35, 1.9, b, size=14.5)
text(s, 0.85, 5.3, 11.6, 1.2, [
    ("A UTR is only money when the bank says so.", {"bold": True, "size": 21, "color": AMBER}),
    "Most hackathon agents over-promise full autonomy. In rent collection, one false credit breaks trust. Ours is built to be doubted — and to show its work.",
], size=16, color=SLATE)

# 7 — Proof table (real run)
s = base("Proof: 6 cases, 0 wrong credits", "Verbatim outcomes from ./demo.sh — reproduce them from the public repo in one command")
rows = [
    ("1 · UPI text (EN)", "Priya Sharma B-101 · ₹10,700", "PAID · bank-confirmed", GREEN),
    ("2 · Voice note (Hinglish)", "\"204 wale flat… barah hazar paanch sau\"", "PAID · provisional (bank pending)", TEAL),
    ("3 · Hindi receipt (photo text)", "Sunita Verma C-402 · ₹8,000 cash", "PARTIAL · ₹1,000 carried", AMBER),
    ("4 · Unclear text (Hinglish)", "\"paise bhej diye hain, dekh lena\"", "ASKED · no guess made", AMBER),
    ("5 · Duplicate screenshot", "Priya UTR 335612098745 again", "HELD · ledger unchanged", RED),
    ("6 · Screenshot image (OCR)", "Amit Patel A-305 · ₹14,500", "PAID · bank-confirmed", GREEN),
]
for i, (a, b, c, col) in enumerate(rows):
    y = 1.9 + i * 0.82
    box(s, 0.85, y, 11.6, 0.68)
    text(s, 1.1, y + 0.16, 3.4, 0.4, a, size=15, bold=True)
    text(s, 4.6, y + 0.16, 4.2, 0.4, b, size=15, color=SLATE)
    text(s, 9.0, y + 0.16, 3.3, 0.4, c, size=15, bold=True, color=col)
text(s, 0.85, 6.95, 11.6, 0.4, "Summary: paid 3 (2 bank-confirmed, 1 provisional) · partial 1 · asked 1 · held 1 · UTRs in statement 3 · bank sweep: silent ₹11,800 credit held · reminders drafted 2 · 98/98 tests", size=13, color=SLATE, italic=True)

# 8 — Moat
s = base("Capturing the reality ERPs ignore", "Closest existing products assume the payment happens inside their app")
rows = [
    ("MyGate / NoBrokerHood / ADDA", "Resident app + in-app payments", "Tenants still confirm on WhatsApp; manager reconciles by hand"),
    ("Spreadsheets + notebooks", "Manual entry from chat scroll", "Duplicates, lost partials, no evidence trail"),
    ("This agent", "Works on the WhatsApp tenants already use", "Zero adoption needed; every credit evidenced + bank-checked"),
]
for i, (a, b, c) in enumerate(rows):
    y = 2.05 + i * 1.35
    hl = AMBER if i == 2 else None
    box(s, 0.85, y, 11.6, 1.15, fill=PANEL2 if i == 2 else PANEL, line=hl)
    text(s, 1.1, y + 0.14, 3.6, 0.9, a, size=16, bold=True, color=AMBER if i == 2 else WHITE)
    text(s, 4.85, y + 0.14, 3.4, 0.9, b, size=14.5, color=SLATE)
    text(s, 8.4, y + 0.14, 3.9, 0.9, c, size=14.5)
text(s, 0.85, 6.3, 11.6, 0.7, "We don't ask India to change how it pays. We make the existing behaviour reconcile itself.", size=18, bold=True, color=TEAL)

# 9 — Maturity + roadmap
s = base("Built, tested, and honest about what's next", "Deterministic core today; live deployment already running")
_done = ["6-case demo · 4 formats · 3 languages", "98/98 tests — webhook, OCR, bank sweep", "Live SIE run 2 Dec — sie, all 6 cases", "Evidence page live 8 Dec — onrender.com", "Console proof: $20 · 4.3K units metered", "Public repo · MIT · 1-command demo"]
if SIE_LIVE:
    _done[3] = "Live on SIE backend — label verified"
    _next = ["Mentoring review — 12 Dec", "Pilot society outreach for January collections", "Finals prep: live re-run + Q&A defence"]
else:
    _next = ["Mentoring review — 12 Dec", "SIE backend on live service — new key swap ready (minutes)", "Pilot society outreach for January collections"]
cols = [
    ("DONE & VERIFIED", _done, GREEN),
    ("NEXT (DAYS)", _next, AMBER),
    ("PRODUCTION PATH", ["WhatsApp Business API number + templates", "Bank feed API replacing statement CSV", "Manager review queue for held items", "Per-society pricing: hours saved, not seats"], TEAL),
]
for i, (h, items, col) in enumerate(cols):
    x = 0.85 + i * 4.15
    box(s, x, 2.0, 3.85, 3.5)
    text(s, x + 0.25, 2.2, 3.35, 0.45, h, size=16, bold=True, color=col)
    text(s, x + 0.25, 2.75, 3.35, 2.7, [("• " + it) for it in items], size=12.5, space=6)
text(s, 0.85, 5.7, 11.6, 1.3, [
    ("Rent & Maintenance Collection Agent — Swarnnim Agnihotri (solo), Track 1.", {"bold": True, "size": 19}),
    ("Ask: shortlist + one pilot society to run January collections with us.", {"size": 15, "color": AMBER}),
    "Swarnnim Agnihotri · samrock9589@gmail.com · github.com/swarnnim/rent-maintenance-agent · Live: rent-maintenance-agent.onrender.com",
], size=15, color=SLATE)

prs.save(ARGS.out)
print(f"slides: {len(prs.slides.__iter__.__self__._sldIdLst)}")
