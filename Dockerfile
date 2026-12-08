# Rent & Maintenance Collection Agent — WhatsApp webhook service
# Stdlib Python + SIE SDK (Superlinked) for the SIE backend path.
FROM python:3.12-slim

WORKDIR /app
RUN pip install --no-cache-dir sie-sdk==0.11.5
COPY rentagent/ rentagent/
COPY data/ data/

# Persistent ledger state lives here (mount a volume or accept ephemeral
# state on free tiers — see DEPLOY.md).
RUN mkdir -p out

EXPOSE 8080
CMD ["sh", "-c", "python3 -m rentagent.webhook --ledger data/ledger.json --statement data/bank_statement.csv --state out/webhook-state.json --port ${PORT:-8080}"]
