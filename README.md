# AUra — Intelligent Banking Discovery Assistant

AI-powered conversational search assistant built for **AUreka: Hackathon by AU Small Finance Bank** (Team: **AlphaQuestTeam** — Madhusudhan Reddy Ayyaluri & Shobhit Kumar)[cite: 2, 3].

## Overview
* **Problem:** Customers struggle to discover accurate information across 3,000+ AU Bank website pages[cite: 2, 3].
* **Solution:** Hybrid RAG conversational search assistant (`en` / `hi` / `hinglish`, plus voice input) grounded in official `au.bank.in` sitemap content with source citations, layered safety gates, and an embeddable Shadow DOM Web Component[cite: 1, 2, 3].



## Frontend Setup and Execution

The AUra frontend is built using React and Vite. Follow these steps to run the application locally.

### Prerequisites

- Node.js and npm installed.
- Git installed.

### 1. Navigate to the frontend directory

From the repository root, run:

```powershell
cd frontend
```

### 2. Install dependencies

On a clean clone, run:

```powershell
Copy-Item .env.example .env
npm install
```

Note: The `.env` file and `node_modules` directory may already be present in an existing local setup. Do not commit `.env` if it contains local configuration or secrets.

### 3. Start the development server

```powershell
npm run dev
```

**Application URLs:**

- Main application: http://localhost:5173
- Shadow DOM widget demo: http://localhost:5173/widget-demo.html

### Other Frontend Commands

Run these commands from inside the `frontend` directory.

| Command | Description |
|---|---|
| `npm test` | Run tests |
| `npm run test:watch` | Run tests in watch mode |
| `npm run build` | Build standalone application (`dist/`) |
| `npm run build:lib` | Build Web Component and React library (`dist/lib/`, `dist/react/`) |
| `npm run build:all` | Build all targets |
| `npm run preview` | Preview production build |

### Notes

- Run frontend commands from the `frontend` directory.
- The backend API should be running separately for live backend integration.
- Configure the API base URL using the frontend environment configuration when connecting to the backend.


## Backend Setup and Execution

The backend ingestion pipeline crawls publicly accessible `au.bank.in` webpages from `sitemap.xml` and `blog-sitemap.xml`, cleans and splits the HTML into chunks, generates multilingual embeddings (`FrontiersMind/EmbeddingNandi-450M`), and indexes them into OpenSearch (`website-documents`) while tracking progress in `backend/ingestion/vectorized_links.json`.

### Prerequisites

- Python 3.10+ (tested on Python 3.13) and `pip` installed.
- Access to an OpenSearch instance and credentials.

### 1. Navigate to the backend directory and install dependencies

From the repository root, run:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configure environment variables

Create `backend/.env` with your OpenSearch credentials and optional ingestion tuning settings:

```env
OPENSEARCH_URL=https://your-opensearch-endpoint
OPENSEARCH_USERNAME=your-username
OPENSEARCH_PASSWORD=your-password

# Optional tuning (recommended for CPU-only laptops: batch size 10-15, concurrency 3-5)
INGEST_URL_BATCH_SIZE=10
INGEST_FETCH_CONCURRENCY=3
```

| Variable | Required | Default | Description |
|---|---|---|---|
| `OPENSEARCH_URL` | Yes | — | OpenSearch endpoint URL |
| `OPENSEARCH_USERNAME` | Yes | — | OpenSearch username |
| `OPENSEARCH_PASSWORD` | Yes | — | OpenSearch password |
| `OPENSEARCH_TIMEOUT` | No | `60` | OpenSearch client timeout in seconds |
| `INGEST_URL_BATCH_SIZE` | No | `50` | Number of URLs fetched, embedded, and checkpointed per batch |
| `INGEST_FETCH_CONCURRENCY` | No | `5` | Max concurrent HTTP requests per batch |
| `INGEST_MAX_URLS` | No | Unset | Limit how many queued URLs to process in a run (useful for testing) |
| `INGEST_REFRESH_SITEMAPS` | No | `false` | Set `true` to re-download `sitemap.xml` and `blog-sitemap.xml` before crawling |
| `INGEST_DELTA_REFRESH` | No | `false` | Set `true` to re-check pages older than `REFRESH_INTERVAL_HOURS`, skip unchanged `content_sha256` hashes without loading `EmbeddingNandi-450M`, and deactivate stale/404/410 URLs |
| `INGEST_FORCE_REINDEX` | No | `false` | Set `true` to re-crawl and re-embed all allowed URLs even if `content_sha256` matches |
| `INGEST_RESET_INDEX` | No | `false` | Set `true` to delete `website-documents` and clear `vectorized_links.json` before starting |
| `REFRESH_INTERVAL_HOURS` | No | `24` | Age threshold (in hours) before a tracked URL is re-checked during delta refreshes |
| `VECTORIZED_LINKS_FILE` | No | `backend/ingestion/vectorized_links.json` | Tracking JSON path (relative or repo-rooted `/backend/...` paths resolve relative to the repo root across Windows and Linux) |
| `USER_AGENT` | No | `AUrekaHackathon/1.0` | HTTP `User-Agent` header sent when checking `robots.txt` and crawling pages |
| `LLM_PROVIDER` | No | `openai` | Optional RAG generator provider (`openai`, `bedrock`, etc.) |
| `LLM_MODEL` | No | `gpt-4o-mini` | Optional RAG generator model identifier |
| `LLM_TEMPERATURE` | No | `0.0` | Optional LLM sampling temperature (`>= 0.0`) |
| `LLM_MAX_TOKENS` | No | `1024` | Optional max generation tokens |
| `RERANKER_ENABLED` | No | `true` | Enable/disable cross-encoder reranking |
| `RERANKER_MODEL` | No | `BAAI/bge-reranker-base` | Cross-encoder reranker model identifier |
| `RERANKER_TOP_N` | No | `5` | Number of top reranked chunks passed to generation |
| `RERANKER_MIN_SCORE` | No | `0.0` | Minimum reranker score threshold |

> Do not commit `backend/.env` to version control.

### 3. Download the sitemaps (optional if `sitemap.xml` and `blog-sitemap.xml` are already present)

From the repository root (or `backend/`):

```powershell
python backend\ingestion\import_sitemap.py
```

This fetches `https://au.bank.in/sitemap.xml` and `https://www.au.bank.in/blog-sitemap.xml` and saves them to `backend/ingestion/sitemap.xml` and `backend/ingestion/blog-sitemap.xml`.

### 4. Run the ingestion pipeline

From the repository root:

- **Run resumable backfill ingestion (skips URLs already recorded in `backend/ingestion/vectorized_links.json`):**

```powershell
python backend\ingestion\ingest_urls.py
```

- **Run a 24h delta refresh (re-downloads sitemaps, skips unchanged `content_sha256` pages without loading `EmbeddingNandi-450M`, re-indexes modified pages, and deactivates `404`/`410`/disappeared URLs):**

```powershell
python backend\ingestion\ingest_urls.py --refresh-sitemaps --delta-refresh
```

- **Test on a small batch first (e.g., 5 URLs):**

```powershell
python backend\ingestion\ingest_urls.py --max-urls 5
```

- **Fresh start (delete & recreate OpenSearch index and clear `vectorized_links.json`):**

```powershell
python backend\ingestion\ingest_urls.py --reset-index
```

- **Re-crawl and re-embed all URLs without deleting the existing index:**

```powershell
python backend\ingestion\ingest_urls.py --force-reindex
```

CLI flags accept `--no-*` negations (`--no-refresh-sitemaps`, `--no-delta-refresh`, `--no-force-reindex`, `--no-reset-index`) to override `.env` defaults, or you can set environment variables in PowerShell:

```powershell
$env:INGEST_MAX_URLS='5'; python backend\ingestion\ingest_urls.py
```

> In PowerShell, `$env:...` variables persist in the current terminal session. Clear temporary overrides with `Remove-Item Env:INGEST_MAX_URLS` (or `Env:INGEST_RESET_INDEX` / `Env:INGEST_FORCE_REINDEX` / `Env:INGEST_DELTA_REFRESH`) before running a normal ingestion.

### 5. Run backend tests & syntax checks

From the repository root (ensure `pytest` is installed in your active Python environment, e.g., `pip install pytest`):

```powershell
python -m pytest backend\tests -v
```

Verify syntax across all backend ingestion modules:

```powershell
python -m py_compile backend\ingestion\config.py backend\ingestion\import_sitemap.py backend\ingestion\ingest_urls.py backend\ingestion\link_tracker.py backend\ingestion\read_sitemap.py backend\ingestion\vector_indexer.py backend\ingestion\web_crawler.py
```

### 6. Automated 24-Hour GitHub Actions Refresh

[`.github/workflows/auto_ingest.yml`](.github/workflows/auto_ingest.yml) runs `python backend/ingestion/ingest_urls.py` automatically every day at `02:00 UTC` (on the default `main` branch) and supports manual runs via **Actions -> Auto 24h Vector Ingestion -> Run workflow** (`workflow_dispatch` with optional `max_urls`, `refresh_sitemaps`, `delta_refresh`, and `force_reindex` inputs).

Before enabling on GitHub, configure these **Repository Secrets** under **Settings -> Secrets and variables -> Actions**:

- `OPENSEARCH_URL`
- `OPENSEARCH_USERNAME`
- `OPENSEARCH_PASSWORD`

Updated `backend/ingestion/vectorized_links.json`, `backend/ingestion/sitemap.xml`, and `backend/ingestion/blog-sitemap.xml` are automatically committed back with `[skip ci]` when changed.

### Backend Ingestion Modules

| File | Responsibility |
|---|---|
| `backend/ingestion/config.py` | Constants, cross-OS repo path resolution, and validated `.env` configuration loader (`IngestConfig`) |
| `backend/ingestion/import_sitemap.py` | Downloads `sitemap.xml` and `blog-sitemap.xml` from `au.bank.in` |
| `backend/ingestion/read_sitemap.py` | Extracts deduplicated `<loc>` URLs from `sitemap.xml` and `blog-sitemap.xml` |
| `backend/ingestion/web_crawler.py` | Enforces `au.bank.in` domain + `robots.txt`, streams HTML headers, serializes `<table>` elements to Markdown, extracts `canonical_url` + `content_sha256`, and skips non-accessible/challenge pages |
| `backend/ingestion/link_tracker.py` | Validates, checks 24h staleness, and atomically persists URL metadata (`content_sha256`, `canonical_url`, `is_active`, `last_checked_at`) in `vectorized_links.json` |
| `backend/ingestion/vector_indexer.py` | Splits documents into 800-char chunks (150 overlap) with deterministic SHA-256 IDs, lazily loads `EmbeddingNandi-450M` (`float32` on CPU), indexes into OpenSearch, and soft-deactivates or deletes stale chunks (`mark_or_delete_url_chunks`) |
| `backend/ingestion/ingest_urls.py` | CLI and callable `run_ingestion()` orchestrator returning `IngestRunSummary` metrics |


## Architecture
* **Ingestion:** Crawl `au.bank.in` sitemap, extract and chunk content, and refresh at least every 24 hours.
* **Retrieval & Generation:** Hybrid search (BM25 + Dense Vector with RRF) and reranking to generate source-cited answers with safety guardrails.
* **Interface:** Embeddable Shadow DOM Web Component (`<script>` / npm) with chat and voice input[cite: 2, 3].

## Project Structure
```text

AUreka-Hackathon-by-AU-Bank/
│
├── .github/
│   └── workflows/
│       └── auto_ingest.yml
│
├── backend/
│   ├── ingestion/
│   │   ├── config.py
│   │   ├── import_sitemap.py
│   │   ├── ingest_urls.py
│   │   ├── link_tracker.py
│   │   ├── read_sitemap.py
│   │   ├── vector_indexer.py
│   │   └── web_crawler.py
│   ├── tests/
│   │   ├── test_config.py
│   │   ├── test_ingestion_pipeline.py
│   │   └── test_web_crawler.py
│   └── requirements.txt
│
├── eval/
│   └── Evaluation datasets and testing resources (planned)
│
├── frontend/
│   ├── public/
│   │   └── Static assets and widget demo
│   │
│   ├── src/
│   │   ├── components/
│   │   ├── services/
│   │   ├── hooks/
│   │   ├── assets/
│   │   └── ...
│   │
│   ├── .env.example
│   ├── index.html
│   ├── package.json
│   └── vite.config.js
│
├── .gitignore
└── README.md

```
