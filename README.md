# AI maintenance assistant — LangGraph agent + RAG + CMMS integration

An agentic assistant for the repair lab of **KYROS ACCESS**, a fictitious manufacturer of access-control devices
(electric locks, electronic cylinders, control units, badge readers, keypads). Technicians ask in Italian; the agent
searches the service manuals (RAG), looks up similar past repairs, queries the repair archive with SQL and works
with the **CMMS** (maintenance management system): installed sites, spare-parts stock, work orders.
Any write to the CMMS stops and waits for **human approval**.

**▶ Live demo: [kyros-assistente-tecnico.streamlit.app](https://kyros-assistente-tecnico.streamlit.app/)** — 10 questions per visitor, each visitor gets their own CMMS. If the app is asleep, click to wake it up (about a minute).

It is the production-oriented follow-up of
[document-ai-schede-riparazione](https://github.com/massimiliano-cantore/document-ai-schede-riparazione):
same synthetic company and archive (~7,400 repairs), from digitized repair sheets to an assistant that uses them.

> All data is synthetic. No real company, customer or document is included.

## What it shows

| Area | How |
|---|---|
| Agentic framework | **LangGraph** `StateGraph` (model ⇄ tools loop), per-thread **checkpointer** for multi-turn chats, `interrupt` for **human-in-the-loop** approval |
| Tools & system integration | 6 tools: manuals (RAG), similar cases (RAG), read-only SQL, and 3 **CMMS REST API** calls over HTTP (FastAPI service) |
| RAG | Section-level chunking of manuals, **Qdrant** vector store (server, on-disk or in-memory), metadata filtering by product family, multilingual dense embeddings (FastEmbed/ONNX), citations of the sources |
| Hybrid search | **BM25 + dense vectors fused with weighted RRF**; the mode (exact / semantic / hybrid) is **chosen automatically** from the query (part codes and component refs → exact, symptom descriptions → semantic, both → hybrid), with a one-click override. Questions that need computing (counts, BOM cross-references, schematic paths) are routed to the agent's SQL/netlist tools |
| Quality | Unit/integration tests with a **scripted LLM** (deterministic, no key), retrieval evaluation (hit@k, MRR) on every push, end-to-end agent evaluation with the real model (weekly / on demand), thresholds that fail the pipeline |
| Versioning | Prompt and model configuration versioned in `config/agente.yaml` + `prompts/`; every evaluation report records config + git commit |
| Observability | Prometheus metrics (latency, tool calls/errors, tokens, approvals), structured JSON logs, optional **Langfuse** tracing |
| Delivery | **Docker** multi-stage (index and embedding model baked at build time), `docker compose` stack, **GitHub Actions** CI/CD, deploy workflows for **AWS** (ECR + ECS Express Mode), **Azure** (ACR + Container Apps) and **Google Cloud Run**, keyless auth via **OIDC**, **Kubernetes** manifests |
| Electronics documentation (company mode) | Netlist read from Altium PDF bookmarks, BOM import (xls/csv), product map with board-to-board connectors, signal path across boards and series parts, components highlighted on the drawing, datasheet lookup (Mouser API, web fallback, compatible parts) with pin table extraction checked against the netlist. See `docs/CONFIGURAZIONI_CLIENTE.md` |
| Frontend | **TypeScript + React** chat: shows every agent step and the approval card for CMMS actions |


## Le tre parti del progetto

| Parte | Repository | Cosa fa |
|---|---|---|
| Document AI | `document-ai-prodotto` | legge le schede di riparazione (anche scritte a mano), semaforo e revisione, export JSON |
| Storico riparazioni | questo, `app/storico` | carica gli export JSON, li collega a prodotti, schede e componenti, statistiche dei guasti |
| Assistente tecnico | questo | diagnosi guidata con schemi, BOM, firmware, datasheet e storico |

Collegamento via file: vedi `docs/CONFIGURAZIONI_CLIENTE.md`.

## Architecture

```mermaid
flowchart LR
  UI[React + TypeScript chat] -->|/api/chat, /api/conferma| API[FastAPI]
  API --> G
  subgraph G[LangGraph agent]
    A[LLM node] -->|tool calls| T[Tool node]
    T --> A
  end
  T -->|RAG| Q[(Qdrant: manuals + case profiles)]
  T -->|read-only SQL| S[(Repair archive SQLite)]
  T -->|HTTP REST| C[CMMS service: sites, parts, work orders]
  T -. interrupt: approve? .-> UI
  API --> M[/metrics → Prometheus/]
  A -. traces .-> L[Langfuse]
```

The LLM is any OpenAI-compatible endpoint (default: Groq free tier), with fallback models if the first is unavailable.

## Run it

**In the browser, nothing to install (GitHub Codespaces):** add `GROQ_API_KEY` under
*GitHub → Settings → Codespaces → Secrets* (free key at console.groq.com), then on this repo
*Code → Codespaces → Create codespace*. When the setup finishes, run `./avvia.sh` in the terminal and open port 8000.

**On your computer** (Python 3.11+, Node 22, Git):

```bash
git clone https://github.com/massimiliano-cantore/assistente-manutenzione-ai
cd assistente-manutenzione-ai
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                                    # then put your GROQ_API_KEY in .env
./avvia.sh                                              # Windows: see GUIDA.md
```

Tests and evaluations: `pytest -q` (no key needed) · `python -m valutazioni.valuta_rag` · `python -m valutazioni.valuta_agente`.

Full stack with Docker (Qdrant server, CMMS as a separate service, Prometheus): `docker compose up --build`.

## Evaluation

| What | Metric | Result |
|---|---|---|
| Retrieval, 26 technician-style questions (paraphrased, not copied from titles) | hit@4 / MRR | TF-IDF baseline **0.81 / 0.73**; dense multilingual MiniLM **0.85 / 0.74** |
| Retrieval, 13 questions with spare-part codes (8 code only, 5 code + symptom) | hit@4 / MRR | dense only: codes **0.62 / 0.48**, mixed 0.80 / 0.67 → hybrid with automatic mode: codes **1.00 / 1.00**, mixed **1.00 / 0.80** |
| Retrieval, all 39 questions | hit@4 / MRR | dense only **0.80 / 0.68** → hybrid **0.90 / 0.80**, no loss on the descriptive questions |
| Agent end-to-end, 12 cases (numbers from SQL, procedures, CMMS stock, approval requested) | correct answers | prompt v1: 10/12 and 9/12 · prompt v2: **12/12** (Groq, `openai/gpt-oss-120b`) |

Why hybrid: for an embedding model a part code like `RUO7702` is close to a random word, so dense search alone
missed 3 of 8 code-only questions. BM25 finds the exact code; the automatic mode keeps the semantic side for
descriptions, where it is better. Codes stay a constraint in the company document search: meaning re-ranks the
documents that contain them, and only if none does are the closest documents by meaning shown, with a warning.
The same evaluation (`python -m valutazioni.valuta_rag`) prints the dense-only vs hybrid table on every push.

How v1 became v2, driven by the evaluation logs: a tool returned an empty list that Groq rejects (fixed in code,
regression test added); the model searched a plant id as a serial number (tool now accepts the id, prompt states the
code formats); the model skipped similar cases for a fault (prompt now requires both sources); one "wrong" answer was
actually right but used a typographic hyphen (evaluator fixed). With 12 cases and a non-deterministic model a single
run is indicative: the weekly run tracks stability.

Each run writes a JSON report with the configuration (model, prompt version, embedder) and the git commit,
so results stay comparable across prompt and model changes.

## CI/CD

- **CI** (every push): ruff, pytest, retrieval evaluation (fast TF-IDF + production embedding model),
  TypeScript typecheck/tests/build, Docker build and a smoke test of the whole stack.
- **Valutazione agente** (weekly / manual): end-to-end evaluation with the real model; fails under threshold.
- **Deploy** (manual or on `v*` tags), same two images on three clouds, each workflow ending with a smoke test of the public URL:

  | Cloud | Registry → runtime | Auth from GitHub | Secret for the LLM key | Setup |
  |---|---|---|---|---|
  | AWS | ECR → **ECS Express Mode** (Fargate + managed ALB) | OIDC role | Secrets Manager | [`deploy/aws.md`](deploy/aws.md) |
  | Azure | ACR → **Container Apps** (scale to zero) | OIDC federated credential | Container Apps secret | [`deploy/azure.md`](deploy/azure.md) |
  | Google Cloud | Artifact Registry → **Cloud Run** | service account key | Secret Manager | [`deploy/cloud-run.md`](deploy/cloud-run.md) |

  Kubernetes manifests in [`deploy/k8s`](deploy/k8s).

## Limits (on purpose, for a demo)

- Conversations live in an in-memory checkpointer → one replica. In production: a database checkpointer (e.g. Postgres) and horizontal scaling.
- The demo CMMS is public and has no authentication; a real integration would use service-to-service auth.
- Synthetic notes are drawn at random, so "similar cases" statistics show the mechanism, not real failure patterns.
  On real data the same pipeline would surface real correlations.

## Project layout

```
app/agente/      LangGraph graph, tools (with interrupt), service layer
app/rag/         embedders (FastEmbed / TF-IDF), Qdrant knowledge base (hybrid: vectors + BM25)
app/ricerca/     automatic choice of the search mode, weighted RRF fusion, BM25
app/documenti/   company document search: SQLite FTS5 (exact) + local semantic layer (vectors in SQLite)
app/cmms/        CMMS store, REST API, HTTP client
app/api.py       FastAPI: chat, approval, health, metrics, static UI
prompts/ config/ versioned prompt and configuration
dati/            synthetic repair archive + service manuals (Markdown)
valutazioni/     retrieval and agent evaluations
tests/           pytest with a scripted LLM
frontend/        React + TypeScript
docker/ deploy/ .github/workflows/
```
