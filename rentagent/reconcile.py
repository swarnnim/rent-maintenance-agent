"""Bank-statement reconciliation: a UTR is only money when the bank says so.

The agent credits the ledger on the tenant's evidence, but settlement
is tracked separately against the society's bank statement feed:

- confirmed    reference found in the statement with the same amount
- provisional  reference claimed but not (yet) in the statement —
               credited provisionally, flagged for the manager; the
               tenant reply says confirmation is pending
- mismatch     reference found but the amount differs — held for review
- n/a          cash / no reference (nothing to reconcile)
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
