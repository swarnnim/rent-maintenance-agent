# Deploy — Rent & Maintenance Collection Agent

The webhook service is stdlib-only Python (no pip installs), so it deploys
anywhere a container or a bare Python process can run.

## Option A — Render (free tier, ~3 minutes)

1. Render dashboard → **New → Blueprint** → connect
   `swarnnim/rent-maintenance-agent`. Render reads `render.yaml`.
2. Set `WHATSAPP_VERIFY_TOKEN` to a token you choose (any string).
3. Deploy. The health check (`GET /` → 200) goes green when the service
   is up; the root URL serves the judge-facing evidence page and
   `GET /health` returns `ok`.
4. In the Meta WhatsApp app dashboard, set the webhook callback URL to
   `https://<your-service>.onrender.com/` and the verify token to the same
   value. Meta's `hub.challenge` handshake is handled by the service.

## Option B — Docker anywhere

```bash
docker build -t rent-maintenance-agent .
docker run -p 8080:8080 \
  -e WHATSAPP_VERIFY_TOKEN=choose-a-token \
  rent-maintenance-agent
curl localhost:8080/health # -> ok
curl localhost:8080        # -> evidence page (HTML)
```

## Option C — bare Python (no Docker)

```bash
WHATSAPP_VERIFY_TOKEN=choose-a-token \
python3 -m rentagent.webhook --ledger data/ledger.json --port 8080
```

## Environment variables

| Variable | Required | Effect |
|---|---|---|
| `WHATSAPP_VERIFY_TOKEN` | yes | Token Meta sends in the verification handshake. Env-only: there is no public default — unset generates a random ephemeral token (value never logged), so the handshake cannot succeed until this is set |
| `WHATSAPP_APP_SECRET` | yes* | Enables `X-Hub-Signature-256` verification. Signature checking fails closed: mismatches are 403, and without a secret POSTs are 403 unless `RENTAGENT_ALLOW_UNSIGNED=1` |
| `RENTAGENT_ALLOW_UNSIGNED` | no | Set to `1` ONLY for unsigned demos: admits webhook POSTs with no app secret (never claimed as verified). Leave unset in production |
| `SIE_API_KEY` | no | Enables the SIE backend (GLM-OCR, GLiNER, bge-m3, Qwen3 rerank). Without it, the deterministic local fallback runs the same pipeline |
| `PORT` | no | Port to listen on (default 8080; Render sets this automatically) |

## State & persistence

Settled payments persist to `out/webhook-state.json` (atomic writes), so
duplicate-UTR protection holds across webhook calls. On free tiers without a
persistent disk the state resets on redeploy — fine for a demo; mount a volume
at `/app/out` for production.

## Verify a deployment

```bash
curl https://<host>/health                              # -> ok
curl https://<host>/                                    # -> evidence page (HTML, backend labelled)
curl "https://<host>/?hub.mode=subscribe&hub.verify_token=<token>&hub.challenge=1234"
# -> 1234
python3 -m rentagent.webhook --selftest                 # offline pipeline check
python3 -m unittest discover -s tests                   # 98/98
```

All demo data is synthetic (fictional society ledger) — no real tenant data.
