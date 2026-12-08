"""Tests for the Rent & Maintenance Collection Agent.

Run: python3 -m unittest discover -s tests -v
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rentagent.agent import process_case, run
from rentagent.extract import (
    detect_language, extract_amount, extract_flat, extract_mode,
    extract_record, extract_reference,
)
from rentagent.matching import match_tenant
from rentagent.ocr import ocr_image
from rentagent.reconcile import (
    bank_first_sweep, due_reminders, load_statement, reconcile,
)
from rentagent.reply import compose_reply
from rentagent.rules import apply_rules, guard_check
from rentagent.sie import sigmoid
from rentagent.webhook import (
    LedgerStore, SAMPLE_PAYLOAD, handle_payload, landing_html,
    payload_to_cases, verify_signature,
)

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

    def test_flat_beyond_c_wing_and_3_digits(self):
        self.assertEqual(extract_flat("main D-1204 se bol raha hu"), "D-1204")
        self.assertEqual(extract_flat("Tower 2, 1204 se payment kiya"), "1204")
        self.assertEqual(extract_flat("flat number 1204"), "1204")

    def test_please_check_is_not_cheque(self):
        self.assertIsNone(extract_mode("please check, paid 5000"))
        self.assertEqual(extract_mode("cheque diya hai"), "cheque")
        self.assertEqual(extract_mode("check se payment kiya"), "cheque")

    def test_invalid_explicit_date_never_crashes(self):
        case = {"case_id": "x", "format": "text",
                "received_at": "2026-12-03T10:00:00+05:30",
                "text": "paid ₹5,000 on 31/02/2026 via UPI"}
        rec = extract_record(case)
        self.assertEqual(rec["date"], "2026-12-03")
        self.assertEqual(rec["date_source"], "received_at_invalid_explicit")

    def test_hindi_number_compounds_and_saadhe(self):
        self.assertEqual(extract_amount("iktaalis hazar bhej diye"), 41000)
        self.assertEqual(extract_amount("saadhe baarah hazar diye"), 12500)
        self.assertEqual(extract_amount("ek lakh paanch hazar diye"), 105000)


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

    def test_amount_evidence_uses_balance_due(self):
        # Sunita owes ₹1,000 after her partial; a ₹1,000 remainder must
        # evidence against the balance due, not rent+maintenance.
        ledger = json.loads(json.dumps(LEDGER))
        t4 = next(t for t in ledger["tenants"] if t["tenant_id"] == "T4")
        t4["balance_due_inr"] = 1000
        case = {"case_id": "x", "format": "text",
                "received_at": "2026-12-04T10:00:00+05:30",
                "text": "Sunita Verma C-402, remaining ₹1,000 paid via UPI, "
                        "UTR 123456789012"}
        match = match_tenant(extract_record(case), ledger)
        self.assertEqual(match["tenant_id"], "T4")
        self.assertIn("equals balance due", " ".join(match["evidence"]))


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

    def test_late_partial_then_remainder_single_fee(self):
        ledger = json.loads(json.dumps(LEDGER))
        t2 = next(t for t in ledger["tenants"] if t["tenant_id"] == "T2")
        # Late partial on 10 Dec: fee charged once, ₹200 of fee remains.
        r1 = process_case(
            {"case_id": "p1", "format": "text",
             "received_at": "2026-12-10T10:00:00+05:30",
             "text": "Priya Sharma B-101 paid ₹10,700 via UPI "
                     "UTR 111111111111"}, ledger, statement=STATEMENT)
        self.assertEqual(r1["rule"]["outcome"], "partial")
        self.assertEqual(r1["rule"]["late_fee_inr"], 200)
        self.assertEqual(t2["balance_due_inr"], 200)
        self.assertEqual(t2["late_fee_charged_for"], "2026-12")
        # Remainder on 12 Dec: no second fee, balance clears.
        r2 = process_case(
            {"case_id": "p2", "format": "text",
             "received_at": "2026-12-12T10:00:00+05:30",
             "text": "Priya Sharma B-101 remaining ₹200 paid via UPI "
                     "UTR 222222222222"}, ledger, statement=STATEMENT)
        self.assertEqual(r2["rule"]["late_fee_inr"], 0)
        self.assertEqual(r2["rule"]["outcome"], "paid")
        self.assertEqual(t2["balance_due_inr"], 0)

    def test_january_payment_for_december_dues_is_late(self):
        rec = {"amount_inr": 10700, "date": "2027-01-01",
               "reference": "777777777777", "raw_text": "paid"}
        rule = apply_rules(rec, tenant("T2"), LEDGER)
        self.assertEqual(rule["late_fee_inr"], 200)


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

    def test_bank_sweep_and_reminders(self):
        out = run(LEDGER, CASES, statement=STATEMENT)
        sweep = out["bank_sweep"]
        # Rahul's silent ₹11,800 credit: proposed, held, never credited.
        self.assertEqual(len(sweep), 1)
        self.assertEqual(sweep[0]["utr"], "660198223410")
        self.assertEqual(sweep[0]["amount_inr"], 11800)
        self.assertEqual(sweep[0]["proposed_tenant_id"], "T5")
        self.assertEqual(sweep[0]["status"], "held_for_review")
        t5 = next(t for t in out["updated_ledger"]["tenants"]
                  if t["tenant_id"] == "T5")
        self.assertEqual(t5["payments"], [])
        self.assertEqual(t5["balance_due_inr"], 11800)
        self.assertEqual(out["summary"]["bank_credits_unclaimed"], 1)
        # Reminders: Rakesh (unpaid) drafted in Hinglish; Rahul skipped
        # (silent credit proposed); Sunita's ₹1,000 remainder drafted.
        drafts = {d["tenant_id"]: d for d in out["reminder_drafts"]}
        self.assertIn("T6", drafts)
        self.assertEqual(drafts["T6"]["language"], "hinglish")
        self.assertEqual(drafts["T6"]["status"],
                         "draft_held_for_manager_send")
        self.assertIn("T4", drafts)
        self.assertNotIn("T5", drafts)


class TestReplyTexts(unittest.TestCase):
    def _held(self, flags, outcome="paid", language="english"):
        record = {"language": language, "amount_inr": 10700,
                  "reference": "335612098745", "mode": "upi",
                  "date": "2026-12-03"}
        t = {"name": "Priya Sharma", "language": language}
        rule = {"outcome": outcome, "balance_after_inr": 10700,
                "credit_after_inr": 0, "flags": flags, "late_fee_inr": 0}
        guard = {"decision": "held_for_review", "flags": flags,
                 "reason": "test"}
        return compose_reply(record, t, rule, guard)

    def test_dispute_held_text_has_no_duplicate_wording(self):
        reply = self._held(["dispute_language"])
        self.assertIn("noted your concern", reply["text"])
        self.assertNotIn("earlier entry", reply["text"])

    def test_mismatch_held_text(self):
        reply = self._held(["settlement_mismatch"],
                           outcome="settlement_mismatch_hold")
        self.assertIn("bank amount differs", reply["text"])

    def test_overdue_amount_held_text(self):
        reply = self._held(["amount_far_above_due"])
        self.assertIn("higher than the dues", reply["text"])

    def test_provisional_sentence_localized_before_signoff(self):
        record = {"language": "hinglish", "amount_inr": 12500,
                  "reference": "918273645501", "mode": "upi",
                  "date": "2026-12-03"}
        t = {"name": "Ramesh Gupta", "language": "hinglish"}
        rule = {"outcome": "paid", "balance_after_inr": 0,
                "credit_after_inr": 0, "flags": [], "late_fee_inr": 0}
        guard = {"decision": "send", "flags": [], "reason": "ok"}
        reply = compose_reply(record, t, rule, guard,
                              settlement="provisional")
        self.assertIn("bank confirmation abhi pending hai", reply["text"])
        self.assertNotIn("Bank confirmation for your UTR is still "
                         "pending", reply["text"])
        self.assertTrue(reply["text"].endswith(
            "hum confirm kar denge. — Shree Heights Society"))

    def test_reply_month_from_record_date(self):
        record = {"language": "english", "amount_inr": 10700,
                  "reference": "335612098745", "mode": "upi",
                  "date": "2027-01-15"}
        t = {"name": "Priya Sharma", "language": "english"}
        rule = {"outcome": "paid", "balance_after_inr": 0,
                "credit_after_inr": 0, "flags": [], "late_fee_inr": 0}
        guard = {"decision": "send", "flags": [], "reason": "ok"}
        reply = compose_reply(record, t, rule, guard)
        self.assertIn("January rent + maintenance", reply["text"])
        self.assertNotIn("December", reply["text"])


class _FakeSie:
    """SIE stub: encode works, rerank down, extract empty."""

    def __init__(self, encode_ok=True):
        self.encode_ok = encode_ok
        self.last_extract_status = "ok"
        self.last_error = None

    def embed(self, texts):
        if not self.encode_ok:
            raise ConnectionError("stub encode failure")
        return [[1.0, 0.0] if i == len(texts) - 1 else [0.5, 0.5]
                for i in range(len(texts))]

    def rerank(self, query, candidates):
        return None

    def extract_entities(self, text):
        return {}

    def ocr_image(self, image_path):
        return ""


class TestSieLabelling(unittest.TestCase):
    def test_sigmoid_is_monotonic(self):
        self.assertLess(sigmoid(-5.0), sigmoid(0.0))
        self.assertLess(sigmoid(0.0), sigmoid(5.0))
        self.assertEqual(sigmoid(float("-inf")), 0.0)
        self.assertAlmostEqual(sigmoid(0.0), 0.5)

    def test_partial_sie_degrades_labels_honestly(self):
        ledger = json.loads(json.dumps(LEDGER))
        r = process_case(CASES[0], ledger, sie=_FakeSie(),
                         statement=STATEMENT)
        self.assertEqual(r["backends"]["matching"], "sie-encode")
        self.assertEqual(r["backends"]["extract"], "empty")
        self.assertEqual(r["backend"], "sie")  # encode contributed
        self.assertTrue(r["sie_attempted"])

    def test_failed_sie_never_claims_sie(self):
        ledger = json.loads(json.dumps(LEDGER))
        fake = _FakeSie(encode_ok=False)
        fake.last_extract_status = "error"
        r = process_case(CASES[0], ledger, sie=fake, statement=STATEMENT)
        self.assertEqual(r["backends"]["matching"], "local-fallback")
        self.assertEqual(r["backends"]["extract"], "fallback")
        self.assertEqual(r["backend"], "local-fallback")
        self.assertTrue(r["sie_attempted"])
        self.assertEqual(r["sie_error"], "ConnectionError")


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
        # Provisional sentence is localized (Hinglish) and pre-sign-off.
        self.assertIn("bank confirmation abhi pending hai",
                      self.by_id["case-2"]["reply"]["text"])
        self.assertNotIn("Bank confirmation for your UTR is still "
                         "pending", self.by_id["case-2"]["reply"]["text"])
        # P-3 split: confirmed CREDITS are case-1 + case-6 only; the
        # held duplicate (case-5) counts as a UTR in the statement,
        # never as a confirmed credit.
        self.assertEqual(self.output["summary"]["credits_confirmed"], 2)
        self.assertEqual(self.output["summary"]["credits_provisional"], 1)
        self.assertEqual(self.output["summary"]["utrs_in_statement"], 3)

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
        # Landing page (GET /) states verified facts and labels this
        # service's backend honestly for both configurations.
        sie_page = landing_html(sie_configured=True).decode()
        self.assertIn("configured with the SIE backend", sie_page)
        self.assertIn("42/42 tests pass", sie_page)
        fb_page = landing_html(sie_configured=False).decode()
        self.assertIn("labelled local fallback", fb_page)
        self.assertIn("LIVE_SIE_RUN_2026-12-02.md", fb_page)

    def test_webhook_duplicate_held_across_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state.json"
            store = LedgerStore(state, LEDGER)
            first = handle_payload(SAMPLE_PAYLOAD, LEDGER,
                                   statement=STATEMENT, store=store)
            self.assertEqual(first["replies"][0]["agent_status"], "sent")
            # Same Priya UTR again in a separate call: persisted state
            # must hold it as a duplicate.
            again = {"entry": [{"changes": [{"value": {"messages": [
                {"from": "919000000002", "id": "wamid.dup",
                 "timestamp": "1796184000", "type": "text",
                 "text": {"body": "Priya Sharma B-101 screenshot again, "
                                  "₹10,700 UPI UTR 335612098745"}}]}}]}]}
            second = handle_payload(again, LEDGER, statement=STATEMENT,
                                    store=store)
            self.assertEqual(second["replies"][0]["agent_status"],
                             "held_for_review")
            # State survives a reload: exactly one Priya payment.
            reloaded = LedgerStore(state)
            t2 = next(t for t in reloaded.ledger["tenants"]
                      if t["tenant_id"] == "T2")
            self.assertEqual(len(t2["payments"]), 1)

    def test_webhook_signature_verdicts(self):
        self.assertEqual(verify_signature(b"{}", None, None),
                         "unverified-no-secret")
        import hashlib
        import hmac as hmac_mod
        sig = "sha256=" + hmac_mod.new(b"s3cret", b"{}",
                                       hashlib.sha256).hexdigest()
        self.assertEqual(verify_signature(b"{}", sig, "s3cret"), "verified")
        self.assertEqual(verify_signature(b"{}", "sha256=bad", "s3cret"),
                         "invalid")

    def test_webhook_media_id_labelled_not_configured(self):
        payload = {"entry": [{"changes": [{"value": {"messages": [
            {"from": "919000000003", "id": "wamid.img",
             "timestamp": "1796184000", "type": "image",
             "image": {"id": "media-123", "caption": ""}}]}}]}]}
        cases = payload_to_cases(payload)
        self.assertEqual(cases[0]["media_fetch"], "not_configured")
        out = handle_payload(payload, LEDGER, statement=STATEMENT)
        # No fetchable image -> agent asks, never invents a payment.
        self.assertEqual(out["replies"][0]["agent_status"], "ask")


if __name__ == "__main__":
    unittest.main()
