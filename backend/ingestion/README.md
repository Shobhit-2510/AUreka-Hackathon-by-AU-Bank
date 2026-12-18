# Backend Ingestion Pipeline (`backend/ingestion/`)

Crawls public `au.bank.in` sitemaps and linked PDFs, deduplicates content, chunks prose and tables, generates `FrontiersMind/EmbeddingNandi-450M` embeddings, and indexes them into OpenSearch (`website-documents`).

## Module Map

| Path | Responsibility |
|---|---|
| `config.py` | Constants, cross-OS repo path resolution, and `IngestConfig` (`pydantic-settings` from `backend/.env`) |
| `ingest_urls.py` | Entrypoint (`python backend/ingestion/ingest_urls.py`) calling `pipeline.runner.run_ingestion()` |
| `crawler/` | `sitemap.py` (recursive `<sitemapindex>` + `<urlset>`), `policy.py` (`au.bank.in` + `robots.txt` + retries), `fetcher.py` & `batch_loader.py` (concurrent `ThreadPoolExecutor`), `html_parser.py` (boilerplate removal + leaf `<table>` to Markdown), `metadata.py` (`canonical_url`, `content_sha256`, Cloudflare/error detection, linked `.pdf` discovery), `pdf_extractor.py` (`pymupdf` + `pymupdf4llm` with `10 MiB` cap) |
| `indexing/` | `table_chunker.py` (keeps tables intact up to `2000` chars, repeats headers on splits), `chunker.py` (`800`/`150` prose chunks + deterministic `sha256(url#idx)` IDs), `opensearch_store.py` (`EmbeddingNandi-450M` CPU `float32` + index setup), `uploader.py` (exponential backoff retries), `cleanup.py` (soft-deactivate `is_active=False` or hard-delete) |
| `pipeline/` | `runner.py` (`run_ingestion() -> IngestRunSummary`, Task 1 HTML + Task 2 page-sorted PDFs), `url_planner.py` (backfill / delta / force-reindex + ascending `page_count` PDF selection), `batch_runner.py`, `dedup.py` & `minhash_lsh.py` (canonical URL + SHA-256 + `datasketch` MinHash LSH `0.90`), `conflict_detector.py` (flags conflicting `%`/INR claims across same-title pages), `stale_cleanup.py` (deactivates `404`/`410`/disappeared URLs) |
| `tracking/` | `json_store.py` (atomic temp-file + `os.replace`), `freshness.py` (`24h` + `<lastmod>` check), `link_state.py`, `pdf_state.py` (stores discovered PDF URLs, `page_count`, and `vectorized` status sorted by page count), `crawl_history.py` (last `30` runs), `alerter.py` (`stale_index`, `crawl_failure`, `content_conflict` alerts + webhook) |
| `data/` | `vectorized_links.json`, `pdf_links.json`, `crawl_history.json`, `sitemaps/sitemap.xml`, `sitemaps/blog-sitemap.xml` |

## Running Ingestion

> [!IMPORTANT]
> `backend/ingestion/ingest_urls.py` has **no CLI flags** (`argparse` is not used). All options are controlled via `backend/.env` or PowerShell `$env:...` environment variables.

From the repository root:

```powershell
# Resumable backfill (skips URLs already in data/vectorized_links.json)
python backend\ingestion\ingest_urls.py

# Quick smoke test on 5 URLs
$env:INGEST_MAX_URLS='5'; python backend\ingestion\ingest_urls.py
Remove-Item Env:INGEST_MAX_URLS

# 24h delta refresh (re-downloads sitemaps, skips unchanged SHA-256, deactivates stale URLs)
$env:INGEST_REFRESH_SITEMAPS='true'; $env:INGEST_DELTA_REFRESH='true'; python backend\ingestion\ingest_urls.py
Remove-Item Env:INGEST_REFRESH_SITEMAPS, Env:INGEST_DELTA_REFRESH

# Re-crawl & re-embed all URLs without deleting the index
$env:INGEST_FORCE_REINDEX='true'; python backend\ingestion\ingest_urls.py
Remove-Item Env:INGEST_FORCE_REINDEX

# Discover PDFs from HTML pages without embedding/indexing any HTML, then extract & index PDFs
$env:INGEST_EMBED_HTML='false'; python backend\ingestion\ingest_urls.py
Remove-Item Env:INGEST_EMBED_HTML

# PDF-only ingestion (skip HTML crawling/embedding completely, process pending PDFs from pdf_links.json)
$env:INGEST_HTML='false'; python backend\ingestion\ingest_urls.py
Remove-Item Env:INGEST_HTML
```

> [!WARNING]
> **Check `VECTORIZED_LINKS_FILE` in `backend/.env`:** If it points to an old path (e.g., `/backend/ingestion/vectorized_links.json` instead of `/backend/ingestion/data/vectorized_links.json`), `IngestConfig` will find `0` valid records and `prepare_vectorstore()` will **delete and recreate** the OpenSearch index.

## Testing

```powershell
python -m pytest backend/tests -v
```
