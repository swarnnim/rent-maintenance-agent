"""Structured extraction from tenant payment inputs (4 formats, 3 languages).

Formats: WhatsApp text, voice-note transcript, receipt/screenshot OCR
text, and screenshot images (via the OCR adapter). Languages: English,
Hinglish (Roman Hindi), Hindi (Devanagari).

Deterministic stdlib extractor — the typed-record core. When SIE is
configured, `rentagent.sie` enriches these fields with GLiNER entities;
the deterministic values stay primary for money/dates so every record
is auditable.
"""

from __future__ import annotations

import re
from datetime import date

_HINDI_NUMBERS = {
    "ek": 1, "do": 2, "teen": 3, "chaar": 4, "char": 4, "paanch": 5,
    "panch": 5, "chhe": 6, "chhah": 6, "saat": 7, "aath": 8, "nau": 9,
    "das": 10, "gyarah": 11, "barah": 12, "baarah": 12, "terah": 13,
    "chaudah": 14,
    "pandrah": 15, "solah": 16, "satrah": 17, "atharah": 18,
    "unnis": 19, "bees": 20,
    # 21-99 compounds (common Roman spellings + variants)
    "ikkis": 21, "baais": 22, "teis": 23, "chaubis": 24,
    "pachees": 25, "pachis": 25, "chhabbis": 26, "sattais": 27,
    "atthais": 28, "untis": 29, "tees": 30, "iktis": 31,
    "battis": 32, "taintis": 33, "chautis": 34, "paintis": 35,
    "chhatis": 36, "saintis": 37, "artis": 38, "untalis": 39,
    "chaalis": 40, "chalis": 40, "iktalis": 41, "iktaalis": 41,
    "bayalis": 42, "taintalis": 43, "chavalis": 44, "paintalis": 45,
    "chhiyalis": 46, "saintalis": 47, "artalis": 48, "unchas": 49,
    "pachaas": 50, "pachas": 50, "ikyavan": 51, "bavan": 52,
    "tirpan": 53, "chauvan": 54, "pachpan": 55, "chhapan": 56,
    "satavan": 57, "athavan": 58, "unsath": 59, "saath": 60,
    "sath": 60, "iksath": 61, "basath": 62, "tirsath": 63,
    "chaunsath": 64, "painsath": 65, "chhiyasath": 66,
    "sadsath": 67, "adsath": 68, "unhattar": 69, "sattar": 70,
    "ikhattar": 71, "bahattar": 72, "tihattar": 73, "chauhattar": 74,
    "pachhattar": 75, "chhihattar": 76, "sathattar": 77,
    "athhattar": 78, "unasi": 79, "assi": 80, "ikyasi": 81,
    "bayasi": 82, "tirasi": 83, "chaurasi": 84, "pachasi": 85,
    "chhiyasi": 86, "satasi": 87, "athasi": 88, "navasi": 89,
    "nabbe": 90, "ikyanve": 91, "banve": 92, "tiranve": 93,
    "chauranve": 94, "pachanve": 95, "chhiyanve": 96,
    "satanve": 97, "athanve": 98, "ninyanve": 99,
}
_HINGLISH_MARKERS = [
    "bhaiya", "bhej", "diye", "diya", "hai", "hu", "maine", "paise",
    "dekh", "lena", "wale", "wala", "ho gaya", "kar diya", "bol raha",
    "bol rahi", "kripya", "dhanyavaad", "aapka", "mera", "meri",
]
_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
_MONTH_RE = r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"


def detect_language(text: str) -> str:
    if re.search(r"[\u0900-\u097F]", text):
        return "hindi"
    low = text.lower()
    hits = sum(1 for m in _HINGLISH_MARKERS if m in low)
    return "hinglish" if hits >= 2 else "english"


_MULTIPLIERS = {"hazar": 1000, "hazaar": 1000, "lakh": 100000, "sau": 100}


def _hindi_words_amount(text: str) -> int | None:
    """Parse amounts like 'barah hazar paanch sau' -> 12500.

    Token scan: number words (1-99 incl. compounds) combine with
    lakh/hazar/sau multipliers; 'saadhe' adds half the next multiplier
    ('saadhe baarah hazar' -> 12500). A multiplier must appear, so
    stray number words in ordinary speech never become an amount.
    """
    tokens = re.findall(r"[a-z]+", text.lower())
    total = 0
    current: int | None = None
    half = False
    found = False
    for tok in tokens:
        if tok in ("saadhe", "sade"):
            half = True
            continue
        if tok in _HINDI_NUMBERS:
            current = _HINDI_NUMBERS[tok]
            continue
        if tok in _MULTIPLIERS and current is not None:
            mult = _MULTIPLIERS[tok]
            total += current * mult + (mult // 2 if half else 0)
            current, half, found = None, False, True
            continue
        if current is not None and found:
            total += current  # trailing remainder, e.g. '... hazar paanch'
            current, half = None, False
    if current is not None and found:
        total += current
    return total if found else None


_PAID_CONTEXT = ("राशि", "amount", "paid", "received", "जमा", "प्राप्त",
                 "payment successful", "भुगतान")


def extract_amount(text: str) -> int | None:
    matches = list(re.finditer(r"(?:₹|Rs\.?|INR)\s?([\d,]+)", text))
    if matches:
        if len(matches) == 1:
            return int(matches[0].group(1).replace(",", ""))
        # Several ₹ figures (e.g. balance + paid): prefer the one near
        # paid/amount wording; earliest wins ties. Never guess silently
        # between equals — the first is the receipt's headline figure.
        best, best_score = matches[0], -1
        for m in matches:
            window = text[max(0, m.start() - 40):m.end() + 40].lower()
            score = 1 if any(w in window for w in _PAID_CONTEXT) else 0
            if score > best_score:
                best, best_score = m, score
        return int(best.group(1).replace(",", ""))
    hindi = _hindi_words_amount(text)
    if hindi:
        return hindi
    m = re.search(r"\b([\d,]{3,})\b\s*(?:rupees|rs)?\s*(?:bhej|paid|pay|diye|diya)", text.lower())
    if m:
        return int(m.group(1).replace(",", ""))
    m = re.search(r"(?:paid|pay|bhej\w*|diye|diya|amount|राशि)[:\s]*(?:₹|Rs\.?)?\s?([\d,]{3,})", text.lower())
    if m:
        return int(m.group(1).replace(",", ""))
    return None


def extract_reference(text: str) -> str | None:
    m = re.search(r"\bUTR[:\s]*(\d{8,16})\b", text, re.IGNORECASE)
    if m:
        return m.group(1)
    m = re.search(r"(?:reference|ref|txn|transaction)(?:\s*(?:number|no\.?|id))?\s*(?:hai|:)?\s*(\d{8,16})",
                  text, re.IGNORECASE)
    if m:
        return m.group(1)
    m = re.search(r"\b(\d{12})\b", text)
    return m.group(1) if m else None


def extract_flat(text: str) -> str | None:
    # Winged flats: any wing letter, 2-4 digit numbers (A-204, D-1204).
    m = re.search(r"\b([A-Z])\s*[- ]\s*(\d{2,4})\b", text)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    low = text.lower()
    # "Tower 2, 1204" / "tower 2 flat 1204" -> bare number, wing resolved
    # (or asked about) by matching.
    m = re.search(r"\btower\s*\d+\s*[, ]\s*(?:flat\s*)?(\d{2,4})\b", low)
    if m:
        return m.group(1)
    m = re.search(r"\b(\d{2,4})\s*(?:wale|wala|number|no\.?)?\s*flat\b", low)
    if m:
        return m.group(1)  # bare flat number; matching resolves the wing
    m = re.search(r"\bflat\s*(?:number|no\.?)?\s*([a-z]?\s*-?\s*\d{2,4})\b", low)
    if m:
        return m.group(1).replace(" ", "").upper()
    return None


def extract_mode(text: str) -> str | None:
    low = text.lower()
    if "upi" in low or "gpay" in low or "phonepe" in low or "paytm" in low:
        return "upi"
    if "नकद" in text or "cash" in low:
        return "cash"
    # Word-boundary cheque detection: "please check, paid 5000" is a
    # request to verify, not a cheque payment.
    if re.search(r"\bcheque\b", low) or re.search(
            r"\bcheck\b\s*(?:se|diya|diye|bheja|bhej|deposit|payment)", low) \
            or "by check" in low:
        return "cheque"
    if "neft" in low or "imps" in low or "bank transfer" in low:
        return "bank_transfer"
    return None


def _safe_date(year: int, month: int, day: int,
               fallback: date) -> tuple[date, str]:
    """Build a date, or fall back — an impossible explicit date (31/02)
    must never crash a case."""
    try:
        return date(year, month, day), "explicit"
    except ValueError:
        return fallback, "received_at_invalid_explicit"


def extract_date(text: str, fallback: date) -> tuple[date, str]:
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if m:
        return _safe_date(int(m.group(3)), int(m.group(2)),
                          int(m.group(1)), fallback)
    m = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+" + _MONTH_RE + r"\s+(\d{4})", text)
    if m:
        return _safe_date(int(m.group(3)), _MONTHS[m.group(2).lower()],
                          int(m.group(1)), fallback)
    m = re.search(_MONTH_RE + r"\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})", text)
    if m:
        return _safe_date(int(m.group(3)), _MONTHS[m.group(1).lower()],
                          int(m.group(2)), fallback)
    return fallback, "received_at"


def extract_name_hint(text: str) -> str | None:
    m = re.search(r"(?:this is|i am|main|naam[:\s]*|from[:\s]*)\s*([A-Za-z\u0900-\u097F]+(?:\s+[A-Za-z\u0900-\u097F]+)?)",
                  text, re.IGNORECASE)
    if m:
        hint = m.group(1).strip()
        hint = re.split(r"\s+(?:bol|from|se|hu|hai)\b", hint, flags=re.IGNORECASE)[0]
        return hint
    return None


def extract_record(case: dict) -> dict:
    """One input case -> structured payment record (typed fields)."""
    text = case["text"]
    received = date.fromisoformat(case["received_at"][:10])
    pay_date, date_source = extract_date(text, received)
    return {
        "case_id": case["case_id"],
        "format": case["format"],
        "language": detect_language(text),
        "name_hint": extract_name_hint(text),
        "flat": extract_flat(text),
        "amount_inr": extract_amount(text),
        "date": pay_date.isoformat(),
        "date_source": date_source,
        "mode": extract_mode(text),
        "reference": extract_reference(text),
        "raw_text": text,
    }
