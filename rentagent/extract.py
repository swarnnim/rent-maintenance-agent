"""Structured extraction from tenant payment inputs (3 formats, 2+ languages).

Formats: WhatsApp text, voice-note transcript, receipt/screenshot OCR
text. Languages: English, Hinglish (Roman Hindi), Hindi (Devanagari).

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
    "das": 10, "gyarah": 11, "barah": 12, "terah": 13, "chaudah": 14,
    "pandrah": 15, "solah": 16, "satrah": 17, "atharah": 18,
    "unnis": 19, "bees": 20, "pachees": 25, "tees": 30, "chaalis": 40,
    "pachaas": 50, "saath": 60, "sattar": 70, "assi": 80, "nabbe": 90,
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


def _hindi_words_amount(text: str) -> int | None:
    """Parse amounts like 'barah hazar paanch sau' -> 12500."""
    low = " " + re.sub(r"[^a-z ]", " ", text.lower()) + " "
    m = re.search(
        r"\b([a-z]+)\s+(hazar|hazaar|lakh)\b(?:\s+([a-z]+)\s+(sau))?"
        r"(?:\s+([a-z]+))?\b", low)
    if not m or m.group(1) not in _HINDI_NUMBERS:
        return None
    total = _HINDI_NUMBERS[m.group(1)] * (1000 if m.group(2).startswith("h") else 100000)
    if m.group(3) and m.group(3) in _HINDI_NUMBERS:
        total += _HINDI_NUMBERS[m.group(3)] * 100
    if m.group(5) and m.group(5) in _HINDI_NUMBERS:
        total += _HINDI_NUMBERS[m.group(5)]
    return total


def extract_amount(text: str) -> int | None:
    m = re.search(r"(?:₹|Rs\.?|INR)\s?([\d,]+)", text)
    if m:
        return int(m.group(1).replace(",", ""))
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
    m = re.search(r"\b([A-C])\s*[- ]\s*(\d{3})\b", text)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    m = re.search(r"\b(\d{3})\s*(?:wale|wala|number|no\.?)?\s*flat\b", text.lower())
    if m:
        return m.group(1)  # bare flat number; matching resolves the wing
    m = re.search(r"\bflat\s*(?:number|no\.?)?\s*([A-C]?\s*-?\s*\d{3})\b", text.lower())
    if m:
        return m.group(1).replace(" ", "").upper()
    return None


def extract_mode(text: str) -> str | None:
    low = text.lower()
    if "upi" in low or "gpay" in low or "phonepe" in low or "paytm" in low:
        return "upi"
    if "नकद" in text or "cash" in low:
        return "cash"
    if "cheque" in low or "check" in low:
        return "cheque"
    if "neft" in low or "imps" in low or "bank transfer" in low:
        return "bank_transfer"
    return None


def extract_date(text: str, fallback: date) -> tuple[date, str]:
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if m:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1))), "explicit"
    m = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+" + _MONTH_RE + r"\s+(\d{4})", text)
    if m:
        return date(int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1))), "explicit"
    m = re.search(_MONTH_RE + r"\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})", text)
    if m:
        return date(int(m.group(3)), _MONTHS[m.group(1).lower()], int(m.group(2))), "explicit"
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
