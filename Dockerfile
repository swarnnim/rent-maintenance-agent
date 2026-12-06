# Rent & Maintenance Collection Agent — WhatsApp webhook service
# Stdlib-only Python: no pip install step needed.
FROM python:3.12-slim

WORKDIR /app
COPY rentagent/ rentagent/
COPY data/ data/

# Persistent ledger state lives here (mount a volume or accept ephemeral
# state on free tiers — see DEPLOY.md).
RUN mkdir -p out

EXPOSE 8080
CMD ["sh", "-c", "python3 -m rentagent.webhook --ledger data/ledger.json --statement data/bank_statement.csv --state out/webhook-state.json --port ${PORT:-8080}"]
