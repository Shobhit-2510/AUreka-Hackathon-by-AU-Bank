![Banner](./assets/banner.svg)

<p align="center">
  <a href="https://www.npmjs.com/package/aureka-ai-assistant"><code>npm: aureka-ai-assistant</code></a> ·
  <code>Azure Container Apps</code> ·
  <code>Python 3.11 · FastAPI</code> ·
  <code>OpenSearch Hybrid RAG</code> ·
  <code>React 19 · Vite 6</code> ·
  <code>License: MIT</code>
</p>

> AI-powered multilingual conversational search assistant built for **AUreka: Hackathon by AU Small Finance Bank** by Team **AlphaQuestTeam** (Madhusudhan Reddy Ayyaluri & Shobhit Kumar).

---

## Overview

- **Problem:** AU Small Finance Bank's public website (`au.bank.in`) spans **3,403** deduplicated sitemap URLs (`1,336` in `sitemap.xml` + `2,067` in `blog-sitemap.xml`) plus linked PDFs—making it challenging for customers to quickly discover accurate, up-to-date product, fee, policy, and eligibility details.
- **Solution:** **AUra** is a grounded Hybrid-RAG discovery assistant supporting **English**, **Hindi**, and **Hinglish** (plus Web Speech voice input), backed by OpenSearch (`website-documents`), layered PII/guardrail gates, `au.bank.in` citation enforcement, and an embeddable Shadow DOM Web Component (`<aura-assistant>`) published as [`aureka-ai-assistant`](https://www.npmjs.com/package/aureka-ai-assistant).

---

## Key Engineering Highlights

- **Hybrid RAG with Reciprocal Rank Fusion (`c=60`):** Combines OpenSearch **BM25** lexical search (`OpenSearchRetriever`) and **Dense k-NN** vector search (`OpenSearchVectorSearch` with `EmbeddingNandi-450M` on CPU float32) via LangChain `EnsembleRetriever`, with optional `CrossEncoderReranker` and `tenacity` retries (`backend/retrieval/retriever.py`).
- **Grounded Generation & Citation Allowlist:** Uses `litellm.acompletion` with structured `GroundedAnswer` Pydantic outputs, strict abstention rules, and `resolve_citations` enforcing `au.bank.in` source links (`backend/retrieval/generator.py`).
- **Layered Security & PII Shield:** Protects every request with Luhn/Verhoeff credential and PII redaction (`pii.py`), prompt-injection / jailbreak / financial-advice guardrails (`guardrails.py`), and a bounded sliding-window `429` rate limiter (`rate_limiter.py`).
- **Multilingual & Document-Aware:** Normalizes `en` / `hi` / `hinglish` queries (`schemas.py`), contextualizes short follow-ups (`<= 10` words) via `InMemorySessionStore` (`orchestrator.py`), and supports user-uploaded PDF/TXT/DOCX parsing (`document_parser.py`).
- **Automated Ingestion & OCR Pipeline:** Crawls sitemaps, deduplicates near-identical pages with MinHash LSH (`datasketch`), extracts tables/text from PDFs via `pymupdf4llm` and `rapidocr-onnxruntime` (`opencv-python-headless`), and indexes chunks into OpenSearch (`backend/ingestion/ingest_urls.py`).
- **PostgreSQL Feedback & Admin API:** Logs chat feedback and session telemetry via SQLAlchemy 2.0 + `psycopg` (`backend/db/`, `backend/app/admin_api.py`).
- **Embeddable npm Web Component:** Built with React 19 + Vite 6 as `<aura-assistant>` (Shadow DOM isolated), React wrapper (`AuraChatWidget`), and vanilla JS initializer (`initAuraWidget`), preconfigured for the Azure Container Apps backend (`aura-backend.livelymoss-14e85e59.uaenorth.azurecontainerapps.io`).
- **Automated CI/CD:** GitHub Actions workflows run daily delta ingestion at `02:00 UTC` opening `chore/auto-ingest` PRs (`.github/workflows/auto_ingest.yml`) and build/push `aura-backend:latest` to GHCR (`.github/workflows/backend-image.yml`).

---

## System Architecture

```mermaid
flowchart LR
  subgraph Ingestion["Offline & Daily Ingestion (auto_ingest.yml)"]
    S["AU Bank Sitemaps & PDFs (3,403 URLs)"] --> P["Parser & OCR (pymupdf4llm / RapidOCR)"]
    P --> D["MinHash LSH Dedup & Table-Aware Chunking"]
    D --> E1["EmbeddingNandi-450M (CPU float32)"]
    E1 --> OS[("OpenSearch Index: website-documents")]
  end

  subgraph Client["Embeddable Frontend (npm: aureka-ai-assistant)"]
    U["User (EN / HI / Hinglish / Voice)"] --> WC["<aura-assistant> Shadow DOM Widget (React 19 + Vite 6)"]
  end

  subgraph Backend["FastAPI Retrieval & Guardrail Service (Azure Container Apps)"]
    WC -->|"POST /chat, /session, /feedback"| RL["Sliding-Window Rate Limiter (429)"]
    RL --> PII["PII & Credential Shield (Luhn / Verhoeff)"]
    PII --> GR["Prompt Injection & Advice Guardrails"]
    GR --> ORC["RagOrchestrator & Session Store (<=10w Contextualizer)"]
    ORC --> HYB["HybridRetriever: BM25 + k-NN (RRF c=60)"]
    OS <-->|"Tenacity Retries"| HYB
    HYB --> GEN["GroundedGenerator (LiteLLM + GroundedAnswer)"]
    GEN --> CIT["au.bank.in Citation Allowlist & Output Gate"]
    CIT -->|"Grounded Response + Citations"| WC
    ORC --> DB[("PostgreSQL (SQLAlchemy 2.0 + psycopg)")]
  end
```

---

## Repository Structure

| Path | Purpose | Docs |
| --- | --- | --- |
| `backend/retrieval/` | FastAPI service (`api.py`), `HybridRetriever`, `GroundedGenerator`, `RagOrchestrator`, `document_parser.py`, `security/` | [Retrieval README](./backend/retrieval/README.md) |
| `backend/ingestion/` | Sitemap & PDF crawler, `pymupdf4llm` / `rapidocr-onnxruntime`, MinHash LSH dedup (`ingest_urls.py`) | [Backend README](./backend/README.md) |
| `backend/app/` & `backend/db/` | Admin API (`admin_api.py`), SQLAlchemy 2.0 models & PostgreSQL feedback persistence | [Architecture](./ARCHITECTURE.md) |
| `frontend/` | React 19 + Vite 6 app, `<aura-assistant>` Web Component, `widget-demo.html` | [Frontend README](./frontend/README.md) |
| `evaluation/` | RAG evaluation suite & 100-case benchmark | — |
| `.github/workflows/` | `auto_ingest.yml` (daily delta ingestion PRs) & `backend-image.yml` (GHCR Docker build) | [Contributing](./CONTRIBUTING.md) |
| `SECURITY.md` | Security policy and vulnerability reporting | [Security](./SECURITY.md) |

---

## Verified Tech Stack

| Layer | Technologies |
| --- | --- |
| **Backend & API** | Python `3.11`, FastAPI, Uvicorn, Pydantic v2 (`pydantic-settings`), `litellm`, `python-multipart` |
| **Hybrid RAG & ML** | OpenSearch (`opensearch-py`, `langchain-opensearch`), `langchain`, `langchain-community`, `langchain-huggingface`, `langchain-text-splitters`, `sentence-transformers` (`EmbeddingNandi-450M`), `tenacity` |
| **Ingestion & OCR** | `pymupdf` (`>=1.25.0`), `pymupdf4llm` (`>=0.0.17`), `rapidocr-onnxruntime`, `opencv-python-headless`, `beautifulsoup4`, `datasketch` |
| **Database** | PostgreSQL, SQLAlchemy (`>=2.0.0`), `psycopg[binary]` (`>=3.1.0`) |
| **Frontend & Widget** | React `19.1`, Vite `6.3`, `lucide-react`, Shadow DOM Web Component (`aureka-ai-assistant` on npm) |
| **Testing & DevOps** | `pytest`, Vitest `3.1`, `@testing-library/react`, `jsdom`, Docker (`python:3.11-slim`), GitHub Actions, GHCR, Azure Container Apps |

---

## Local Setup & Run Commands

### 1. Backend API (`backend/`)

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Configure backend/.env (OpenSearch URL, LiteLLM keys, PostgreSQL DSN)
uvicorn retrieval.api:app --host 0.0.0.0 --port 8000 --reload
```

### 2. Frontend & Web Component (`frontend/`)

```bash
cd frontend
npm install

# Run local dev server
npm run dev

# Build app + npm Web Component library
npm run build:all
```

### 3. Tests

```bash
# Backend retrieval & guardrail unit tests (from repo root)
python -m pytest backend/retrieval/tests/ -q

# Frontend & widget unit tests (from frontend/)
npm test
```
