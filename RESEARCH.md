# Research — Infer-a-Thon X SWOC starter (1 Dec 2026)

## Event facts (from Swarnnim's registration record + event page)

- Geek Room × Superlinked. Swarnnim Agnihotri registered solo 1 Dec 2026 (Luma
  "You're In", 1,014 going at registration). Free.
- Timeline: building phase **1–7 Dec**, mentoring/evaluation **12 Dec**,
  finalists **14–15 Dec**, finals **20 Dec** live pitching.
- Prizes: ₹1.5 lakh+ cash (~$1,500) + credits. Teams 1–4 (solo OK).
- Tracks: **Agentic Businesses in India** and **Agentic Engineering**.
- Problem statements are **LIVE** (Google Doc via Luma Blasts, found
  1 Dec): **every project must use SIE (Superlinked)**; **project
  submission deadline 7 Dec**; SIE **$20 credits** via
  console.superlinked.com signup (+$500 grant if shortlisted); Kiro $20
  credits RSVP form after 3 Dec, open to 5 Dec. (Page timeline earlier
  conflicted on statement dates — resolved by the live doc.)
- Register page: https://luma.com/f7ef30j2

## What Superlinked provides

Superlinked is an open-source vector-compute / retrieval framework. Its
core idea: instead of one embedding per document, each field gets its
own **Space** (encoder), and spaces are fused into one Index with
query-time weights:

- **Schema** (`@schema`) — declares document fields (`IdField`, `String`,
  `Integer`, ...).
- **Spaces** — `TextSimilaritySpace` (sentence-transformer embeddings,
  e.g. `all-MiniLM-L6-v2`, `sentence-transformers/all-mpnet-base-v2`),
  `NumberSpace` (numeric signals with SIMILAR/MAXIMUM/MINIMUM modes),
  `CategoricalSimilaritySpace` (discrete categories), recency/event
  spaces, image spaces.
- **Index** — combines spaces; **Query** — declarative
  `.find().similar(space, Param, weight=...).limit().select_all()`;
  `Param` knobs tune weights at query time.
- **Sources/Executors** — `InMemorySource` + `InMemoryExecutor` run
  everything in-process for notebooks/scripts; production paths compile
  to a service and integrate vector DBs (Qdrant, Redis, etc.).
- Optional natural-language query parsing (`.with_natural_query`) uses an
  LLM — that part needs an LLM key; the core retrieval does not.

Sources:
- PyPI package + canonical semantic-search example (schema → spaces →
  index → query → InMemoryExecutor): https://pypi.org/project/superlinked/3.34.0/
- Framework overview (spaces, building blocks, step-by-step):
  https://alis-newsletter-c5d7e0.beehiiv.com/p/superlinked-the-next-evolution-in-retrieval-rag-systems
- Multi-index RAG walkthrough (schema/chunking/spaces in practice):
  https://www.decodingai.com/p/build-multi-index-advanced-rag-apps
- Multimodal search with Qdrant (text + number + categorical spaces,
  weighted ranking): https://qdrant.tech/blog/superlinked-multimodal-search/
- Superlinked + Redis semantic search (text + rating spaces):
  https://redis.io/blog/build-genai-apps-with-superlinked-and-redis/

## Superlinked Inference Engine (SIE) — REQUIRED by the event

The live problem statements require every project to use **SIE**.
Superlinked's own PyPI page now states the legacy `superlinked`
framework is **deprecated for new projects** — "Use `sie-sdk`
instead" — so SIE is the primary integration path, with the legacy
framework kept only as a local fallback in this prototype.

SIE serves 85+ models (BGE, Qwen3, ColBERT, GLiNER...) behind three
primitives on one client:

- `encode(model, Item(text=...))` → dense/sparse/multivector embeddings
  (e.g. `sentence-transformers/all-MiniLM-L6-v2` → 384-dim dense,
  `BAAI/bge-m3` for multilingual flagship).
- `score(model, query, items)` → cross-encoder reranking
  (e.g. `cross-encoder/ms-marco-MiniLM-L-6-v2`,
  `BAAI/bge-reranker-v2-m3`).
- `extract(model, Item, labels=[...])` → GLiNER entity extraction
  (`urchade/gliner_multi-v2.1`).

Connection: `SIEClient()` reads `SIE_API_KEY` (→ SIE Serverless at
https://api.superlinked.com, where the event's $20 credits apply) or
`SIE_BASE_URL` (self-hosted Docker server on :8080; CPU image exists,
primary target is NVIDIA GPUs). SDK: `pip install sie-sdk`.

Sources:
- SIE Python SDK reference (SIEClient, encode/score/extract, env vars):
  https://superlinked.com/docs/reference/sdk
- SIE quickstart (Docker server, SDK, encode/rerank/extract examples):
  https://superlinked.com/docs/quickstart
- SIE integration paths (native SDK vs adapters):
  https://superlinked.com/docs/integrations
- PyPI: legacy framework deprecated, SIE is the current product:
  https://pypi.org/project/superlinked/
- SIE Haystack integration docs: https://superlinked.com/docs/integrations/haystack
- SIE example app (local zero-setup mode + full SIE mode):
  https://superlinked.com/docs/examples/semantic-hf-model-search

### How NoticeOps uses SIE (all three primitives)

1. **encode** — every notice + query embedded with all-MiniLM-L6-v2;
   cosine search fused with category/urgency weights.
2. **score** — top candidates reranked with the ms-marco cross-encoder.
3. **extract** — GLiNER pulls organisations/schemes/money/dates to
   enrich the rule-based entities on the board.

Backend chain in `noticeops/retrieval.py`: SIE (env-configured) →
legacy Superlinked framework (local) → TF-IDF (offline). Every board
names the backend that actually ran.

## What runs free, locally (zero-cost fit)

- `pip install superlinked` (Python 3.10–3.12 per PyPI notes) — the
  in-memory executor + a sentence-transformers model runs fully locally;
  first run downloads the embedding model (free, one-time).
- The cookbook/repo examples use `InMemorySource`/`InMemoryExecutor`, so
  no vector DB or cloud account is required for a hackathon prototype.
- Natural-language query parsing needs an LLM key (e.g. OpenAI) — avoid
  it for zero-cost; use explicit `Param` weights instead.
- SIE via Docker is free to run locally but heavier (model downloads);
  the framework's in-memory path is the lighter hackathon route.

## Judging signals for agentic hackathons (inference, labelled)

No official Infer-a-Thon rubric was publicly verified at research time
(**unverified** — recheck the event page/WhatsApp announcements when
problem statements land). Signals inferred from the sponsor (Superlinked),
the track names, and typical agentic-hackathon judging:

1. **Real agent behaviour** — multi-step pipeline (ingest → reason →
   retrieve → act), not a single prompt wrapper.
2. **Sponsor-tech depth** — genuine Superlinked usage (multi-space
   fusion, query-time weights) likely scores; a token import likely
   doesn't.
3. **India-specific problem fit** (Businesses track) — a named Indian
   user (SME, coaching institute, CA office) with a painful, frequent
   workflow.
4. **Working demo + evidence** — live run on realistic data, tests,
   honest limitations.
5. **Pitch clarity** — 3-minute live pitch on 20 Dec: problem, demo,
   why retrieval matters, what's next.

## Track expectations (inference)

- **Agentic Businesses in India**: an agent that does useful work for an
  Indian business workflow (compliance, admissions, tenders, support,
  sales ops). Retrieval over the business's own documents/notices is a
  natural Superlinked fit.
- **Agentic Engineering**: agents for developers/engineering workflows
  (code search, incident triage, docs Q&A). Stronger competition from
  dev-tool builders; harder for a solo diploma student to differentiate
  in 7 days without deep infra.

## Unverified / to recheck

- Exact problem-statement text (live Google Doc 1WWQrRUKV… via Luma
  Blasts) — parent agent holds the link; align sector/category choices
  to it before the 7 Dec submission.
- Judging rubric and weights — not publicly verified.
- Submission format (repo/video/deck requirements) — confirm from the
  statements doc/announcements; PITCH.md checklist covers the standard
  set. **Submission deadline: 7 Dec** (building phase end).

---

# Addendum (1 Dec 2026, evening) — official problem statements + pivot

The official problem statements landed (Google Doc, read in full
1 Dec 23:06 IST; extract in the goal's hidden_files). Key facts that
changed the plan:

- **SIE usage is mandatory for every project** (no minimum); SIE
  Serverless $20 credits via console.superlinked.com signup, or
  open-source self-host (github.com/superlinked/sie). Cookbook:
  github.com/superlinked/cookbook.
- **Submission deadline 7 Dec 2026**; shortlist after; mentoring/
  evaluation 12 Dec; finalists 14–15 Dec; finals 20 Dec, 5 teams/track.
- README must start with Workflow / Input / Action / Proof; public
  repo; MIT/Apache LICENSE; exact line "Superlinked has permission to
  republish this project as an example."
- Track 1 musts: WhatsApp/phone/paper workflow, >1 language, money or
  goods change hands; >=3 input formats; typed records; messy-name
  ledger matching with the match shown; rule/history decision; reply
  in the user's language with a guard check; structured JSON.
- Demo must show 5 cases / 3 formats / 2 languages, 1 messy match,
  1 ask-instead-of-guess, 1 rule holdback, final outputs, and the
  closest existing product + gap.

**Pivot:** the NoticeOps concept is replaced by the **Rent &
Maintenance Collection Agent** (see CONCEPT.md). The extraction/
retrieval scaffolding and SIE research above carry over: the SIE
client pattern (one client, model id per call — encode/score/extract)
is implemented in `rentagent/sie.py` behind `SIE_API_KEY` /
`SIE_BASE_URL`, with a labelled local fallback until the event key
lands.

**Closest existing product:** MyGate (society ERP: in-app payments,
reminders, receipts, reconciliation; 4M+ households per its public
materials) — peers NoBrokerHood, ADDA, ApnaComplex; PG rent tools
RentOk/ManagR. Gap: all assume structured in-app payments; none
handle unstructured WhatsApp inputs (Hinglish text, voice notes,
receipt/screenshot photos) with messy-name ledger matching and
guarded tenant-language replies. (Product capability summaries from
public product pages/search snippets, 1 Dec 2026; treat marketing
numbers as unverified.)
