"""WhatsApp webhook surface — the agent as a real messaging endpoint.

Accepts Meta WhatsApp Cloud API-shaped webhook payloads
(entry[].changes[].value.messages[]) for text, image and audio
messages, runs the collection pipeline, and returns WhatsApp
send-message-shaped replies. Stdlib-only HTTP server; the payload
handler is a pure function so it is unit-testable without sockets.

Prototype scope, stated plainly:
- Ledger state persists to a JSON store file (atomic write + fsync)
  after EVERY message, together with processed WhatsApp message
  IDs, so duplicate protection and wamid idempotency hold across
  calls, crashes, and Meta redeliveries. The server is threaded;
  a lock serializes ledger access so /health never blocks behind
  a slow SIE call.
- The bank statement CSV reloads automatically when it changes.
- Payload-supplied image paths are confined to the media directory
  (RENTAGENT_MEDIA_DIR, default ./data) — never arbitrary file reads.
- GET answers Meta's verification handshake (hub.challenge) when the
  verify token matches WHATSAPP_VERIFY_TOKEN. There is NO public
  default token: when the env var is unset a random ephemeral token
  is generated at startup (its value is never logged), so the
  handshake fails closed until a real token is configured.
- POST verifies X-Hub-Signature-256 and fails closed: a mismatched
  signature is 403, and when WHATSAPP_APP_SECRET is unset the POST
  is 403 unless the operator explicitly opts into unsigned demo
  mode with RENTAGENT_ALLOW_UNSIGNED=1. Unsigned requests are never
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
import secrets
import sys
import tempfile
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .agent import process_case
from .reconcile import load_statement
from .sie import make_sie_client

def resolve_verify_token(env_token: str | None = None) -> str:
    """Verify token from WHATSAPP_VERIFY_TOKEN only.

    No public default: when unset, a random ephemeral token is
    generated for this process and logged ONCE without its value,
    so Meta's handshake cannot succeed until the operator sets a
    real WHATSAPP_VERIFY_TOKEN.
    """
    token = env_token if env_token is not None else os.environ.get(
        "WHATSAPP_VERIFY_TOKEN")
    if token:
        return token
    print("webhook: WHATSAPP_VERIFY_TOKEN not set; generated an "
          "ephemeral verify token for this process (value not "
          "logged) — set WHATSAPP_VERIFY_TOKEN to configure the "
          "Meta handshake", file=sys.stderr)
    return secrets.token_urlsafe(32)


def allow_unsigned_demo(env_value: str | None = None) -> bool:
    """Explicit demo opt-in for unsigned POSTs (RENTAGENT_ALLOW_UNSIGNED=1)."""
    value = env_value if env_value is not None else os.environ.get(
        "RENTAGENT_ALLOW_UNSIGNED")
    return value == "1"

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
<span>98/98 tests pass</span><span>0 wrong credits</span>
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
<tr><td>2</td><td>Voice note (Hinglish) — “204 wale flat… barah hazar paanch sau”</td><td>Messy match 0.80 with evidence · paid, provisional (bank pending)</td></tr>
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
<code>python3 -m unittest discover -s tests</code> runs the 98 tests ·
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
    """JSON-file ledger state with atomic, durable persistence.

    Loads the state file when present (so restarts keep recorded
    payments and duplicate protection), otherwise seeds from the
    initial ledger. The state file wraps the ledger together with
    the processed WhatsApp message IDs, so wamid idempotency and
    duplicate protection survive restarts in the same atomic write.
    (Legacy bare-ledger state files still load.) save() writes via
    a temp file + fsync + os.replace + directory fsync, so a crash
    mid-write never corrupts the state and a completed save is
    durable. A lock serializes access from the threading server.
    """

    def __init__(self, path: str | Path, initial_ledger: dict | None = None):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.processed_ids: set[str] = set()
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if (isinstance(data, dict) and isinstance(data.get("ledger"), dict)
                    and "tenants" in data["ledger"]):
                self.ledger = data["ledger"]
                self.processed_ids = set(
                    data.get("processed_message_ids") or [])
            elif isinstance(data, dict) and "tenants" in data:
                self.ledger = data  # legacy bare-ledger state file
            else:
                raise ValueError(
                    f"ledger state at {self.path} is not a ledger")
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
                json.dump(
                    {"ledger": self.ledger,
                     "processed_message_ids": sorted(self.processed_ids)},
                    fh, indent=2, ensure_ascii=False)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
            try:  # make the rename itself durable
                dir_fd = os.open(str(self.path.parent), os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            except OSError:
                pass  # best-effort on filesystems without dir fsync
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


class StatementReloader:
    """Bank statement that reloads when the CSV changes on disk.

    The webhook is long-lived; a statement loaded once at startup
    would reconcile against stale bank data forever. get() stats
    the file (cheap) and reloads only on mtime change. A failed
    reload keeps the previous statement and logs — reconciliation
    degrades to the last good data, never to a crash.
    """

    def __init__(self, path: str | Path | None):
        self.path = Path(path) if path else None
        self._mtime: float | None = None
        self._statement: dict | None = None
        self._warned_missing = False

    def get(self) -> dict | None:
        if self.path is None:
            return None
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            if not self._warned_missing:
                print(f"webhook: bank statement {self.path} not found; "
                      "settlement reconciliation disabled until it "
                      "appears", file=sys.stderr)
                self._warned_missing = True
            return self._statement
        if mtime != self._mtime:
            try:
                self._statement = load_statement(self.path)
                print(f"webhook: bank statement reloaded "
                      f"({len(self._statement)} UTRs)", file=sys.stderr)
            except Exception as exc:
                print(f"webhook: statement reload failed "
                      f"({type(exc).__name__}: {exc}); keeping previous",
                      file=sys.stderr)
            self._mtime = mtime
        return self._statement


_MEDIA_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}


def allowed_media_path(path: str) -> str | None:
    """Resolve a payload-supplied image path inside the media dir.

    Webhook payloads are untrusted input (especially while no app
    secret is configured): an image `path` must never become an
    arbitrary local file read. Only image-suffixed files under
    RENTAGENT_MEDIA_DIR (default: ./data) are accepted; anything
    else returns None and the message is labelled path_rejected.
    """
    if not path:
        return None
    root = Path(os.environ.get("RENTAGENT_MEDIA_DIR", "data")).resolve()
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = Path.cwd() / candidate
    candidate = candidate.resolve()
    if candidate.suffix.lower() not in _MEDIA_SUFFIXES:
        return None
    if not candidate.is_relative_to(root):
        return None
    return str(candidate)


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
    # Compare as bytes: compare_digest on str raises TypeError for
    # non-ASCII headers, which would crash the handler instead of
    # returning "invalid".
    return ("verified" if hmac.compare_digest(
        expected.encode("utf-8"), signature_header.encode("utf-8"))
        else "invalid")


def _as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _as_list(value) -> list:
    return value if isinstance(value, list) else []


def payload_to_cases(payload: dict) -> list[dict]:
    """Meta Cloud API webhook payload -> pipeline case dicts.

    Fully defensive about shapes: a malformed entry/change/message
    is skipped, never an exception. Unsupported message types
    (sticker, location, ...) are logged to stderr, not silently
    dropped. Each case carries the WhatsApp message ID (wamid) for
    idempotency; image paths are confined to the media directory.
    """
    cases: list[dict] = []
    for entry in _as_list(_as_dict(payload).get("entry")):
        for change in _as_list(_as_dict(entry).get("changes")):
            value = _as_dict(_as_dict(change).get("value"))
            for msg in _as_list(value.get("messages")):
                if not isinstance(msg, dict):
                    continue
                ts = msg.get("timestamp")
                try:
                    received = datetime.fromtimestamp(
                        int(ts), tz=timezone.utc).isoformat()
                except (TypeError, ValueError, OverflowError, OSError):
                    # Missing/non-numeric timestamp: fall back to now
                    # rather than crashing the whole payload.
                    received = datetime.now(timezone.utc).isoformat()
                base = {"case_id": f"wa-{msg.get('id', len(cases))}",
                        "message_id": msg.get("id"),
                        "channel": "whatsapp", "received_at": received,
                        "from": msg.get("from", "")}
                mtype = msg.get("type")
                if mtype == "text":
                    body = _as_dict(msg.get("text")).get("body", "")
                    cases.append({**base, "format": "text",
                                  "text": body if isinstance(body, str)
                                  else ""})
                elif mtype == "image":
                    img = _as_dict(msg.get("image"))
                    raw_path = img.get("path", "")
                    image_path = allowed_media_path(
                        raw_path if isinstance(raw_path, str) else "")
                    case = {**base, "format": "image",
                            "image_path": image_path or "",
                            "text": img.get("caption", "")}
                    if raw_path and not image_path:
                        # Untrusted path outside the media directory:
                        # never read it; label and ask for details.
                        case["media_fetch"] = "path_rejected"
                        print(f"webhook: rejected image path outside "
                              f"media dir (wamid {msg.get('id')})",
                              file=sys.stderr)
                    elif img.get("id") and not raw_path:
                        # Real Meta payloads carry a media ID. Fetch is
                        # not configured: label it; OCR reports
                        # unavailable and the agent asks for details.
                        case["media_id"] = img["id"]
                        case["media_fetch"] = "not_configured"
                    cases.append(case)
                elif mtype == "audio":
                    aud = _as_dict(msg.get("audio"))
                    case = {**base, "format": "voice_transcript",
                            "text": aud.get("transcript", "")}
                    if aud.get("id") and not aud.get("transcript"):
                        case["media_id"] = aud["id"]
                        case["media_fetch"] = "not_configured"
                    cases.append(case)
                else:
                    print(f"webhook: unsupported message type "
                          f"{mtype!r} (wamid {msg.get('id')}) ignored",
                          file=sys.stderr)
    return cases


def decode_webhook_body(raw: bytes, signature_header: str | None,
                        app_secret: str | None,
                        allow_unsigned: bool | None = None
                        ) -> tuple[int, dict | None, str]:
    """Verify + parse a POST body. Returns (http_status, payload, verdict).

    The signature is verified over the body EXACTLY as received —
    substituting b"{}" for an empty body before verification would
    reject a legitimately signed empty body and mislabel the
    verdict. An empty body that verifies parses as {}.

    Fail closed: a mismatched signature (secret set) is 403, and
    with no secret configured the POST is 403 unless the operator
    explicitly opted into unsigned demo mode
    (RENTAGENT_ALLOW_UNSIGNED=1, or allow_unsigned=True).
    """
    if allow_unsigned is None:
        allow_unsigned = allow_unsigned_demo()
    verdict = verify_signature(raw, signature_header, app_secret)
    if verdict == "invalid":
        return 403, None, verdict
    if verdict == "unverified-no-secret" and not allow_unsigned:
        return 403, None, verdict
    try:
        payload = json.loads(raw if raw.strip() else b"{}")
    except ValueError:
        return 400, None, verdict
    if not isinstance(payload, dict):
        return 400, None, verdict
    return 200, payload, verdict


def handle_payload(payload: dict, ledger: dict, sie=None,
                   statement: dict | None = None,
                   store: LedgerStore | None = None) -> dict:
    """Run every message in the payload; return send-shaped replies.

    Reliability contract (with a LedgerStore):
    - Each message is persisted immediately after it processes
      (ledger mutation + wamid in one atomic save), so a crash
      mid-batch can neither lose an earlier payment nor duplicate
      it on Meta's retry.
    - A redelivered wamid is ignored: no re-processing, no second
      reply (counted in duplicates_ignored).
    - A message that raises is rolled back to its pre-message
      snapshot, logged, and answered with an "error" reply; the
      rest of the batch still processes, and the failed wamid is
      NOT marked processed, so a retry can succeed.
    Without a store, a deep copy is used (stateless, for tests);
    wamid dedupe still applies within the payload.
    """
    working = store.ledger if store is not None else copy.deepcopy(ledger)
    seen: set[str] = set(store.processed_ids) if store is not None else set()
    replies: list[dict] = []
    duplicates_ignored = 0

    def _run() -> None:
        nonlocal duplicates_ignored
        for case in payload_to_cases(payload):
            message_id = case.get("message_id")
            if message_id and message_id in seen:
                duplicates_ignored += 1
                continue
            snapshot = copy.deepcopy(working)
            try:
                result = process_case(case, working, sie=sie,
                                      statement=statement)
            except Exception as exc:
                print(f"webhook: message {message_id or case['case_id']} "
                      f"failed: {type(exc).__name__}: {exc}",
                      file=sys.stderr)
                working.clear()
                working.update(snapshot)  # roll back any partial mutation
                replies.append({
                    "messaging_product": "whatsapp",
                    "to": case.get("from", ""),
                    "type": "text",
                    "text": {"body": "Sorry, we could not process your "
                                     "message just now. Please resend "
                                     "your payment details."},
                    "agent_status": "error",
                    "rule_outcome": "error",
                    "settlement": None,
                })
                continue
            reply = result["reply"]
            replies.append({
                "messaging_product": "whatsapp",
                "to": case.get("from", ""),
                "type": "text",
                "text": {"body": reply["text"]},
                "agent_status": reply["status"],  # sent | ask | held_for_review
                "rule_outcome": result["rule"]["outcome"],
                "settlement": result.get("reconciliation", {}).get("settlement"),
            })
            if message_id:
                seen.add(message_id)
                if store is not None:
                    store.processed_ids.add(message_id)
            if store is not None:
                store.save()  # persist THIS message before the next

    if store is not None:
        with store.lock:
            _run()
    else:
        _run()
    return {"replies": replies,
            "duplicates_ignored": duplicates_ignored,
            "updated_ledger": working}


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
    verify_token = resolve_verify_token()
    app_secret = os.environ.get("WHATSAPP_APP_SECRET")
    unsigned_demo = allow_unsigned_demo()
    if not app_secret and not unsigned_demo:
        print("webhook: WHATSAPP_APP_SECRET not set and "
              "RENTAGENT_ALLOW_UNSIGNED != 1 — POSTs will be "
              "rejected (403) until a secret or the explicit "
              "unsigned-demo opt-in is configured", file=sys.stderr)

    if args.selftest:
        out = handle_payload(SAMPLE_PAYLOAD, ledger, sie=sie,
                             statement=statement)
        page = landing_html(sie_configured=sie is not None).decode()
        assert "Rent &amp; Maintenance Collection Agent" in page
        assert "98/98 tests pass" in page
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
    reloader = StatementReloader(args.statement)
    handler = make_handler(store, ledger, sie=sie,
                           statement_getter=reloader.get,
                           verify_token=verify_token,
                           app_secret=app_secret,
                           allow_unsigned=unsigned_demo)
    print(f"WhatsApp webhook listening on :{args.port} "
          f"(backend: {'sie' if sie else 'local-fallback'}, "
          f"state: {args.state})")
    make_server(args.port, handler).serve_forever()
    return 0


def _health_body(sie) -> bytes:
    """Health text: always starts "ok"; SIE capability state appended
    so a failed SIE probe is visible to operators, not swallowed."""
    if sie is None:
        return b"ok"
    caps = getattr(sie, "capabilities", {}) or {}
    encode = caps.get("encode")
    state = "ok" if encode else f"failed:{getattr(sie, 'last_error', None)}"
    return f"ok sie_encode={state}".encode()


def make_handler(store: LedgerStore, ledger: dict, sie=None,
                 statement_getter=lambda: None,
                 verify_token: str | None = None,
                 app_secret: str | None = None,
                 allow_unsigned: bool | None = None):
    """Build the HTTP handler class bound to this service's state.

    verify_token=None resolves via resolve_verify_token() (env or
    ephemeral random — never a public default). allow_unsigned=None
    reads RENTAGENT_ALLOW_UNSIGNED; without a secret or that opt-in
    POSTs fail closed with 403.
    """
    if verify_token is None:
        verify_token = resolve_verify_token()
    if allow_unsigned is None:
        allow_unsigned = allow_unsigned_demo()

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
                self.wfile.write(_health_body(sie))
                return
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"not found")

        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length", 0))
            except ValueError:
                self.send_response(400)
                self.end_headers()
                return
            if length < 0:
                self.send_response(400)
                self.end_headers()
                return
            if length > 5_000_000:
                self.send_response(413)
                self.end_headers()
                return
            raw = self.rfile.read(length)
            status, payload, verdict = decode_webhook_body(
                raw, self.headers.get("X-Hub-Signature-256"), app_secret,
                allow_unsigned=allow_unsigned)
            if verdict == "unverified-no-secret":
                print("webhook: signature unverified "
                      "(WHATSAPP_APP_SECRET not configured; "
                      + ("accepted under RENTAGENT_ALLOW_UNSIGNED=1 "
                         "demo opt-in)" if status == 200 else
                         "rejected — fail closed)"),
                      file=sys.stderr)
            if status != 200 or payload is None:
                self.send_response(status)
                self.end_headers()
                return
            try:
                out = handle_payload(payload, ledger, sie=sie,
                                     statement=statement_getter(),
                                     store=store)
            except Exception as exc:  # last-resort guard: never drop
                print(f"webhook: payload handling failed: "
                      f"{type(exc).__name__}: {exc}", file=sys.stderr)
                self.send_response(500)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error": "internal"}')
                return
            body = json.dumps({"replies": out["replies"],
                               "duplicates_ignored":
                                   out["duplicates_ignored"]},
                              ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):  # keep stdout clean
            pass

    return Handler


def make_server(port: int, handler_cls) -> ThreadingHTTPServer:
    """Threading server: a slow SIE call on one POST must never
    block /health or other tenants' messages."""
    return ThreadingHTTPServer(("0.0.0.0", port), handler_cls)


if __name__ == "__main__":
    raise SystemExit(main())
