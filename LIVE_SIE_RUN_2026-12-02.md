# Live SIE run — 2 Dec 2026

Run: `SIE_API_KEY=<event key> python3 -m rentagent.agent --ledger data/ledger.json --cases data/cases.json --outdir out`
against SIE Serverless (`https://api.superlinked.com`, sie-sdk 0.11.5),
account samrock9589@gmail.com, $20 starter balance.

Models actually served (verified against the live catalog):
- encode: `BAAI/bge-m3` (dense 1024)
- score: `Qwen/Qwen3-Reranker-0.6B` (probabilities in [0, 1]; the
  `BAAI/bge-reranker-v2-m3` named in early docs is not in the
  Serverless catalog)
- extract: `urchade/gliner_multi-v2.1` (threshold 0.3)
- OCR: `zai-org/GLM-OCR` (25 credits/image)

Per-case backends from `out/results.json` (top-level backend `sie`
only when an SIE capability contributed data):

| case | backend | capabilities |
|---|---|---|
| case-1 | sie | ocr=None extract=sie matching=sie-encode+rerank |
| case-2 | sie | ocr=None extract=sie matching=sie-encode+rerank |
| case-3 | sie | ocr=None extract=sie matching=sie-encode+rerank |
| case-4 | sie | ocr=None extract=sie matching=sie-encode+rerank |
| case-5 | sie | ocr=None extract=sie matching=sie-encode+rerank |
| case-6 | sie | ocr=sie extract=sie matching=sie-encode+rerank |

Summary (identical to the offline fallback run):

```json
{"cases": 6, "paid": 3, "paid_with_credit": 0, "partial": 1, "asked": 1, "held_for_review": 1, "replies_sent": 4, "credits_confirmed": 2, "credits_provisional": 1, "utrs_in_statement": 3, "bank_credits_unclaimed": 1, "reminders_drafted": 2, "images_ocrd": 1}
```

Case-6 GLM-OCR read of `data/upi-screenshot-amit.png` (verbatim entity
text): "UPI Payment Successful / 03 Dec 2026, 11:48 AM / Rs 14,500 /
To Shree Heights Society / From Amit Patel / Flat A-305 / UTR
771204558901 / Date December rent and maintenance" → record
amount=14500, flat=A-305, mode=upi, ref=771204558901 → matched T3 at
0.956 confidence → paid, bank-confirmed.

Credits: encode 1, score 1, extract 1 per call batch; OCR 25/image.
Whole demo run ≈ 35 credits ≈ $0.0035 of the $20 starter balance
(10,000 credits = $1).
