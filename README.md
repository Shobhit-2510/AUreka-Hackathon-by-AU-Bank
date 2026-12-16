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
| `INGEST_URL_BATCH_SIZE` | No | `50` | Number of URLs fetched, embedded, and checkpointed per batch |
| `INGEST_FETCH_CONCURRENCY` | No | `5` | Max concurrent HTTP requests per batch |
| `INGEST_MAX_URLS` | No | Unset | Limit how many queued URLs to process in a run (useful for testing) |
| `INGEST_FORCE_REINDEX` | No | `false` | Set `true` to re-crawl URLs already recorded in `vectorized_links.json` |
| `INGEST_RESET_INDEX` | No | `false` | Set `true` to delete `website-documents` and clear `vectorized_links.json` before starting |
| `VECTORIZED_LINKS_FILE` | No | `backend/ingestion/vectorized_links.json` | Custom path for the ingestion tracking JSON file |
| `USER_AGENT` | No | `AUrekaHackathon/1.0` | HTTP `User-Agent` header sent when checking `robots.txt` and crawling pages |

> Do not commit `backend/.env` to version control.

### 3. Download the sitemaps (optional if `sitemap.xml` and `blog-sitemap.xml` are already present)

From the repository root (or `backend/`):

```powershell
python backend\ingestion\import_sitemap.py
```

This fetches `https://au.bank.in/sitemap.xml` and `https://www.au.bank.in/blog-sitemap.xml` and saves them to `backend/ingestion/sitemap.xml` and `backend/ingestion/blog-sitemap.xml`.

### 4. Run the ingestion pipeline

From the repository root:

- **Run full ingestion (resumes automatically using `backend/ingestion/vectorized_links.json`):**

```powershell
python backend\ingestion\ingest_urls.py
```

- **Test on a small batch first (e.g., 5 URLs):**

```powershell
$env:INGEST_MAX_URLS='5'; python backend\ingestion\ingest_urls.py
```

- **Fresh start (delete & recreate OpenSearch index and clear `vectorized_links.json`):**

```powershell
$env:INGEST_RESET_INDEX='true'; python backend\ingestion\ingest_urls.py
```

- **Re-crawl all URLs without deleting the existing index:**

```powershell
$env:INGEST_FORCE_REINDEX='true'; python backend\ingestion\ingest_urls.py
```

> In PowerShell, `$env:...` variables persist in the current terminal session. Clear temporary overrides with `Remove-Item Env:INGEST_MAX_URLS` (or `Env:INGEST_RESET_INDEX` / `Env:INGEST_FORCE_REINDEX`) before running a normal ingestion.

### Backend Ingestion Modules

| File | Responsibility |
|---|---|
| `backend/ingestion/config.py` | Constants and validated `.env` configuration loader |
| `backend/ingestion/import_sitemap.py` | Downloads `sitemap.xml` and `blog-sitemap.xml` from `au.bank.in` |
| `backend/ingestion/read_sitemap.py` | Extracts deduplicated `<loc>` URLs from `sitemap.xml` and `blog-sitemap.xml` |
| `backend/ingestion/web_crawler.py` | Enforces `au.bank.in` domain + `robots.txt`, fetches HTML via `requests`, strips boilerplate, and skips non-accessible/challenge pages |
| `backend/ingestion/link_tracker.py` | Validates and atomically persists timestamped URL metadata in `vectorized_links.json` |
| `backend/ingestion/vector_indexer.py` | Splits documents into 800-char chunks (150 overlap) with deterministic SHA-256 IDs, loads `EmbeddingNandi-450M` (`float32` on CPU), and indexes into OpenSearch |
| `backend/ingestion/ingest_urls.py` | Main pipeline orchestrator |


## Architecture
* **Ingestion:** Crawl `au.bank.in` sitemap, extract and chunk content, and refresh at least every 24 hours.
* **Retrieval & Generation:** Hybrid search (BM25 + Dense Vector with RRF) and reranking to generate source-cited answers with safety guardrails.
* **Interface:** Embeddable Shadow DOM Web Component (`<script>` / npm) with chat and voice input[cite: 2, 3].

## Project Structure
```text

AUreka-Hackathon-by-AU-Bank/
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
│   └── requirements.txt
│
├── eval/
│   └── Evaluation datasets and testing resources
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
