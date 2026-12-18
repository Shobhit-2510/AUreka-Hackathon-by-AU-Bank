# AUra Phase 5E — Evaluation Latency Correction & Pilot Revalidation Report

- **Generated At:** 2026-12-18T10:50:35+00:00
- **Phase 5D Preserved Run ID:** `phase5_a56e0919fc` (`data/responses/smoke_pilot_responses.jsonl`, SHA-256 `7bf8bad6ceb585d6447c6f4cca701d7ceef2303dc3f0fc673376c296aef9f8b8`)
- **Phase 5E Revalidated Run ID:** `phase5_7ab98ee6a3` (`data/responses/smoke_pilot_revalidated_responses.jsonl`)
- **Dataset Version:** `phase4c-2026-12-18-9b743e8cac` (`provisional_smoke_test.jsonl`, 5 unique pilot cases)
- **Backend Target:** `http://127.0.0.1:8000/api/chat` (`LLM_MODEL=gemini/gemini-3.1-flash-lite`, `EMBEDDING_MODEL=FrontiersMind/EmbeddingNandi-450M`, OpenSearch `website-documents`)
- **Execution Settings:** `max_concurrency=1`, `timeout_seconds=120.0`, `max_retries=0`, `requests_per_second=1.0`, `reuse_pilot_in_smoke=true`

---

## 1. Root Cause & Before/After Instrumentation

- **Root Cause:** In Phase 5D, `response_collector.py` launched all tasks concurrently through `asyncio.gather`, while `AuraAsyncClient.post_chat()` captured `attempt_start = time.perf_counter()` and `request_timestamp = utc_now_iso()` **before** `async with self._semaphore:` and `await self._rate_limiter.acquire()`. Consequently, `end_to_end_latency_ms` included cumulative queue/rate-limit waiting time (`2953.29ms -> 5097.57ms -> 7198.21ms -> 9127.36ms -> 10618.25ms`).
- **Corrected Instrumentation:**
  - `AsyncRateLimiter.acquire()` now measures and returns `rate_limit_wait_ms`.
  - `AuraAsyncClient.post_chat()` tracks `queue_wait_ms` (semaphore wait), `rate_limit_wait_ms`, captures `http_start = time.perf_counter()` and `request_timestamp = utc_now_iso()` **immediately before** `client.stream("POST", ...)` strictly after acquiring both semaphore and rate limiter, captures `response_timestamp = utc_now_iso()` at completion/error/timeout, distinguishes `is_timeout`, and records `total_task_duration_ms` separately.
  - `compute_latency_and_observability_stats()` tracks `benchmark_wall_clock_ms`, `min_latency_ms`, `average_latency_ms`, `p50_latency_ms`, `p95_latency_ms`, `max_latency_ms`, `http_api_success_rate`, `backend_answer_success_rate` (excluding abstained), `backend_abstention_rate`, `api_error_rate`, `timeout_rate`, `empty_answer_rate`, `citation_availability_rate`, `homepage_fallback_citation_rate`, `substantive_citation_rate`, and `unique_question_count`.

---

## 2. Phase 5D vs. Phase 5E Latency & Response Comparison

| Question ID | Phase 5D Queue-Inclusive Latency (Invalid for API Scoring) | Phase 5E Queue Wait (ms) | Phase 5E Rate-Limit Wait (ms) | Phase 5E Actual HTTP Latency (ms) | Phase 5E Total Task Duration (ms) | Raw Backend Status (5D -> 5E) | Citations Identical? | Homepage Fallback Only? |
|---|---:|---:|---:|---:|---:|---|---|---|
| `AURA_Q_0094` | `2953.29` | `0.01` | `0.01` | `15000.59` | `15000.85` | `success` -> `success` | Yes | No |
| `AURA_Q_0128` | `5097.57` | `15006.08` | `0.01` | `4892.69` | `19899.25` | `success` -> `success` | Yes | No |
| `AURA_Q_0089` | `7198.21` | `19901.54` | `0.01` | `4783.32` | `24685.53` | `success` -> `success` | Yes | No |
| `AURA_Q_0103` | `9127.36` | `24687.21` | `0.01` | `3158.96` | `27846.58` | `success` -> `success` | Yes | No |
| `AURA_Q_0116` | `10618.25` | `27849.78` | `0.01` | `3184.68` | `31034.83` | `abstained` -> `abstained` | Yes (`https://www.au.bank.in/`) | **Yes** |

- **Benchmark Wall-Clock Duration (`phase5_7ab98ee6a3`):** `31,668.43 ms` (`31.67 s`)
- **Corrected API Latency Summary (ms):** `min = 3,158.96`, `mean = 6,204.05`, `median (P50) = 4,783.32`, `P95 = 12,979.01`, `max = 15,000.59`
- **Answer Differences Observed:** `AURA_Q_0094` and `AURA_Q_0128` were byte-identical across runs; `AURA_Q_0089`, `AURA_Q_0103`, and `AURA_Q_0116` had slight wording variations due to LLM `temperature=0.1` in `generator.py`, while preserving identical citation URL sets and abstention classification.

---

## 3. Separated Success, Abstention, Fallback & Error Rates (`phase5_7ab98ee6a3`)

- **HTTP/API Execution Success Rate:** `5 / 5` (`1.0`)
- **Backend Substantive Answer Success Rate:** `4 / 5` (`0.8`)
- **Backend Abstention Rate:** `1 / 5` (`0.2` — `AURA_Q_0116`)
- **API Error Rate / Timeout Rate / Empty Answer Rate:** `0.0` / `0.0` / `0.0` (`0` errors, `0` timeouts, `0` empty answers)
- **Citation Availability Rate (Any Citation):** `5 / 5` (`1.0`)
- **Substantive Deep-Link Citation Rate:** `4 / 5` (`0.8`)
- **Homepage Fallback Citation Rate:** `1 / 5` (`0.2` — `AURA_Q_0116` fell back to `https://www.au.bank.in/`, not counted as supporting evidence)

---

## 4. Artifact Locations & Readiness for Remaining 45 Smoke Cases

- **Preserved Phase 5D Legacy Pilot:** `evaluation/data/responses/smoke_pilot_responses.jsonl` & `evaluation/results/phase5d_original_pilot_summary.json` (`latency_validity: QUEUE_INCLUSIVE_UNSUITABLE_FOR_INDIVIDUAL_API_LATENCY_SCORING`)
- **Phase 5E Revalidated Pilot:** `evaluation/data/responses/smoke_pilot_revalidated_responses.jsonl` & `evaluation/results/phase5e_pilot_revalidation_summary.json`
- **Summary & Observability:** `evaluation/results/smoke_test_summary.json`, `evaluation/results/integration_summary.json`, `evaluation/results/retrieval_observability.json`, `evaluation/reports/phase5_integration_report.md`
- **50-Case Smoke Readiness:** Ready. `collect_dataset("smoke", limit=50, reuse_pilot=True)` automatically prefers `smoke_pilot_revalidated_responses.jsonl` for the 5 pilot IDs so only the remaining 45 unique smoke cases are queried (`50` unique cases total). Recommend checking RAM (~`1.0 GB` free with Antigravity + Chrome open) and updating `average_latency_ms` note: if first-request warm-up (`15s` on Q1) reflects cold OpenSearch/HTTP connection vs `3.1–4.9s` steady-state, running `--dataset smoke --limit 50` from standalone PowerShell with `max_retries=0` and `timeout_seconds=120.0` will take roughly `~3–4 minutes`.
