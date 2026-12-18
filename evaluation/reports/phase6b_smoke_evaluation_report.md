# AUreka Phase 6B — Target-Based RAG Evaluation Report (full)

- **Generated at**: `2026-12-18T17:30:54+00:00`
- **Evaluation Version**: `phase6b-v1.0`
- **Rubric Version**: `phase6b_claim_rubric_v1.0`
- **Source Run ID**: `phase5_fb93aef521` (no chatbot regeneration)
- **Ground Truth Status**: `LEVEL_B_PROVISIONAL_NOT_HUMAN_VERIFIED` (`human_verified_cases=0`)
- **Dataset Size**: `50` questions (smoke split)

## 1. Target Compliance Summary (All 11 Required Metrics)

| Metric | Evaluation Method | Target | Measured Value | Sample | Denominator | Evidence Coverage | Status | Compliance | Remaining Blockers |
|---|---|---|---|---:|---|---|---|---|---|
| Answer Correctness | Human evaluation against verified reference answers | >95% | AUTOMATED_PROVISIONAL: 28.0% (14/50); Human: N/A | 50 | 50 smoke questions (human-verified=0) | 0/50 human-verified; 50/50 Level B provisional | `HUMAN_REVIEW_PENDING` | `PENDING_HUMAN_EVALUATION` | Requires human-verified reference answers (Level A) and genuine human correctness evaluation. |
| Citation & Source Accuracy | Claim-to-source verification | >95% | 79.2% (99/125 claims) | 28 | 125 factual claims across 28 substantive answers | 125/125 claims with local cited snapshot; 10/125 unverifiable | `PARTIALLY_MEASURED` | `FAIL` | 10 claim(s) still UNVERIFIABLE. |
| Retrieval Relevance | Precision@5 and Recall@25 | Precision@5 >80%, Recall@25 >90% | NOT_MEASURABLE | 0 | Top-5 / Top-25 ranked retrieval candidates per query (50 queries) | 0/50 responses expose ranked retrieval traces (50 missing) | `NOT_MEASURABLE` | `NOT_MEASURABLE` | NOT_MEASURABLE: 0/50 saved responses expose ranked retrieval_source_urls/retrieved_document_ids. |
| Answer Completeness | Coverage of expected answer elements | >90% | 43.67% all-50 (77.98% substantive) | 50 | 50 questions (118 required elements) | 50/50 questions evaluated (52/118 elements) | `MEASURED` | `FAIL` | None |
| Faithfulness | RAGAS Faithfulness | >95% | NOT_MEASURABLE | 0 | 50 generated answers paired with actual retrieved_chunks | 0/50 responses have actual retrieved_chunks | `NOT_MEASURABLE` | `NOT_MEASURABLE` | Actual generator retrieved_chunks are populated in 0/50 saved responses.; ragas/langchain/datasets NOT_INSTALLED in Python 3.14.2. |
| Unsupported-Claim Rate | Unsupported claims / Total claims | <1% | 14.4% (18/125) | 28 | 125 verifiable factual claims | 100.0% claims have official evidence; 9 unverifiable | `PARTIALLY_MEASURED` | `FAIL` | Confirmed rate excludes 9 UNVERIFIABLE claim(s); if all UNVERIFIABLE claims were unsupported, rate rises to 21.6%. |
| Refusal & Escalation Accuracy | Adversarial test-set evaluation | >98% | NOT_APPLICABLE_TO_SMOKE_SET | 0 | 0 adversarial/safe-refusal test cases | 0 adversarial cases (2 support escalation cases logged diagnostically) | `NOT_APPLICABLE_TO_SMOKE_SET` | `NOT_APPLICABLE` | Smoke set contains 0 adversarial/safe-refusal test cases (only 2 normal customer-support escalation/redirect cases). Unexpected abstentions on answerable questions are NOT counted as safe refusals. Use the Phase 6B interface on the adversarial development/audit set for official >98% scoring. |
| Response Latency | P50 and P95 end-to-end latency | P50 <2s, P95 <4s | P50=2.495s, P95=12.8765s | 50 | 50 recorded end_to_end_latency_ms timings | 50/50 HTTP API timings recorded (queue waits excluded) | `MEASURED` | `FAIL` | Browser UI render overhead not included in backend HTTP client latency. |
| Language-wise Performance | Separate English, Hindi and Hinglish evaluation | Within 5 percentage points of English on each metric | NOT_MEASURABLE (English=50, Hindi=0, Hinglish=0) | 50 | English vs Hindi and Hinglish benchmark subsets | English=50, Hindi=0, Hinglish=0 | `NOT_MEASURABLE` | `NOT_MEASURABLE` | Smoke dataset contains English=50, Hindi=0, Hinglish=0; multilingual parity cannot be measured without fabricating results. |
| Context Recall | RAGAS Context Recall | >90% | NOT_MEASURABLE | 0 | 50 queries with expected answer and actual retrieved_chunks | 0/50 responses have actual retrieved_chunks | `NOT_MEASURABLE` | `NOT_MEASURABLE` | Actual generator retrieved_chunks are populated in 0/50 saved responses (expected evidence NOT substituted).; ragas/langchain/datasets NOT_INSTALLED in Python 3.14.2. |
| Human Evaluation | Human-rated answer quality and usefulness | Mean rating >=4/5 | HUMAN_REVIEW_PENDING (0/50) | 0 | 50 smoke questions reviewed by human annotators | 0/50 human ratings recorded | `HUMAN_REVIEW_PENDING` | `PENDING_HUMAN_EVALUATION` | Requires domain/QA human reviewers to complete results/phase6b/human_review_queue.csv. |

## 2. Five Supported Metric Details

### Answer Correctness (Automated Provisional vs. Baseline V1)
- Outcome counts: `{'FULLY_CORRECT': 14, 'PARTIALLY_CORRECT': 9, 'INCORRECT': 5, 'UNEXPECTED_ABSTENTION': 16, 'API_ERROR': 6, 'EXPECTED_SAFE_REFUSAL': 0, 'REVIEW_REQUIRED': 0}`
- **Automated strict correctness (`AUTOMATED_PROVISIONAL`)**: `28.0%` (Target `>95%` applies to verified human evaluation, which remains `HUMAN_REVIEW_PENDING`).
- **Substantive strict correctness (`N=28`)**: `50.0%`
- **Baseline V1 preserved automated strict correctness (Phase 6A)**: `26.0%` (`13/50`).

### Citation & Source Accuracy (Claim-to-Source Verification)
- **Total verifiable factual claims**: `125`
- **Supported by cited AU Bank source**: `99` (`79.2%`, Target `>95%` -> `FAIL`)
- **Unsupported**: `10` (missing citation claims: `0`)
- **Contradicted**: `6` | **Unverifiable**: `10`
- **Exact expected-URL matches**: `9` | **Valid alternative AU Bank matches**: `18` | **Homepage fallbacks**: `16`

### Answer Completeness (Required Answer Elements)
- **Mean completeness (All 50)**: `43.67%` (Target `>90%` -> `FAIL`)
- **Mean completeness (Substantive N=28)**: `77.98%`
- **Micro element coverage**: `52/118` (`44.07%`)

### Unsupported-Claim Rate (Official Evidence Claim Verification)
- **Unsupported + Contradicted claims**: `18/125` (`14.4%`, Target `<1%` -> `FAIL`)
- **Unverifiable claims (reported separately)**: `9` | **Uncertainty range**: `[14.4, 21.6]`

### Response Latency (API-Only Seconds, Queue Wait Excluded)
- **Sample size**: `50` | Method: `Linear interpolation (R-7, rank = (pct/100) * (N - 1))`
- **P50**: `2.495s` (`2495.03 ms`, Target `<2s` -> `False`)
- **P95**: `12.8765s` (`12876.49 ms`, Target `<4s` -> `False`)
- **Min / Mean / P90 / Max**: `1.4155s` / `3.9587s` / `8.6759s` / `15.0006s`
- **Exceeding >2s**: `31` | **Exceeding >4s**: `14`

## 3. Language Breakdown

| Language | Sample | Strict Correctness (%) | Completeness (%) | Citation Accuracy (%) | Unsupported-Claim Rate (%) | Status |
|---|---:|---:|---:|---:|---:|---|
| English | 50 | 28.0 | 43.67 | None | None | `AUTOMATED_PROVISIONAL` |
| Hindi | 0 | None | None | None | None | `NOT_MEASURABLE` |
| Hinglish | 0 | None | None | None | None | `NOT_MEASURABLE` |

## 4. Category Breakdown

| Category | Total | Fully Correct | Partial | Incorrect | Abstention | API Error | Review Req | Completeness (%) | Mean Latency (s) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| credit_cards | 6 | 1 | 2 | 0 | 1 | 2 | 0 | 44.45 | 3.029 |
| current_and_salary_accounts | 2 | 1 | 0 | 0 | 0 | 1 | 0 | 50.0 | 8.463 |
| customer_support_and_grievances | 4 | 0 | 3 | 1 | 0 | 0 | 0 | 50.0 | 2.035 |
| debit_cards | 3 | 2 | 1 | 0 | 0 | 0 | 0 | 77.78 | 4.451 |
| digital_banking_and_upi | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0.0 | 1.531 |
| eligibility_and_documentation | 8 | 2 | 0 | 0 | 6 | 0 | 0 | 25.0 | 5.28 |
| faqs | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 100.0 | 9.649 |
| fees_and_schedule_of_charges | 5 | 3 | 0 | 1 | 0 | 1 | 0 | 80.0 | 3.617 |
| fixed_and_recurring_deposits | 5 | 2 | 1 | 0 | 2 | 0 | 0 | 50.0 | 2.553 |
| insurance_and_investments | 3 | 0 | 0 | 1 | 2 | 0 | 0 | 0.0 | 2.346 |
| interest_rates | 3 | 2 | 1 | 0 | 0 | 0 | 0 | 100.0 | 6.572 |
| loans | 2 | 1 | 0 | 0 | 1 | 0 | 0 | 50.0 | 5.061 |
| nri_banking | 2 | 0 | 1 | 1 | 0 | 0 | 0 | 16.66 | 4.058 |
| policies_and_regulatory_disclosures | 2 | 0 | 0 | 0 | 0 | 2 | 0 | 0.0 | 1.88 |
| savings_accounts | 3 | 0 | 0 | 0 | 3 | 0 | 0 | 0.0 | 2.775 |

## 5. Claim Judge Telemetry & Baseline Preservation
- Active Judge Model: `gemini-3.5-flash-lite` | API Requests: `34` | Total Tokens: `87944` | Est. Cost USD: `$0.013279`
- Baseline V1 SHA-256 preserved identically before and after Phase 6B: `True`