#!/usr/bin/env python3
"""Infer-a-Thon demo deck v2 — visual, evidence-led, 9 slides (<10 organizer guidance)."""
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN

NAVY = RGBColor(0x0B, 0x10, 0x20)
PANEL = RGBColor(0x14, 0x1E, 0x38)
WHITE = RGBColor(0xED, 0xF1, 0xF8)
AMBER = RGBColor(0xF5, 0xA6, 0x23)
GREEN = RGBColor(0x2E, 0xC4, 0x8F)
RED = RGBColor(0xE5, 0x5A, 0x5A)
SLATE = RGBColor(0x9A, 0xA7, 0xC7)
DARK = RGBColor(0x0B, 0x10, 0x20)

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
    p.font.size = Pt(33); p.font.bold = True; p.font.color.rgb = WHITE
    if kicker:
        kb = s.shapes.add_textbox(Inches(0.85), Inches(1.28), Inches(12), Inches(0.4))
        p = kb.text_frame.paragraphs[0]; p.text = kicker
        p.font.size = Pt(15); p.font.color.rgb = SLATE
    return s


def box(s, x, y, w, h, fill=PANEL, line=None, radius=True):
    shp = s.shapes.add_shape(5 if radius else 1, Inches(x), Inches(y), Inches(w), Inches(h))
    shp.fill.solid(); shp.fill.fore_color.rgb = fill
    if line:
        shp.line.color.rgb = line; shp.line.width = Pt(1.25)
    else:
        shp.line.fill.background()
    return shp


def text(s, x, y, w, h, runs, size=18, color=WHITE, bold=False, align=PP_ALIGN.LEFT, space=8, italic=False):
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
    text(s, x, y, 0.5, 0.4, "›", size=26, color=AMBER, bold=True, align=PP_ALIGN.CENTER)


# 1 — Title
s = prs.slides.add_slide(blank)
bg = s.shapes.add_shape(1, 0, 0, prs.slide_width, prs.slide_height)
bg.fill.solid(); bg.fill.fore_color.rgb = NAVY; bg.line.fill.background()
text(s, 0.9, 1.35, 11.5, 1.7, "Rent & Maintenance Collection Agent", size=47, bold=True)
text(s, 0.9, 3.15, 11.5, 0.7, "WhatsApp payments in. A correct ledger out.", size=27, color=AMBER)
text(s, 0.9, 3.95, 11.5, 0.6, "Infer-a-Thon X SWOC · Track 1 — Agentic Businesses in India · Swarnnim Agnihotri (solo)", size=17, color=SLATE)
for i, (n, lab) in enumerate([("5", "demo cases"), ("3", "input formats"), ("3", "languages"), ("18/18", "tests pass"), ("0", "wrong credits")]):
    x = 0.9 + i * 2.35
    box(s, x, 5.0, 2.05, 1.35)
    text(s, x + 0.15, 5.15, 1.75, 0.6, n, size=30, bold=True, color=AMBER, align=PP_ALIGN.CENTER)
    text(s, x + 0.15, 5.85, 1.75, 0.4, lab, size=13, color=SLATE, align=PP_ALIGN.CENTER)

# 2 — Pain with message bubbles
s = base("Rent collection runs on WhatsApp. The ledger doesn't.", "The pain — real tenant messages, not forms")
bubbles = [
    ("Priya · UPI text", "\"Bhaiya, December rent bhej diya UPI se. UTR 335612098745\""),
    ("Ramesh · voice note", "\"204 wale flat se, barah hazar paanch sau bhej diye hain\""),
    ("Sunita · paper receipt photo", "\"₹8,000 diye hain, baaki kal de dungi\""),
]
for i, (who, msg) in enumerate(bubbles):
    x = 0.85 + i * 4.15
    box(s, x, 2.0, 3.85, 1.9, fill=RGBColor(0x1B, 0x2A, 0x4A))
    text(s, x + 0.25, 2.15, 3.35, 0.35, who, size=13, color=AMBER, bold=True)
    text(s, x + 0.25, 2.55, 3.35, 1.2, msg, size=17, italic=True)
text(s, 0.85, 4.3, 11.6, 2.2, [
    "Someone reads each one, guesses the flat, and updates a notebook or spreadsheet.",
    ("Duplicates get credited twice. Partials get lost. Nobody can prove who paid what.", {"bold": True, "color": AMBER, "size": 21}),
    "Society apps (MyGate, ADDA) assume tenants pay inside the app. Tenants don't.",
], size=19)

# 3 — Agent loop diagram
s = base("One loop: read the mess, move money by rules", "Extract → Match → Rules → Guard → Reply")
steps = [
    ("EXTRACT", "SIE turns text / voice transcript / receipt text into a structured record"),
    ("MATCH", "SIE embedding + rerank finds the tenant — evidence shown, never hidden"),
    ("RULES", "Deterministic: due day, grace, late fee, partials, duplicates, credit"),
    ("GUARD", "Every reply checked; risky ones held for a human, not sent"),
    ("REPLY", "In the tenant's language + JSON record + updated ledger"),
]
for i, (h, b) in enumerate(steps):
    x = 0.7 + i * 2.52
    box(s, x, 2.2, 2.25, 2.5, line=AMBER if i in (0, 1) else None)
    text(s, x + 0.15, 2.4, 1.95, 0.45, h, size=19, bold=True, color=AMBER, align=PP_ALIGN.CENTER)
    text(s, x + 0.15, 2.95, 1.95, 1.6, b, size=13.5, align=PP_ALIGN.CENTER)
    if i < 4:
        arrow(s, x + 2.28, 3.2)
text(s, 0.85, 5.3, 11.6, 1.2, [
    ("SIE does the semantic work (amber). Rules do the money. The guard keeps a human in charge of anything risky.", {"size": 19}),
    "3 formats · English / Hinglish / Hindi · every decision carries its evidence.",
], size=17, color=SLATE)

# 4 — Evidence table (5 cases)
s = base("Proof: five cases, five correct decisions", "Real run output — ./demo.sh, summary {paid 2 · partial 1 · asked 1 · held 1}")
rows = [
    ("Case", "Input", "Decision", "Ledger effect"),
    ("1 · Priya", "UPI text + UTR", "Matched 0.90 → credited", "Paid in full, English reply sent"),
    ("2 · Ramesh", "Hinglish voice note", "Matched 0.70 → credited", "₹12,500 paid, Hinglish reply sent"),
    ("3 · Sunita", "Hindi receipt ₹8,000", "Matched 0.80 → partial", "₹1,000 carried forward, Hindi reply"),
    ("4 · Unknown", "\"paise bhej diye hain\"", "Confidence 0.0 → ASK", "No credit — asks flat + amount"),
    ("5 · Priya again", "Screenshot, same UTR", "Duplicate → HELD", "Ledger untouched, human review"),
]
tbl_shape = s.shapes.add_table(len(rows), 4, Inches(0.7), Inches(2.0), Inches(11.9), Inches(3.9))
tbl = tbl_shape.table
widths = [1.9, 3.1, 3.3, 3.6]
for j, w in enumerate(widths):
    tbl.columns[j].width = Inches(w)
for i, row in enumerate(rows):
    for j, val in enumerate(row):
        c = tbl.cell(i, j)
        c.text = val
        c.fill.solid()
        c.fill.fore_color.rgb = RGBColor(0x1B, 0x2A, 0x4A) if i == 0 else PANEL
        for p in c.text_frame.paragraphs:
            p.font.size = Pt(15 if i else 14)
            p.font.bold = (i == 0)
            p.font.color.rgb = AMBER if i == 0 else WHITE
        c.vertical_anchor = 1
text(s, 0.85, 6.15, 11.6, 0.6, "Zero wrong credits across all five — including the duplicate and the guess-bait.", size=19, bold=True, color=GREEN)

# 5 — Messy match deep dive
s = base("The messy match, with receipts", "Case 2 — why this beats a form")
box(s, 0.85, 1.95, 5.6, 1.7, fill=RGBColor(0x1B, 0x2A, 0x4A))
text(s, 1.1, 2.1, 5.1, 0.35, "VOICE NOTE (transcript)", size=12, color=AMBER, bold=True)
text(s, 1.1, 2.45, 5.1, 1.1, "\"bhaiya main Ramesh bol raha hu 204 wale flat se, maine barah hazar paanch sau bhej diye hain UPI se…\"", size=16, italic=True)
box(s, 6.9, 1.95, 5.6, 1.7)
text(s, 7.15, 2.1, 5.1, 0.35, "EXTRACTED RECORD", size=12, color=AMBER, bold=True)
text(s, 7.15, 2.45, 5.1, 1.1, "name: Ramesh · flat: 204 · amount: ₹12,500 (\"barah hazar paanch sau\") · mode: UPI · ref 918273645501", size=15)
box(s, 0.85, 3.95, 5.6, 1.85)
text(s, 1.1, 4.1, 5.1, 0.35, "MATCH EVIDENCE (confidence 0.70)", size=12, color=AMBER, bold=True)
text(s, 1.1, 4.45, 5.1, 1.2, ["flat 204 matches A-204", "first name 'ramesh' in message", "₹12,500 equals monthly due"], size=15)
box(s, 6.9, 3.95, 5.6, 1.85, fill=RGBColor(0x1B, 0x2A, 0x4A))
text(s, 7.15, 4.1, 5.1, 0.35, "REPLY SENT (Hinglish)", size=12, color=AMBER, bold=True)
text(s, 7.15, 4.45, 5.1, 1.2, "\"Dhanyavaad Ramesh ji. Aapke ₹12,500 mil gaye hain… Ab aapka balance ₹0 hai.\"", size=15, italic=True)
text(s, 0.85, 6.15, 11.6, 0.6, "Spoken Hindi amount → structured record → evidenced match → tenant's own language back. No form ever sees this.", size=18, bold=True)

# 6 — Money rules + guard
s = base("Models read the mess. Rules move the money.", "Deterministic collection rules + a guard on every reply")
rules = [
    ("Due day 5", "2-day grace, then ₹200 late fee"),
    ("Partials carry", "₹8,000 of ₹9,000 → ₹1,000 stays due, not lost"),
    ("Duplicates held", "Same UTR twice → second is held, never double-credited"),
    ("Overpay = credit", "Extra amount becomes tenant credit, tracked"),
]
for i, (h, b) in enumerate(rules):
    x = 0.85 + (i % 2) * 6.1
    y = 2.0 + (i // 2) * 1.85
    box(s, x, y, 5.8, 1.6)
    text(s, x + 0.25, y + 0.15, 5.3, 0.45, h, size=19, bold=True, color=AMBER)
    text(s, x + 0.25, y + 0.65, 5.3, 0.8, b, size=16)
box(s, 0.85, 5.85, 11.6, 1.05, fill=RGBColor(0x2A, 0x1B, 0x1B), line=RED)
text(s, 1.1, 6.0, 11.1, 0.8, "GUARD: any reply that could misstate money is flagged for human review instead of sent. Case 5's duplicate never reached the tenant.", size=16, bold=True)

# 7 — SIE architecture
s = base("SIE does the semantic work — by design", "Superlinked SIE: extraction + embedding/rerank matching")
box(s, 0.85, 2.0, 5.7, 3.3, line=AMBER)
text(s, 1.1, 2.2, 5.2, 0.45, "SIE (Superlinked)", size=20, bold=True, color=AMBER)
text(s, 1.1, 2.75, 5.2, 2.3, [
    "extract — message → structured payment record",
    "encode — tenant/message embeddings",
    "score — rerank candidates, evidence-ranked match",
    "Handles aliases, spoken amounts, Hinglish/Hindi text",
], size=16)
box(s, 6.85, 2.0, 5.7, 3.3)
text(s, 7.1, 2.2, 5.2, 0.45, "Deterministic core", size=20, bold=True)
text(s, 7.1, 2.75, 5.2, 2.3, [
    "Money rules, ledger updates, guard checks",
    "No model output ever moves money directly",
    "18/18 tests pass; every decision reproducible",
], size=16)
text(s, 0.85, 5.7, 11.6, 1.0, [
    "Client verified against the real sie-sdk 0.11.5 (encode / score / extract). Live SIE run: one API key away — the demo switches backend to \"sie\" with no code change.",
], size=16, color=SLATE)

# 8 — Business
s = base("Who pays, and why we win the WhatsApp layer", "Agentic Businesses in India — the collection layer societies actually use")
box(s, 0.85, 2.0, 3.8, 3.4)
text(s, 1.1, 2.2, 3.3, 0.45, "Buyer", size=19, bold=True, color=AMBER)
text(s, 1.1, 2.7, 3.3, 2.4, "Housing societies, PG/hostel operators, small landlords — anyone collecting monthly rent + maintenance from 20–500 units.", size=15)
box(s, 4.85, 2.0, 3.8, 3.4)
text(s, 5.1, 2.2, 3.3, 0.45, "Value", size=19, bold=True, color=AMBER)
text(s, 5.1, 2.7, 3.3, 2.4, "Hours of manual reconciliation saved monthly; disputes answered with evidence, not memory; zero app-install friction for tenants.", size=15)
box(s, 8.85, 2.0, 3.8, 3.4)
text(s, 9.1, 2.2, 3.3, 0.45, "Gap", size=19, bold=True, color=AMBER)
text(s, 9.1, 2.7, 3.3, 2.4, "MyGate / ADDA need in-app payment. We meet tenants where they already pay — WhatsApp, any language, any format.", size=15)
text(s, 0.85, 5.8, 11.6, 0.7, "Pricing angle: per-unit monthly fee to the society — cheaper than one hour of a manager's reconciliation time.", size=17)

# 9 — Close
s = base("Built, tested, and honest about what's next", "Rent & Maintenance Collection Agent — Track 1")
text(s, 0.85, 2.0, 11.6, 2.6, [
    ("Done: 5-case demo end-to-end · 18/18 tests · evidenced matching · guard-held duplicate · replies in 3 languages.", {"size": 19}),
    ("Next: live SIE run (key in progress) · WhatsApp webhook · voice transcription + receipt OCR through SIE.", {"size": 19}),
    "Public repo with MIT licence and the required README format. Demo video from real run output.",
], size=18)
box(s, 0.85, 4.9, 11.6, 1.5, fill=RGBColor(0x1B, 0x2A, 0x4A))
text(s, 1.1, 5.15, 11.1, 1.1, "\"Five cases, three formats, three languages, zero wrong credits. The agent doesn't guess with people's money — it shows its evidence, or it asks.\"", size=20, bold=True, italic=True)
text(s, 0.85, 6.7, 11.6, 0.4, "Thank you — Swarnnim Agnihotri, solo builder", size=16, color=SLATE)

prs.save("demo-deck.pptx")
print("saved demo-deck.pptx slides:", len(prs.slides._sldIdLst))
