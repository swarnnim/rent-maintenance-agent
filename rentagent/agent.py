#!/usr/bin/env python3
"""Rent & Maintenance Collection Agent — Infer-a-Thon X SWOC Track 1.

WhatsApp-style tenant inputs (text, voice-note transcripts, receipt /
UPI-screenshot text) -> structured payment records -> ledger matching
with shown evidence -> business rules (due date, late fee, partial,
duplicate, overpayment) -> tenant-language reply behind a guard check
-> structured JSON + updated ledger.

SIE (Superlinked) is the primary intelligence path when configured
(SIE_API_KEY / SIE_BASE_URL): extract enriches entities, encode+score
drive ledger matching. Without it, a clearly-labelled local fallback
runs the identical pipeline offline. The backend used is recorded in
every result — SIE usage is never faked.

Usage:
  python3 -m rentagent.agent --ledger data/ledger.json --cases data/cases.json
  python3 -m rentagent.agent --ledger data/ledger.json --cases data/cases.json --outdir out
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

from .extract import extract_record
from .matching import match_tenant
from .ocr import ocr_image
from .reconcile import load_statement, reconcile
from .reply import compose_reply
from .rules import apply_rules, guard_check
from .sie import make_sie_client


def process_case(case: dict, ledger: dict, sie=None,
                 statement: dict | None = None) -> dict:
    case = dict(case)
    ocr_info = None
    if case.get("format") == "image" or case.get("image_path"):
        ocr_info = ocr_image(case.get("image_path", ""), sie=sie)
        caption = case.get("text", "")
        case["text"] = (ocr_info["text"] + ("\n" + caption if caption else "")
                        ).strip()
    record = extract_record(case)
    if ocr_info is not None:
        record["ocr"] = {"backend": ocr_info["ocr_backend"],
                         "model": ocr_info["model"]}
    backend = "sie" if sie is not None else "local-fallback"
    if sie is not None:
        sie_entities = sie.extract_entities(case["text"])
        if sie_entities:
            record["sie_entities"] = sie_entities

    match = match_tenant(record, ledger, sie=sie)
    tenant = None
    if match["status"] == "matched":
        tenant = next(t for t in ledger["tenants"]
                      if t["tenant_id"] == match["tenant_id"])

    if tenant is None:
        rule = {"outcome": "ask_amount", "late_fee_inr": 0,
                "balance_after_inr": 0, "credit_after_inr": 0,
                "flags": ["unmatched"], "note": "No confident ledger match; ask."}
        guard = {"decision": "send", "flags": [], "reason": "Clarifying question."}
        reply = compose_reply(record, None, rule, guard)
        return {
            "case_id": case["case_id"], "format": case["format"],
            "backend": backend, "record": record, "match": match,
            "rule": rule, "guard": guard, "reply": reply,
            "reconciliation": reconcile(record, statement),
            "ledger_update": None,
        }

    rule = apply_rules(record, tenant, ledger)
    reconciliation = reconcile(record, statement)
    if (reconciliation["settlement"] == "mismatch"
            and rule["outcome"] in ("paid", "paid_with_credit", "partial")):
        rule = {**rule, "outcome": "settlement_mismatch_hold",
                "flags": [*rule.get("flags", []), "settlement_mismatch"],
                "note": reconciliation["note"]}
    guard = guard_check(rule)
    if rule["outcome"] == "settlement_mismatch_hold":
        guard = {"decision": "held_for_review",
                 "flags": ["settlement_mismatch"],
                 "reason": "Bank amount differs from claimed amount."}
    reply = compose_reply(record, tenant, rule, guard)
    if (reconciliation["settlement"] == "provisional"
            and reply["status"] == "sent"):
        reply = {**reply, "text": reply["text"] +
                 " Bank confirmation for your UTR is still pending; "
                 "we will confirm once it reflects."}

    ledger_update = None
    if rule["outcome"] in ("paid", "paid_with_credit", "partial"):
        payment = {
            "case_id": case["case_id"],
            "date": record["date"],
            "amount_inr": record["amount_inr"],
            "mode": record["mode"],
            "reference": record["reference"],
            "late_fee_inr": rule["late_fee_inr"],
            "settlement": reconciliation["settlement"],
        }
        tenant["payments"].append(payment)
        tenant["balance_due_inr"] = rule["balance_after_inr"]
        tenant["credit_inr"] = rule["credit_after_inr"]
        ledger_update = {
            "tenant_id": tenant["tenant_id"],
            "payment_recorded": payment,
            "balance_due_inr": tenant["balance_due_inr"],
            "credit_inr": tenant["credit_inr"],
        }

    return {
        "case_id": case["case_id"], "format": case["format"],
        "backend": backend, "record": record, "match": match,
        "rule": rule, "guard": guard, "reply": reply,
        "reconciliation": reconciliation,
        "ledger_update": ledger_update,
    }


def run(ledger: dict, cases: list[dict], sie=None,
        statement: dict | None = None) -> dict:
    working = copy.deepcopy(ledger)
    results = [process_case(case, working, sie=sie, statement=statement)
               for case in cases]
    summary = {
        "cases": len(results),
        "paid": sum(1 for r in results if r["rule"]["outcome"] == "paid"),
        "paid_with_credit": sum(1 for r in results if r["rule"]["outcome"] == "paid_with_credit"),
        "partial": sum(1 for r in results if r["rule"]["outcome"] == "partial"),
        "asked": sum(1 for r in results if r["reply"]["status"] == "ask"),
        "held_for_review": sum(1 for r in results if r["reply"]["status"] == "held_for_review"),
        "replies_sent": sum(1 for r in results if r["reply"]["status"] == "sent"),
        "settlement_confirmed": sum(
            1 for r in results
            if r.get("reconciliation", {}).get("settlement") == "confirmed"),
        "settlement_provisional": sum(
            1 for r in results
            if r.get("reconciliation", {}).get("settlement") == "provisional"),
        "images_ocrd": sum(
            1 for r in results if r["record"].get("ocr")),
    }
    return {
        "agent": "Rent & Maintenance Collection Agent",
        "backend": "sie" if sie is not None else "local-fallback",
        "summary": summary,
        "results": results,
        "updated_ledger": working,
    }


def render_text(output: dict) -> str:
    lines = [
        f"Rent & Maintenance Collection Agent — backend: {output['backend']}",
        f"Summary: {json.dumps(output['summary'])}",
        "",
    ]
    for r in output["results"]:
        rec, match, rule, reply = r["record"], r["match"], r["rule"], r["reply"]
        lines.append(f"== {r['case_id']} ({r['format']}, {rec['language']}) ==")
        lines.append(
            f"Record: amount={rec['amount_inr']} flat={rec['flat']} "
            f"mode={rec['mode']} ref={rec['reference']} date={rec['date']}")
        if match["status"] == "matched":
            lines.append(
                f"Match: {match['tenant_id']} confidence={match['confidence']} "
                f"evidence={'; '.join(match['evidence'])}")
        else:
            lines.append(
                f"Match: ASK (confidence={match['confidence']}, "
                f"{'; '.join(match['evidence'])})")
        lines.append(f"Rule: {rule['outcome']} — {rule['note']}")
        rec_settle = r.get("reconciliation", {})
        if rec_settle.get("settlement") not in (None, "n/a"):
            lines.append(f"Settlement: {rec_settle['settlement']} — "
                         f"{rec_settle['note']}")
        if rec.get("ocr"):
            lines.append(f"OCR: {rec['ocr']['backend']}"
                         + (f" ({rec['ocr']['model']})"
                            if rec["ocr"].get("model") else ""))
        lines.append(f"Guard: {r['guard']['decision']} ({r['guard']['reason']})")
        lines.append(f"Reply [{reply['status']}, {reply['language']}]: {reply['text']}")
        lines.append("")
    lines.append("== Updated ledger balances ==")
    for t in output["updated_ledger"]["tenants"]:
        lines.append(
            f"{t['tenant_id']} {t['name']} ({t['flat']}): "
            f"due ₹{t['balance_due_inr']:,}, credit ₹{t['credit_inr']:,}, "
            f"payments {len(t['payments'])}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rent & Maintenance Collection Agent")
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--outdir", type=Path, default=Path("out"))
    parser.add_argument("--statement", type=Path,
                        default=Path("data/bank_statement.csv"))
    parser.add_argument("--no-write", action="store_true")
    args = parser.parse_args(argv)

    ledger = json.loads(args.ledger.read_text(encoding="utf-8"))
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    statement = (load_statement(args.statement)
                 if args.statement.exists() else None)
    sie = make_sie_client()
    output = run(ledger, cases, sie=sie, statement=statement)

    if not args.no_write:
        args.outdir.mkdir(parents=True, exist_ok=True)
        (args.outdir / "results.json").write_text(
            json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")
        (args.outdir / "ledger-updated.json").write_text(
            json.dumps(output["updated_ledger"], indent=2, ensure_ascii=False),
            encoding="utf-8")
        print(f"Wrote {args.outdir}/results.json and ledger-updated.json "
              f"(backend: {output['backend']})", file=sys.stderr)
    print(render_text(output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
