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
    # Word-boundary matching: substring hits misfire on English
    # ("hai" in "chair", "hu" in "Thursday").
    hits = sum(1 for m in _HINGLISH_MARKERS
               if re.search(r"\b" + re.escape(m) + r"\b", low))
    return "hinglish" if hits >= 2 else "english"


_MULTIPLIERS = {"hazar": 1000, "hazaar": 1000, "lakh": 100000, "sau": 100}

# Hindi-word amounts are only trusted in a payment context: without
# one, "paanch sau log aaye" (500 people came) or "saadhe teen baje"
# (at 3:30) would corrupt the record. Stems match by substring so
# bheja/bhejo/bhej all count.
_PAYMENT_CONTEXT_WORDS = (
    "bhej", "diye", "diya", "paid", "pay", "payment", "amount",
    "rakam", "paise", "paisa", "rent", "maintenance", "jama",
    "transfer", "deposit", "kiraya", "rupaye", "rupees",
)


def _hindi_phrase_value(phrase: list[str]) -> int | None:
    """Value of one contiguous number-word phrase, or None.

    A multiplier (lakh/hazar/sau) must appear; 'saadhe' adds half the
    next multiplier ('saadhe baarah hazar' -> 12500). A trailing
    number inside the same phrase is a remainder ('... hazar
    paanch' -> +5) — contiguity is what makes that safe.
    """
    total = 0
    current: int | None = None
    half = False
    found = False
    for tok in phrase:
        if tok in ("saadhe", "sade"):
            half = True
        elif tok in _HINDI_NUMBERS:
            current = _HINDI_NUMBERS[tok]
        elif tok in _MULTIPLIERS and current is not None:
            mult = _MULTIPLIERS[tok]
            total += current * mult + (mult // 2 if half else 0)
            current, half, found = None, False, True
    if current is not None and found:
        total += current
    return total if found and total > 0 else None


def _hindi_words_amount(text: str) -> int | None:
    """Parse amounts like 'barah hazar paanch sau' -> 12500.

    Only a CONTIGUOUS run of number/multiplier/'saadhe' tokens can be
    an amount, and only when the message carries payment context.
    Any other word breaks the phrase, so "das hazar bhej diye, ek
    receipt bhej do" stays 10000 (the stray 'ek'/'do' never add on)
    and "saadhe teen baje" (3:30) is a time, not money.
    """
    low = text.lower()
    if not any(w in low for w in _PAYMENT_CONTEXT_WORDS):
        return None
    tokens = re.findall(r"[a-z]+", low)
    phrase: list[str] = []
    for tok in tokens + [None]:  # sentinel flushes the last phrase
        if tok is not None and (tok in _HINDI_NUMBERS
                                or tok in _MULTIPLIERS
                                or tok in ("saadhe", "sade")):
            phrase.append(tok)
            continue
        if phrase:
            value = _hindi_phrase_value(phrase)
            if value is not None:
                return value
            phrase = []
    return None


_PAID_CONTEXT = ("राशि", "amount", "paid", "received", "जमा", "प्राप्त",
                 "payment successful", "भुगतान")


def _parse_money(raw: str) -> int | None:
    """Digit string (commas/paise allowed) -> whole rupees, or None.

    Never raises: a malformed capture must degrade to "no amount",
    not crash the case. Paise round half-up, never truncate.
    """
    from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
    cleaned = raw.replace(",", "").strip()
    if not cleaned or not cleaned[0].isdigit():
        return None
    try:
        return int(Decimal(cleaned).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP))
    except InvalidOperation:
        return None


def _amount_candidate_ok(raw: str, flat_digits: str | None) -> int | None:
    """Parse a bare-number amount candidate, rejecting impostors.

    11+ digit runs are UTRs/phone numbers, never rent amounts; a
    number equal to the flat number ("flat 204 paid") is the flat,
    not money.
    """
    digits = raw.replace(",", "").split(".")[0]
    if len(digits) >= 11:
        return None
    if flat_digits and digits == flat_digits:
        return None
    return _parse_money(raw)


_DATE_SCRUB_RES = [
    re.compile(r"\d{4}-\d{1,2}-\d{1,2}"),
    re.compile(r"\d{1,2}[/.\-]\d{1,2}[/.\-]\d{4}"),
    re.compile(r"\d{1,2}(?:st|nd|rd|th)?[-\s]+"
               r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
               r"[a-z]*[-\s,]+\d{4}", re.IGNORECASE),
    re.compile(r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
               r"[a-z]*\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}",
               re.IGNORECASE),
]


def extract_amount(text: str) -> int | None:
    # Currency-anchored figures: ₹/Rs/INR in any case, any spacing.
    # The capture must start with a digit, so "paid in INR, 10700"
    # can never capture a comma-only group and crash int().
    matches = []
    for m in re.finditer(r"(?:₹|\brs\.?|\binr\b)\s*"
                         r"(\d[\d,]*(?:\.\d{1,2})?)", text, re.IGNORECASE):
        value = _amount_candidate_ok(m.group(1), None)
        if value is not None:
            matches.append((m, value))
    if matches:
        if len(matches) == 1:
            return matches[0][1]
        # Several ₹ figures (e.g. balance + paid): prefer the one near
        # paid/amount wording; earliest wins ties. Never guess silently
        # between equals — the first is the receipt's headline figure.
        best, best_score = matches[0], -1
        for m, value in matches:
            window = text[max(0, m.start() - 40):m.end() + 40].lower()
            score = 1 if any(w in window for w in _PAID_CONTEXT) else 0
            if score > best_score:
                best, best_score = (m, value), score
        return best[1]
    hindi = _hindi_words_amount(text)
    if hindi:
        return hindi
    # Bare-number fallbacks run on scrubbed text: dates and the
    # payment reference are masked out so their digits can never be
    # mistaken for the amount, and flat numbers are rejected.
    scrubbed = text.lower()
    for pattern in _DATE_SCRUB_RES:
        scrubbed = pattern.sub(" ", scrubbed)
    reference = extract_reference(text)
    if reference:
        scrubbed = scrubbed.replace(reference.lower(), " ")
    flat = extract_flat(text)
    flat_digits = re.sub(r"\D", "", flat) if flat else None
    for pattern in (
            r"\b(\d[\d,]{2,}(?:\.\d{1,2})?)\s*(?:rupees|rs\.?|inr)?\s*"
            r"(?:bhej|paid|pay|diye|diya|bheja)",
            r"(?:paid|pay|bhej\w*|diye|diya|amount|राशि|inr|rs\.?|₹)"
            r"[^0-9]{0,12}?(\d[\d,]{2,}(?:\.\d{1,2})?)"):
        for m in re.finditer(pattern, scrubbed):
            value = _amount_candidate_ok(m.group(1), flat_digits)
            if value is not None:
                return value
    return None


_PHONE_CONTEXT = ("phone", "call", "mobile", "contact", "whatsapp",
                  "mob.", "number par", "number pe")


def extract_reference(text: str) -> str | None:
    """Payment reference (UTR / txn id), alphanumeric-capable.

    Labelled references may be alphanumeric (bank UTRs like
    HDFC1234567890AB); a label match must contain a digit so
    "UTR successful" never becomes a reference. A bare 12-digit
    number counts only when it is not phone-shaped (91 + Indian
    mobile) and not in phone context ("call me on ...").
    """
    for pattern in (
            r"\bUTR[:\s]*([A-Za-z0-9]{8,22})\b",
            r"(?:reference|ref|txn|transaction)"
            r"(?:\s*(?:number|no\.?|id))?\s*(?:hai|:|is)?\s*"
            r"([A-Za-z0-9]{8,22})\b"):
        m = re.search(pattern, text, re.IGNORECASE)
        if m and any(ch.isdigit() for ch in m.group(1)):
            return m.group(1)
    for m in re.finditer(r"\b(\d{12})\b", text):
        candidate = m.group(1)
        if re.fullmatch(r"91[6-9]\d{9}", candidate):
            continue  # 91 + 10-digit Indian mobile: a phone number
        window = text[max(0, m.start() - 25):m.start()].lower()
        if any(w in window for w in _PHONE_CONTEXT):
            continue
        return candidate
    return None


def extract_flat(text: str) -> str | None:
    # Hyphenated winged flats, any case (tenants write "b-101").
    m = re.search(r"\b([A-Za-z])\s*-\s*(\d{2,4})\b", text)
    if m:
        return f"{m.group(1).upper()}-{m.group(2)}"
    # No-separator winged flats ("B101", "A305").
    m = re.search(r"\b([A-Za-z])(\d{3,4})\b", text)
    if m:
        return f"{m.group(1).upper()}-{m.group(2)}"
    # Space-separated wing ("B 101"): uppercase wing only, and never
    # the article "A" or pronoun "I" — "I paid a 5000 advance" must
    # not become flat A-5000. Year-shaped numbers are dates, not flats.
    m = re.search(r"\b([B-HJ-Z])\s+(\d{2,4})\b", text)
    if m and not (len(m.group(2)) == 4
                  and 1900 <= int(m.group(2)) <= 2099):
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
    m = re.search(r"\bflat\s*(?:number|no\.?)?\s*(?:hai|is|:)?\s*"
                  r"([a-z]?\s*-?\s*\d{2,4})\b", low)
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
    """Explicit payment date in any common format, else received date.

    Accepts ISO (2026-12-03), d/m/Y and d-m-Y and d.m.Y, and
    month-name forms in any case with space or hyphen separators
    ("03-Dec-2026", "3 december 2026", "DECEMBER 3, 2026"). A missed
    explicit date silently becomes the received date and can invent
    a late fee, so the format net is deliberately wide.
    """
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if m:
        return _safe_date(int(m.group(1)), int(m.group(2)),
                          int(m.group(3)), fallback)
    m = re.search(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})", text)
    if m:
        return _safe_date(int(m.group(3)), int(m.group(2)),
                          int(m.group(1)), fallback)
    m = re.search(r"(\d{1,2})(?:st|nd|rd|th)?[-\s]+" + _MONTH_RE
                  + r"[-\s,]+(\d{4})", text, re.IGNORECASE)
    if m:
        return _safe_date(int(m.group(3)), _MONTHS[m.group(2).lower()],
                          int(m.group(1)), fallback)
    m = re.search(_MONTH_RE + r"[-\s]+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})",
                  text, re.IGNORECASE)
    if m:
        return _safe_date(int(m.group(3)), _MONTHS[m.group(1).lower()],
                          int(m.group(2)), fallback)
    return fallback, "received_at"


def extract_name_hint(text: str) -> str | None:
    # Word boundaries matter: without them "main" matches inside
    # "maintenance" and yields the garbage hint "tenance via".
    m = re.search(r"\b(?:this is|i am|main|naam|from)\b[:\s]*([A-Za-z\u0900-\u097F]+(?:\s+[A-Za-z\u0900-\u097F]+)?)",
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
        "received_date": received.isoformat(),
        "mode": extract_mode(text),
        "reference": extract_reference(text),
        "raw_text": text,
    }
