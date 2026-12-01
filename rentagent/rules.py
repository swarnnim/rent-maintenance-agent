"""Business rules + guard for rent/maintenance collection.

Rules (ledger-configured): due day 5, grace 2 days, late fee ₹200.
Outcomes: paid, paid_with_credit (overpayment), partial (balance
carried), duplicate_hold (reference already recorded), late fee added
when payment lands after the grace window.

Guard: an outgoing reply is HELD for human review when flagged —
duplicate payment, dispute language, or a wildly over-due amount.
Held replies are drafted but not sent; the ledger is not credited for
duplicates.
"""

from __future__ import annotations

from datetime import date

_DISPUTE_WORDS = ["galat", "wrong", "dispute", "nahi diya", "not paid",
                  "fraud", "shikayat", "complaint"]


def apply_rules(record: dict, tenant: dict, ledger: dict) -> dict:
    """Decide the rule outcome for a matched payment. No ledger mutation here."""
    amount = record.get("amount_inr")
    pay_date = date.fromisoformat(record["date"])
    due_total = tenant["balance_due_inr"]  # includes any carried balance
    reference = record.get("reference")

    known_refs = {p.get("reference") for p in tenant.get("payments", [])}
    same_day_same_amount = any(
        p.get("amount_inr") == amount and p.get("date") == record["date"]
        for p in tenant.get("payments", []))
    if (reference and reference in known_refs) or same_day_same_amount:
        return {
            "outcome": "duplicate_hold",
            "late_fee_inr": 0,
            "balance_after_inr": due_total,
            "credit_after_inr": tenant.get("credit_inr", 0),
            "flags": ["duplicate_payment"],
            "note": "Reference/amount already recorded for this tenant; "
                    "held for human verification, ledger unchanged.",
        }

    if amount is None:
        return {
            "outcome": "ask_amount",
            "late_fee_inr": 0,
            "balance_after_inr": due_total,
            "credit_after_inr": tenant.get("credit_inr", 0),
            "flags": ["missing_amount"],
            "note": "No amount could be extracted; ask the tenant.",
        }

    due_day = ledger.get("due_day", 5)
    grace = ledger.get("grace_days", 2)
    late_fee = ledger.get("late_fee_inr", 200) if pay_date.day > due_day + grace else 0
    effective_due = due_total + late_fee

    flags = []
    if late_fee:
        flags.append("late_payment")
    low = record["raw_text"].lower()
    if any(w in low for w in _DISPUTE_WORDS):
        flags.append("dispute_language")
    if amount > effective_due * 1.5 and effective_due > 0:
        flags.append("amount_far_above_due")

    if amount < effective_due:
        return {
            "outcome": "partial",
            "late_fee_inr": late_fee,
            "balance_after_inr": effective_due - amount,
            "credit_after_inr": tenant.get("credit_inr", 0),
            "flags": flags,
            "note": f"Partial payment: ₹{amount} of ₹{effective_due}; "
                    f"₹{effective_due - amount} carried forward.",
        }
    if amount > effective_due:
        return {
            "outcome": "paid_with_credit",
            "late_fee_inr": late_fee,
            "balance_after_inr": 0,
            "credit_after_inr": tenant.get("credit_inr", 0) + (amount - effective_due),
            "flags": flags,
            "note": f"Overpayment: ₹{amount - effective_due} credited to next month.",
        }
    return {
        "outcome": "paid",
        "late_fee_inr": late_fee,
        "balance_after_inr": 0,
        "credit_after_inr": tenant.get("credit_inr", 0),
        "flags": flags,
        "note": "Full payment received" + (f" (includes ₹{late_fee} late fee)." if late_fee else "."),
    }


_HOLD_FLAGS = {"duplicate_payment", "dispute_language", "amount_far_above_due"}


def guard_check(rule: dict) -> dict:
    """Decide whether the reply may be sent or must be held for a human."""
    held = [f for f in rule.get("flags", []) if f in _HOLD_FLAGS]
    if rule["outcome"] == "duplicate_hold" or held:
        return {
            "decision": "held_for_review",
            "flags": held or rule.get("flags", []),
            "reason": "Flagged by guard: " + ", ".join(held or rule.get("flags", [])),
        }
    return {"decision": "send", "flags": rule.get("flags", []),
            "reason": "No guard flags; reply may be sent."}
