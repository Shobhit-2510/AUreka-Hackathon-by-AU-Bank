# AUra — Intelligent Banking Discovery Assistant

AI-powered conversational search assistant built for **AUreka: Hackathon by AU Small Finance Bank** by Team **AlphaQuestTeam** (Madhusudhan Reddy Ayyaluri & Shobhit Kumar).

## Overview

- **Problem:** AU Small Finance Bank's public website (`au.bank.in`) spans **3,403** deduplicated sitemap URLs (`1,336` in `sitemap.xml` + `2,067` in `blog-sitemap.xml`) plus linked PDFs—making it hard for customers to find accurate, up-to-date product, fee, policy, and eligibility details.
- **Solution:** A grounded Hybrid-RAG assistant supporting **English**, **Hindi**, and **Hinglish** (plus Web Speech voice input), backed by OpenSearch (`website-documents`), layered safety/citation gates, and an embeddable Shadow DOM Web Component (`<aura-assistant>`).

## Documentation Map

| Document | What It Covers |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | End-to-end system diagram, design tradeoffs, RAM/hosting constraints, deferred Redis/PostgreSQL extension hooks, and CI/CD topology |
| [SECURITY.md](SECURITY.md) | Layered prompt-injection, jailbreak, leakage, rate-limiting, credential/PII protection, responsible AI boundaries, and known limitations |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Git & branch workflow, dev setup, pre-PR verification checklist, and known gotchas/troubleshooting |
| [backend/README.md](backend/README.md) | Backend overview, shared `backend/.env` reference, Docker setup, and backend test commands |
| [backend/retrieval/README.md](backend/retrieval/README.md) | Hybrid RAG pipeline (`BM25` + dense `k-NN` + RRF), LiteLLM grounded generator, FastAPI chat/session/feedback endpoints |
| [backend/ingestion/README.md](backend/ingestion/README.md) | Sitemap & PDF ingestion pipeline, MinHash LSH dedup, conflict detection, delta refresh, and env-var configuration |
| [backend/app/README.md](backend/app/README.md) | Standalone Admin API (`/api/admin/crawl-status`, `/api/admin/refresh`, `/api/admin/failures`, `/api/admin/jobs`, `/api/admin/conflicts`) with fail-closed `X-Admin-Key` auth, single-flight locking, and job audit tracking |
| [backend/tests/README.md](backend/tests/README.md) | Ingestion & Admin API pytest suite (20 offline tests) |
| [backend/retrieval/tests/README.md](backend/retrieval/tests/README.md) | Retrieval & FastAPI contract pytest suite (9 offline tests) |
| [.github/workflows/README.md](.github/workflows/README.md) | GitHub Actions CI/CD (GHCR + Azure Container Apps deploy) and 24h auto-ingestion workflows |
| [frontend/README.md](frontend/README.md) | React + Vite standalone app, Shadow DOM `<aura-assistant>` Web Component, React library build, and REST/voice contracts |

## Quickstart (Local Run)

### 1. Start the Backend Retrieval API

Ensure `backend/.env` has valid `OPENSEARCH_URL`, `OPENSEARCH_USERNAME`, `OPENSEARCH_PASSWORD`, and your LLM API key (e.g., `GEMINI_API_KEY` or `GROQ_API_KEY`). See [backend/README.md](backend/README.md) for the full variable list.

```powershell
cd backend
pip install -r requirements.txt
uvicorn retrieval.api:app --host 0.0.0.0 --port 8000 --reload
```

Verify the server is healthy:

```powershell
curl.exe -s http://localhost:8000/health
```

### 2. Start the Frontend App

```powershell
cd frontend
Copy-Item .env.example .env
npm install
npm run dev
```

- **Main application:** `http://localhost:5173`
- **Shadow DOM widget demo:** `http://localhost:5173/widget-demo.html`

> [!NOTE]
> The ingestion pipeline (`backend/ingestion/ingest_urls.py`) and Admin API (`backend/app/admin.py`) run separately from the Retrieval API. See [backend/ingestion/README.md](backend/ingestion/README.md) and [backend/app/README.md](backend/app/README.md).

## Repository Structure

```text
Repo/
├── .github/
│   └── workflows/
│       ├── auto_ingest.yml          # Daily 02:00 UTC delta ingestion -> chore/auto-ingest PR
│       └── backend-image.yml        # Builds & pushes aura-backend:latest to ghcr.io
│
├── backend/
│   ├── app/                         # Standalone Admin API (crawl status & manual refresh)
│   ├── ingestion/                   # Sitemap/PDF crawler, table-aware chunker, OpenSearch indexer
│   │   ├── crawler/                 # Sitemap parser, robots/domain policy, HTML & PDF extractors
│   │   ├── data/                    # vectorized_links.json, crawl_history.json, sitemaps/
│   │   ├── indexing/                # Table-aware chunking, EmbeddingNandi-450M, OpenSearch store
│   │   ├── pipeline/                # Runner, batching, MinHash LSH dedup, conflict detection
│   │   └── tracking/                # Atomic JSON state, 24h freshness, crawl history, alerts
│   ├── retrieval/                   # Hybrid RAG (BM25 + k-NN RRF), LiteLLM generator, FastAPI API
│   │   └── tests/                   # Retrieval & FastAPI contract tests
│   ├── tests/                       # Ingestion & Admin API unit/integration tests
│   ├── Dockerfile                   # python:3.11-slim + CPU PyTorch serving retrieval.api:app:7860
│   └── requirements.txt
│
├── frontend/                        # React + Vite app & <aura-assistant> Shadow DOM Web Component
│   ├── public/                      # Static assets & widget-demo.html
│   ├── src/                         # Components, hooks, services, styles, webcomponent, tests
│   └── widget/                      # Web Component auto-registration entry
│
├── ARCHITECTURE.md
├── CONTRIBUTING.md
└── README.md
```

## Testing

```powershell
# Backend ingestion & admin tests
python -m pytest backend/tests -v

# Backend retrieval & FastAPI contract tests
python -m pytest backend/retrieval/tests -v

# Frontend Vitest suite (from frontend/)
npm test
```

## Deployment & CI/CD Summary

- **Backend:** Packaged via [backend/Dockerfile](backend/Dockerfile), published to GitHub Container Registry (`ghcr.io/<owner>/aura-backend`), and automatically deployed to **Azure Container Apps** (`aura-backend` in `aura-rg-uae`, `2.0` CPU / `4.0 GiB` RAM for `EmbeddingNandi-450M`) by [backend-image.yml](.github/workflows/backend-image.yml) on pushes to `main`.
- **Frontend:** Hosted as a static Vite/React build on **Vercel**, pointing `VITE_API_BASE_URL` at the Azure Container App URL.
- **24h Auto-Ingestion:** Scheduled daily at `02:00 UTC` via [auto_ingest.yml](.github/workflows/auto_ingest.yml), opening an auto-merged PR on `chore/auto-ingest` when tracking JSONs or sitemaps change (subject to Cloudflare datacenter IP rules—see [ARCHITECTURE.md](ARCHITECTURE.md#cicd--cloud-topology)).
