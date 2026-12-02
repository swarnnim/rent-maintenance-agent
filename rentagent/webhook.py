"""WhatsApp webhook surface — the agent as a real messaging endpoint.

Accepts Meta WhatsApp Cloud API-shaped webhook payloads
(entry[].changes[].value.messages[]) for text, image and audio
messages, runs the collection pipeline, and returns WhatsApp
send-message-shaped replies. Stdlib-only HTTP server; the payload
handler is a pure function so it is unit-testable without sockets.

Prototype scope, stated plainly:
- Ledger state persists to a JSON store file (atomic write) so
  duplicate protection holds across separate webhook calls.
- GET answers Meta's verification handshake (hub.challenge) when the
  verify token matches WHATSAPP_VERIFY_TOKEN (demo default labelled
  below — set a real token before any deployment).
- POST verifies X-Hub-Signature-256 when WHATSAPP_APP_SECRET is set;
  without a secret the signature is logged as unverified, never
  claimed as verified.
- Real Meta image/audio messages carry media IDs, not files or
  transcripts. Media fetch/transcription are not configured in this
  prototype: such messages are labelled (media_fetch:
  not_configured) and the agent asks the tenant for details instead
  of inventing content. Demo payloads may carry a local `path` /
  `transcript` field to exercise the pipeline offline.

Run:  python3 -m rentagent.webhook --ledger data/ledger.json \
          --statement data/bank_statement.csv --port 8080
Test: python3 -m rentagent.webhook --selftest
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import hmac
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .agent import process_case
from .reconcile import load_statement
from .sie import make_sie_client

DEMO_VERIFY_TOKEN = "rentagent-demo-verify"  # demo only; override via env


class LedgerStore:
    """JSON-file ledger state with atomic persistence.

    Loads the state file when present (so restarts keep recorded
    payments and duplicate protection), otherwise seeds from the
    initial ledger. save() writes via a temp file + os.replace so a
    crash mid-write never corrupts the state.
    """

    def __init__(self, path: str | Path, initial_ledger: dict | None = None):
        self.path = Path(path)
        if self.path.exists():
            self.ledger = json.loads(self.path.read_text(encoding="utf-8"))
        elif initial_ledger is not None:
            self.ledger = copy.deepcopy(initial_ledger)
        else:
            raise FileNotFoundError(
                f"no ledger state at {self.path} and no initial ledger")

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent),
                                   prefix=".ledger-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self.ledger, fh, indent=2, ensure_ascii=False)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


def verify_signature(body: bytes, signature_header: str | None,
                     app_secret: str | None) -> str:
    """Meta X-Hub-Signature-256 check.

    Returns "verified", "invalid", or "unverified-no-secret" — the
    last is the honest prototype state when no secret is configured.
    """
    if not app_secret:
        return "unverified-no-secret"
    if not signature_header:
        return "invalid"
    expected = "sha256=" + hmac.new(
        app_secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return ("verified" if hmac.compare_digest(expected, signature_header)
            else "invalid")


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
                    case = {**base, "format": "image",
                            "image_path": img.get("path", ""),
                            "text": img.get("caption", "")}
                    if img.get("id") and not img.get("path"):
                        # Real Meta payloads carry a media ID. Fetch is
                        # not configured: label it; OCR reports
                        # unavailable and the agent asks for details.
                        case["media_id"] = img["id"]
                        case["media_fetch"] = "not_configured"
                    cases.append(case)
                elif mtype == "audio":
                    aud = msg.get("audio", {})
                    case = {**base, "format": "voice_transcript",
                            "text": aud.get("transcript", "")}
                    if aud.get("id") and not aud.get("transcript"):
                        case["media_id"] = aud["id"]
                        case["media_fetch"] = "not_configured"
                    cases.append(case)
    return cases


def handle_payload(payload: dict, ledger: dict, sie=None,
                   statement: dict | None = None,
                   store: LedgerStore | None = None) -> dict:
    """Run every message in the payload; return send-shaped replies.

    With a LedgerStore, the store's ledger is mutated in place and
    persisted after the payload, so duplicate protection holds across
    calls. Without one, a deep copy is used (stateless, for tests).
    """
    working = store.ledger if store is not None else copy.deepcopy(ledger)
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
    if store is not None:
        store.save()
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
    parser.add_argument("--state", type=Path,
                        default=Path("out/webhook-state.json"),
                        help="persistent ledger state file")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    ledger = json.loads(args.ledger.read_text(encoding="utf-8"))
    statement = (load_statement(args.statement)
                 if args.statement.exists() else None)
    sie = make_sie_client()
    verify_token = os.environ.get("WHATSAPP_VERIFY_TOKEN",
                                  DEMO_VERIFY_TOKEN)
    app_secret = os.environ.get("WHATSAPP_APP_SECRET")

    if args.selftest:
        out = handle_payload(SAMPLE_PAYLOAD, ledger, sie=sie,
                             statement=statement)
        print(json.dumps({"replies": out["replies"]}, indent=2,
                         ensure_ascii=False))
        return 0

    store = LedgerStore(args.state, ledger)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # health + Meta verification handshake
            params = parse_qs(urlparse(self.path).query)
            if params.get("hub.mode", [""])[0] == "subscribe":
                if params.get("hub.verify_token", [""])[0] == verify_token:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(
                        params.get("hub.challenge", [""])[0].encode())
                else:
                    self.send_response(403)
                    self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length) or b"{}"
            verdict = verify_signature(
                raw, self.headers.get("X-Hub-Signature-256"), app_secret)
            if verdict == "invalid":
                self.send_response(403)
                self.end_headers()
                return
            if verdict == "unverified-no-secret":
                print("webhook: signature unverified "
                      "(WHATSAPP_APP_SECRET not configured)",
                      file=sys.stderr)
            payload = json.loads(raw)
            out = handle_payload(payload, ledger, sie=sie,
                                 statement=statement, store=store)
            body = json.dumps({"replies": out["replies"]},
                              ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):  # keep stdout clean
            pass

    print(f"WhatsApp webhook listening on :{args.port} "
          f"(backend: {'sie' if sie else 'local-fallback'}, "
          f"state: {args.state})")
    HTTPServer(("0.0.0.0", args.port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
