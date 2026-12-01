#!/usr/bin/env python3
"""Build the Infer-a-Thon demo deck (8 slides, <10 per organizer guidance)."""
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN

NAVY = RGBColor(0x0B, 0x10, 0x20)
WHITE = RGBColor(0xED, 0xF1, 0xF8)
AMBER = RGBColor(0xF5, 0xA6, 0x23)
SLATE = RGBColor(0x9A, 0xA7, 0xC7)

prs = Presentation()
prs.slide_width = Inches(13.33)
prs.slide_height = Inches(7.5)
blank = prs.slide_layouts[6]


def slide(title, bullets, footer=None, title_size=36):
    s = prs.slides.add_slide(blank)
    bg = s.shapes.add_shape(1, 0, 0, prs.slide_width, prs.slide_height)
    bg.fill.solid()
    bg.fill.fore_color.rgb = NAVY
    bg.line.fill.background()
    bar = s.shapes.add_shape(1, Inches(0.6), Inches(0.55), Inches(0.09), Inches(0.85))
    bar.fill.solid()
    bar.fill.fore_color.rgb = AMBER
    bar.line.fill.background()
    tb = s.shapes.add_textbox(Inches(0.9), Inches(0.5), Inches(11.8), Inches(1.1))
    tf = tb.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = title
    p.font.size = Pt(title_size)
    p.font.bold = True
    p.font.color.rgb = WHITE
    tb2 = s.shapes.add_textbox(Inches(0.9), Inches(1.75), Inches(11.8), Inches(5.2))
    tf2 = tb2.text_frame
    tf2.word_wrap = True
    for i, b in enumerate(bullets):
        p = tf2.paragraphs[0] if i == 0 else tf2.add_paragraph()
        p.space_after = Pt(14)
        if b.startswith("**"):
            text = b.replace("**", "")
            run = p.add_run()
            run.text = "▸ " + text
            run.font.size = Pt(23)
            run.font.bold = True
            run.font.color.rgb = AMBER
        else:
            run = p.add_run()
            run.text = "•  " + b
            run.font.size = Pt(21)
            run.font.color.rgb = WHITE
    if footer:
        fb = s.shapes.add_textbox(Inches(0.9), Inches(6.9), Inches(11.8), Inches(0.4))
        p = fb.text_frame.paragraphs[0]
        p.text = footer
        p.font.size = Pt(13)
        p.font.color.rgb = SLATE
    return s


# 1 Title
s = prs.slides.add_slide(blank)
bg = s.shapes.add_shape(1, 0, 0, prs.slide_width, prs.slide_height)
bg.fill.solid(); bg.fill.fore_color.rgb = NAVY; bg.line.fill.background()
tb = s.shapes.add_textbox(Inches(0.9), Inches(2.2), Inches(11.8), Inches(2.2))
tf = tb.text_frame; tf.word_wrap = True
p = tf.paragraphs[0]
p.text = "Rent & Maintenance Collection Agent"
p.font.size = Pt(48); p.font.bold = True; p.font.color.rgb = WHITE
p2 = tf.add_paragraph()
p2.text = "WhatsApp payments in. A correct ledger out."
p2.font.size = Pt(26); p2.font.color.rgb = AMBER
tb2 = s.shapes.add_textbox(Inches(0.9), Inches(5.2), Inches(11.8), Inches(1.2))
tf2 = tb2.text_frame; tf2.word_wrap = True
p = tf2.paragraphs[0]
p.text = "Infer-a-Thon X SWOC · Track 1 — Agentic Businesses in India · Sam Rock (solo)"
p.font.size = Pt(18); p.font.color.rgb = SLATE

slide("The pain: rent collection runs on WhatsApp", [
    "Lakhs of landlords and society managers collect rent on WhatsApp — tenants don't fill forms.",
    "They send \"bhaiya paise bhej diye\", a voice note, or a photo of a receipt.",
    "Someone reads each message, guesses which flat it belongs to, and updates a notebook.",
    "**Duplicates get credited twice. Partials get lost. Nobody can prove who paid what.**",
])

slide("The agent loop", [
    "**Extract → Match → Rules → Guard → Reply**",
    "3 input formats: Hinglish/English text, voice-note transcripts, receipt & UPI-screenshot text.",
    "3 languages: English, Hinglish, Hindi — replies go back in the tenant's own language.",
    "Every match shows its evidence (name alias, flat, amount, UTR) before money moves.",
    "Output: structured JSON records + an updated tenant ledger.",
])

slide("Demo 1–2: credited, and the messy match", [
    "**Case 1 — Priya's UPI text with UTR:** extracted, matched, credited. English confirmation sent.",
    "**Case 2 — Ramesh's voice note:** \"204 wale flat se, barah hazar paanch sau\"",
    "Spoken Hindi amount parsed → ₹12,500; matched to Ramesh Gupta, A-204 at 0.70 confidence — with the evidence line shown, not hidden.",
    "This is the case a form-based app never sees.",
])

slide("Demo 3–5: partial, unclear, duplicate held", [
    "**Case 3 — Sunita's Hindi paper receipt:** ₹8,000 of ₹9,000 → partial recorded, ₹1,000 carried forward, Hindi reply.",
    "**Case 4 — \"bhaiya paise bhej diye hain, dekh lena\":** no flat, no amount → the agent asks. It does not guess with people's money.",
    "**Case 5 — Priya's screenshot, same UTR as Case 1:** duplicate caught, reply held for human review, ledger untouched.",
    "Result across 5 cases: 2 paid, 1 partial, 1 asked, 1 held — zero wrong credits.",
])

slide("Money rules are deterministic", [
    "Due day 5 · 2-day grace · ₹200 late fee after grace.",
    "Partial payments carry forward; overpayments become credit.",
    "Duplicate UTR/reference → held, never double-credited.",
    "Guard check on every outgoing reply: anything risky is flagged for a human instead of sent.",
    "**Models read the mess. Rules move the money.**",
])

slide("Where SIE does the work", [
    "The hard part is semantic: name aliases, spoken amounts, messy references.",
    "SIE extraction turns tenant messages into structured payment records.",
    "SIE embedding + rerank matching links a message to the right ledger entry — with evidence.",
    "Client verified against the real sie-sdk 0.11.5 signatures (encode / score / extract); live run switches the backend to \"sie\" with the console API key.",
])

slide("Closest product — and why this is different", [
    "MyGate and ADDA are the closest products: society apps with in-app payments and ledgers.",
    "They assume tenants pay inside the app. Real collection happens on WhatsApp, in the tenant's language, from a photo or a voice note.",
    "**Our agent works where collection actually happens — no app install, no form, no English-only flow.**",
    "Next: live voice transcription + receipt OCR through SIE, and a WhatsApp webhook so a real society can run it this month.",
    "Thank you.",
])

out = "demo-deck.pptx"
prs.save(out)
print("saved", out, "slides:", len(prs.slides.__iter__.__self__._sldIdLst))
