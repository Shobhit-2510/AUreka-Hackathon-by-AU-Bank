# AUra RAG Pipeline Improvement Recommendations (Prioritized from Phase 5F.1 RCA)

> **NOTE FOR TEAM**: These recommendations are derived strictly from Phase 5F (`phase5_fb93aef521`) read-only diagnostics. **No production files in `backend/` or OpenSearch data were modified** during evaluation.

- **Generated At:** 2026-12-18T11:28:09+00:00
- **Target Impact:** Recovering the `263` missing URLs (`13/16` abstentions + `6/11` incomplete citations), preventing generic blog saturation in Top-5, and eliminating unhandled `HTTP 500` errors cleanly address **>90% of observed Phase 5F smoke failures**.

## Priority 0 — Immediate High-Impact Fixes

### P0-1: Reconcile `vectorized_links.json` Against Live OpenSearch & Re-Ingest 263 Missing URLs
- **Evidence:** `263` URLs marked `is_active: true` in `backend/ingestion/data/vectorized_links.json` (all vectorized `2026-12-16T09–11 UTC`, including 225 `/personal-banking/*` product pages) currently have **0 chunks** in OpenSearch `website-documents`, causing incremental runs (`dedup.py`) to skip them forever.
- **Recommended Fix:** Query OpenSearch distinct `metadata.source.keyword` counts prior to `url_planner.select_urls_to_process()` (or cross-check missing `metadata.source` entries in batches) so URLs with `0` active chunks in OpenSearch are automatically re-queued regardless of `vectorized_links.json` timestamps.

### P0-2: Add FastAPI Exception Handling, Structured Logging & LLM Rate-Limit Backoff
- **Evidence:** `backend/retrieval/api.py`, `orchestrator.py`, and `generator.py` lack `try/except` guards and persistent error logs, causing 6 consecutive unhandled `HTTP 500` failures inside 16 seconds (`1.81–3.10s`).
- **Recommended Fix:**
  1. Configure structured rotating file logging + request-ID correlation in `retrieval/api.py`.
  2. Catch `litellm.RateLimitError` / `ServiceUnavailableError` / `ValidationError` and OpenSearch `TransportError`, returning structured HTTP `429`/`503` JSON (or clean bilingual busy message) rather than raw HTTP `500`.
  3. Increase LLM retry attempts (`stop_after_attempt(4)`) specifically for `429`/`503` with jittered exponential backoff.

### P0-3: Add Per-URL Chunk Diversity Cap & Down-Rank `/blogs/` Relative to Official Product Pages
- **Evidence:** `AURA_Q_0184` (all 5 BM25 slots from ONE unrelated blog), `AURA_Q_0116` (4 slots from one rent blog), `AURA_Q_0246` (blog lacked ₹50,000 TDS figure), `AURA_Q_0103`, `AURA_Q_0049`.
- **Recommended Fix:**
  1. Group RRF candidates by `metadata.source` and keep at most `2` chunks per unique URL before `final_top_k` cut.
  2. Increase `FINAL_TOP_K` from `5` to `8–10` (or retrieve top 15–20 -> cross-encoder rerank to top 8).
  3. Apply small metadata weighting / tie-breaking or enable `RERANKER_MODEL` so `/personal-banking/`, `/cards/`, `/service-fee`, `/officially-valid-documents-for-kyc`, and `/interest-rates/` beat educational `/blogs/` articles unless the query is purely educational.

### P0-4: Strip Cloudflare `[email protected]` Artifacts & In-Container Boilerplate During HTML Ingestion
- **Evidence:** `AURA_Q_0449` returned literal **`[email protected]`** scraped from footer widgets inside `/support/contact-us/*` pages; product pages also contain noisy `'Try saying something'` / `'2 min read'` promo carousels in chunks.
- **Recommended Fix:** Decompose `<a data-cfemail>` / obfuscated `[email protected]` tokens and sidebar blog widgets (`AU Blogs`, footer contact blocks inside non-`<footer>` divs) in `backend/ingestion/crawler/html_parser.py` before chunking.

## Priority 1 — High-Value Retrieval & Ingestion Fixes

### P1-1: Increase Linked PDF Discovery Cap & Whitelist Regulatory/Policy PDFs
- **Evidence:** Key policy PDFs (`policy-for-issuance-and-conduct-of-credit-card.pdf`, `policy-on-preservation-of-documents.pdf`, `investor-grievance-redressal-policy.pdf`) are absent from both `sitemap.xml` and OpenSearch (`AURA_Q_0003`, `0089`, `0263`, `0449`, `0452`, `0010`), partly constrained by `MAX_LINKED_PDFS_PER_RUN = 200`.
- **Recommended Fix:** Maintain an explicit seed list / priority queue for PDFs linked on `/cards/credit-card/documents`, `/investor-grievance`, `/terms-and-conditions`, and `/regulatory-disclosures`, and raise `MAX_LINKED_PDFS_PER_RUN` until backlog drains.

### P1-2: Resolve HTTP 403 WAF Blocks on 1,068 Sitemap URLs
- **Evidence:** `crawl_history.json` runs 1–3 failed with `HTTP 403` on `1,068` sitemap URLs (including `AURA_Q_0038` commission disclosures).
- **Recommended Fix:** Coordinate with AU Bank / competition infra on authorized crawler User-Agent/IP allowlisting or official static snapshots rather than bypassing security controls.

### P1-3: Add Sub-Query Decomposition for Multi-Document Questions & Partial Citations
- **Evidence:** `AURA_Q_0338` answered Part 1 cleanly yet abstained on Part 2 (`service-fee` missing from Top 5) and `cannot_answer=True` suppressed Doc 1's valid citation (`resolve_citations` returns `[]` when `cannot_answer=True`).
- **Recommended Fix:** Decompose multi-part queries before hybrid search (`service-fee` fee rules alongside product page) and preserve Doc 1 citations for partially answered responses instead of replacing all sources with homepage fallback.

## Priority 2 — Medium-Term Relevance & Benchmark Refinements

- **P2-1 Exclude Legacy `/old/` PDFs from Active Product Retrieval:** `AURA_Q_0308` co-cited `/content-fragmnets/pdf/service-fees/current-account/old/SOC-AU-Current-Account-Banks.pdf`. Filter `/old/` paths or down-weight archived fee schedules when active `/service-fee` is present.
- **P2-2 Strict Product-Entity Matching Prompt Rule:** Prevent cross-product substitutions (e.g., `Generali Central Care Plus` vs `Heart & Health Plan` in `AURA_Q_0178`) and reinforce direct yes/no premise answering (`AURA_Q_0049` NRI regular account rule) and demographic caveats (`AURA_Q_0222` women tractor-loan rate).
- **P2-3 Benchmark Maintenance (`BENCHMARK_GROUND_TRUTH_ISSUE`):** Expand acceptable alternative official URLs (`AURA_Q_0226` -> `agri-infrastructure-loan`, `AURA_Q_0443` -> `report-unauthorised-transactions`) and align `AURA_Q_0124` required points strictly to the asked NRI scope during Phase 4 human review.
