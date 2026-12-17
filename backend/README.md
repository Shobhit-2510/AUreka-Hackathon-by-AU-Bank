# AUra Backend

The `backend/` directory contains three Python packages sharing `backend/.env` and `backend/requirements.txt`:

| Package | Responsibility | Documentation |
|---|---|---|
| `backend/retrieval/` | FastAPI Chat API, Hybrid Search (BM25 + k-NN RRF), Grounded LiteLLM Generator | [retrieval/README.md](retrieval/README.md) |
| `backend/ingestion/` | Sitemap/PDF crawler, MinHash LSH dedup, table-aware chunker, OpenSearch indexer | [ingestion/README.md](ingestion/README.md) |
| `backend/app/` | Standalone Admin API (`crawl-status`, `refresh`) with `X-Admin-Key` auth | [app/README.md](app/README.md) |

## Python Environment Setup

From the repository root or `backend/`:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

> [!NOTE]
> `pymupdf` / `pymupdf4llm` (optional layout-aware PDF extraction) and `pytest` / `pytest-asyncio` / `httpx` (test runner) are not listed in `requirements.txt` to keep the production container lean. Install them separately when running tests or PDF ingestion.

## Environment Configuration (`backend/.env`)

Both `RetrievalConfig` (`retrieval/config.py`) and `IngestConfig` (`ingestion/config.py`) load `backend/.env` via `pydantic-settings`. **Never commit `backend/.env`.**

### OpenSearch & Embeddings (Shared)

| Variable | Required | Default | Description |
|---|---|---|---|
| `OPENSEARCH_URL` | Yes | — | OpenSearch endpoint URL |
| `OPENSEARCH_USERNAME` | Yes | — | OpenSearch username |
| `OPENSEARCH_PASSWORD` | Yes | — | OpenSearch password (`#`-prefixed passwords are preserved safely) |
| `OPENSEARCH_TIMEOUT` | No | `60` | OpenSearch client timeout in seconds |
| `OPENSEARCH_INDEX_NAME` | No | `website-documents` | Target OpenSearch index (used by `RetrievalConfig`) |
| `EMBEDDING_MODEL` | No | `FrontiersMind/EmbeddingNandi-450M` | HuggingFace embedding model (`trust_remote_code=True`, CPU `float32`) |

### Retrieval & Chat API (`backend/retrieval/`)

| Variable | Required | Default | Description |
|---|---|---|---|
| `GEMINI_API_KEY` / `GROQ_API_KEY` | Yes (for live LLM) | — | LiteLLM provider API key matching `LLM_MODEL` |
| `LLM_MODEL` | No | `gemini/gemini-2.5-flash` | LiteLLM model identifier (e.g. `gemini/gemini-2.5-flash`, `groq/...`) |
| `LLM_TEMPERATURE` | No | `0.1` | LLM sampling temperature |
| `LLM_MAX_TOKENS` | No | `1024` | Max tokens per grounded response |
| `LLM_TIMEOUT` | No | `15` | LiteLLM request timeout in seconds |
| `RETRIEVAL_K` | No | `15` | Candidates fetched per leg (BM25 and k-NN) |
| `FINAL_TOP_K` | No | `5` | Max chunks passed to generation after RRF / reranking |
| `RERANKER_MODEL` | No | `""` | Optional Cross-Encoder (e.g. `BAAI/bge-reranker-base`); empty disables reranking |
| `CHAT_HISTORY_WINDOW` | No | `6` | Recent messages kept per in-memory session |
| `CORS_ORIGINS` | No | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated allowed CORS origins |

### Ingestion & Admin (`backend/ingestion/` & `backend/app/`)

| Variable | Required | Default | Description |
|---|---|---|---|
| `INGEST_URL_BATCH_SIZE` | No | `50` | URLs fetched, embedded, and checkpointed per batch (`10` recommended on CPU) |
| `INGEST_FETCH_CONCURRENCY` | No | `5` | Concurrent HTTP requests per batch (`3–5` recommended on laptops) |
| `INGEST_MAX_URLS` | No | Unset | Limit queued URLs per run (useful for smoke testing) |
| `INGEST_REFRESH_SITEMAPS` | No | `false` | Re-download `sitemap.xml` and `blog-sitemap.xml` before crawling |
| `INGEST_DELTA_REFRESH` | No | `false` | Re-check URLs older than `REFRESH_INTERVAL_HOURS`, skip unchanged `content_sha256` |
| `INGEST_FORCE_REINDEX` | No | `false` | Re-crawl and re-embed all allowed URLs even if `content_sha256` matches |
| `INGEST_RESET_INDEX` | No | `false` | Delete & recreate `website-documents` and clear `vectorized_links.json` |
| `INGEST_LINKED_PDFS` | No | `true` | Discover and extract same-domain `.pdf` links on crawled pages |
| `INGEST_RESPECT_SITEMAP_LASTMOD` | No | `true` | Skip re-fetching when sitemap `<lastmod>` is older than `last_checked_at` |
| `REFRESH_INTERVAL_HOURS` | No | `24` | Staleness threshold in hours for delta refresh and `/api/admin/crawl-status` |
| `VECTORIZED_LINKS_FILE` | No | `backend/ingestion/data/vectorized_links.json` | Tracking JSON path (must point to `data/` if set, or omit to use default) |
| `CRAWL_HISTORY_FILE` | No | `backend/ingestion/data/crawl_history.json` | Crawl run history JSON path |
| `USER_AGENT` | No | `AUrekaHackathon/1.0` | HTTP `User-Agent` for `robots.txt` and crawling |
| `ADMIN_API_KEY` | No | `""` | `X-Admin-Key` secret for `/api/admin/*` (if unset, auth check is skipped) |
| `ALERT_WEBHOOK_URL` | No | `""` | Optional webhook URL for `stale_index`, `crawl_failure`, and `content_conflict` alerts |

## Docker Container (`backend/Dockerfile`)

[Dockerfile](Dockerfile) builds the **Retrieval API** (`retrieval.api:app`) on `python:3.11-slim`:
- Installs CPU-only PyTorch (`--index-url https://download.pytorch.org/whl/cpu`) and `requirements.txt`.
- Runs as non-root `user` (UID `1000`) with `HF_HOME=/home/user/.cache/huggingface`.
- Exposes port `7860` (`uvicorn retrieval.api:app --host 0.0.0.0 --port 7860`).
- **Note:** `app.admin:app` is **not** mounted or started by this container, and `.dockerignore` excludes `.env`, `.venv/`, and `ingestion/data/`.

```powershell
# Build and run locally (requires >= 3-4 GB RAM for EmbeddingNandi-450M)
docker build -t aura-backend ./backend
docker run --rm -p 7860:7860 --env-file backend/.env aura-backend
```

## Running Backend Tests

```powershell
# Ingestion & Admin API tests (12 test files)
python -m pytest backend/tests -v

# Retrieval & FastAPI contract tests (mocked OpenSearch & LiteLLM)
python -m pytest backend/retrieval/tests -v
```

See [tests/README.md](tests/README.md) and [retrieval/tests/README.md](retrieval/tests/README.md) for test prerequisites and per-file coverage.
