"""Business rules + guard for rent/maintenance collection.

Rules (ledger-configured): due day 5, grace 2 days, late fee ₹200.
Outcomes: paid, paid_with_credit (overpayment), partial (balance
carried), duplicate_hold (reference already recorded), late fee added
when payment lands after the billing month's grace deadline. The fee
is charged once per tenant per billing month: a late partial followed
by a late remainder pays it once, and a payment on the 1st of the
next month for last month's dues is still late.

Guard: an outgoing reply is HELD for human review when flagged —
duplicate payment, dispute language, a wildly over-due amount, or a
WhatsApp sender that does not match the tenant's phone on file.
Held replies are drafted but not sent, and a held case NEVER mutates
the ledger: money moves only after a human confirms (enforced in
agent.process_case, which credits only guard-cleared outcomes). A
payment reference (UTR) recorded for any tenant can never credit
another — the duplicate check is global across tenants.

Duplicate heuristic, stated plainly: a repeated reference always
holds. A same-day, same-amount repeat holds ONLY when it carries no
distinct reference — a second legitimate payment with its own new
UTR/reference is credited normally, while a reference-less repeat
(cash re-sent, screenshot re-shared) stays held for a human, because
nothing distinguishes it from a duplicate submission.

Late-fee date: the bank statement date when settlement is
reconciled-confirmed; else the tenant-claimed explicit date only
when within ±3 days of when the message was received; else the
received date, flagged. A tenant cannot backdate their way out of
a late fee, and an impossible explicit date (31/02) is never
silently replaced — agent.process_case asks for clarification.

Month rollover: rollover_month() opens the next billing month —
each tenant's new dues are carried balance + rent + maintenance,
with any credit_inr (overpayment) applied against them first.
"""

from __future__ import annotations

import calendar
from datetime import date

_DISPUTE_WORDS = ["galat", "wrong", "dispute", "nahi diya", "not paid",
                  "fraud", "shikayat", "complaint"]


def _billing_deadline(ledger: dict, pay_date: date) -> tuple[date, str]:
    """Grace deadline for the ledger's billing month (year-month aware).

    Falls back to the payment's own month when the ledger carries no
    billing month. The deadline day is capped at the month's last day.
    """
    due_day = ledger.get("due_day", 5)
    grace = ledger.get("grace_days", 2)
    month_label = ledger.get("month") or pay_date.strftime("%Y-%m")
    year, month = (int(part) for part in month_label.split("-")[:2])
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(due_day + grace, last_day)), month_label


def effective_payment_date(record: dict,
                           reconciliation: dict | None = None
                           ) -> tuple[date, str, list[str]]:
    """Date that decides the late fee. Returns (date, source, flags).

    - reconciled-confirmed: the bank statement date (the bank's
      word beats the tenant's claim);
    - else a tenant-claimed explicit date only within ±3 days of
      received_at (a screenshot sent days later is plausible; a
      month-old claim is not);
    - else the received date, flagged claimed_date_out_of_window.
    Records without received-date metadata (unit-test fixtures)
    keep the legacy behavior: the record date decides.
    """
    claimed = date.fromisoformat(record["date"])
    received_raw = record.get("received_date") or record.get("received_at")
    received = None
    if received_raw:
        try:
            received = date.fromisoformat(str(received_raw)[:10])
        except ValueError:
            received = None
    if reconciliation and reconciliation.get("settlement") == "confirmed":
        bank_raw = reconciliation.get("bank_date")
        if bank_raw:
            try:
                return date.fromisoformat(str(bank_raw)[:10]), "statement", []
            except ValueError:
                pass  # unparseable bank date: fall through to claim rules
    if record.get("date_source") in ("explicit", "sie_entity"):
        if received is None:
            return claimed, "claimed", []
        if abs((claimed - received).days) <= 3:
            return claimed, "claimed", []
        return received, "received_at", ["claimed_date_out_of_window"]
    return claimed, record.get("date_source") or "received_at", []


def apply_rules(record: dict, tenant: dict, ledger: dict,
                reconciliation: dict | None = None) -> dict:
    """Decide the rule outcome for a matched payment. No ledger mutation here."""
    amount = record.get("amount_inr")
    pay_date, pay_date_source, date_flags = effective_payment_date(
        record, reconciliation)
    due_total = tenant["balance_due_inr"]  # includes any carried balance
    reference = record.get("reference")

    known_refs = {p.get("reference") for p in tenant.get("payments", [])}
    same_day_same_amount = any(
        p.get("amount_inr") == amount and p.get("date") == record["date"]
        for p in tenant.get("payments", []))
    # A distinct reference is a distinct bank credit: the same-day /
    # same-amount heuristic must not hold a legitimate second payment
    # that carries its own new reference. Reference-less repeats
    # stay held (see module docstring).
    distinct_reference = bool(reference) and reference not in known_refs
    if (reference and reference in known_refs) or (
            same_day_same_amount and not distinct_reference):
        return {
            "outcome": "duplicate_hold",
            "late_fee_inr": 0,
            "late_fee_month": None,
            "balance_after_inr": due_total,
            "credit_after_inr": tenant.get("credit_inr", 0),
            "flags": ["duplicate_payment"],
            "note": "Reference/amount already recorded for this tenant; "
                    "held for human verification, ledger unchanged.",
        }
    if reference:
        # A UTR is one bank credit: once it is recorded for ANY tenant
        # it can never credit another. A cross-tenant replay (tenant B
        # quoting tenant A's UTR) is held, never confirmed twice.
        owner = next(
            (t["tenant_id"] for t in ledger.get("tenants", [])
             if t["tenant_id"] != tenant["tenant_id"]
             and reference in {p.get("reference")
                               for p in t.get("payments", [])}),
            None)
        if owner is not None:
            return {
                "outcome": "duplicate_hold",
                "late_fee_inr": 0,
                "late_fee_month": None,
                "balance_after_inr": due_total,
                "credit_after_inr": tenant.get("credit_inr", 0),
                "flags": ["duplicate_payment"],
                "note": f"Reference already recorded for another tenant "
                        f"({owner}); one UTR is one bank credit — held "
                        "for human verification, ledger unchanged.",
            }

    if amount is None or amount <= 0:
        # A zero/negative "payment" is not money: never record it as a
        # partial (which would also consume the once-per-month late
        # fee and inflate the balance). Ask instead.
        return {
            "outcome": "ask_amount",
            "late_fee_inr": 0,
            "late_fee_month": None,
            "balance_after_inr": due_total,
            "credit_after_inr": tenant.get("credit_inr", 0),
            "flags": ["missing_amount" if amount is None
                      else "invalid_amount"],
            "note": ("No amount could be extracted; ask the tenant."
                     if amount is None else
                     "Non-positive amount; ask the tenant to confirm."),
        }

    deadline, billing_month = _billing_deadline(ledger, pay_date)
    already_charged = tenant.get("late_fee_charged_for") == billing_month
    # A late fee punishes late payment of money owed; with nothing
    # owed (advance/extra payments) there is nothing to be late on.
    late_fee = (ledger.get("late_fee_inr", 200)
                if pay_date > deadline and not already_charged
                and due_total > 0 else 0)
    late_fee_month = billing_month if late_fee else None
    effective_due = due_total + late_fee

    flags = list(date_flags)
    if late_fee:
        flags.append("late_payment")
    low = record["raw_text"].lower()
    if any(w in low for w in _DISPUTE_WORDS):
        flags.append("dispute_language")
    # Far-above-due guard: threshold is 1.5x the larger of what is
    # owed now and one month's dues, so a typo'd ₹100,000 against a
    # ₹0 balance is held, while paying a small remainder plus next
    # month in advance is not.
    monthly_due = tenant.get("rent_inr", 0) + tenant.get("maintenance_inr", 0)
    if amount > max(effective_due, monthly_due) * 1.5:
        flags.append("amount_far_above_due")

    if amount < effective_due:
        return {
            "outcome": "partial",
            "late_fee_inr": late_fee,
            "late_fee_month": late_fee_month,
            "balance_after_inr": effective_due - amount,
            "credit_after_inr": tenant.get("credit_inr", 0),
            "flags": flags,
            "pay_date_used": pay_date.isoformat(),
            "pay_date_source": pay_date_source,
            "note": f"Partial payment: ₹{amount} of ₹{effective_due}; "
                    f"₹{effective_due - amount} carried forward.",
        }
    if amount > effective_due:
        return {
            "outcome": "paid_with_credit",
            "late_fee_inr": late_fee,
            "late_fee_month": late_fee_month,
            "balance_after_inr": 0,
            "credit_after_inr": tenant.get("credit_inr", 0) + (amount - effective_due),
            "flags": flags,
            "pay_date_used": pay_date.isoformat(),
            "pay_date_source": pay_date_source,
            "note": f"Overpayment: ₹{amount - effective_due} credited to next month.",
        }
    return {
        "outcome": "paid",
        "late_fee_inr": late_fee,
        "late_fee_month": late_fee_month,
        "balance_after_inr": 0,
        "credit_after_inr": tenant.get("credit_inr", 0),
        "flags": flags,
        "pay_date_used": pay_date.isoformat(),
        "pay_date_source": pay_date_source,
        "note": "Full payment received" + (f" (includes ₹{late_fee} late fee)." if late_fee else "."),
    }


_HOLD_FLAGS = {"duplicate_payment", "dispute_language",
               "amount_far_above_due", "sender_mismatch"}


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


def rollover_month(ledger: dict, new_month: str) -> dict:
    """Open the next billing month, consuming overpayment credit.

    Per tenant: new dues = carried balance_due_inr + rent +
    maintenance; credit_inr is applied against those dues first
    (credit_applied = min(credit, dues)), so an overpayment last
    month genuinely reduces this month's bill instead of sitting
    unused forever. Any credit beyond the dues stays as credit.
    The once-per-month late-fee marker resets. Mutates `ledger`
    (callers pass their working copy) and returns a per-tenant
    summary. Raises ValueError for a malformed month or a rollover
    to the current/earlier month (which would double-charge dues).
    """
    parts = str(new_month).split("-")
    if len(parts) != 2:
        raise ValueError(f"new_month must be YYYY-MM, got {new_month!r}")
    try:
        year, month = int(parts[0]), int(parts[1])
        date(year, month, 1)
    except ValueError as exc:
        raise ValueError(f"new_month must be YYYY-MM, got {new_month!r}") from exc
    current = ledger.get("month")
    if current and new_month <= current:
        raise ValueError(
            f"rollover target {new_month} is not after current "
            f"billing month {current}")
    summary = {}
    for tenant in ledger.get("tenants", []):
        monthly = tenant.get("rent_inr", 0) + tenant.get("maintenance_inr", 0)
        carried = tenant.get("balance_due_inr", 0)
        credit = tenant.get("credit_inr", 0)
        dues = carried + monthly
        applied = min(credit, dues)
        tenant["balance_due_inr"] = dues - applied
        tenant["credit_inr"] = credit - applied
        tenant["late_fee_charged_for"] = None
        summary[tenant["tenant_id"]] = {
            "carried_inr": carried,
            "monthly_dues_inr": monthly,
            "credit_applied_inr": applied,
            "balance_due_inr": tenant["balance_due_inr"],
            "credit_after_inr": tenant["credit_inr"],
        }
    ledger["month"] = new_month
    return {"from_month": current, "to_month": new_month,
            "tenants": summary}
