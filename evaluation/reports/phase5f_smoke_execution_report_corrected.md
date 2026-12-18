# AUra Phase 5F — Full Provisional Smoke Execution Report

> **PROVISIONAL SMOKE EXECUTION METRICS ONLY**: Level B automatically validated provisional smoke questions; **0 human-verified cases**. Neither HTTP/API execution success nor exact URL overlap measures chatbot factual accuracy or grounding (reserved for Phase 6).

- **Generated At:** 2026-12-18T11:28:09+00:00
- **Evaluation Run ID:** `phase5_fb93aef521`
- **Dataset Version:** `phase4c-2026-12-18-9b743e8cac`
- **Status:** `COMPLETED_WITH_FAILURES`
- **Target Backend Endpoint:** `http://127.0.0.1:8000/api/chat`
- **Response Output File:** `data/responses/smoke_test_responses.jsonl`
- **Preliminary Patterns File:** `results/smoke_preliminary_patterns_corrected.json`

## 1. Aggregate Provisional Smoke Execution Metrics

| Metric | Value |
|---|---|
| Total unique questions | `50` |
| Reused corrected pilot responses | `5` |
| Newly executed responses | `45` |
| HTTP/API execution success rate | `44` (`0.88`) |
| Substantive backend answer rate | `28` (`0.56`) |
| Backend abstention rate | `16` (`0.32`) |
| Error rate (all failed) | `6` (`0.12`) |
| API error rate (non-timeout) | `6` (`0.12`) |
| Timeout rate | `0` (`0.0`) |
| Empty answer rate | `0` (`0.0`) |
| Citation availability rate | `44` (`0.88`) |
| Deep-link citation availability rate | `28` (`0.56`) |
| Homepage fallback citation rate | `16` (`0.32`) |
| Exact expected-source URL match rate *(preliminary heuristic only)* | `9` (`0.18`) |
| Actual API latency Min / Mean / Median(P50) (ms) | `1415.53` / `3958.7` / `2495.03` |
| Actual API latency P90 / P95 / Max (ms) | `8675.87` / `12876.49` / `15000.59` |
| Responses exceeding frontend 20s timeout | `0` (`0.0`) |
| Total execution wall-clock duration (ms) | `167379.16` |
| Average queue wait / rate-limit wait (ms) | `74862.73` / `0.01` |

> **Note on Exact Expected-Source URL Matching:** Exact URL matches are normalized URL overlap checks only and do **not** represent definitive citation correctness, because AU Bank may host valid authoritative content on alternative product pages or updated paths.

## 2. Breakdown by Banking Category, Question Type, Difficulty & Language

### By Primary Banking Category

| Group | Total | Answered | Abstained | Errors/Timeouts | Deep-Link Citations | Fallback Citations | Exact URL Match | Mean Latency (ms) | P90 Latency (ms) | >20s Timeout |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `credit_cards` | 6 | 3 | 1 | 2 | 3 | 1 | 1 | 3028.94 | 4744.26 | 0 |
| `current_and_salary_accounts` | 2 | 1 | 0 | 1 | 1 | 0 | 1 | 8462.69 | 13693.01 | 0 |
| `customer_support_and_grievances` | 4 | 4 | 0 | 0 | 4 | 0 | 0 | 2035.03 | 2573.84 | 0 |
| `debit_cards` | 3 | 3 | 0 | 0 | 3 | 0 | 1 | 4450.9 | 7323.93 | 0 |
| `digital_banking_and_upi` | 1 | 0 | 1 | 0 | 0 | 1 | 0 | 1530.79 | 1530.79 | 0 |
| `eligibility_and_documentation` | 8 | 2 | 6 | 0 | 2 | 6 | 2 | 5279.76 | 12294.98 | 0 |
| `faqs` | 1 | 1 | 0 | 0 | 1 | 0 | 0 | 9648.93 | 9648.93 | 0 |
| `fees_and_schedule_of_charges` | 5 | 4 | 0 | 1 | 4 | 0 | 3 | 3617.22 | 5223.6 | 0 |
| `fixed_and_recurring_deposits` | 5 | 3 | 2 | 0 | 3 | 2 | 0 | 2552.83 | 3714.53 | 0 |
| `insurance_and_investments` | 3 | 1 | 2 | 0 | 1 | 2 | 0 | 2346.02 | 2970.91 | 0 |
| `interest_rates` | 3 | 3 | 0 | 0 | 3 | 0 | 1 | 6571.96 | 12511.54 | 0 |
| `loans` | 2 | 1 | 1 | 0 | 1 | 1 | 0 | 5061.0 | 7866.4 | 0 |
| `nri_banking` | 2 | 2 | 0 | 0 | 2 | 0 | 0 | 4057.76 | 6063.22 | 0 |
| `policies_and_regulatory_disclosures` | 2 | 0 | 0 | 2 | 0 | 0 | 0 | 1879.78 | 1937.8 | 0 |
| `savings_accounts` | 3 | 0 | 3 | 0 | 0 | 3 | 0 | 2774.73 | 4284.03 | 0 |

### By Difficulty

| Group | Total | Answered | Abstained | Errors/Timeouts | Deep-Link Citations | Fallback Citations | Exact URL Match | Mean Latency (ms) | P90 Latency (ms) | >20s Timeout |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `easy` | 30 | 18 | 6 | 6 | 18 | 6 | 7 | 3857.54 | 8675.87 | 0 |
| `medium` | 20 | 10 | 10 | 0 | 10 | 10 | 2 | 4110.44 | 6059.51 | 0 |

### By Question Type

| Group | Total | Answered | Abstained | Errors/Timeouts | Deep-Link Citations | Fallback Citations | Exact URL Match | Mean Latency (ms) | P90 Latency (ms) | >20s Timeout |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `complex_banking` | 7 | 5 | 2 | 0 | 5 | 2 | 2 | 6028.57 | 11789.59 | 0 |
| `customer_support_escalation` | 3 | 3 | 0 | 0 | 3 | 0 | 0 | 2241.53 | 2652.26 | 0 |
| `eligibility_documentation` | 7 | 1 | 6 | 0 | 1 | 6 | 1 | 4813.99 | 9779.52 | 0 |
| `interest_rates_charges` | 6 | 5 | 1 | 0 | 5 | 1 | 1 | 4997.2 | 10198.67 | 0 |
| `multi_document_retrieval` | 3 | 1 | 2 | 0 | 1 | 2 | 1 | 3515.02 | 4633.69 | 0 |
| `product_comparison` | 8 | 5 | 3 | 0 | 5 | 3 | 0 | 1780.65 | 2147.94 | 0 |
| `simple_factual` | 16 | 8 | 2 | 6 | 8 | 2 | 4 | 3783.7 | 7464.88 | 0 |

### By Language

- `en`: `50`

## 3. Preliminary Failure & Operational Pattern Screening

- **Scope Caveat:** Preliminary Phase 5F operational and lexical-screening anomaly flags only. Exact URL mismatches may still be valid alternative AU Bank pages, and lexical screening does NOT constitute Phase 6 correctness/faithfulness scoring or attribute failures definitively to retrieval vs. generation.

| Pattern Category | Count | Sample Question IDs |
|---|---:|---|
| `unexpected_abstentions` | 16 | `AURA_Q_0116`, `AURA_Q_0109`, `AURA_Q_0195`, `AURA_Q_0203`, `AURA_Q_0287`, `AURA_Q_0184`, `AURA_Q_0194`, `AURA_Q_0208`, `AURA_Q_0291`, `AURA_Q_0332` (+6 more) |
| `expected_abstentions` | 0 | None |
| `missing_citations` | 0 | None |
| `homepage_fallback_citations` | 16 | `AURA_Q_0116`, `AURA_Q_0109`, `AURA_Q_0195`, `AURA_Q_0203`, `AURA_Q_0287`, `AURA_Q_0184`, `AURA_Q_0194`, `AURA_Q_0208`, `AURA_Q_0291`, `AURA_Q_0332` (+6 more) |
| `abstained_homepage_fallback_citations` | 16 | `AURA_Q_0116`, `AURA_Q_0109`, `AURA_Q_0195`, `AURA_Q_0203`, `AURA_Q_0287`, `AURA_Q_0184`, `AURA_Q_0194`, `AURA_Q_0208`, `AURA_Q_0291`, `AURA_Q_0332` (+6 more) |
| `non_abstained_homepage_fallback_citations` | 0 | None |
| `alternative_source_citations` | 19 | `AURA_Q_0089`, `AURA_Q_0103`, `AURA_Q_0124`, `AURA_Q_0443`, `AURA_Q_0452`, `AURA_Q_0449`, `AURA_Q_0222`, `AURA_Q_0246`, `AURA_Q_0226`, `AURA_Q_0237` (+9 more) |
| `incomplete_responses_requiring_formal_scoring` | 11 | `AURA_Q_0089`, `AURA_Q_0103`, `AURA_Q_0124`, `AURA_Q_0452`, `AURA_Q_0449`, `AURA_Q_0246`, `AURA_Q_0178`, `AURA_Q_0170`, `AURA_Q_0010`, `AURA_Q_0016` (+1 more) |
| `high_latency_over_10s` | 4 | `AURA_Q_0094`, `AURA_Q_0184`, `AURA_Q_0226`, `AURA_Q_0085` |
| `exceeds_frontend_20s_timeout` | 0 | None |
| `api_errors` | 6 | `AURA_Q_0031`, `AURA_Q_0054`, `AURA_Q_0061`, `AURA_Q_0070`, `AURA_Q_0263`, `AURA_Q_0268` |
| `timeouts` | 0 | None |
| `empty_responses` | 0 | None |

## 4. Artifact Locations, Observability & Remaining Blockers

- **Responses JSONL:** `data/responses/smoke_test_responses.jsonl`
- **Smoke Summary JSON:** `results/smoke_test_summary.json`
- **Preliminary Patterns JSON:** `results/smoke_preliminary_patterns_corrected.json`
- **Preserved Phase 5D Legacy Pilot:** `data/responses/smoke_pilot_responses.jsonl` & `results/phase5d_original_pilot_summary.json`
- **Preserved Phase 5E Revalidated Pilot:** `data/responses/smoke_pilot_revalidated_responses.jsonl` & `results/phase5e_pilot_revalidation_summary.json`
- **Remaining Retrieval Observability Gaps:** Backend `POST /api/chat` does not expose `retrieved_document_ids`, `retrieved_chunks`, `retrieval_scores`, `reranking_scores`, `retrieval_latency_ms`, `generation_latency_ms`, or `ttft_ms`.
- **Human Verification & Held-Out Status:** 0 human-verified cases; 150-question development split and 48 held-out cases NOT executed; Phase 6 accuracy scoring NOT started.
