"""Tests for the Rent & Maintenance Collection Agent.

Run: python3 -m unittest discover -s tests -v
"""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rentagent.agent import run
from rentagent.extract import (
    detect_language, extract_amount, extract_flat, extract_record,
    extract_reference,
)
from rentagent.matching import match_tenant
from rentagent.ocr import ocr_image
from rentagent.reconcile import load_statement, reconcile
from rentagent.rules import apply_rules, guard_check
from rentagent.webhook import SAMPLE_PAYLOAD, handle_payload, payload_to_cases

LEDGER = json.loads((ROOT / "data" / "ledger.json").read_text(encoding="utf-8"))
CASES = json.loads((ROOT / "data" / "cases.json").read_text(encoding="utf-8"))
STATEMENT = load_statement(ROOT / "data" / "bank_statement.csv")


def tenant(tid):
    return next(t for t in LEDGER["tenants"] if t["tenant_id"] == tid)


class TestExtraction(unittest.TestCase):
    def test_english_text_record(self):
        rec = extract_record(CASES[0])
        self.assertEqual(rec["amount_inr"], 10700)
        self.assertEqual(rec["flat"], "B-101")
        self.assertEqual(rec["reference"], "335612098745")
        self.assertEqual(rec["mode"], "upi")
        self.assertEqual(rec["language"], "english")

    def test_hinglish_voice_hindi_amount(self):
        rec = extract_record(CASES[1])
        self.assertEqual(rec["amount_inr"], 12500)  # barah hazar paanch sau
        self.assertEqual(rec["reference"], "918273645501")
        self.assertEqual(rec["language"], "hinglish")
        self.assertEqual(rec["flat"], "204")

    def test_hindi_receipt_record(self):
        rec = extract_record(CASES[2])
        self.assertEqual(rec["amount_inr"], 8000)
        self.assertEqual(rec["flat"], "C-402")
        self.assertEqual(rec["mode"], "cash")
        self.assertEqual(rec["date"], "2026-12-03")
        self.assertEqual(rec["language"], "hindi")

    def test_hindi_number_words(self):
        self.assertEqual(extract_amount("maine das hazar bhej diye"), 10000)
        self.assertEqual(extract_amount("paanch hazar paanch sau diye"), 5500)

    def test_language_detection(self):
        self.assertEqual(detect_language("I have paid the rent"), "english")
        self.assertEqual(detect_language("bhaiya paise bhej diye hain"), "hinglish")
        self.assertEqual(detect_language("राशि प्राप्त हुई"), "hindi")

    def test_reference_and_flat(self):
        self.assertEqual(extract_reference("UTR 335612098745"), "335612098745")
        self.assertEqual(extract_flat("from B-101 please"), "B-101")
        self.assertEqual(extract_flat("204 wale flat se"), "204")


class TestMatching(unittest.TestCase):
    def test_clear_match(self):
        match = match_tenant(extract_record(CASES[0]), LEDGER)
        self.assertEqual(match["status"], "matched")
        self.assertEqual(match["tenant_id"], "T2")
        self.assertGreaterEqual(match["confidence"], 0.6)
        self.assertTrue(match["evidence"])

    def test_messy_match_shows_evidence(self):
        match = match_tenant(extract_record(CASES[1]), LEDGER)
        self.assertEqual(match["status"], "matched")
        self.assertEqual(match["tenant_id"], "T1")  # Ramesh Gupta, A-204
        joined = " ".join(match["evidence"])
        self.assertIn("204", joined)

    def test_unclear_case_asks(self):
        match = match_tenant(extract_record(CASES[3]), LEDGER)
        self.assertEqual(match["status"], "ask")
        self.assertIsNone(match["tenant_id"])


class TestRulesAndGuard(unittest.TestCase):
    def test_partial_payment(self):
        rule = apply_rules(extract_record(CASES[2]), tenant("T4"), LEDGER)
        self.assertEqual(rule["outcome"], "partial")
        self.assertEqual(rule["balance_after_inr"], 1000)
        self.assertEqual(guard_check(rule)["decision"], "send")

    def test_duplicate_held(self):
        rec = extract_record(CASES[0])
        t = json.loads(json.dumps(tenant("T2")))
        t["payments"] = [{"reference": "335612098745", "amount_inr": 10700,
                          "date": "2026-12-03"}]
        rule = apply_rules(rec, t, LEDGER)
        self.assertEqual(rule["outcome"], "duplicate_hold")
        self.assertEqual(guard_check(rule)["decision"], "held_for_review")

    def test_late_fee(self):
        rec = {"amount_inr": 10700, "date": "2026-12-10", "reference": "999999999999",
               "raw_text": "paid"}
        rule = apply_rules(rec, tenant("T2"), LEDGER)
        self.assertEqual(rule["late_fee_inr"], 200)
        self.assertEqual(rule["outcome"], "partial")  # 10700 of 10900
        self.assertEqual(rule["balance_after_inr"], 200)

    def test_overpayment_credit(self):
        rec = {"amount_inr": 11000, "date": "2026-12-03", "reference": "888888888888",
               "raw_text": "paid"}
        rule = apply_rules(rec, tenant("T2"), LEDGER)
        self.assertEqual(rule["outcome"], "paid_with_credit")
        self.assertEqual(rule["credit_after_inr"], 300)


class TestPipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.output = run(LEDGER, CASES)

    def test_five_cases_three_formats_two_languages(self):
        formats = {c["format"] for c in CASES}
        languages = {extract_record(c)["language"] for c in CASES}
        self.assertGreaterEqual(len(CASES), 5)  # PS minimum; demo runs 6
        self.assertGreaterEqual(len(formats), 3)
        self.assertGreaterEqual(len(languages), 2)

    def test_demo_outcomes(self):
        by_id = {r["case_id"]: r for r in self.output["results"]}
        self.assertEqual(by_id["case-1"]["rule"]["outcome"], "paid")
        self.assertEqual(by_id["case-1"]["reply"]["status"], "sent")
        self.assertEqual(by_id["case-2"]["match"]["tenant_id"], "T1")
        self.assertEqual(by_id["case-2"]["rule"]["outcome"], "paid")
        self.assertEqual(by_id["case-3"]["rule"]["outcome"], "partial")
        self.assertEqual(by_id["case-3"]["reply"]["language"], "hindi")
        self.assertEqual(by_id["case-4"]["reply"]["status"], "ask")
        self.assertIsNone(by_id["case-4"]["ledger_update"])
        self.assertEqual(by_id["case-5"]["rule"]["outcome"], "duplicate_hold")
        self.assertEqual(by_id["case-5"]["reply"]["status"], "held_for_review")
        self.assertIsNone(by_id["case-5"]["ledger_update"])

    def test_reply_languages(self):
        by_id = {r["case_id"]: r for r in self.output["results"]}
        self.assertEqual(by_id["case-1"]["reply"]["language"], "english")
        self.assertEqual(by_id["case-2"]["reply"]["language"], "hinglish")
        self.assertEqual(by_id["case-4"]["reply"]["language"], "hinglish")

    def test_ledger_not_double_credited(self):
        t2 = next(t for t in self.output["updated_ledger"]["tenants"]
                  if t["tenant_id"] == "T2")
        self.assertEqual(len(t2["payments"]), 1)  # case-5 duplicate not recorded
        self.assertEqual(t2["balance_due_inr"], 0)

    def test_backend_labelled(self):
        self.assertIn(self.output["backend"], ("sie", "local-fallback"))


class TestOcrReconcileWebhook(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.output = run(LEDGER, CASES, statement=STATEMENT)
        cls.by_id = {r["case_id"]: r for r in cls.output["results"]}

    def test_image_case_ocrd_and_paid(self):
        r = self.by_id["case-6"]
        self.assertIn("ocr", r["record"])
        self.assertIn(r["record"]["ocr"]["backend"],
                      ("sie", "local-text-adapter"))
        self.assertEqual(r["match"]["tenant_id"], "T3")
        self.assertEqual(r["rule"]["outcome"], "paid")
        self.assertEqual(r["reconciliation"]["settlement"], "confirmed")

    def test_settlement_confirmed_and_provisional(self):
        self.assertEqual(
            self.by_id["case-1"]["reconciliation"]["settlement"], "confirmed")
        # Ramesh's UTR is not in the bank statement yet -> provisional.
        self.assertEqual(
            self.by_id["case-2"]["reconciliation"]["settlement"], "provisional")
        self.assertIn("Bank confirmation",
                      self.by_id["case-2"]["reply"]["text"])
        # case-1, case-5 (duplicate screenshot, same UTR) and case-6 all
        # reconcile against the statement; case-5 is still held as duplicate.
        self.assertEqual(self.output["summary"]["settlement_confirmed"], 3)
        self.assertEqual(self.output["summary"]["settlement_provisional"], 1)

    def test_reconcile_mismatch(self):
        rec = {"reference": "335612098745", "amount_inr": 9999}
        self.assertEqual(reconcile(rec, STATEMENT)["settlement"], "mismatch")
        rec = {"reference": None, "amount_inr": 8000}
        self.assertEqual(reconcile(rec, STATEMENT)["settlement"], "n/a")

    def test_ocr_fallback_labelled(self):
        out = ocr_image(ROOT / "data" / "upi-screenshot-amit.png")
        self.assertEqual(out["ocr_backend"], "local-text-adapter")
        self.assertIn("771204558901", out["text"])

    def test_webhook_payload_roundtrip(self):
        cases = payload_to_cases(SAMPLE_PAYLOAD)
        self.assertEqual(len(cases), 3)
        out = handle_payload(SAMPLE_PAYLOAD, LEDGER, statement=STATEMENT)
        statuses = [r["agent_status"] for r in out["replies"]]
        self.assertEqual(statuses, ["sent", "sent", "ask"])
        self.assertEqual(out["replies"][0]["settlement"], "confirmed")
        self.assertEqual(out["replies"][1]["settlement"], "provisional")


if __name__ == "__main__":
    unittest.main()
