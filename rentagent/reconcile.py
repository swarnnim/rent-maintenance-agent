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
import re
import sys
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path


def load_statement(path: str | Path) -> dict[str, dict]:
    """UTR -> {date, amount_inr, narration} from a statement CSV.

    Amounts may be comma-formatted ("11,800") or carry paise
    ("10700.50"); both parse to whole rupees (paise rounded half-up,
    never truncated toward a false confirmation). A row whose amount
    cannot be parsed fails loudly with its UTR — a bank credit must
    never vanish silently.
    """
    statement: dict[str, dict] = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            utr = (row.get("utr") or "").strip()
            if not utr:
                continue
            raw = (row.get("amount_inr") or "").strip().replace(",", "")
            if not raw:
                # Blank amount (e.g. a charges/debit row in a bank
                # export): not a credit. Skip it loudly on stderr —
                # never crash the load, never vanish silently.
                print(f"statement row UTR {utr}: blank amount skipped",
                      file=sys.stderr)
                continue
            try:
                amount = int(Decimal(raw).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP))
            except InvalidOperation as exc:
                raise ValueError(
                    f"statement row UTR {utr}: unparseable amount "
                    f"{row.get('amount_inr')!r}") from exc
            entry = {
                "date": row.get("date", ""),
                "amount_inr": amount,
                "narration": row.get("narration", ""),
            }
            if utr in statement:
                # Duplicate UTR row: keep the FIRST occurrence and
                # flag the duplicate — never silently overwrite a
                # bank credit with a later row.
                first = statement[utr]
                first.setdefault("duplicates", []).append(entry)
                first["duplicate_count"] = len(first["duplicates"])
                print(f"statement row UTR {utr}: duplicate row "
                      f"(₹{amount}, {entry['date']}) flagged; first "
                      f"occurrence (₹{first['amount_inr']}, "
                      f"{first['date']}) kept", file=sys.stderr)
                continue
            statement[utr] = entry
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
    if amount is None:
        # A UTR with no claimed amount cannot be "confirmed": there
        # is no amount to match against the bank's figure.
        return {"settlement": "provisional",
                "bank_amount_inr": entry["amount_inr"],
                "bank_date": entry.get("date", ""),
                "note": "UTR is in the bank statement but no amount "
                        "was claimed; cannot confirm an amount match."}
    if entry["amount_inr"] != amount:
        return {"settlement": "mismatch",
                "bank_amount_inr": entry["amount_inr"],
                "bank_date": entry.get("date", ""),
                "note": f"Bank shows ₹{entry['amount_inr']} for this UTR, "
                        f"tenant claimed ₹{amount}; held for review."}
    return {"settlement": "confirmed",
            "bank_amount_inr": entry["amount_inr"],
            "bank_date": entry.get("date", ""),
            "note": "UTR and amount match the bank statement."}


def _propose_tenant(entry: dict, tenants: list[dict]) -> dict:
    """Score tenants against a statement credit's narration + amount."""
    narration = (entry.get("narration") or "").lower()
    # Token matching, not substrings: "B-207" must not match inside
    # "B-2070", nor a name inside a longer word.
    narration_tokens = set(re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)?",
                                      narration))
    scored = []
    for tenant in tenants:
        score, evidence = 0.0, []
        names = [tenant["name"]] + tenant.get("aliases", [])
        def _name_in_narration(name: str) -> bool:
            name_tokens = set(re.findall(r"[a-z0-9]+", name.lower()))
            return bool(name_tokens) and name_tokens <= narration_tokens

        if any(_name_in_narration(name) for name in names if name):
            score += 0.4
            evidence.append(f"narration names {tenant['name']}")
        if tenant["flat"].lower() in narration_tokens:
            score += 0.4
            evidence.append(f"narration shows flat {tenant['flat']}")
        if entry["amount_inr"] == tenant.get("balance_due_inr"):
            score += 0.2
            evidence.append(
                f"amount ₹{entry['amount_inr']} equals balance due")
        scored.append({"tenant_id": tenant["tenant_id"],
                       "flat": tenant["flat"],
                       "confidence": round(score, 2),
                       "evidence": evidence})
    if not scored:
        return {"tenant_id": None, "flat": None, "confidence": 0.0,
                "evidence": ["no tenants in ledger"]}
    best_score = max(s["confidence"] for s in scored)
    winners = [s for s in scored if s["confidence"] == best_score]
    if best_score < 0.6:
        best = winners[0]
        return {**best, "tenant_id": None, "flat": None,
                "evidence": best["evidence"] + [
                    "no tenant clears the proposal threshold"]}
    if len(winners) > 1:
        # A tie must not silently pick the first tenant: proposing
        # the wrong tenant also suppresses the right tenant's due
        # reminder. Propose nobody; the manager decides.
        return {"tenant_id": None, "flat": None,
                "confidence": best_score,
                "evidence": [
                    f"ambiguous: {len(winners)} tenants tie at "
                    f"{best_score} ("
                    + ", ".join(w["tenant_id"] for w in winners)
                    + "); manager to confirm"]}
    return winners[0]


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
        # A UTR a tenant claimed but that is held (amount mismatch /
        # duplicate / guard hold) is already with the manager — the
        # sweep must not surface it again as a silent, unclaimed
        # credit.
        if (r.get("rule") or {}).get("outcome") in (
                "settlement_mismatch_hold", "duplicate_hold",
                "held_for_review"):
            held_ref = (r.get("record") or {}).get("reference")
            if held_ref:
                claimed.add(str(held_ref))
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
            "statement_duplicate_rows": entry.get("duplicate_count", 0),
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
