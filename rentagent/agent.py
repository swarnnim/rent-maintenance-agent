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

from .extract import (
    extract_date, extract_flat, extract_record, extract_reference,
)
from .matching import match_tenant
from .ocr import ocr_image
from .reconcile import bank_first_sweep, due_reminders, load_statement, reconcile
from .reply import compose_reply
from .rules import apply_rules, guard_check, rollover_month
from .sie import make_sie_client


def _result_backends(record: dict, match: dict, sie,
                     extract_backend: str) -> dict:
    """Per-capability backend labels + honest top-level backend.

    Top-level "sie" is claimed only when an SIE capability actually
    contributed data to this result (OCR text, extracted entities, or
    semantic matching). Otherwise the result is "local-fallback",
    with `sie_attempted` and the error class recorded when SIE was
    configured but contributed nothing.
    """
    ocr_backend = (record.get("ocr") or {}).get("backend")
    matching_backend = match.get("matching_backend", "local-fallback")
    sie_contributed = (
        ocr_backend == "sie"
        or extract_backend == "sie"
        or matching_backend.startswith("sie"))
    sie_attempted = sie is not None
    sie_error = match.get("sie_error")
    if sie_attempted and not sie_contributed and not sie_error:
        sie_error = getattr(sie, "last_error", None)
    return {
        "backend": "sie" if sie_contributed else "local-fallback",
        "backends": {
            "ocr": ocr_backend,
            "extract": extract_backend,
            "matching": matching_backend,
        },
        "sie_attempted": sie_attempted,
        "sie_error": sie_error if (sie_attempted
                                   and not sie_contributed) else None,
    }


def _parse_money_entity(value: str) -> int | None:
    """GLiNER money entity ('₹10,700', 'Rs 5000.50') -> whole rupees."""
    from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
    cleaned = (value.replace("₹", "").replace(",", "").strip()
               .removeprefix("Rs").removeprefix("rs")
               .removeprefix("INR").removeprefix("inr").strip())
    try:
        amount = int(Decimal(cleaned).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP))
    except InvalidOperation:
        return None
    return amount if amount > 0 else None


def _enrich_from_sie(record: dict, entities: dict) -> list[str]:
    """Fill fields the deterministic extractor missed from SIE entities.

    Deterministic values stay primary (money/dates stay auditable);
    SIE only fills gaps. Returns the field names filled, so the
    extract backend is labelled "sie" only when SIE data actually
    entered the record.
    """
    filled: list[str] = []
    if record.get("amount_inr") is None:
        for value in entities.get("money", []):
            amount = _parse_money_entity(str(value))
            if amount is not None:
                record["amount_inr"] = amount
                filled.append("amount_inr")
                break
    if not record.get("flat"):
        for value in entities.get("flat number", []):
            flat = extract_flat(str(value))
            if flat:
                record["flat"] = flat
                filled.append("flat")
                break
    if not record.get("reference"):
        for value in entities.get("payment reference", []):
            ref = extract_reference(str(value))
            if ref:
                record["reference"] = ref
                filled.append("reference")
                break
    if not record.get("name_hint"):
        for value in entities.get("person", []):
            if str(value).strip():
                record["name_hint"] = str(value).strip()
                filled.append("name_hint")
                break
    if record.get("date_source") == "received_at":
        from datetime import date as _date
        for value in entities.get("date", []):
            parsed, source = extract_date(
                str(value), _date.fromisoformat(record["date"]))
            if source == "explicit":
                record["date"] = parsed.isoformat()
                record["date_source"] = "sie_entity"
                filled.append("date")
                break
    return filled


_PHONE_KEYS = ("phone", "phone_number", "whatsapp_number", "mobile",
               "whatsapp")


def _normalize_phone(value) -> str:
    """Digits only, last 10 (Indian mobile) — +91/91 prefixes ignored."""
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return digits[-10:] if len(digits) > 10 else digits


def sender_binding(case: dict, tenant: dict | None) -> dict:
    """Bind the WhatsApp sender to the matched tenant.

    - tenant has a phone on file and the sender differs ->
      mismatch (guard-hold; never auto-credit a stranger quoting a
      tenant's flat + UTR);
    - tenant has a phone and the sender matches -> bound;
    - no phone on file, or no sender identity on the input (CLI
      cases carry none) -> unbound: current behavior, flagged
      sender_unbound in the result so the gap is visible, never
      silently treated as verified.
    """
    sender = _normalize_phone(case.get("from") or case.get("sender"))
    on_file = ""
    if tenant:
        for key in _PHONE_KEYS:
            if tenant.get(key):
                on_file = _normalize_phone(tenant[key])
                break
    if on_file and sender:
        if sender == on_file:
            return {"status": "bound", "sender_unbound": False,
                    "phone_on_file": True}
        return {"status": "mismatch", "sender_unbound": False,
                "phone_on_file": True}
    return {"status": "unbound", "sender_unbound": True,
            "phone_on_file": bool(on_file)}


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
    extract_backend = "fallback"
    if sie is not None:
        sie_entities = sie.extract_entities(case["text"])
        if sie_entities:
            record["sie_entities"] = sie_entities
            filled = _enrich_from_sie(record, sie_entities)
            if filled:
                record["sie_enriched_fields"] = filled
                extract_backend = "sie"  # SIE data entered the record
            else:
                # SIE ran and found entities, but every field was
                # already determined — claiming "sie" as a contributor
                # would overstate its role in this result.
                extract_backend = "sie-noop"
        elif getattr(sie, "last_extract_status", None) == "ok":
            extract_backend = "empty"  # SIE ran, found nothing
        # on error: stays "fallback" — SIE contributed nothing

    match = match_tenant(record, ledger, sie=sie)
    backends = _result_backends(record, match, sie, extract_backend)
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
            **backends, "record": record, "match": match,
            "sender_binding": sender_binding(case, None),
            "rule": rule, "guard": guard, "reply": reply,
            "reconciliation": reconcile(record, statement),
            "ledger_update": None,
        }

    binding = sender_binding(case, tenant)
    reconciliation = reconcile(record, statement)
    if record.get("date_source") == "received_at_invalid_explicit":
        # An impossible explicit date (31/02) must never silently
        # become the received date: that fallback can invent or
        # erase a late fee. Ask for the correct date; no credit.
        rule = {"outcome": "needs_clarification", "late_fee_inr": 0,
                "late_fee_month": None,
                "balance_after_inr": tenant["balance_due_inr"],
                "credit_after_inr": tenant.get("credit_inr", 0),
                "flags": ["invalid_payment_date"],
                "note": "Explicit payment date in the message is "
                        "impossible; ask the tenant to confirm the "
                        "correct date. Ledger unchanged."}
        guard = {"decision": "send", "flags": [],
                 "reason": "Clarifying question."}
        reply = compose_reply(record, tenant, rule, guard,
                              month_label=ledger.get("month"))
        return {
            "case_id": case["case_id"], "format": case["format"],
            **backends, "record": record, "match": match,
            "sender_binding": binding,
            "rule": rule, "guard": guard, "reply": reply,
            "reconciliation": reconciliation,
            "ledger_update": None,
        }

    # Reconciliation first: a confirmed settlement's statement date
    # decides the late fee (see rules.effective_payment_date).
    rule = apply_rules(record, tenant, ledger,
                       reconciliation=reconciliation)
    if binding["status"] == "mismatch" and "sender_mismatch" not in rule["flags"]:
        rule = {**rule,
                "flags": [*rule.get("flags", []), "sender_mismatch"]}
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
    if (guard["decision"] == "held_for_review"
            and rule["outcome"] in ("paid", "paid_with_credit", "partial")):
        # The guard is a money gate, not just a reply gate: a held
        # case (dispute language, wildly over-due amount) must NOT
        # credit the ledger while the reply says "verifying". The
        # outcome becomes held_for_review and balances stay as they
        # were until a human confirms.
        rule = {**rule,
                "outcome": "held_for_review",
                "late_fee_inr": 0,
                "late_fee_month": None,
                "balance_after_inr": tenant["balance_due_inr"],
                "credit_after_inr": tenant.get("credit_inr", 0),
                "note": ("Held for human review ("
                         + ", ".join(guard.get("flags") or rule["flags"])
                         + "); ledger unchanged until a human confirms.")}
    reply = compose_reply(record, tenant, rule, guard,
                          month_label=ledger.get("month"),
                          settlement=reconciliation["settlement"])

    ledger_update = None
    if rule["outcome"] in ("paid", "paid_with_credit", "partial"):
        payment = {
            "case_id": case["case_id"],
            "date": rule.get("pay_date_used") or record["date"],
            "amount_inr": record["amount_inr"],
            "mode": record["mode"],
            "reference": record["reference"],
            "late_fee_inr": rule["late_fee_inr"],
            "settlement": reconciliation["settlement"],
        }
        tenant.setdefault("payments", []).append(payment)
        tenant["balance_due_inr"] = rule["balance_after_inr"]
        tenant["credit_inr"] = rule["credit_after_inr"]
        if rule.get("late_fee_inr") and rule.get("late_fee_month"):
            # Fee charged once per billing month (see rules.py).
            tenant["late_fee_charged_for"] = rule["late_fee_month"]
        ledger_update = {
            "tenant_id": tenant["tenant_id"],
            "payment_recorded": payment,
            "balance_due_inr": tenant["balance_due_inr"],
            "credit_inr": tenant["credit_inr"],
        }

    return {
        "case_id": case["case_id"], "format": case["format"],
        **backends, "record": record, "match": match,
        "sender_binding": binding,
        "rule": rule, "guard": guard, "reply": reply,
        "reconciliation": reconciliation,
        "ledger_update": ledger_update,
    }


def run(ledger: dict, cases: list[dict], sie=None,
        statement: dict | None = None,
        rollover_to: str | None = None) -> dict:
    working = copy.deepcopy(ledger)
    rollover = None
    if rollover_to:
        # Open the next billing month first: carried balances plus
        # new monthly dues, overpayment credit applied (rules.py).
        rollover = rollover_month(working, rollover_to)
    results = [process_case(case, working, sie=sie, statement=statement)
               for case in cases]
    # Bank-first sweep + reminder drafts run on the post-case ledger.
    sweep = bank_first_sweep(statement, working, results)
    reminders = due_reminders(working, sweep)

    def _settlement(r):
        return r.get("reconciliation", {}).get("settlement")

    credited = ("paid", "paid_with_credit", "partial")
    summary = {
        "cases": len(results),
        "paid": sum(1 for r in results if r["rule"]["outcome"] == "paid"),
        "paid_with_credit": sum(1 for r in results if r["rule"]["outcome"] == "paid_with_credit"),
        "partial": sum(1 for r in results if r["rule"]["outcome"] == "partial"),
        "asked": sum(1 for r in results if r["reply"]["status"] == "ask"),
        "held_for_review": sum(1 for r in results if r["reply"]["status"] == "held_for_review"),
        "replies_sent": sum(1 for r in results if r["reply"]["status"] == "sent"),
        # Settlement split (P-3): confirmed/provisional count only
        # outcomes that actually credited the ledger; a held duplicate
        # whose UTR sits in the statement is not a confirmed credit.
        "credits_confirmed": sum(
            1 for r in results
            if r["rule"]["outcome"] in credited
            and _settlement(r) == "confirmed"),
        "credits_provisional": sum(
            1 for r in results
            if r["rule"]["outcome"] in credited
            and _settlement(r) == "provisional"),
        "utrs_in_statement": sum(
            1 for r in results if _settlement(r) == "confirmed"),
        "bank_credits_unclaimed": len(sweep),
        "reminders_drafted": len(reminders),
        "images_ocrd": sum(
            1 for r in results if r["record"].get("ocr")),
    }
    return {
        "agent": "Rent & Maintenance Collection Agent",
        "backend": ("sie" if any(r["backend"] == "sie" for r in results)
                    else "local-fallback"),
        "sie_attempted": sie is not None,
        "rollover": rollover,
        "summary": summary,
        "results": results,
        "bank_sweep": sweep,
        "reminder_drafts": reminders,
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
        backends = r.get("backends") or {}
        lines.append(
            f"Backends: ocr={backends.get('ocr')} "
            f"extract={backends.get('extract')} "
            f"matching={backends.get('matching')} "
            f"-> {r['backend']}")
        lines.append(f"Guard: {r['guard']['decision']} ({r['guard']['reason']})")
        lines.append(f"Reply [{reply['status']}, {reply['language']}]: {reply['text']}")
        lines.append("")
    if output.get("bank_sweep"):
        lines.append("== Bank-first sweep (unclaimed credits, held) ==")
        for s in output["bank_sweep"]:
            lines.append(
                f"UTR {s['utr']} ₹{s['amount_inr']:,} ({s['date']}) -> "
                f"proposed {s['proposed_tenant_id']} "
                f"({s['proposed_flat']}, confidence {s['confidence']}, "
                f"{'; '.join(s['evidence'])}) — {s['status']}")
        lines.append("")
    if output.get("reminder_drafts"):
        lines.append("== Reminder drafts (held for manager send) ==")
        for d in output["reminder_drafts"]:
            lines.append(
                f"{d['tenant_id']} ({d['flat']}, {d['language']}): "
                f"{d['text']}")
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
    parser.add_argument("--rollover-to", metavar="YYYY-MM", default=None,
                        help="open this billing month first, applying "
                             "overpayment credit to the new dues")
    args = parser.parse_args(argv)

    ledger = json.loads(args.ledger.read_text(encoding="utf-8"))
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    if args.statement.exists():
        statement = load_statement(args.statement)
    else:
        # Never degrade settlement silently: without the statement
        # every UTR reads provisional/n-a and the sweep is empty.
        print(f"WARNING: bank statement {args.statement} not found; "
              "settlement reconciliation disabled for this run",
              file=sys.stderr)
        statement = None
    sie = make_sie_client()
    output = run(ledger, cases, sie=sie, statement=statement,
                 rollover_to=args.rollover_to)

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
