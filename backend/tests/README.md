# Ingestion & Admin API Tests (`backend/tests/`)

Offline pytest suite (20 tests across 12 files) verifying the ingestion pipeline, configuration parsing, HTML/PDF extraction, deduplication, OpenSearch cleanup, freshness tracking, alerting, and Admin API.

## Prerequisites

Install `pytest` and `httpx` (required by FastAPI `TestClient`, not listed in `backend/requirements.txt`):

```powershell
pip install pytest httpx
```

## Running Tests

From the repository root:

```powershell
python -m pytest backend/tests -v
```

## Fixtures & Test Isolation

- [conftest.py](conftest.py) adds `backend/` to `sys.path` and provides `make_test_config(record_file, **overrides)` so tests run against `tmp_path` without touching `backend/ingestion/data/` or live OpenSearch.
- External HTTP requests, OpenSearch calls, and embedding models are mocked via `monkeypatch` or fakes.

## Test Inventory

| File | Coverage |
|---|---|
| `test_admin_api.py` | `/health`, `/api/admin/crawl-status`, `/api/admin/refresh`, `X-Admin-Key` auth, and error handling |
| `test_config.py` | `resolve_repo_path`, `IngestConfig` defaults/overrides, and `#`-prefixed `OPENSEARCH_PASSWORD` preservation |
| `test_dedup_and_pdfs.py` | Cross-URL deduplication and linked same-domain `.pdf` ingestion |
| `test_delta_skip.py` | Skipping unchanged `content_sha256` pages during delta refresh without loading `EmbeddingNandi-450M` |
| `test_freshness.py` | 24h `REFRESH_INTERVAL_HOURS` staleness check and sitemap `<lastmod>` comparison |
| `test_html_parser.py` | Boilerplate removal, leaf `<table>` to Markdown conversion, and nested layout table handling |
| `test_indexing_cleanup.py` | Soft-deactivation (`update_by_query`) and hard-deletion (`delete_by_query`) of OpenSearch chunks |
| `test_metadata_and_fetch.py` | `canonical_url` extraction/validation, `content_sha256` hashing, and metadata persistence |
| `test_pdf_extractor.py` | PDF response fetching and bounded extraction with `allow_pdf` |
| `test_pipeline_updates.py` | End-to-end `run_ingestion()` updating changed pages and deactivating `404`/disappeared URLs |
| `test_sitemap_minhash_conflicts_alerts.py` | Recursive `<sitemapindex>` parsing, MinHash LSH (`0.90`) near-dedup, numeric claim conflicts, and alert evaluation |
| `test_table_chunking.py` | Table-aware chunking preserving tables and repeating Markdown headers across splits |
