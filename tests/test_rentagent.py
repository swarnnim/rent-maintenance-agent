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
    extract_name_hint, extract_record, extract_reference,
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
        import re as _re
        m = _re.search(r"(\d+)/(\d+) tests pass", sie_page)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), m.group(2))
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


class TestAuditRegressions20261208(unittest.TestCase):
    """Regression tests from the 8 Dec 2026 codebase audit."""

    def test_zero_and_negative_amount_ask_not_partial(self):
        for amount in (0, -500):
            rule = apply_rules(
                {"amount_inr": amount, "date": "2026-12-10",
                 "reference": "111111111111", "raw_text": "paid"},
                tenant("T2"), LEDGER)
            self.assertEqual(rule["outcome"], "ask_amount")
            self.assertEqual(rule["late_fee_inr"], 0)
            self.assertEqual(rule["balance_after_inr"], 10700)
        ledger = json.loads(json.dumps(LEDGER))
        r = process_case(
            {"case_id": "z", "format": "text",
             "received_at": "2026-12-10T10:00:00+05:30",
             "text": "Priya Sharma B-101 paid ₹0 via UPI "
                     "UTR 111111111111"}, ledger, statement=STATEMENT)
        self.assertIsNone(r["ledger_update"])
        t2 = next(t for t in ledger["tenants"] if t["tenant_id"] == "T2")
        self.assertEqual(t2["payments"], [])
        self.assertEqual(t2["balance_due_inr"], 10700)

    def test_lowercase_wing_flat(self):
        self.assertEqual(extract_flat("paid from b-101 please"), "B-101")
        self.assertEqual(extract_flat("main a-204 se hu"), "A-204")

    def test_name_hint_not_from_maintenance(self):
        self.assertIsNone(
            extract_name_hint("I paid rent and maintenance via UPI"))
        self.assertEqual(
            extract_name_hint("main Ramesh bol raha hu"), "Ramesh")
        self.assertEqual(extract_name_hint(CASES[0]["text"]),
                         "Priya Sharma")

    def test_language_word_boundaries(self):
        # Substring markers misfired: "hai" in "chair", "hu" in
        # "Thursday" used to classify this English text as Hinglish.
        self.assertEqual(
            detect_language("I sat on a chair on Thursday and paid"),
            "english")
        self.assertEqual(
            detect_language("bhaiya paise bhej diye hain, dekh lena"),
            "hinglish")

    def test_iso_date_extracted(self):
        rec = extract_record(
            {"case_id": "x", "format": "text",
             "received_at": "2026-12-03T10:00:00+05:30",
             "text": "paid ₹5,000 on 2026-12-10 via UPI"})
        self.assertEqual(rec["date"], "2026-12-10")
        self.assertEqual(rec["date_source"], "explicit")
        rec = extract_record(
            {"case_id": "x", "format": "text",
             "received_at": "2026-12-03T10:00:00+05:30",
             "text": "paid ₹5,000 on 2026-02-31 via UPI"})
        self.assertEqual(rec["date"], "2026-12-03")
        self.assertEqual(rec["date_source"],
                         "received_at_invalid_explicit")

    def test_empty_ledger_asks_not_crashes(self):
        match = match_tenant(extract_record(CASES[0]), {"tenants": []})
        self.assertEqual(match["status"], "ask")
        self.assertEqual(match["confidence"], 0.0)
        self.assertEqual(match["candidates"], [])

    def test_reconcile_no_amount_not_confirmed(self):
        out = reconcile({"reference": "335612098745",
                         "amount_inr": None}, STATEMENT)
        self.assertEqual(out["settlement"], "provisional")
        self.assertEqual(out["bank_amount_inr"], 10700)

    def test_sweep_does_not_resurface_mismatch_utr(self):
        out = run(LEDGER, [
            {"case_id": "m1", "format": "text",
             "received_at": "2026-12-03T10:00:00+05:30",
             "text": "Priya Sharma B-101 paid ₹9,999 via UPI "
                     "UTR 335612098745"}], statement=STATEMENT)
        self.assertEqual(out["results"][0]["rule"]["outcome"],
                         "settlement_mismatch_hold")
        sweep_utrs = [s["utr"] for s in out["bank_sweep"]]
        self.assertNotIn("335612098745", sweep_utrs)
        self.assertIn("660198223410", sweep_utrs)  # silent credit stays

    def test_statement_comma_and_paise_amounts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "s.csv"
            path.write_text(
                "date,utr,amount_inr,narration\n"
                '2026-12-03,123456789012,"11,800",UPI/Rahul Mehta/B-207\n'
                "2026-12-03,123456789013,10700.50,UPI/x\n",
                encoding="utf-8")
            statement = load_statement(path)
            self.assertEqual(statement["123456789012"]["amount_inr"],
                             11800)
            self.assertEqual(statement["123456789013"]["amount_inr"],
                             10701)  # paise rounded half-up, not truncated
            path.write_text(
                "date,utr,amount_inr,narration\n"
                "2026-12-03,123456789014,abc,UPI/x\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_statement(path)

    def test_tenant_without_payments_key(self):
        ledger = json.loads(json.dumps(LEDGER))
        t2 = next(t for t in ledger["tenants"] if t["tenant_id"] == "T2")
        del t2["payments"]
        r = process_case(
            {"case_id": "x", "format": "text",
             "received_at": "2026-12-03T10:00:00+05:30",
             "text": "Priya Sharma B-101 paid ₹10,700 via UPI "
                     "UTR 999999999998"}, ledger, statement=STATEMENT)
        self.assertEqual(r["rule"]["outcome"], "paid")
        self.assertEqual(len(t2["payments"]), 1)

    def test_unsupported_tenant_language_falls_back(self):
        record = {"language": "english", "amount_inr": 10700,
                  "reference": "335612098745", "mode": "upi",
                  "date": "2026-12-03"}
        t = {"name": "Priya Sharma", "language": "marathi"}
        rule = {"outcome": "paid", "balance_after_inr": 0,
                "credit_after_inr": 0, "flags": [], "late_fee_inr": 0}
        guard = {"decision": "send", "flags": [], "reason": "ok"}
        reply = compose_reply(record, t, rule, guard)
        self.assertEqual(reply["language"], "english")
        self.assertEqual(reply["status"], "sent")

    def test_webhook_malformed_payload_and_signature(self):
        cases = payload_to_cases({"entry": [{"changes": [{"value": {
            "messages": [{"type": "text"}]}}]}]})
        self.assertEqual(cases[0]["text"], "")
        cases = payload_to_cases({"entry": [{"changes": [{"value": {
            "messages": [{"type": "text", "timestamp": "abc",
                          "text": {"body": "hi"}}]}}]}]})
        self.assertEqual(cases[0]["text"], "hi")
        self.assertEqual(verify_signature(b"{}", "sha256=éé", "s3cret"),
                         "invalid")

    def test_propose_tenant_token_boundaries(self):
        from rentagent.reconcile import _propose_tenant
        # "B-207" inside "B-2070" must not count as flat evidence.
        proposal = _propose_tenant(
            {"amount_inr": 11800,
             "narration": "UPI/RAHUL MEHTA/B-2070 Dec"}, LEDGER["tenants"])
        self.assertNotIn("narration shows flat B-207",
                         proposal["evidence"])

    def test_missing_statement_warns(self):
        import contextlib
        import io
        from rentagent.agent import main as agent_main
        stderr = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(stderr):
            agent_main(["--ledger", str(ROOT / "data" / "ledger.json"),
                        "--cases", str(ROOT / "data" / "cases.json"),
                        "--statement", "/nonexistent/statement.csv",
                        "--no-write"])
        self.assertIn("WARNING: bank statement", stderr.getvalue())


class TestGeminiReview20261208(unittest.TestCase):
    """Regression tests from the 8 Dec 2026 Gemini cross-review (30 findings)."""

    # -- #1 guard-held payments must not credit -------------------------
    def test_guard_held_dispute_does_not_credit(self):
        ledger = json.loads(json.dumps(LEDGER))
        r = process_case(
            {"case_id": "d1", "format": "text",
             "received_at": "2026-12-03T10:00:00+05:30",
             "text": "Priya Sharma B-101, I have not paid ₹10,700 yet, "
                     "this is wrong, please check"},
            ledger, statement=STATEMENT)
        self.assertEqual(r["guard"]["decision"], "held_for_review")
        self.assertEqual(r["rule"]["outcome"], "held_for_review")
        self.assertIsNone(r["ledger_update"])
        self.assertEqual(r["reply"]["status"], "held_for_review")
        t2 = next(t for t in ledger["tenants"] if t["tenant_id"] == "T2")
        self.assertEqual(t2["payments"], [])
        self.assertEqual(t2["balance_due_inr"], 10700)

    def test_guard_held_far_above_due_does_not_credit(self):
        ledger = json.loads(json.dumps(LEDGER))
        r = process_case(
            {"case_id": "d2", "format": "text",
             "received_at": "2026-12-03T10:00:00+05:30",
             "text": "Priya Sharma B-101 paid ₹50,000 via UPI "
                     "UTR 444444444444"},
            ledger, statement=STATEMENT)
        self.assertIn("amount_far_above_due", r["rule"]["flags"])
        self.assertEqual(r["rule"]["outcome"], "held_for_review")
        self.assertIsNone(r["ledger_update"])
        t2 = next(t for t in ledger["tenants"] if t["tenant_id"] == "T2")
        self.assertEqual(t2["payments"], [])
        self.assertEqual(t2["balance_due_inr"], 10700)
        self.assertEqual(t2["credit_inr"], 0)

    # -- #2 cross-tenant UTR replay -------------------------------------
    def test_cross_tenant_utr_replay_held(self):
        ledger = json.loads(json.dumps(LEDGER))
        r1 = process_case(CASES[0], ledger, statement=STATEMENT)
        self.assertEqual(r1["rule"]["outcome"], "paid")
        r2 = process_case(
            {"case_id": "x1", "format": "text",
             "received_at": "2026-12-03T11:00:00+05:30",
             "text": "Ramesh Gupta A-204 paid ₹10,700 via UPI "
                     "UTR 335612098745"},
            ledger, statement=STATEMENT)
        self.assertEqual(r2["match"]["tenant_id"], "T1")
        self.assertEqual(r2["rule"]["outcome"], "duplicate_hold")
        self.assertIsNone(r2["ledger_update"])
        t1 = next(t for t in ledger["tenants"] if t["tenant_id"] == "T1")
        t2 = next(t for t in ledger["tenants"] if t["tenant_id"] == "T2")
        self.assertEqual(t1["payments"], [])
        self.assertEqual(t1["balance_due_inr"], 12500)
        self.assertEqual(len(t2["payments"]), 1)

    # -- #3 mid-batch crash persistence ---------------------------------
    def test_mid_batch_crash_persists_prior_and_retry_safe(self):
        from unittest import mock
        import rentagent.webhook as wh
        payload = {"entry": [{"changes": [{"value": {"messages": [
            {"from": "919000000002", "id": "wamid.c1",
             "timestamp": "1796180000", "type": "text",
             "text": {"body": "Priya Sharma B-101 paid ₹10,700 via UPI "
                              "UTR 335612098745"}},
            {"from": "919000000001", "id": "wamid.c2",
             "timestamp": "1796183600", "type": "text",
             "text": {"body": "Ramesh Gupta A-204 paid ₹12,500 via UPI "
                              "UTR 918273645501"}},
        ]}}]}]}
        real_process = wh.process_case
        calls = {"n": 0}

        def flaky(case, ledger, sie=None, statement=None):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("simulated crash")
            return real_process(case, ledger, sie=sie, statement=statement)

        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state.json"
            store = LedgerStore(state, LEDGER)
            with mock.patch.object(wh, "process_case", flaky):
                out = handle_payload(payload, LEDGER,
                                     statement=STATEMENT, store=store)
            self.assertEqual([r["agent_status"] for r in out["replies"]],
                             ["sent", "error"])
            # First message persisted despite the second crashing.
            reloaded = LedgerStore(state)
            t2 = next(t for t in reloaded.ledger["tenants"]
                      if t["tenant_id"] == "T2")
            self.assertEqual(len(t2["payments"]), 1)
            # Retry of the whole payload: wamid.c1 ignored (idempotent),
            # wamid.c2 processed exactly once.
            out2 = handle_payload(payload, LEDGER, statement=STATEMENT,
                                  store=store)
            self.assertEqual(out2["duplicates_ignored"], 1)
            self.assertEqual([r["agent_status"] for r in out2["replies"]],
                             ["sent"])
            t1 = next(t for t in store.ledger["tenants"]
                      if t["tenant_id"] == "T1")
            t2 = next(t for t in store.ledger["tenants"]
                      if t["tenant_id"] == "T2")
            self.assertEqual(len(t1["payments"]), 1)
            self.assertEqual(len(t2["payments"]), 1)

    # -- #4/#5 late fee & far-above-due at zero balance ------------------
    def test_no_late_fee_on_zero_balance(self):
        t = json.loads(json.dumps(tenant("T2")))
        t["balance_due_inr"] = 0
        rule = apply_rules(
            {"amount_inr": 150, "date": "2026-12-20",
             "reference": "555555555555", "raw_text": "paid"}, t, LEDGER)
        self.assertEqual(rule["late_fee_inr"], 0)
        self.assertEqual(rule["outcome"], "paid_with_credit")
        self.assertEqual(rule["balance_after_inr"], 0)
        self.assertEqual(rule["credit_after_inr"], 150)

    def test_far_above_due_flagged_when_nothing_due(self):
        t = json.loads(json.dumps(tenant("T2")))
        t["balance_due_inr"] = 0
        rule = apply_rules(
            {"amount_inr": 100000, "date": "2026-12-03",
             "reference": "666666666666", "raw_text": "paid"}, t, LEDGER)
        self.assertIn("amount_far_above_due", rule["flags"])
        self.assertEqual(guard_check(rule)["decision"], "held_for_review")
        # A one-month advance at the monthly due is legitimate.
        rule = apply_rules(
            {"amount_inr": 10700, "date": "2026-12-03",
             "reference": "666666666667", "raw_text": "paid"}, t, LEDGER)
        self.assertNotIn("amount_far_above_due", rule["flags"])
        self.assertEqual(rule["outcome"], "paid_with_credit")

    # -- #7 wamid idempotency --------------------------------------------
    def test_wamid_redelivery_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = LedgerStore(Path(tmp) / "state.json", LEDGER)
            first = handle_payload(SAMPLE_PAYLOAD, LEDGER,
                                   statement=STATEMENT, store=store)
            self.assertEqual(len(first["replies"]), 3)
            second = handle_payload(SAMPLE_PAYLOAD, LEDGER,
                                    statement=STATEMENT, store=store)
            self.assertEqual(second["replies"], [])
            self.assertEqual(second["duplicates_ignored"], 3)
            t2 = next(t for t in store.ledger["tenants"]
                      if t["tenant_id"] == "T2")
            self.assertEqual(len(t2["payments"]), 1)

    # -- #8/#16 extract_amount robustness --------------------------------
    def test_extract_amount_comma_only_and_variants(self):
        self.assertEqual(extract_amount("paid in INR, 10700"), 10700)
        self.assertEqual(extract_amount("paid rs 5000"), 5000)
        self.assertEqual(extract_amount("paid INR  5000"), 5000)
        self.assertEqual(extract_amount("₹10,700.50 paid"), 10701)
        self.assertIsNone(extract_amount("flat 204 paid"))
        self.assertIsNone(extract_amount("paid UTR 335612098745"))
        self.assertEqual(extract_amount("paid 5000 on 03/12/2026"), 5000)

    # -- #9 hindi words need amount context ------------------------------
    def test_hindi_words_require_amount_context(self):
        self.assertEqual(
            extract_amount("das hazar bhej diye, ek receipt bhej do"),
            10000)
        self.assertIsNone(extract_amount("saadhe teen baje aa jana"))
        self.assertIsNone(extract_amount("paanch sau log aaye the"))
        self.assertEqual(
            extract_amount("das hazar bhej diye saadhe paanch baje"),
            10000)
        self.assertEqual(
            extract_amount("barah hazar paanch sau bhej diye"), 12500)

    # -- #10 reference: alphanumeric + phone exclusion --------------------
    def test_reference_alphanumeric_and_phone_exclusion(self):
        self.assertEqual(extract_reference("UTR: HDFC1234567890AB"),
                         "HDFC1234567890AB")
        self.assertEqual(
            extract_reference("paid ₹5,000, txn id TXN9988776655"),
            "TXN9988776655")
        self.assertIsNone(extract_reference("call me on 919876543210"))
        self.assertIsNone(
            extract_reference("contact 919876543210 for details"))
        self.assertEqual(extract_reference("paid ₹5000 123456789012"),
                         "123456789012")

    # -- #11 dates: hyphenated / lowercase months -------------------------
    def test_extract_date_hyphenated_and_lowercase_months(self):
        from datetime import date as _date
        from rentagent.extract import extract_date
        fb = _date(2026, 1, 1)
        for text in ("paid on 03-Dec-2026", "paid on 3 december 2026",
                     "paid on DECEMBER 3, 2026", "paid on 03-12-2026",
                     "paid on 03.12.2026", "paid on 3rd Dec 2026"):
            got, source = extract_date(text, fb)
            self.assertEqual(got, _date(2026, 12, 3), text)
            self.assertEqual(source, "explicit", text)

    # -- #12 statement blank amount row -----------------------------------
    def test_statement_blank_amount_row_skipped(self):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "s.csv"
            path.write_text(
                "date,utr,amount_inr,narration\n"
                "2026-12-03,123456789012,,UPI/charges row\n"
                "2026-12-03,123456789013,5000,UPI/x\n", encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                statement = load_statement(path)
            self.assertEqual(list(statement), ["123456789013"])
            self.assertIn("123456789012", err.getvalue())

    # -- #13 webhook robustness + image path ------------------------------
    def test_decode_webhook_body_edges(self):
        import hashlib
        import hmac as hmac_mod
        from rentagent.webhook import decode_webhook_body
        sig = "sha256=" + hmac_mod.new(b"s3cret", b"",
                                       hashlib.sha256).hexdigest()
        status, payload, verdict = decode_webhook_body(b"", sig, "s3cret")
        self.assertEqual((status, payload, verdict),
                         (200, {}, "verified"))
        # Unsigned demo opt-in: parse errors still surface as 400.
        status, payload, _ = decode_webhook_body(
            b"not json", None, None, allow_unsigned=True)
        self.assertEqual(status, 400)
        self.assertIsNone(payload)
        status, payload, _ = decode_webhook_body(
            b"[1,2]", None, None, allow_unsigned=True)
        self.assertEqual(status, 400)
        status, _, _ = decode_webhook_body(b"{}", "sha256=bad", "s3cret")
        self.assertEqual(status, 403)

    def test_payload_to_cases_malformed_shapes(self):
        self.assertEqual(payload_to_cases({"entry": "nope"}), [])
        self.assertEqual(payload_to_cases(
            {"entry": [{"changes": [{"value": {"messages": {"x": 1}}}]}]}),
            [])
        self.assertEqual(payload_to_cases(
            {"entry": [{"changes": [{"value": {"messages": ["junk"]}}]}]}),
            [])

    def test_image_path_outside_media_dir_rejected(self):
        import os
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            shot = Path(tmp) / "shot.png"
            shot.write_bytes(b"png")
            (Path(tmp) / "shot.txt").write_text(
                "Priya Sharma B-101 ₹10,700 UPI UTR 335612098745",
                encoding="utf-8")
            with mock.patch.dict(os.environ,
                                 {"RENTAGENT_MEDIA_DIR": tmp}):
                ok = payload_to_cases({"entry": [{"changes": [{"value": {
                    "messages": [{"type": "image", "id": "w1",
                                  "image": {"path": str(shot)}}]}}]}]})
                self.assertEqual(ok[0]["image_path"], str(shot.resolve()))
                bad = payload_to_cases({"entry": [{"changes": [{"value": {
                    "messages": [{"type": "image", "id": "w2",
                                  "image": {"path": "/etc/passwd"}}]}}]}]})
                self.assertEqual(bad[0]["image_path"], "")
                self.assertEqual(bad[0]["media_fetch"], "path_rejected")

    # -- #14 threading server + health ------------------------------------
    def test_threading_server_health_and_post(self):
        import http.client
        import threading
        from http.server import ThreadingHTTPServer
        from rentagent.webhook import make_handler, make_server
        fake = _FakeSie(encode_ok=False)
        fake.capabilities = {"encode": False}
        fake.last_error = "ConnectionError"
        with tempfile.TemporaryDirectory() as tmp:
            store = LedgerStore(Path(tmp) / "state.json", LEDGER)
            # No app secret in this test: unsigned POSTs work only
            # under the explicit demo opt-in.
            handler = make_handler(store, LEDGER, sie=fake,
                                   statement_getter=lambda: STATEMENT,
                                   verify_token="tok", app_secret=None,
                                   allow_unsigned=True)
            server = make_server(0, handler)
            self.assertIsInstance(server, ThreadingHTTPServer)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever,
                                      daemon=True)
            thread.start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port,
                                                  timeout=5)
                conn.request("GET", "/health")
                resp = conn.getresponse()
                body = resp.read().decode()
                self.assertEqual(resp.status, 200)
                self.assertTrue(body.startswith("ok"))
                self.assertIn("sie_encode=failed", body)
                conn.request("POST", "/webhook",
                             body=json.dumps(SAMPLE_PAYLOAD),
                             headers={"Content-Type": "application/json"})
                resp = conn.getresponse()
                out = json.loads(resp.read().decode())
                self.assertEqual(resp.status, 200)
                self.assertEqual(len(out["replies"]), 3)
            finally:
                server.shutdown()
                server.server_close()

    # -- #15 flat extraction ----------------------------------------------
    def test_extract_flat_no_false_single_letter(self):
        self.assertIsNone(extract_flat("I paid a 5000 advance"))
        self.assertEqual(extract_flat("B101 se payment kiya"), "B-101")
        self.assertEqual(extract_flat("flat B 101 se"), "B-101")
        self.assertIsNone(extract_flat("paid on 03 Dec 2026"))

    # -- #17 propose tie ----------------------------------------------------
    def test_propose_tenant_tie_is_ambiguous(self):
        from rentagent.reconcile import _propose_tenant
        tenants = [
            {"tenant_id": "T5", "name": "Rahul Mehta", "flat": "B-207",
             "aliases": ["Rahul"], "balance_due_inr": 5000,
             "language": "english"},
            {"tenant_id": "T7", "name": "Rahul Verma", "flat": "C-101",
             "aliases": ["Rahul"], "balance_due_inr": 5000,
             "language": "english"},
        ]
        proposal = _propose_tenant(
            {"amount_inr": 5000, "narration": "UPI/RAHUL Dec rent"},
            tenants)
        self.assertIsNone(proposal["tenant_id"])
        self.assertIn("ambiguous", " ".join(proposal["evidence"]))
        # An ambiguous proposal must not suppress either reminder.
        sweep = [{"proposed_tenant_id": None}]
        drafts = due_reminders({"month": "2026-12", "tenants": tenants},
                               sweep)
        self.assertEqual({d["tenant_id"] for d in drafts}, {"T5", "T7"})

    # -- #18 sweep: guard-held UTR not resurfaced ---------------------------
    def test_sweep_does_not_resurface_guard_held_utr(self):
        out = run(LEDGER, [
            {"case_id": "g1", "format": "text",
             "received_at": "2026-12-03T10:00:00+05:30",
             "text": "Priya Sharma B-101, I have not paid ₹10,700 yet, "
                     "this is wrong, UTR 335612098745"}],
            statement=STATEMENT)
        self.assertEqual(out["results"][0]["rule"]["outcome"],
                         "held_for_review")
        self.assertNotIn("335612098745",
                         [s["utr"] for s in out["bank_sweep"]])

    # -- #19 SIE entities enrich + honest labels ------------------------------
    def test_sie_entities_enrich_missing_fields(self):
        class EnrichSie(_FakeSie):
            def extract_entities(self, text):
                return {"money": ["₹10,700"], "flat number": ["B-101"]}

        ledger = json.loads(json.dumps(LEDGER))
        r = process_case(
            {"case_id": "s1", "format": "text",
             "received_at": "2026-12-03T10:00:00+05:30",
             "text": "Priya Sharma paid via UPI, screenshot attached"},
            ledger, sie=EnrichSie(), statement=STATEMENT)
        self.assertEqual(r["record"]["amount_inr"], 10700)
        self.assertEqual(r["record"]["flat"], "B-101")
        self.assertIn("amount_inr", r["record"]["sie_enriched_fields"])
        self.assertEqual(r["backends"]["extract"], "sie")
        self.assertEqual(r["rule"]["outcome"], "paid")

    def test_sie_entities_noop_not_claimed_as_contribution(self):
        class EnrichSie(_FakeSie):
            def extract_entities(self, text):
                return {"money": ["₹10,700"]}

        ledger = json.loads(json.dumps(LEDGER))
        fake = EnrichSie(encode_ok=False)  # matching falls back too
        r = process_case(CASES[0], ledger, sie=fake, statement=STATEMENT)
        self.assertEqual(r["backends"]["extract"], "sie-noop")
        self.assertEqual(r["backend"], "local-fallback")

    # -- #20 probe failure surfaces -------------------------------------------
    def test_sie_probe_failure_logged(self):
        import contextlib
        import io
        import os
        import types
        from unittest import mock
        from rentagent.sie import SieClient
        fake_sdk = types.ModuleType("sie_sdk")

        class FakeItem:
            def __init__(self, **kw):
                self.kw = kw

        class FakeClient:
            def __init__(self, **kw):
                pass

            def encode(self, model, items):
                raise ConnectionError("down")

        fake_sdk.SIEClient = FakeClient
        fake_sdk.Item = FakeItem
        err = io.StringIO()
        with mock.patch.dict(sys.modules, {"sie_sdk": fake_sdk}), \
                mock.patch.dict(os.environ, {"SIE_API_KEY": "test-key"}), \
                contextlib.redirect_stderr(err):
            client = SieClient()
        self.assertIs(client.capabilities["encode"], False)
        self.assertIn("probe", err.getvalue().lower())

    # -- #21 OCR None ----------------------------------------------------------
    def test_sie_ocr_none_returns_empty_not_string(self):
        from rentagent.sie import SieClient
        client = SieClient.__new__(SieClient)
        client.capabilities = {}
        client.last_error = None
        client._Item = lambda **kw: kw

        class FakeSdkClient:
            def extract(self, model, item):
                return None

        client._client = FakeSdkClient()
        self.assertEqual(
            client.ocr_image(ROOT / "data" / "upi-screenshot-amit.png"),
            "")

    # -- #22 name score best alias ---------------------------------------------
    def test_name_score_best_alias_wins(self):
        match = match_tenant(extract_record(CASES[1]), LEDGER)
        self.assertEqual(match["tenant_id"], "T1")
        self.assertEqual(match["confidence"], 0.8)
        self.assertIn("204 wale", " ".join(match["evidence"]))

    # -- #23 reply month = billing month ----------------------------------------
    def test_reply_month_is_billing_month(self):
        record = {"language": "english", "amount_inr": 10900,
                  "reference": "335612098745", "mode": "upi",
                  "date": "2027-01-15"}
        t = {"name": "Priya Sharma", "language": "english"}
        rule = {"outcome": "paid", "balance_after_inr": 0,
                "credit_after_inr": 0, "flags": [], "late_fee_inr": 200}
        guard = {"decision": "send", "flags": [], "reason": "ok"}
        reply = compose_reply(record, t, rule, guard,
                              month_label="2026-12")
        self.assertIn("December rent + maintenance", reply["text"])
        self.assertNotIn("January", reply["text"])
        # End-to-end: January payment for December dues names December.
        ledger = json.loads(json.dumps(LEDGER))
        r = process_case(
            {"case_id": "j1", "format": "text",
             "received_at": "2027-01-01T10:00:00+05:30",
             "text": "Priya Sharma B-101 paid ₹10,900 via UPI "
                     "UTR 999999999990"}, ledger, statement=STATEMENT)
        self.assertEqual(r["rule"]["outcome"], "paid")
        self.assertIn("December", r["reply"]["text"])
        self.assertNotIn("January", r["reply"]["text"])

    # -- #24 language casing ------------------------------------------------------
    def test_language_casing_normalized(self):
        record = {"language": "english", "amount_inr": 10700,
                  "reference": "335612098745", "mode": "upi",
                  "date": "2026-12-03"}
        rule = {"outcome": "paid", "balance_after_inr": 0,
                "credit_after_inr": 0, "flags": [], "late_fee_inr": 0}
        guard = {"decision": "send", "flags": [], "reason": "ok"}
        for raw, expected in (("Hindi", "hindi"), ("ENGLISH", "english"),
                              (" Hinglish ", "hinglish")):
            reply = compose_reply(
                record, {"name": "Priya Sharma", "language": raw},
                rule, guard)
            self.assertEqual(reply["language"], expected)

    # -- #27 statement reload --------------------------------------------------------
    def test_statement_reloader_picks_up_changes(self):
        import os
        from rentagent.webhook import StatementReloader
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "s.csv"
            path.write_text(
                "date,utr,amount_inr,narration\n"
                "2026-12-03,111111111111,5000,UPI/a\n", encoding="utf-8")
            reloader = StatementReloader(path)
            self.assertEqual(list(reloader.get()), ["111111111111"])
            path.write_text(
                "date,utr,amount_inr,narration\n"
                "2026-12-03,111111111111,5000,UPI/a\n"
                "2026-12-04,222222222222,6000,UPI/b\n", encoding="utf-8")
            st = path.stat()
            os.utime(path, (st.st_atime + 10, st.st_mtime + 10))
            self.assertEqual(sorted(reloader.get()),
                             ["111111111111", "222222222222"])

    # -- #28 unsupported message types logged ------------------------------------------
    def test_unsupported_message_type_logged(self):
        import contextlib
        import io
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            cases = payload_to_cases({"entry": [{"changes": [{"value": {
                "messages": [{"type": "sticker", "id": "wamid.st1",
                              "sticker": {"id": "s1"}}]}}]}]})
        self.assertEqual(cases, [])
        self.assertIn("unsupported", err.getvalue().lower())
        self.assertIn("sticker", err.getvalue())

    # -- #30 fsync + lock ----------------------------------------------------------------
    def test_ledger_store_fsync_and_lock(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            store = LedgerStore(Path(tmp) / "state.json", LEDGER)
            self.assertTrue(hasattr(store, "lock"))
            with mock.patch("os.fsync") as fsync:
                store.save()
            self.assertTrue(fsync.called)
            reloaded = LedgerStore(Path(tmp) / "state.json")
            self.assertEqual(len(reloaded.ledger["tenants"]), 6)

    # -- sigmoid overflow (sie.py) ----------------------------------------------------------
    def test_sigmoid_extreme_logits_no_overflow(self):
        self.assertEqual(sigmoid(-1000.0), 0.0)
        self.assertEqual(sigmoid(1000.0), 1.0)
        self.assertAlmostEqual(sigmoid(-5.0), 0.0067, places=3)


class TestChatGptCrosscheck20261208(unittest.TestCase):
    """Regression tests from the 8 Dec 2026 ChatGPT cross-check."""

    # -- (a) webhook signature fail-closed + env-only verify token ----
    def test_unsigned_post_fails_closed_without_optin(self):
        from rentagent.webhook import decode_webhook_body
        # No secret, no opt-in: 403 (was 200 — fail-open).
        status, payload, verdict = decode_webhook_body(
            b"{}", None, None, allow_unsigned=False)
        self.assertEqual(status, 403)
        self.assertIsNone(payload)
        self.assertEqual(verdict, "unverified-no-secret")
        # Secret set but mismatched: 403 (already failed closed).
        status, _, verdict = decode_webhook_body(
            b"{}", "sha256=bad", "s3cret", allow_unsigned=True)
        self.assertEqual((status, verdict), (403, "invalid"))
        # Explicit opt-in (param and env var) admits unsigned demos.
        status, payload, _ = decode_webhook_body(
            b"{}", None, None, allow_unsigned=True)
        self.assertEqual((status, payload), (200, {}))
        import os
        from unittest import mock
        with mock.patch.dict(os.environ,
                             {"RENTAGENT_ALLOW_UNSIGNED": "1"}):
            status, _, _ = decode_webhook_body(b"{}", None, None)
        self.assertEqual(status, 200)

    def test_verify_token_env_only_random_fallback_not_logged(self):
        import contextlib
        import io
        import os
        from unittest import mock
        from rentagent.webhook import resolve_verify_token
        # The old public default must be gone from the source.
        source = (ROOT / "rentagent" / "webhook.py").read_text(
            encoding="utf-8")
        self.assertNotIn("rentagent-" + "demo-verify", source)
        err = io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=True), \
                contextlib.redirect_stderr(err):
            token = resolve_verify_token()
        self.assertGreaterEqual(len(token), 20)
        self.assertNotIn(token, err.getvalue())  # logged once, no value
        self.assertIn("WHATSAPP_VERIFY_TOKEN", err.getvalue())
        with mock.patch.dict(
                os.environ, {"WHATSAPP_VERIFY_TOKEN": "chosen-token"}):
            self.assertEqual(resolve_verify_token(), "chosen-token")

    # -- (b) sender binding -------------------------------------------
    def test_sender_mismatch_guard_held_never_credits(self):
        ledger = json.loads(json.dumps(LEDGER))
        t2 = next(t for t in ledger["tenants"] if t["tenant_id"] == "T2")
        t2["phone"] = "919876543210"
        case = {"case_id": "sb1", "format": "text", "from": "919000000099",
                "received_at": "2026-12-03T10:00:00+05:30",
                "text": "Priya Sharma B-101 paid ₹10,700 via UPI "
                        "UTR 335612098745"}
        r = process_case(case, ledger, statement=STATEMENT)
        self.assertEqual(r["sender_binding"]["status"], "mismatch")
        self.assertEqual(r["rule"]["outcome"], "held_for_review")
        self.assertIn("sender_mismatch", r["rule"]["flags"])
        self.assertIsNone(r["ledger_update"])
        self.assertEqual(t2["payments"], [])
        self.assertEqual(t2["balance_due_inr"], 10700)
        # The tenant's own number (bare 10-digit form) binds + credits.
        r2 = process_case({**case, "case_id": "sb2", "from": "9876543210"},
                          ledger, statement=STATEMENT)
        self.assertEqual(r2["sender_binding"]["status"], "bound")
        self.assertEqual(r2["rule"]["outcome"], "paid")

    def test_sender_unbound_flagged_when_no_phone_on_file(self):
        ledger = json.loads(json.dumps(LEDGER))
        r = process_case(CASES[0], ledger, statement=STATEMENT)
        self.assertTrue(r["sender_binding"]["sender_unbound"])
        self.assertEqual(r["rule"]["outcome"], "paid")  # behavior kept

    # -- (c) claimed dates ----------------------------------------------
    def test_invalid_explicit_date_needs_clarification(self):
        ledger = json.loads(json.dumps(LEDGER))
        r = process_case(
            {"case_id": "dt1", "format": "text",
             "received_at": "2026-12-03T10:00:00+05:30",
             "text": "Priya Sharma B-101 paid ₹10,700 on 31/02/2026 "
                     "via UPI UTR 335612098745"},
            ledger, statement=STATEMENT)
        self.assertEqual(r["rule"]["outcome"], "needs_clarification")
        self.assertEqual(r["reply"]["status"], "ask")
        self.assertIn("date", r["reply"]["text"])
        self.assertIsNone(r["ledger_update"])
        t2 = next(t for t in ledger["tenants"] if t["tenant_id"] == "T2")
        self.assertEqual(t2["payments"], [])
        self.assertEqual(t2["balance_due_inr"], 10700)

    def test_late_fee_uses_statement_date_when_confirmed(self):
        ledger = json.loads(json.dumps(LEDGER))
        statement = {"111111111111": {"date": "2026-12-04",
                                      "amount_inr": 10700,
                                      "narration": "UPI/Priya"}}
        # Received 10 Dec (would be late) but the bank settled 4 Dec.
        r = process_case(
            {"case_id": "dt2", "format": "text",
             "received_at": "2026-12-10T10:00:00+05:30",
             "text": "Priya Sharma B-101 paid ₹10,700 via UPI "
                     "UTR 111111111111"},
            ledger, statement=statement)
        self.assertEqual(r["reconciliation"]["settlement"], "confirmed")
        self.assertEqual(r["rule"]["pay_date_source"], "statement")
        self.assertEqual(r["rule"]["pay_date_used"], "2026-12-04")
        self.assertEqual(r["rule"]["late_fee_inr"], 0)
        self.assertEqual(r["rule"]["outcome"], "paid")

    def test_claimed_date_window_for_late_fee(self):
        # Claimed 3 Dec, received 10 Dec: outside ±3 days -> received
        # date decides (late fee), flagged.
        ledger = json.loads(json.dumps(LEDGER))
        r = process_case(
            {"case_id": "dt3", "format": "text",
             "received_at": "2026-12-10T10:00:00+05:30",
             "text": "Priya Sharma B-101 paid ₹10,700 on 03/12/2026 "
                     "via UPI UTR 222222222222"},
            ledger, statement={})
        self.assertIn("claimed_date_out_of_window", r["rule"]["flags"])
        self.assertEqual(r["rule"]["pay_date_used"], "2026-12-10")
        self.assertEqual(r["rule"]["late_fee_inr"], 200)
        # Claimed 7 Dec, received 9 Dec: inside the window -> claimed
        # date decides (on the grace deadline, no fee).
        ledger = json.loads(json.dumps(LEDGER))
        r = process_case(
            {"case_id": "dt4", "format": "text",
             "received_at": "2026-12-09T10:00:00+05:30",
             "text": "Priya Sharma B-101 paid ₹10,700 on 07/12/2026 "
                     "via UPI UTR 222222222222"},
            ledger, statement={})
        self.assertEqual(r["rule"]["pay_date_source"], "claimed")
        self.assertEqual(r["rule"]["pay_date_used"], "2026-12-07")
        self.assertEqual(r["rule"]["late_fee_inr"], 0)
        self.assertEqual(r["rule"]["outcome"], "paid")

    # -- (d) credit consumption / month rollover -------------------------
    def test_month_rollover_applies_credit(self):
        from rentagent.rules import rollover_month
        ledger = json.loads(json.dumps(LEDGER))
        t2 = next(t for t in ledger["tenants"] if t["tenant_id"] == "T2")
        t4 = next(t for t in ledger["tenants"] if t["tenant_id"] == "T4")
        t6 = next(t for t in ledger["tenants"] if t["tenant_id"] == "T6")
        t2["balance_due_inr"] = 0
        t2["credit_inr"] = 300
        t2["late_fee_charged_for"] = "2026-12"
        t4["balance_due_inr"] = 1000  # carried partial
        t6["balance_due_inr"] = 0
        t6["credit_inr"] = 20000  # credit beyond one month's dues
        out = rollover_month(ledger, "2027-01")
        self.assertEqual(ledger["month"], "2027-01")
        self.assertEqual(t2["balance_due_inr"], 10700 - 300)
        self.assertEqual(t2["credit_inr"], 0)
        self.assertIsNone(t2["late_fee_charged_for"])
        self.assertEqual(t4["balance_due_inr"], 1000 + 9000)
        self.assertEqual(t6["balance_due_inr"], 0)
        self.assertEqual(t6["credit_inr"], 20000 - 7900)
        self.assertEqual(out["tenants"]["T2"]["credit_applied_inr"], 300)
        # Rolling into the same/earlier month would double-charge.
        with self.assertRaises(ValueError):
            rollover_month(ledger, "2027-01")
        # End-to-end via run(): rollover happens before cases; without
        # it the single-month demo ledger is untouched.
        out = run(LEDGER, [], statement=STATEMENT,
                  rollover_to="2027-01")
        self.assertEqual(out["rollover"]["to_month"], "2027-01")
        self.assertEqual(out["updated_ledger"]["month"], "2027-01")
        out = run(LEDGER, [], statement=STATEMENT)
        self.assertIsNone(out["rollover"])
        self.assertEqual(out["updated_ledger"]["month"], "2026-12")

    # -- (e) rerank completeness ------------------------------------------
    def test_rerank_missing_or_duplicate_candidates_discarded(self):
        from rentagent.sie import SieClient
        client = SieClient.__new__(SieClient)
        client.capabilities = {}
        client.last_error = None
        client._Item = lambda **kw: kw

        class FakeSdkClient:
            def __init__(self, scores):
                self.scores = scores

            def score(self, model, query, items):
                return {"scores": self.scores}

        def entry(i, s=0.5):
            return {"item_id": f"item-{i}", "score": s}

        client._client = FakeSdkClient([entry(0), entry(1)])  # 2 of 3
        self.assertIsNone(client.rerank("q", ["a", "b", "c"]))
        self.assertIs(client.capabilities["rerank"], False)
        client._client = FakeSdkClient([entry(0), entry(0), entry(1)])
        self.assertIsNone(client.rerank("q", ["a", "b", "c"]))
        client._client = FakeSdkClient([entry(0, 0.9), entry(1, 0.1),
                                        entry(2, 0.5)])
        self.assertEqual(client.rerank("q", ["a", "b", "c"]),
                         [0.9, 0.1, 0.5])

    def test_matching_invalid_rerank_falls_back_encode_only(self):
        class ShortRerankSie(_FakeSie):
            def rerank(self, query, candidates):
                return [0.5]  # missing candidates: must be discarded

        rec = extract_record(CASES[0])
        bad = match_tenant(rec, LEDGER, sie=ShortRerankSie())
        self.assertEqual(bad["matching_backend"], "sie-encode")
        self.assertEqual(bad["rerank_status"], "invalid_fallback")
        # Confidence identical to the no-rerank run: nothing was
        # silently scored 0 for the missing candidates.
        plain = match_tenant(rec, LEDGER, sie=_FakeSie())
        self.assertEqual(plain["rerank_status"], "unavailable")
        self.assertEqual(bad["confidence"], plain["confidence"])

    # -- (f) statement duplicate UTR ---------------------------------------
    def test_statement_duplicate_utr_keeps_first_and_flags(self):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "s.csv"
            path.write_text(
                "date,utr,amount_inr,narration\n"
                "2026-12-03,123456789012,5000,UPI/first\n"
                "2026-12-04,123456789012,9999,UPI/duplicate row\n",
                encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                statement = load_statement(path)
            entry = statement["123456789012"]
            self.assertEqual(entry["amount_inr"], 5000)  # first kept
            self.assertEqual(entry["date"], "2026-12-03")
            self.assertEqual(entry["duplicate_count"], 1)
            self.assertEqual(entry["duplicates"][0]["amount_inr"], 9999)
            self.assertIn("duplicate", err.getvalue().lower())

    # -- (g) same-day-same-amount heuristic ---------------------------------
    def test_second_payment_distinct_reference_not_held(self):
        ledger = json.loads(json.dumps(LEDGER))
        t2 = next(t for t in ledger["tenants"] if t["tenant_id"] == "T2")
        base = {"format": "text",
                "received_at": "2026-12-03T10:00:00+05:30"}
        r1 = process_case(
            {**base, "case_id": "g1",
             "text": "Priya Sharma B-101 paid ₹5,000 via UPI "
                     "UTR 111111111111"}, ledger, statement={})
        self.assertEqual(r1["rule"]["outcome"], "partial")
        # Same day, same amount, DISTINCT reference: legitimate.
        r2 = process_case(
            {**base, "case_id": "g2",
             "text": "Priya Sharma B-101 paid ₹5,000 via UPI "
                     "UTR 222222222222"}, ledger, statement={})
        self.assertEqual(r2["rule"]["outcome"], "partial")
        self.assertEqual(t2["balance_due_inr"], 700)
        # Same day, same amount, NO reference: stays held.
        r3 = process_case(
            {**base, "case_id": "g3",
             "text": "Priya Sharma B-101 paid ₹5,000 cash"},
            ledger, statement={})
        self.assertEqual(r3["rule"]["outcome"], "duplicate_hold")
        self.assertIsNone(r3["ledger_update"])
        self.assertEqual(t2["balance_due_inr"], 700)
        self.assertEqual(len(t2["payments"]), 2)


if __name__ == "__main__":
    unittest.main()
