"""Tenant-language replies (English / Hinglish / Hindi)."""

from __future__ import annotations

_MONTH_NAMES = {
    "english": "December", "hinglish": "December", "hindi": "दिसंबर",
}


def _fmt(amount: int | None) -> str:
    return f"₹{amount:,}" if amount is not None else "₹—"


def compose_reply(record: dict, tenant: dict | None, rule: dict,
                  guard: dict, month_label: str = "2026-12") -> dict:
    """Return {language, text, status} — status: sent | held_for_review | ask."""
    language = (tenant or {}).get("language") or record["language"]
    name = (tenant or {}).get("name", "")
    first = name.split()[0] if name else ""
    amount = record.get("amount_inr")
    ref = record.get("reference") or "—"
    mode = (record.get("mode") or "payment").upper()
    balance = rule["balance_after_inr"]
    outcome = rule["outcome"]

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
        texts = {
            "english": (f"Thank you, {first}. We received your payment of "
                        f"{_fmt(amount)} (ref {ref}). It matches an earlier "
                        "entry, so our team is verifying it and will confirm "
                        "shortly. — Shree Heights Society"),
            "hinglish": (f"Dhanyavaad {first} ji. Aapka {_fmt(amount)} ka payment "
                         f"(ref {ref}) mil gaya hai. Yeh pehle ki entry se milta "
                         "hai, isliye hamari team verify karke jald confirm "
                         "karegi. — Shree Heights Society"),
            "hindi": (f"धन्यवाद {first} जी। आपका {_fmt(amount)} का भुगतान "
                      f"(संदर्भ {ref}) मिला है। यह पिछली प्रविष्टि से मेल खाता "
                      "है, इसलिए हमारी टीम सत्यापन करके शीघ्र पुष्टि करेगी। "
                      "— श्री हाइट्स सोसायटी"),
        }
        return {"language": language, "text": texts[language],
                "status": "held_for_review"}

    month = _MONTH_NAMES[language]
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
    return {"language": language, "text": texts[language], "status": "sent"}
