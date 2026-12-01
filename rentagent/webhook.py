"""WhatsApp webhook surface — the agent as a real messaging endpoint.

Accepts Meta WhatsApp Cloud API-shaped webhook payloads
(entry[].changes[].value.messages[]) for text, image and audio
messages, runs the collection pipeline, and returns WhatsApp
send-message-shaped replies. Stdlib-only HTTP server; the payload
handler is a pure function so it is unit-testable without sockets.

Run:  python3 -m rentagent.webhook --ledger data/ledger.json \
          --statement data/bank_statement.csv --port 8080
Test: python3 -m rentagent.webhook --selftest
"""

from __future__ import annotations

import argparse
import copy
import json
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .agent import process_case
from .reconcile import load_statement
from .sie import make_sie_client


def payload_to_cases(payload: dict) -> list[dict]:
    """Meta Cloud API webhook payload -> pipeline case dicts."""
    cases: list[dict] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for msg in value.get("messages", []):
                ts = msg.get("timestamp")
                received = (datetime.fromtimestamp(int(ts), tz=timezone.utc)
                            .isoformat() if ts else
                            datetime.now(timezone.utc).isoformat())
                base = {"case_id": f"wa-{msg.get('id', len(cases))}",
                        "channel": "whatsapp", "received_at": received,
                        "from": msg.get("from", "")}
                mtype = msg.get("type")
                if mtype == "text":
                    cases.append({**base, "format": "text",
                                  "text": msg["text"]["body"]})
                elif mtype == "image":
                    img = msg.get("image", {})
                    cases.append({**base, "format": "image",
                                  "image_path": img.get("path", ""),
                                  "text": img.get("caption", "")})
                elif mtype == "audio":
                    aud = msg.get("audio", {})
                    cases.append({**base, "format": "voice_transcript",
                                  "text": aud.get("transcript", "")})
    return cases


def handle_payload(payload: dict, ledger: dict, sie=None,
                   statement: dict | None = None) -> dict:
    """Run every message in the payload; return send-shaped replies."""
    working = copy.deepcopy(ledger)
    replies = []
    for case in payload_to_cases(payload):
        result = process_case(case, working, sie=sie, statement=statement)
        reply = result["reply"]
        replies.append({
            "messaging_product": "whatsapp",
            "to": case.get("from", ""),
            "type": "text",
            "text": {"body": reply["text"]},
            "agent_status": reply["status"],       # sent | ask | held_for_review
            "rule_outcome": result["rule"]["outcome"],
            "settlement": result.get("reconciliation", {}).get("settlement"),
        })
    return {"replies": replies, "updated_ledger": working}


SAMPLE_PAYLOAD = {
    "object": "whatsapp_business_account",
    "entry": [{"id": "WABA-DEMO", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp",
        "messages": [
            {"from": "919000000002", "id": "wamid.demo1",
             "timestamp": "1796180000", "type": "text",
             "text": {"body": "Hi, this is Priya Sharma from B-101. I have "
                              "paid ₹10,700 for December rent and maintenance "
                              "via UPI. UTR: 335612098745. Please confirm."}},
            {"from": "919000000001", "id": "wamid.demo2",
             "timestamp": "1796183600", "type": "audio",
             "audio": {"transcript": "bhaiya main Ramesh bol raha hu 204 wale "
                                     "flat se, maine barah hazar paanch sau "
                                     "bhej diye hain UPI se, reference number "
                                     "hai 918273645501, December ka rent aur "
                                     "maintenance dono ho gaya"}},
            {"from": "919000000099", "id": "wamid.demo3",
             "timestamp": "1796187200", "type": "text",
             "text": {"body": "bhaiya paise bhej diye hain, dekh lena"}},
        ]}}]}],
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="WhatsApp webhook for the "
                                                 "Rent & Maintenance Agent")
    parser.add_argument("--ledger", type=Path, default=Path("data/ledger.json"))
    parser.add_argument("--statement", type=Path,
                        default=Path("data/bank_statement.csv"))
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    ledger = json.loads(args.ledger.read_text(encoding="utf-8"))
    statement = (load_statement(args.statement)
                 if args.statement.exists() else None)
    sie = make_sie_client()

    if args.selftest:
        out = handle_payload(SAMPLE_PAYLOAD, ledger, sie=sie,
                             statement=statement)
        print(json.dumps({"replies": out["replies"]}, indent=2,
                         ensure_ascii=False))
        return 0

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # health + Meta verification handshake
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length) or b"{}")
            out = handle_payload(payload, ledger, sie=sie,
                                 statement=statement)
            body = json.dumps({"replies": out["replies"]},
                              ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):  # keep stdout clean
            pass

    print(f"WhatsApp webhook listening on :{args.port} "
          f"(backend: {'sie' if sie else 'local-fallback'})")
    HTTPServer(("0.0.0.0", args.port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
