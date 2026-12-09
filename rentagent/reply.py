"""Tenant-language replies (English / Hinglish / Hindi).

Held replies are worded per guard flag — a disputing tenant never
receives duplicate wording. The provisional-settlement sentence is
localized and sits before the society sign-off. The month named in a
reply is the ledger's billing month (a January payment for December
dues is December rent), never a hardcoded month.
"""

from __future__ import annotations

_MONTHS_EN = ["January", "February", "March", "April", "May", "June",
              "July", "August", "September", "October", "November",
              "December"]
_MONTHS_HI = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून",
              "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]

_SIGN_OFFS = (" — Shree Heights Society", " — श्री हाइट्स सोसायटी")

_PROVISIONAL = {
    "english": ("Bank confirmation for your UTR is still pending; "
                "we will confirm once it reflects."),
    "hinglish": ("Aapke UTR ki bank confirmation abhi pending hai; "
                 "bank mein dikhte hi hum confirm kar denge."),
    "hindi": ("आपके UTR की बैंक पुष्टि अभी लंबित है; बैंक में दिखते ही "
              "हम पुष्टि कर देंगे।"),
}


def _month_name(language: str, record: dict,
                month_label: str | None) -> str:
    """Month name for the reply: the BILLING month when known.

    A payment made on 1 January for December dues is December rent;
    naming the payment month would mislabel it. The ledger's billing
    month (month_label) wins; the record date is only a fallback
    when no billing month is supplied.
    """
    month_num = None
    for raw in (month_label or "", (record or {}).get("date") or ""):
        try:
            month_num = int(raw[5:7])
        except (ValueError, IndexError):
            month_num = None
        if month_num is not None and 1 <= month_num <= 12:
            break
        month_num = None
    if month_num is None:
        month_num = 12
    if language == "hindi":
        return _MONTHS_HI[month_num - 1]
    return _MONTHS_EN[month_num - 1]


def _fmt(amount: int | None) -> str:
    return f"₹{amount:,}" if amount is not None else "₹—"


def _held_text(language: str, first: str, amount, ref: str,
               flags: list[str], outcome: str) -> str:
    """Held-reply wording chosen by the flag that held it."""
    if "settlement_mismatch" in flags or outcome == "settlement_mismatch_hold":
        texts = {
            "english": (f"Thank you, {first}. We received your payment "
                        f"details for {_fmt(amount)} (ref {ref}), but the "
                        "bank amount differs from the amount shared. We "
                        "are verifying it and will confirm shortly. "
                        "— Shree Heights Society"),
            "hinglish": (f"Dhanyavaad {first} ji. Aapke {_fmt(amount)} "
                         f"(ref {ref}) payment ki jaankari mil gayi hai, "
                         "lekin bank ki rakam aapki batayi rakam se alag "
                         "hai. Hum verify karke jald confirm karenge. "
                         "— Shree Heights Society"),
            "hindi": (f"धन्यवाद {first} जी। आपके {_fmt(amount)} "
                      f"(संदर्भ {ref}) भुगतान की जानकारी मिली है, लेकिन "
                      "बैंक की राशि आपके द्वारा बताई गई राशि से भिन्न है। "
                      "हम सत्यापन करके शीघ्र पुष्टि करेंगे। "
                      "— श्री हाइट्स सोसायटी"),
        }
    elif "duplicate_payment" in flags or outcome == "duplicate_hold":
        texts = {
            "english": (f"Thank you, {first}. We received your payment of "
                        f"{_fmt(amount)} (ref {ref}). It matches an earlier "
                        "entry, so our team is verifying it and will "
                        "confirm shortly. — Shree Heights Society"),
            "hinglish": (f"Dhanyavaad {first} ji. Aapka {_fmt(amount)} ka "
                         f"payment (ref {ref}) mil gaya hai. Yeh pehle ki "
                         "entry se milta hai, isliye hamari team verify "
                         "karke jald confirm karegi. "
                         "— Shree Heights Society"),
            "hindi": (f"धन्यवाद {first} जी। आपका {_fmt(amount)} का भुगतान "
                      f"(संदर्भ {ref}) मिला है। यह पिछली प्रविष्टि से मेल "
                      "खाता है, इसलिए हमारी टीम सत्यापन करके शीघ्र पुष्टि "
                      "करेगी। — श्री हाइट्स सोसायटी"),
        }
    elif "sender_mismatch" in flags:
        texts = {
            "english": (f"Thank you, {first}. We received your payment of "
                        f"{_fmt(amount)} (ref {ref}). The number this "
                        "message came from does not match the number on "
                        "your account, so our team is verifying it and "
                        "will confirm shortly. — Shree Heights Society"),
            "hinglish": (f"Dhanyavaad {first} ji. Aapka {_fmt(amount)} ka "
                         f"payment (ref {ref}) mil gaya hai. Jis number se "
                         "yeh message aaya hai woh aapke khaate ke number "
                         "se alag hai, isliye hamari team verify karke "
                         "jald confirm karegi. — Shree Heights Society"),
            "hindi": (f"धन्यवाद {first} जी। आपका {_fmt(amount)} का भुगतान "
                      f"(संदर्भ {ref}) मिला है। जिस नंबर से यह संदेश आया है "
                      "वह आपके खाते के नंबर से भिन्न है, इसलिए हमारी टीम "
                      "सत्यापन करके शीघ्र पुष्टि करेगी। "
                      "— श्री हाइट्स सोसायटी"),
        }
    elif "dispute_language" in flags:
        texts = {
            "english": (f"Thank you, {first}. We have noted your concern "
                        f"about the payment of {_fmt(amount)} (ref {ref}). "
                        "Our team will review it and respond shortly. "
                        "— Shree Heights Society"),
            "hinglish": (f"Dhanyavaad {first} ji. Aapki {_fmt(amount)} "
                         f"(ref {ref}) payment ko lekar chinta note kar li "
                         "gayi hai. Hamari team review karke jald jawab "
                         "degi. — Shree Heights Society"),
            "hindi": (f"धन्यवाद {first} जी। {_fmt(amount)} "
                      f"(संदर्भ {ref}) भुगतान को लेकर आपकी चिंता नोट कर "
                      "ली गई है। हमारी टीम समीक्षा करके शीघ्र उत्तर देगी। "
                      "— श्री हाइट्स सोसायटी"),
        }
    elif "amount_far_above_due" in flags:
        texts = {
            "english": (f"Thank you, {first}. We received {_fmt(amount)} "
                        f"(ref {ref}), which is higher than the dues on "
                        "your account. We are verifying it before "
                        "crediting and will confirm shortly. "
                        "— Shree Heights Society"),
            "hinglish": (f"Dhanyavaad {first} ji. Aapka {_fmt(amount)} "
                         f"(ref {ref}) payment mil gaya hai, jo aapke "
                         "khaate ki dues se zyada hai. Credit karne se "
                         "pehle hum verify karke jald confirm karenge. "
                         "— Shree Heights Society"),
            "hindi": (f"धन्यवाद {first} जी। आपका {_fmt(amount)} "
                      f"(संदर्भ {ref}) भुगतान मिला है, जो आपके खाते की "
                      "देय राशि से अधिक है। जमा करने से पहले हम सत्यापन "
                      "करके शीघ्र पुष्टि करेंगे। — श्री हाइट्स सोसायटी"),
        }
    else:
        texts = {
            "english": (f"Thank you, {first}. We received your payment of "
                        f"{_fmt(amount)} (ref {ref}). It is under review "
                        "and our team will confirm shortly. "
                        "— Shree Heights Society"),
            "hinglish": (f"Dhanyavaad {first} ji. Aapka {_fmt(amount)} ka "
                         f"payment (ref {ref}) mil gaya hai. Yeh review "
                         "mein hai aur hamari team jald confirm karegi. "
                         "— Shree Heights Society"),
            "hindi": (f"धन्यवाद {first} जी। आपका {_fmt(amount)} का भुगतान "
                      f"(संदर्भ {ref}) मिला है। यह समीक्षा में है और "
                      "हमारी टीम शीघ्र पुष्टि करेगी। — श्री हाइट्स सोसायटी"),
        }
    return texts[language]


def _with_provisional(text: str, language: str) -> str:
    """Insert the localized provisional sentence before the sign-off."""
    sentence = _PROVISIONAL[language]
    for sign_off in _SIGN_OFFS:
        if text.endswith(sign_off):
            return text[: -len(sign_off)] + " " + sentence + sign_off
    return text + " " + sentence


def _safe_language(language: str | None, fallback: str | None) -> str:
    """Only english/hinglish/hindi have reply texts; anything else in
    a ledger must degrade to a known language, never KeyError.
    Casing/whitespace in the ledger ("Hindi", " ENGLISH ") is
    normalized so the tenant still gets their language."""
    normalized = (language or "").strip().lower()
    if normalized in _PROVISIONAL:
        return normalized
    normalized_fallback = (fallback or "").strip().lower()
    return (normalized_fallback if normalized_fallback in _PROVISIONAL
            else "english")


def compose_reply(record: dict, tenant: dict | None, rule: dict,
                  guard: dict, month_label: str | None = None,
                  settlement: str | None = None) -> dict:
    """Return {language, text, status} — status: sent | held_for_review | ask."""
    language = _safe_language((tenant or {}).get("language"),
                              record.get("language"))
    name = (tenant or {}).get("name", "")
    first = name.split()[0] if name else ""
    amount = record.get("amount_inr")
    ref = record.get("reference") or "—"
    mode = (record.get("mode") or "payment").upper()
    balance = rule["balance_after_inr"]
    outcome = rule["outcome"]

    if outcome == "needs_clarification":
        texts = {
            "english": ("Thank you for the update. The payment date in "
                        "your message does not look valid — could you "
                        "please confirm the correct date you paid, so "
                        "we can credit the right account?"),
            "hinglish": ("Payment ki jaankari ke liye dhanyavaad. Aapke "
                         "message mein di gayi payment date sahi nahi lag "
                         "rahi — kripya sahi date bata dijiye, taaki hum "
                         "sahi khaate mein entry kar saken."),
            "hindi": ("जानकारी के लिए धन्यवाद। आपके संदेश में दी गई भुगतान "
                      "तिथि सही नहीं लग रही — कृपया सही तिथि बता दीजिए, "
                      "ताकि हम सही खाते में प्रविष्टि कर सकें।"),
        }
        return {"language": language, "text": texts[language], "status": "ask"}

    if outcome == "ask_amount" or tenant is None:
        texts = {
            "english": ("Thank you for the update. Could you please share your "
                        "flat number and the amount paid, so we can credit the "
                        "right account?"),
            "hinglish": ("Payment ki jaankari ke liye dhanyavaad. Kripya apna "
                         "flat number aur bheji gayi rakam bata dijiye, taaki hum "
                         "sahi khaate mein entry kar saken."),
            "hindi": ("जानकारी के लिए धन्यवाद। कृपया अपना फ्लैट नंबर और भेजी गई "
                      "राशि बता दीजिए, ताकि हम सही खाते में प्रविष्टि कर सकें।"),
        }
        return {"language": language, "text": texts[language], "status": "ask"}

    if guard["decision"] == "held_for_review":
        flags = list(guard.get("flags") or []) + list(rule.get("flags") or [])
        return {"language": language,
                "text": _held_text(language, first, amount, ref, flags,
                                   outcome),
                "status": "held_for_review"}

    month = _month_name(language, record, month_label)
    if outcome == "partial":
        texts = {
            "english": (f"Thank you, {first}. We received {_fmt(amount)} towards "
                        f"{month} rent + maintenance. A balance of {_fmt(balance)} "
                        "remains — please clear it soon. — Shree Heights Society"),
            "hinglish": (f"Dhanyavaad {first} ji. {_fmt(amount)} mil gaye hain "
                         f"({month} rent + maintenance). {_fmt(balance)} abhi baki "
                         "hai, kripya jald jama kar dein. — Shree Heights Society"),
            "hindi": (f"धन्यवाद {first} जी। हमें {_fmt(amount)} प्राप्त हुए हैं। "
                      f"{month} का शेष {_fmt(balance)} बाकी है, कृपया जल्द जमा "
                      "करें। — श्री हाइट्स सोसायटी"),
        }
    elif outcome == "paid_with_credit":
        credit = rule["credit_after_inr"]
        texts = {
            "english": (f"Thank you, {first}. We received {_fmt(amount)} via "
                        f"{mode} (ref {ref}) for {month}. Your balance is ₹0 and "
                        f"{_fmt(credit)} is credited to next month. "
                        "— Shree Heights Society"),
            "hinglish": (f"Dhanyavaad {first} ji. {_fmt(amount)} mil gaye hain "
                         f"({month}, {mode}, ref {ref}). Balance ₹0 hai aur "
                         f"{_fmt(credit)} agle mahine ke liye credit ho gaya hai. "
                         "— Shree Heights Society"),
            "hindi": (f"धन्यवाद {first} जी। {_fmt(amount)} प्राप्त हुए "
                      f"({month}, {mode}, संदर्भ {ref})। शेष ₹0 है और "
                      f"{_fmt(credit)} अगले महीने के लिए जमा हो गया है। "
                      "— श्री हाइट्स सोसायटी"),
        }
    else:  # paid
        late_note = ""
        if rule.get("late_fee_inr"):
            late_note = {
                "english": f" (includes ₹{rule['late_fee_inr']} late fee)",
                "hinglish": f" (₹{rule['late_fee_inr']} late fee sahit)",
                "hindi": f" (₹{rule['late_fee_inr']} विलंब शुल्क सहित)",
            }[language]
        texts = {
            "english": (f"Thank you, {first}. We received {_fmt(amount)} via "
                        f"{mode} (ref {ref}) for {month} rent + maintenance"
                        f"{late_note}. Your balance is now ₹0. "
                        "— Shree Heights Society"),
            "hinglish": (f"Dhanyavaad {first} ji. Aapke {_fmt(amount)} mil gaye "
                         f"hain ({month} rent + maintenance, {mode}, ref {ref})"
                         f"{late_note}. Ab aapka balance ₹0 hai. "
                         "— Shree Heights Society"),
            "hindi": (f"धन्यवाद {first} जी। आपके {_fmt(amount)} प्राप्त हुए "
                      f"({month} किराया + रखरखाव, {mode}, संदर्भ {ref})"
                      f"{late_note}। अब आपका शेष ₹0 है। — श्री हाइट्स सोसायटी"),
        }
    text = texts[language]
    if settlement == "provisional":
        text = _with_provisional(text, language)
    return {"language": language, "text": text, "status": "sent"}


def compose_reminder(tenant: dict, month_label: str = "2026-12") -> dict:
    """Due-date reminder draft for an unpaid tenant.

    Drafts are held for the manager to send — the agent never
    auto-sends reminders.
    """
    language = _safe_language(tenant.get("language"), "english")
    first = (tenant.get("name") or "").split()[0] if tenant.get("name") else ""
    balance = tenant.get("balance_due_inr", 0)
    month = _month_name(language, {"date": f"{month_label}-01"}, month_label)
    texts = {
        "english": (f"Hello {first}, this is a gentle reminder that "
                    f"{_fmt(balance)} towards {month} rent + maintenance "
                    f"for flat {tenant.get('flat', '')} is still due. "
                    "Please pay at your earliest convenience. "
                    "— Shree Heights Society"),
        "hinglish": (f"Namaste {first} ji, ek chhota sa reminder — flat "
                     f"{tenant.get('flat', '')} ka {month} rent + "
                     f"maintenance {_fmt(balance)} abhi baki hai. Kripya "
                     "jald jama kar dein. — Shree Heights Society"),
        "hindi": (f"नमस्ते {first} जी, एक छोटा सा स्मरण — फ्लैट "
                  f"{tenant.get('flat', '')} का {month} किराया + रखरखाव "
                  f"{_fmt(balance)} अभी बाकी है। कृपया जल्द जमा करें। "
                  "— श्री हाइट्स सोसायटी"),
    }
    return {"tenant_id": tenant.get("tenant_id"),
            "flat": tenant.get("flat"),
            "language": language,
            "text": texts[language],
            "balance_due_inr": balance,
            "status": "draft_held_for_manager_send"}
