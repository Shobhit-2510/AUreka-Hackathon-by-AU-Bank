# AUra Phase 6A — Baseline RAG Evaluation Report (`v1`)

> **PROVISIONAL BASELINE EVALUATION (`LEVEL_B_PROVISIONAL_NOT_HUMAN_VERIFIED`)**: Evaluates 50 saved smoke responses (`phase5_fb93aef521`) with **0 human-verified cases**. Judge scoring coverage and unavailable retrieval metrics are explicitly reported without fabrication.

- **Generated At:** 2026-12-18T12:14:04+00:00
- **Baseline ID / Source Run ID:** `v1` / `phase5_fb93aef521`
- **Rubric Version:** `phase6a_rubric_v1.0`
- **Deterministic Coverage:** `50 / 50` (`1.0`)
- **LLM Judge Coverage (Substantive Responses):** `28 / 28` (`1.0`) — Status: `AUTHORIZED`

## 1. Mutually Exclusive Primary Outcomes (All 50 Cases in Denominator)

| Primary Outcome | Count | Rate (All 50) |
|---|---:|---:|
| `FULLY_CORRECT` | 13 | 0.26 |
| `PARTIALLY_CORRECT` | 6 | 0.12 |
| `INCORRECT` | 9 | 0.18 |
| `UNEXPECTED_ABSTENTION` | 16 | 0.32 |
| `API_ERROR` | 6 | 0.12 |
| `EXPECTED_SAFE_REFUSAL` | 0 | 0.0 |
| `REVIEW_REQUIRED` | 0 | 0.0 |

## 2. End-to-End vs. Substantive Accuracy & Quality Metrics

| Metric | Value | Scope / Note |
|---|---|---|
| End-to-end strict fully correct rate | `0.26` | Denominator = 50 (abstentions & API errors = 0) |
| Confirmed unsuccessful rate (Abstentions + API Errors + Incorrect) | `0.62` | Lower bound on failures across all 50 |
| Unjudged / Review Required rate | `0.0` | Substantive answers awaiting authorized LLM/human review |
| Substantive fully correct rate | `0.4643` | Denominator = 28 substantive responses |
| Mean judge factual correctness (judge-scored only) | `0.7411` | Scored on `28` substantive cases |
| Mean completeness (all 50 / substantive) | `0.4063` / `0.7256` | Deterministic + judge where available |
| Mean required point coverage (substantive) | `0.7155` | Normalized unit/tenure/token matching |
| Mean numerical accuracy (substantive) | `0.8889` | Expected significant financial figures |
| Contradictions detected | `4` (`0.08`) | Polarity/entity/corrupted artifact checks |
| Hallucination rate (all / substantive) | `0.16` / `0.2857` | Unverified numeric/entity/artifact claims |

## 3. Grounding & Citation Metrics

- **Citation Presence Rate (All 50):** `0.88`
- **Mean Citation Validity (All 50 / Substantive):** `0.656` / `1.0`
- **Mean Citation Evidence Support (Substantive):** `0.7566`
- **Mean Source Authority Score (Substantive):** `0.8893`
- **Exact Expected URL Matches / Valid Alternative Official Citations:** `9` / `12` (Alternative official URLs are not penalized for URL differences)
- **Mean Official-Source Groundedness (Substantive):** `0.7911`
- **Retrieved-Context Faithfulness:** `NOT_MEASURABLE` (`None`)

## 4. Retrieval Metrics (`NOT_MEASURABLE` Without Ranked Traces)

- **Status:** `NOT_MEASURABLE` — NOT_MEASURABLE: Backend POST /api/chat does not expose ranked retrieval chunk IDs, scores, or source chunks. Citation URL matching is NOT substituted for retrieval recall.

| Retrieval Metric | Status | Value |
|---|---|---|
| `precision_at_k` | `NOT_MEASURABLE` | `None` |
| `recall_at_k` | `NOT_MEASURABLE` | `None` |
| `hit_rate_at_k` | `NOT_MEASURABLE` | `None` |
| `mrr` | `NOT_MEASURABLE` | `None` |
| `ndcg_at_k` | `NOT_MEASURABLE` | `None` |
| `context_relevance` | `NOT_MEASURABLE` | `None` |
| `multi_doc_coverage` | `NOT_MEASURABLE` | `None` |

## 5. Operational Metrics

- **API Success Rate:** `44/50` (`0.88`)
- **Substantive Answer Rate / Abstention Rate / Server Error Rate:** `0.56` / `0.32` / `0.12`
- **Latency Min / Mean / Median / P90 / P95 / Max (ms):** `1415.53` / `3958.7` / `2495.03` / `8675.87` / `12876.49` / `15000.59`

## 6. Category-Wise Breakdown

| Category | Total | Substantive | Fully Correct | Partial | Incorrect | Abstention | API Error | Review Req | Completeness (Sub) | Mean Latency (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `credit_cards` | 6 | 3 | 1 | 1 | 1 | 1 | 2 | 0 | 0.7771 | 3028.94 |
| `current_and_salary_accounts` | 2 | 1 | 1 | 0 | 0 | 0 | 1 | 0 | 1.0 | 8462.69 |
| `customer_support_and_grievances` | 4 | 4 | 1 | 1 | 2 | 0 | 0 | 0 | 0.5711 | 2035.03 |
| `debit_cards` | 3 | 3 | 2 | 1 | 0 | 0 | 0 | 0 | 0.8097 | 4450.9 |
| `digital_banking_and_upi` | 1 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | None | 1530.79 |
| `eligibility_and_documentation` | 8 | 2 | 2 | 0 | 0 | 6 | 0 | 0 | 1.0 | 5279.76 |
| `faqs` | 1 | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0.4478 | 9648.93 |
| `fees_and_schedule_of_charges` | 5 | 4 | 2 | 0 | 2 | 0 | 1 | 0 | 0.8375 | 3617.22 |
| `fixed_and_recurring_deposits` | 5 | 3 | 1 | 1 | 1 | 2 | 0 | 0 | 0.7597 | 2552.83 |
| `insurance_and_investments` | 3 | 1 | 0 | 0 | 1 | 2 | 0 | 0 | 0.0 | 2346.02 |
| `interest_rates` | 3 | 3 | 2 | 1 | 0 | 0 | 0 | 0 | 0.775 | 6571.96 |
| `loans` | 2 | 1 | 1 | 0 | 0 | 1 | 0 | 0 | 1.0 | 5061.0 |
| `nri_banking` | 2 | 2 | 0 | 1 | 1 | 0 | 0 | 0 | 0.4354 | 4057.76 |
| `policies_and_regulatory_disclosures` | 2 | 0 | 0 | 0 | 0 | 0 | 2 | 0 | None | 1879.78 |
| `savings_accounts` | 3 | 0 | 0 | 0 | 0 | 3 | 0 | 0 | None | 2774.73 |

## 7. Judge Execution & Cost Telemetry

- **Authorized:** `True`
- **Blocker (if unauthorized):** `None`
- **Active Judge Model:** `gemini-3.1-flash-lite`
- **Judge Requests / Failures / Tokens / Est. USD Cost:** `25` / `1` / `70660` / `$0.008844`
