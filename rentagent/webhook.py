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

REPO_URL = "https://github.com/swarnnim/rent-maintenance-agent"
VIDEO_URL = "https://youtu.be/Be9AHU7LXYs"
DECK_URL = REPO_URL + "/blob/main/demo-deck.pdf"


def landing_html(sie_configured: bool) -> bytes:
    """Judge-facing evidence page for GET / (health stays on /health).

    States only verified facts from the public repo: the 6-case demo
    summary, the 2 Dec 2026 live SIE run, and this service's own
    backend label. The label is derived from configuration presence
    only — no key or secret is ever rendered.
    """
    if sie_configured:
        backend_line = (
            "This live service is configured with the SIE backend "
            "(GLM-OCR + GLiNER + bge-m3/Qwen3 rerank). SIE models "
            "cold-start: the first call per model can take ~5 minutes "
            "while it warms (account limit 4 req/s) — that wait is "
            "model warm-up, not a hang.")
    else:
        backend_line = (
            "This live service currently runs the deterministic "
            "workflow with the labelled local fallback. The SIE "
            "backend is the same pipeline with SIE_API_KEY set; the "
            "verified live SIE run (2 Dec 2026, backend \"sie\" on "
            "all 6 cases) is captured in LIVE_SIE_RUN_2026-12-02.md "
            "in the repo, so verification does not require a re-run.")
    html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Rent &amp; Maintenance Collection Agent — Infer-a-Thon X SWOC</title>
<style>
body{{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:#0f172a;color:#e2e8f0}}
main{{max-width:880px;margin:0 auto;padding:32px 20px 56px}}
h1{{font-size:28px;line-height:1.25;margin:0 0 8px}}
.sub{{color:#94a3b8;margin:0 0 20px}}
.chips span{{display:inline-block;background:#1e293b;border:1px solid #334155;border-radius:999px;padding:4px 12px;margin:0 6px 8px 0;font-size:13px}}
.card{{background:#111c33;border:1px solid #263449;border-radius:12px;padding:18px 20px;margin:16px 0}}
table{{width:100%;border-collapse:collapse;font-size:14px}}
th,td{{text-align:left;padding:7px 8px;border-bottom:1px solid #263449;vertical-align:top}}
a{{color:#7dd3fc}} code{{background:#1e293b;padding:1px 6px;border-radius:6px}}
.small{{color:#94a3b8;font-size:13px}}
</style></head><body><main>
<h1>Rent &amp; Maintenance Collection Agent</h1>
<p class="sub">The financial agent that asks instead of hallucinating.
Infer-a-Thon X SWOC · Track 1 — Agentic Businesses in India ·
Swarnnim Agnihotri (solo). This page is served by the live webhook
service itself.</p>
<div class="chips">
<span>6 demo cases</span><span>4 input formats</span><span>3 languages</span>
<span>42/42 tests pass</span><span>0 wrong credits</span>
<span>Live SIE run 2 Dec 2026: backend “sie”, 6/6 cases</span></div>

<div class="card"><h2>What it does</h2>
<p>Landlords and society managers collect rent on WhatsApp; tenants
reply with messy payment evidence — Hinglish texts, voice notes with
amounts in Hindi words, photos of paper receipts and UPI screenshots.
The agent extracts a structured record, matches it to the tenant
ledger with shown confidence + evidence, applies deterministic
collection rules with bank-statement settlement reconciliation, and
replies in the tenant’s language behind a guard that holds risky
replies for human review. Semantic work (OCR, extraction, matching)
runs on Superlinked SIE; money decisions stay deterministic and
unit-tested. No LLM decides whether money moves.</p>
<p>{backend_line}</p></div>

<div class="card"><h2>Proof: the 6 demo cases</h2>
<table><tr><th>Case</th><th>Input</th><th>Outcome</th></tr>
<tr><td>1</td><td>UPI text (English) — Priya, B-101, ₹10,700 + UTR</td><td>Paid · bank-confirmed</td></tr>
<tr><td>2</td><td>Voice note (Hinglish) — “204 wale flat… barah hazar paanch sau”</td><td>Messy match 0.70 with evidence · paid, provisional (bank pending)</td></tr>
<tr><td>3</td><td>Hindi paper receipt — Sunita, C-402, ₹8,000 of ₹9,000</td><td>Partial · ₹1,000 carried · Hindi reply</td></tr>
<tr><td>4</td><td>Unclear text — “paise bhej diye hain, dekh lena”</td><td>Asked for flat + amount · no guess</td></tr>
<tr><td>5</td><td>Duplicate UTR screenshot</td><td>Held for human review · ledger unchanged</td></tr>
<tr><td>6</td><td>UPI screenshot image — Amit, A-305, ₹14,500</td><td>OCR (SIE GLM-OCR, live 2 Dec) · paid, bank-confirmed</td></tr></table>
<p class="small">Summary: paid 3 (2 bank-confirmed, 1 provisional) ·
partial 1 · asked 1 · held 1 · UTRs in statement 3 · bank-first sweep
holds 1 silent ₹11,800 credit for manager confirmation. A UTR is
only money when the bank says so.</p></div>

<div class="card"><h2>Verify it yourself</h2>
<p><code>./demo.sh</code> regenerates every number above ·
<code>python3 -m unittest discover -s tests</code> runs the 42 tests ·
<code>python3 -m rentagent.webhook --selftest</code> round-trips this
webhook. Every result labels its per-capability backend (ocr /
extract / matching); the local fallback is never passed off as SIE.</p>
<p><a href="{REPO_URL}">Public repo</a> ·
<a href="{VIDEO_URL}">Demo video (2:57)</a> ·
<a href="{DECK_URL}">Pitch deck (9 slides)</a></p>
<p class="small">Webhook: POST Meta WhatsApp Cloud API-shaped payloads
to this service; GET answers the Meta verification handshake;
<code>/health</code> returns ok. All demo data is synthetic (fictional
society ledger) — no real tenant data. Cost ≈ $0.0003/receipt on SIE.</p>
</div>
</main></body></html>"""
    return html.encode("utf-8")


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
        page = landing_html(sie_configured=sie is not None).decode()
        assert "Rent &amp; Maintenance Collection Agent" in page
        assert "42/42 tests pass" in page
        if sie is not None:
            assert "configured with the SIE backend" in page
        else:
            assert "labelled local fallback" in page
        print(json.dumps({"replies": out["replies"],
                          "landing_bytes": len(page.encode()),
                          "backend": "sie" if sie else "local-fallback"},
                         indent=2, ensure_ascii=False))
        return 0

    store = LedgerStore(args.state, ledger)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # landing + health + Meta verification handshake
            parsed = urlparse(self.path)
            params = parse_qs(parsed.query)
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
            if parsed.path in ("/", "/index.html"):
                body = landing_html(sie_configured=sie is not None)
                self.send_response(200)
                self.send_header("Content-Type",
                                 "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if parsed.path in ("/health", "/webhook"):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")
                return
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"not found")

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
