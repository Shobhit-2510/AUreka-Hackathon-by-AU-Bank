# AUra Phase 5F.1 — Smoke Evaluation Failure Root Cause Analysis

> **SCOPE & PROVISIONAL STATUS**: Analysis of Phase 5F Run `phase5_fb93aef521` (50 Level B provisional smoke cases; 0 human-verified cases). All Phase 5F baseline files remain strictly preserved unmodified. No backend code, frontend, benchmark dataset, or OpenSearch index was altered.

- **Generated At:** 2026-12-18T11:28:09+00:00
- **Baseline Run ID:** `phase5_fb93aef521`
- **Corrected Phase 5F Reporting Artifacts:** `results/smoke_preliminary_patterns_corrected.json`, `reports/phase5f_smoke_execution_report_corrected.md`
- **Failure Analysis Tables & Summary:** `results/smoke_failure_analysis.csv`, `results/root_cause_summary.json`, `results/backend_error_analysis.json`

## 1. Executive Summary & Confirmed vs. Hypothesized Findings

Of the 50 provisional smoke questions in `phase5_fb93aef521`: **28** returned substantive answers (9 exact expected-URL matches + 19 alternative official citations), **16** abstained (`raw_backend_status='abstained'`), and **6** failed with `HTTP 500 Internal Server Error` (all clustered within 16 seconds).

Read-only OpenSearch (`website-documents`: 25,250 total / 25,203 active chunks across 2,945 distinct URLs) and ingestion-registry (`vectorized_links.json`: 3,049 URLs) diagnostics prove the **dominant systemic defect is index/registry desynchronization (`INDEXING_MISSING_CONTENT`)**, NOT conservative LLM hallucination-blocking:

1. **CONFIRMED — 263 Active `vectorized_links.json` URLs Missing from OpenSearch (`INDEXING_MISSING_CONTENT`):** Exactly 263 URLs (predominantly `personal-banking/` [225] and `premium-banking/` [27], vectorized between `2026-12-16T09:00` and `11:59 UTC`) have `0` chunks in OpenSearch despite `is_active: true` in local `backend/ingestion/data/vectorized_links.json`. Subsequent incremental crawls (`crawl_history.json` runs 0-3) skip all 263 URLs without checking OpenSearch presence. Meanwhile, 159 URLs exist in OpenSearch that are absent from `vectorized_links.json`.
2. **CONFIRMED — WAF HTTP 403 & Unindexed Policy PDFs (`INDEXING_MISSING_CONTENT`):** `health-insurance-commission-disclosure` (`AURA_Q_0038`) failed with `HTTP 403` across all 4 crawl runs (part of 1,068 `HTTP 403` URLs), and 3 regulatory/card policy PDFs (`in_sitemap=False`) were never ingested (`MAX_LINKED_PDFS_PER_RUN=200` / parent crawl skips).
3. **CONFIRMED — Hybrid Retrieval Ranking & Multi-Chunk Blog Flooding (`RETRIEVAL_RANKING_ERROR` & `MULTI_DOCUMENT_RETRIEVAL_ERROR`):** On questions where the authoritative page *is* active in OpenSearch (`AURA_Q_0116`, `AURA_Q_0184`, `AURA_Q_0103`, `AURA_Q_0246`, `AURA_Q_0222`), generic `/blogs/*` pages occupied multiple slots of `FINAL_TOP_K=5` (up to all 5 slots from a single blog in `AURA_Q_0184`) due to the absence of per-URL chunk deduplication and cross-encoder reranking (`RERANKER_MODEL=''`). Multi-doc query `AURA_Q_0338` answered Part 1 but missed `service-fee` (Part 2) in Top 5.
4. **CONFIRMED — Cloudflare Email Obfuscation in Scraped Chunks (`EXTRACTION_MISSING_CONTENT`):** `AURA_Q_0449` emitted literal `[email protected]` copied from scraped Cloudflare-protected support footer blocks despite `investorrelations@aubank.in` existing cleanly in `/investor-grievance` chunk 2.
5. **CONFIRMED Code Defect / UNCONFIRMED Trigger — 6 HTTP 500 Errors (`BACKEND_EXCEPTION` + `LLM_PROVIDER_ERROR` Hypothesis):** Uncaught exceptions in `retrieval/api.py`, `orchestrator.py`, and `generator.py` turn downstream errors into opaque HTTP 500s with no disk log file. Temporal clustering (`11:06:29–11:06:45Z`, 1.81–3.10s latency matching `tenacity` 2-attempt backoff) points toward a transient Gemini 429/503 burst, but remains a **hypothesis** until standalone PowerShell backend terminal logs are inspected.
6. **CONFIRMED Reporting Inconsistency Fixed (`16` vs `0` Homepage Fallbacks):** Aggregate stats counted all 16 abstentions that returned `OFFICIAL_SUPPORT_CITATION` (`https://www.au.bank.in/`), while `_build_preliminary_failure_patterns` filtered out `abstained=True`. Evaluation code has been fixed and verified with regression tests, and separate corrected reports were generated without touching the baseline.

## 2. Step 2 — HTTP 500 Errors Investigation (6 Cases)

- **Window:** All 6 errors occurred between `2026-12-18T11:06:29+00:00` and `11:06:45+00:00` (`16` seconds), interleaved only by `AURA_Q_0041` (`HTTP 200`, `2745.12 ms`). Requests `#01–#32` before `11:06:29Z` and `#40–#45` after `11:06:45Z` all returned `HTTP 200`.
- **Missing Logs Request:** No `*.log` files exist under `backend/`. Please inspect/share the uvicorn stdout/stderr from your standalone PowerShell process (`PID 2496`) around `16:36:29–16:36:45 IST` (`11:06:29–11:06:45 UTC`), or approve a 6-question sequential diagnostic replay at `<=0.25 RPS`.

| QID | Category | Req Timestamp (UTC) | Latency (ms) | Expected URL Active in OS? | Confirmed / Hypothesis Assessment |
|---|---|---|---:|---|---|
| `AURA_Q_0031` | `fees_and_schedule_of_charges` | `2026-12-18T11:06:29+00:00` | 2293.41 | PRESENT_ACTIVE (service-fee: 648 active chunks; ev_token_ratio=1.0) | BACKEND_EXCEPTION (`CONFIRMED (unhandled exception propagation) / HYPOTHESIS (transient LLM 429/503)`) |
| `AURA_Q_0054` | `policies_and_regulatory_disclosures` | `2026-12-18T11:06:34+00:00` | 1952.31 | PRESENT_ACTIVE (terms-and-conditions: 3 active chunks; ev_token_ratio=1.0) | BACKEND_EXCEPTION (`CONFIRMED (unhandled exception propagation) / HYPOTHESIS (transient LLM 429/503)`) |
| `AURA_Q_0061` | `credit_cards` | `2026-12-18T11:06:36+00:00` | 3095.16 | MISSING_IN_OS (ca-credit-card: 0 OS chunks despite 8 in vectorized_links.json at T11:19) | BACKEND_EXCEPTION (`CONFIRMED (exception propagation + index desync) / HYPOTHESIS (LLM 429/503 trigger)`) |
| `AURA_Q_0070` | `current_and_salary_accounts` | `2026-12-18T11:06:39+00:00` | 1924.79 | PRESENT_ACTIVE (au-salary-account-platinum: 11 active chunks; 15 lakh cover present) | BACKEND_EXCEPTION (`CONFIRMED (unhandled exception propagation) / HYPOTHESIS (transient LLM 429/503)`) |
| `AURA_Q_0263` | `policies_and_regulatory_disclosures` | `2026-12-18T11:06:41+00:00` | 1807.26 | MISSING_IN_OS (policy-on-preservation-of-documents.pdf: 0 chunks, in_sitemap=False, not in vectorized_links) | BACKEND_EXCEPTION (`CONFIRMED (exception propagation + missing PDF) / HYPOTHESIS (LLM 429/503 trigger)`) |
| `AURA_Q_0268` | `credit_cards` | `2026-12-18T11:06:43+00:00` | 1945.44 | PRESENT_ACTIVE (lit-terms-and-conditions: 22 active chunks; 90 days validity present) | BACKEND_EXCEPTION (`CONFIRMED (unhandled exception propagation) / HYPOTHESIS (transient LLM 429/503)`) |

## 3. Step 3 — Unexpected Abstentions Root Cause Breakdown (16 Cases)

Every single unexpected abstention lacked supporting evidence in the Top-5 LLM context for a verifiable structural reason (0 instances of ungrounded LLM over-refusal):

| Root Cause Category | Count | Question IDs | Verified Mechanism |
|---|---:|---|---|
| `INDEXING_MISSING_CONTENT` | 13 | `AURA_Q_0109`, `0195`, `0194`, `0203`, `0208`, `0287`, `0291`, `0332`, `0144`, `0177`, `0139`, `0003`, `0038` | 11 URLs in `vectorized_links.json` (Dec 16 `T10-T11` UTC) missing from OpenSearch (`263` URLs total); `AURA_Q_0003` unindexed PDF; `AURA_Q_0038` HTTP 403 WAF block |
| `RETRIEVAL_RANKING_ERROR` | 2 | `AURA_Q_0116`, `AURA_Q_0184` | Exact evidence active in OpenSearch (`cards/credit-card/documents`, `officially-valid-documents-for-kyc` with 1.0 coverage), crowded out of BM25 Top 5 by multi-chunk blog hits |
| `MULTI_DOCUMENT_RETRIEVAL_ERROR` | 1 | `AURA_Q_0338` | Answered CS Royale upgrade via `au-company-secretaries-program`, abstained on 30-day fee notice because `service-fee` failed to co-retrieve into `FINAL_TOP_K=5` |

## 4. Step 4 — Alternative Source Citations (19 Cases) & Completeness Review (11 Lexical-Screened + 1 Audit Catch)

- **8 Valid Equivalent/Superior Alternative Citations (`NONE_VALID_ALTERNATIVE_CITATION` / `BENCHMARK_GROUND_TRUTH_ISSUE` / `NONE_LEXICAL_SCREEN_FALSE_POSITIVE`):** `AURA_Q_0443`, `AURA_Q_0226` (superior `agri-infrastructure-loan` page), `AURA_Q_0237`, `AURA_Q_0160` (business-banking mirror w/ `2%`/`3%`), `AURA_Q_0147`, `AURA_Q_0281`, `AURA_Q_0016` (`4 digits long` vs `4-digit code` lexical false positive), `AURA_Q_0033`.
- **1 Valid with Minor Benchmark Scope Difference:** `AURA_Q_0124` (question asked about NRIs only; cited `send-money-abroad` + `faqs/europe` cleanly, missed volunteering Resident Indians / `'valid accounts'` from `faqs/usa`).
- **10 Substantive Defects Requiring Remediation:**
  - `INDEXING_MISSING_CONTENT` (6 cases): `AURA_Q_0089` (missing CC policy PDF -> missed OVL/APR), `AURA_Q_0452` (missing Investor PDF -> missed Demat/folio no.), `AURA_Q_0010` (missing Investor PDF -> retrieved unrelated `form-isr-2`), `AURA_Q_0178` (missing Care Plus -> substituted Heart & Health plan), `AURA_Q_0170` (missing NRI/FCNR pages -> generic blog summary), `AURA_Q_0049` (missing `personal-banking/.../nri-savings-account` + missed RBI blog -> inverted 'Yes...' without stating NRIs cannot hold regular savings accounts).
  - `RETRIEVAL_RANKING_ERROR` + `GENERATION_INCOMPLETE` (3 cases): `AURA_Q_0103` (`personal-banking/debit-cards` chunk 6 active in OS, missed RBI default-disabled rule), `AURA_Q_0246` (`regular-fixed-deposits` active in OS, outranked by blog lacking ₹50,000 TDS figure), `AURA_Q_0222` (Step 4 inspection caught omission of `'women'` even though cited `new-tractor-loan` chunk 6 explicitly states it alongside `co-applicant`).
  - `EXTRACTION_MISSING_CONTENT` + `INDEXING_MISSING_CONTENT` (1 case): `AURA_Q_0449` (emitted literal `[email protected]` copied from noisy `support/contact-us/` chunk while `investor-grievance` chunk 2 held `investorrelations@aubank.in`; policy PDF missing).

## 5. Step 5 — Reporting Discrepancy Fix (Homepage Fallback: `16` vs `0`)

- **Cause:** `compute_latency_and_observability_stats()` counted homepage fallback citations (`https://www.au.bank.in/`) across **all** 50 responses (`16`, all emitted by `OFFICIAL_SUPPORT_CITATION` on abstentions in `backend/retrieval/generator.py`), while `_build_preliminary_failure_patterns()` gated `elif homepage_fb:` inside `if not abstained:`, yielding `0`.
- **Resolution:** Updated `_build_preliminary_failure_patterns()` in `evaluation/integration/response_collector.py` to count all homepage fallbacks consistently (`homepage_fallback_citations = 16`) and expose `abstained_homepage_fallback_citations` (`16`) vs `non_abstained_homepage_fallback_citations` (`0`), added regression test `test_phase5f1_corrected_report_reconciles_homepage_fallback_and_preserves_original`, and wrote separate corrected reports (`results/smoke_preliminary_patterns_corrected.json` & `reports/phase5f_smoke_execution_report_corrected.md`).

## 6. Root Cause Distribution (All 50 Smoke Questions)

| Primary Root Cause | All 50 Cases | Share |
|---|---:|---:|
| `BACKEND_EXCEPTION` | 6 | 12.0% |
| `BENCHMARK_GROUND_TRUTH_ISSUE` | 2 | 4.0% |
| `EXTRACTION_MISSING_CONTENT` | 1 | 2.0% |
| `INDEXING_MISSING_CONTENT` | 19 | 38.0% |
| `MULTI_DOCUMENT_RETRIEVAL_ERROR` | 1 | 2.0% |
| `NONE_BASELINE_PASS` | 9 | 18.0% |
| `NONE_LEXICAL_SCREEN_FALSE_POSITIVE` | 1 | 2.0% |
| `NONE_VALID_ALTERNATIVE_CITATION` | 6 | 12.0% |
| `RETRIEVAL_RANKING_ERROR` | 5 | 10.0% |

## 7. Preserved Baseline Integrity & Restrictions

- Original `smoke_test_responses.jsonl`, `smoke_test_summary.json`, `smoke_preliminary_patterns.json`, and `phase5f_smoke_execution_report.md` were **not modified** (SHA-256 checksums verified before and after).
- `backend/`, `frontend/`, Phase 1–4C benchmark datasets, and OpenSearch `website-documents` remain **strictly unmodified**.
- `150`-question development evaluation and `48` held-out questions remain **unexecuted**, and formal Phase 6 accuracy scoring has **not** started.
