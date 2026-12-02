"""Bank-statement reconciliation: a UTR is only money when the bank says so.

The agent credits the ledger on the tenant's evidence, but settlement
is tracked separately against the society's bank statement feed:

- confirmed    reference found in the statement with the same amount
- provisional  reference claimed but not (yet) in the statement —
               credited provisionally, flagged for the manager; the
               tenant reply says confirmation is pending
- mismatch     reference found but the amount differs — held for review
- n/a          cash / no reference (nothing to reconcile)

Bank-first sweep: statement credits with no tenant message are
surfaced with a proposed tenant match and HELD for manager
confirmation — a silent bank credit is never auto-credited. Due
reminders for still-unpaid tenants are drafted (held for the manager
to send), skipping tenants whose silent credit is already proposed.
"""

from __future__ import annotations

import csv
from pathlib import Path


def load_statement(path: str | Path) -> dict[str, dict]:
    """UTR -> {date, amount_inr, narration} from a statement CSV."""
    statement: dict[str, dict] = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            utr = (row.get("utr") or "").strip()
            if utr:
                statement[utr] = {
                    "date": row.get("date", ""),
                    "amount_inr": int(float(row["amount_inr"])),
                    "narration": row.get("narration", ""),
                }
    return statement


def reconcile(record: dict, statement: dict[str, dict] | None) -> dict:
    reference = record.get("reference")
    amount = record.get("amount_inr")
    if not reference or statement is None:
        return {"settlement": "n/a", "bank_amount_inr": None,
                "note": "No bank reference to reconcile (cash/no UTR)."}
    entry = statement.get(str(reference))
    if entry is None:
        return {"settlement": "provisional", "bank_amount_inr": None,
                "note": "UTR not in bank statement yet; credit is "
                        "provisional until the bank confirms."}
    if amount is not None and entry["amount_inr"] != amount:
        return {"settlement": "mismatch",
                "bank_amount_inr": entry["amount_inr"],
                "note": f"Bank shows ₹{entry['amount_inr']} for this UTR, "
                        f"tenant claimed ₹{amount}; held for review."}
    return {"settlement": "confirmed",
            "bank_amount_inr": entry["amount_inr"],
            "note": "UTR and amount match the bank statement."}


def _propose_tenant(entry: dict, tenants: list[dict]) -> dict:
    """Score tenants against a statement credit's narration + amount."""
    narration = (entry.get("narration") or "").lower()
    best = {"tenant_id": None, "flat": None, "confidence": 0.0,
            "evidence": []}
    for tenant in tenants:
        score, evidence = 0.0, []
        names = [tenant["name"]] + tenant.get("aliases", [])
        if any(name.lower() in narration for name in names if name):
            score += 0.4
            evidence.append(f"narration names {tenant['name']}")
        if tenant["flat"].lower() in narration:
            score += 0.4
            evidence.append(f"narration shows flat {tenant['flat']}")
        if entry["amount_inr"] == tenant.get("balance_due_inr"):
            score += 0.2
            evidence.append(
                f"amount ₹{entry['amount_inr']} equals balance due")
        if score > best["confidence"]:
            best = {"tenant_id": tenant["tenant_id"],
                    "flat": tenant["flat"],
                    "confidence": round(score, 2),
                    "evidence": evidence}
    if best["confidence"] < 0.6:
        best = {**best, "tenant_id": None, "flat": None,
                "evidence": best["evidence"] + [
                    "no tenant clears the proposal threshold"]}
    return best


def bank_first_sweep(statement: dict[str, dict] | None, ledger: dict,
                     results: list[dict] | None = None) -> list[dict]:
    """Statement credits no tenant claimed -> held proposals.

    A credit counts as claimed when its UTR is recorded on a tenant's
    payments (including payments recorded by this run's results).
    Unclaimed credits are returned held_for_review with a proposed
    match; the ledger is never mutated here.
    """
    if not statement:
        return []
    claimed = {str(p.get("reference"))
               for t in ledger["tenants"] for p in t.get("payments", [])
               if p.get("reference")}
    for r in results or []:
        update = r.get("ledger_update") or {}
        ref = (update.get("payment_recorded") or {}).get("reference")
        if ref:
            claimed.add(str(ref))
    sweep = []
    for utr, entry in statement.items():
        if str(utr) in claimed:
            continue
        proposal = _propose_tenant(entry, ledger["tenants"])
        sweep.append({
            "utr": str(utr),
            "date": entry.get("date", ""),
            "amount_inr": entry["amount_inr"],
            "narration": entry.get("narration", ""),
            "proposed_tenant_id": proposal["tenant_id"],
            "proposed_flat": proposal["flat"],
            "confidence": proposal["confidence"],
            "evidence": proposal["evidence"],
            "status": "held_for_review",
            "note": ("Bank credit with no tenant message; held for "
                     "manager confirmation — never auto-credited."),
        })
    return sweep


def due_reminders(ledger: dict, sweep: list[dict] | None = None) -> list[dict]:
    """Reminder drafts for tenants still owing after the run.

    Tenants with a proposed silent bank credit are skipped (reminding
    someone who already paid would be wrong); drafts are held for the
    manager to send.
    """
    from .reply import compose_reminder

    proposed = {s["proposed_tenant_id"] for s in sweep or []
                if s.get("proposed_tenant_id")}
    month_label = ledger.get("month", "2026-12")
    return [compose_reminder(tenant, month_label)
            for tenant in ledger["tenants"]
            if tenant.get("balance_due_inr", 0) > 0
            and tenant["tenant_id"] not in proposed]
