#!/usr/bin/env bash
# Demo: 6 cases, 4 input formats (incl. screenshot image via SIE GLM-OCR), 3 languages.
# case-1 English UPI text -> paid
# case-2 Hinglish voice note, messy name+flat -> matched with evidence -> paid
# case-3 Hindi receipt photo -> partial, balance carried
# case-4 unclear Hinglish -> agent asks, no guess
# case-5 duplicate UTR screenshot -> held for human review
# case-6 UPI screenshot IMAGE -> OCR -> paid, bank-confirmed
set -euo pipefail
cd "$(dirname "$0")"
python3 -m rentagent.agent --ledger data/ledger.json --cases data/cases.json --outdir out
echo
echo "== Structured JSON (messy-match case) =="
python3 -c "import json; d=json.load(open('out/results.json')); print(json.dumps(d['results'][1], indent=2, ensure_ascii=False))"
