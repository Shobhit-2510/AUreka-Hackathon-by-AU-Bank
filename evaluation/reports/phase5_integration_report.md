# AUra Phase 5 — RAG Backend Integration & Provisional Response Collection Report

- **Generated At:** 2026-12-18T11:07:25+00:00
- **Evaluation Run ID:** `phase5_fb93aef521`
- **Dataset Version:** `phase4c-2026-12-18-9b743e8cac`
- **Overall Status:** `COMPLETED_WITH_FAILURES`
- **Provisional Label:** `PROVISIONAL INTEGRATION RESULTS ONLY (0 HUMAN-VERIFIED CASES)`

## 1. Discovered RAG Architecture & API Contract

- **backend/ Status:** `python_modules_present` (files: `['.dockerignore', '.gitignore', 'app/__init__.py', 'app/admin.py', 'app/core/__init__.py', 'app/core/schemas.py', 'app/core/security.py', 'app/README.md', 'app/routes/__init__.py', 'app/routes/admin.py', 'app/services/__init__.py', 'app/services/refresh_job.py', 'Dockerfile', 'ingestion/__init__.py', 'ingestion/config.py', 'ingestion/crawler/__init__.py', 'ingestion/crawler/batch_loader.py', 'ingestion/crawler/fetcher.py', 'ingestion/crawler/html_parser.py', 'ingestion/crawler/metadata.py', 'ingestion/crawler/pdf_extractor.py', 'ingestion/crawler/policy.py', 'ingestion/crawler/sitemap.py', 'ingestion/data/crawl_history.json', 'ingestion/data/sitemaps/blog-sitemap.xml', 'ingestion/data/sitemaps/sitemap.xml', 'ingestion/data/vectorized_links.json', 'ingestion/indexing/__init__.py', 'ingestion/indexing/chunker.py', 'ingestion/indexing/cleanup.py', 'ingestion/indexing/opensearch_store.py', 'ingestion/indexing/table_chunker.py', 'ingestion/indexing/uploader.py', 'ingestion/ingest_urls.py', 'ingestion/pipeline/__init__.py', 'ingestion/pipeline/batch_runner.py', 'ingestion/pipeline/chunk_indexer.py', 'ingestion/pipeline/conflict_detector.py', 'ingestion/pipeline/dedup.py', 'ingestion/pipeline/minhash_lsh.py', 'ingestion/pipeline/models.py', 'ingestion/pipeline/runner.py', 'ingestion/pipeline/stale_cleanup.py', 'ingestion/pipeline/url_planner.py', 'ingestion/README.md', 'ingestion/tracking/__init__.py', 'ingestion/tracking/alerter.py', 'ingestion/tracking/crawl_history.py', 'ingestion/tracking/freshness.py', 'ingestion/tracking/json_store.py', 'ingestion/tracking/link_state.py', 'README.md', 'requirements.txt', 'retrieval/__init__.py', 'retrieval/api.py', 'retrieval/config.py', 'retrieval/generator.py', 'retrieval/orchestrator.py', 'retrieval/README.md', 'retrieval/retriever.py', 'retrieval/schemas.py', 'retrieval/tests/conftest.py', 'retrieval/tests/README.md', 'retrieval/tests/test_retrieval_pipeline.py', 'tests/conftest.py', 'tests/README.md', 'tests/test_admin_api.py', 'tests/test_config.py', 'tests/test_dedup_and_pdfs.py', 'tests/test_delta_skip.py', 'tests/test_freshness.py', 'tests/test_html_parser.py', 'tests/test_indexing_cleanup.py', 'tests/test_metadata_and_fetch.py', 'tests/test_pdf_extractor.py', 'tests/test_pipeline_updates.py', 'tests/test_sitemap_minhash_conflicts_alerts.py', 'tests/test_table_chunking.py']`)
- **eval/ Status:** `placeholder_readme_only` (files: `['README.md']`)
- **Target Base URL:** `http://localhost:8000`
- **Chat Endpoint:** `POST /api/chat`
- **Optional Endpoints:** `POST /api/session`, `POST /api/feedback`
- **Frontend Streaming Mode:** `False` (client expects JSON; SSE/NDJSON supported cleanly by eval parser)
- **Authentication:** No authentication headers configured in frontend/src/services/api.js (standard unauthenticated JSON request to local FastAPI). Evaluation client additionally supports optional env-configured Bearer/API-key auth headers.
- **Session Handling:** Frontend generates client session IDs formatted `aura_<uuid>` in sessionService.js (`window.sessionStorage`), passes `session_id` on every `POST /api/chat`, updates local `sessionId` if backend returns one, and optionally supports `POST /api/session` with `{ language }`.

### Request & Response Contract

- **Request JSON:** `{ "message": str, "session_id": str, "language": "English" | "Hindi" | "Hinglish" }`
- **Response JSON:** `{ "answer": str, "sources": [{"title": str, "url": str}], "suggested_questions": [str], "status": str, "session_id"?: str }`

## 2. Backend Connectivity Check

- **Target URL:** `http://127.0.0.1:8000/api/chat`
- **Reachable:** `True`
- **Health Probe:** `HTTP 200`
- **Chat Probe:** `OPTIONS HTTP 405`
- **Probe Latency:** `39.49 ms`
- **Error Details:** `None`

## 3. Blockers Identified

- None

## 4. Retrieval Observability Assessment (No Fabrication)

- **Status:** `observed_from_provisional_responses`
- `actual_answer`: available_in_contract (answer/response/reply/message/content)
- `actual_citations`: available_in_contract (sources: [{title, url}])
- `suggested_questions`: available_in_contract (suggested_questions)
- `session_id`: available_in_contract (request + optional response override)
- `http_status_code`: measurable_by_eval_client
- `end_to_end_latency_ms`: measurable_by_eval_client
- `retrieved_document_ids`: unexposed_in_contract (optional extension field if backend adds it; else null)
- `retrieved_source_urls`: unexposed_directly (derivable only from citations if retrieval list absent)
- `retrieved_chunks`: unexposed_in_contract (null unless backend adds retrieved_chunks/contexts)
- `retrieval_scores`: unexposed_in_contract (null unless backend adds retrieval_scores)
- `reranking_scores`: unexposed_in_contract (null unless backend adds reranking_scores)
- `retrieval_latency_ms`: unexposed_in_contract (null unless backend adds retrieval_latency_ms)
- `generation_latency_ms`: unexposed_in_contract (null unless backend adds generation_latency_ms)
- `ttft_ms`: unavailable_non_streaming_contract (measurable only if backend serves SSE/NDJSON)
- `cache_status`: unexposed_in_contract (null unless backend exposes cache header/field)
- `backend_version`: unexposed_in_contract (checked via X-Backend-Version header or response metadata)

## 5. Provisional Smoke Collection Summary

- **Status:** `COMPLETED_WITH_FAILURES`
- **Split / Output File:** `smoke` -> `data/responses/smoke_test_responses.jsonl`
- **Attempted / Unique Questions:** `50` / `50`
- **HTTP/API Success Rate:** `44` (`0.88`)
- **Backend Answer Success Rate (Substantive):** `28` (`0.56`)
- **Backend Abstention Rate:** `16` (`0.32`)
- **Empty Answer Rate:** `0` (`0.0`)
- **API Error Rate / Timeout Rate:** `6` (`0.12`) / `0` (`0.0`)
- **Reused From Pilot / Newly Executed:** `5` / `45`
- **Citation Availability / Deep-Link / Homepage Fallback Rates:** `0.88` / `0.56` / `0.32`
- **Exact Expected-Source URL Match (Preliminary Heuristic Only):** `9` (`0.18`)
- **Actual API Latency Min / Mean / Median(P50) / P90 / P95 / Max (ms):** `1415.53` / `3958.7` / `2495.03` / `8675.87` / `12876.49` / `15000.59`
- **Responses Exceeding Frontend 20s Timeout:** `0` (`0.0`)
- **Avg Queue Wait / Avg Rate-Limit Wait / Benchmark Wall-Clock (ms):** `74862.73` / `0.01` / `167379.16`

## 6. Guardrails & Scope Verification

- `frontend/`, `backend/`, `eval/`, and Phase 1-4C datasets remain strictly unmodified.
- Held-out remainder (`48` IDs) and unresolved cases (`252` IDs) are hard-blocked prior to request construction.
- Expected answers and supporting evidence are never sent to the chatbot API.
- `150`-case development command (`--dataset development --limit 150`) is implemented and NOT executed in Phase 5.
- Answer correctness / faithfulness scoring (Phase 6) has NOT been executed.
