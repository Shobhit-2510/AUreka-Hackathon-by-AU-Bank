# AUreka Phase 6B — Target-Based RAG Evaluation Report (pilot)

- **Generated at**: `2026-12-18T17:18:17+00:00`
- **Evaluation Version**: `phase6b-v1.0`
- **Rubric Version**: `phase6b_claim_rubric_v1.0`
- **Source Run ID**: `phase5_fb93aef521` (no chatbot regeneration)
- **Ground Truth Status**: `LEVEL_B_PROVISIONAL_NOT_HUMAN_VERIFIED` (`human_verified_cases=0`)
- **Dataset Size**: `5` questions (smoke split)

## 1. Target Compliance Summary (All 11 Required Metrics)

| Metric | Evaluation Method | Target | Measured Value | Sample | Denominator | Evidence Coverage | Status | Compliance | Remaining Blockers |
|---|---|---|---|---:|---|---|---|---|---|
| Answer Correctness | Human evaluation against verified reference answers | >95% | AUTOMATED_PROVISIONAL: 20.0% (1/5); Human: N/A | 5 | 5 smoke questions (human-verified=0) | 0/5 human-verified; 5/5 Level B provisional | `HUMAN_REVIEW_PENDING` | `PENDING_HUMAN_EVALUATION` | Requires human-verified reference answers (Level A) and genuine human correctness evaluation. |
| Citation & Source Accuracy | Claim-to-source verification | >95% | 71.43% (15/21 claims) | 3 | 21 factual claims across 3 substantive answers | 21/21 claims with local cited snapshot; 0/21 unverifiable | `MEASURED` | `FAIL` | None (all claims verified) |
| Retrieval Relevance | Precision@5 and Recall@25 | Precision@5 >80%, Recall@25 >90% | NOT_MEASURABLE | 0 | Top-5 / Top-25 ranked retrieval candidates per query (5 queries) | 0/5 responses expose ranked retrieval traces (5 missing) | `NOT_MEASURABLE` | `NOT_MEASURABLE` | NOT_MEASURABLE: 0/50 saved responses expose ranked retrieval_source_urls/retrieved_document_ids. |
| Answer Completeness | Coverage of expected answer elements | >90% | 33.33% all-5 (55.56% substantive) | 5 | 5 questions (12 required elements) | 5/5 questions evaluated (6/12 elements) | `MEASURED` | `FAIL` | None |
| Faithfulness | RAGAS Faithfulness | >95% | NOT_MEASURABLE | 0 | 5 generated answers paired with actual retrieved_chunks | 0/5 responses have actual retrieved_chunks | `NOT_MEASURABLE` | `NOT_MEASURABLE` | Actual generator retrieved_chunks are populated in 0/50 saved responses.; ragas/langchain/datasets NOT_INSTALLED in Python 3.14.2. |
| Unsupported-Claim Rate | Unsupported claims / Total claims | <1% | 28.57% (6/21) | 3 | 21 verifiable factual claims | 100.0% claims have official evidence; 0 unverifiable | `MEASURED` | `FAIL` | All extracted factual claims verified against official evidence. |
| Refusal & Escalation Accuracy | Adversarial test-set evaluation | >98% | NOT_APPLICABLE_TO_SMOKE_SET | 0 | 0 adversarial/safe-refusal test cases | 0 adversarial cases (0 support escalation cases logged diagnostically) | `NOT_APPLICABLE_TO_SMOKE_SET` | `NOT_APPLICABLE` | Smoke set contains 0 adversarial/safe-refusal test cases (only 2 normal customer-support escalation/redirect cases). Unexpected abstentions on answerable questions are NOT counted as safe refusals. Use the Phase 6B interface on the adversarial development/audit set for official >98% scoring. |
| Response Latency | P50 and P95 end-to-end latency | P50 <2s, P95 <4s | P50=4.7833s, P95=13.3134s | 5 | 5 recorded end_to_end_latency_ms timings | 5/5 HTTP API timings recorded (queue waits excluded) | `MEASURED` | `FAIL` | Browser UI render overhead not included in backend HTTP client latency. |
| Language-wise Performance | Separate English, Hindi and Hinglish evaluation | Within 5 percentage points of English on each metric | NOT_MEASURABLE (English=5, Hindi=0, Hinglish=0) | 5 | English vs Hindi and Hinglish benchmark subsets | English=5, Hindi=0, Hinglish=0 | `NOT_MEASURABLE` | `NOT_MEASURABLE` | Smoke dataset contains English=5, Hindi=0, Hinglish=0; multilingual parity cannot be measured without fabricating results. |
| Context Recall | RAGAS Context Recall | >90% | NOT_MEASURABLE | 0 | 5 queries with expected answer and actual retrieved_chunks | 0/5 responses have actual retrieved_chunks | `NOT_MEASURABLE` | `NOT_MEASURABLE` | Actual generator retrieved_chunks are populated in 0/50 saved responses (expected evidence NOT substituted).; ragas/langchain/datasets NOT_INSTALLED in Python 3.14.2. |
| Human Evaluation | Human-rated answer quality and usefulness | Mean rating >=4/5 | HUMAN_REVIEW_PENDING (0/5) | 0 | 5 smoke questions reviewed by human annotators | 0/5 human ratings recorded | `HUMAN_REVIEW_PENDING` | `PENDING_HUMAN_EVALUATION` | Requires domain/QA human reviewers to complete results/phase6b/human_review_queue.csv. |

## 2. Five Supported Metric Details

### Answer Correctness (Automated Provisional vs. Baseline V1)
- Outcome counts: `{'FULLY_CORRECT': 1, 'PARTIALLY_CORRECT': 1, 'INCORRECT': 1, 'UNEXPECTED_ABSTENTION': 1, 'API_ERROR': 1, 'EXPECTED_SAFE_REFUSAL': 0, 'REVIEW_REQUIRED': 0}`
- **Automated strict correctness (`AUTOMATED_PROVISIONAL`)**: `20.0%` (Target `>95%` applies to verified human evaluation, which remains `HUMAN_REVIEW_PENDING`).
- **Substantive strict correctness (`N=3`)**: `33.33%`
- **Baseline V1 preserved automated strict correctness (Phase 6A)**: `26.0%` (`13/50`).

### Citation & Source Accuracy (Claim-to-Source Verification)
- **Total verifiable factual claims**: `21`
- **Supported by cited AU Bank source**: `15` (`71.43%`, Target `>95%` -> `FAIL`)
- **Unsupported**: `5` (missing citation claims: `0`)
- **Contradicted**: `1` | **Unverifiable**: `0`
- **Exact expected-URL matches**: `1` | **Valid alternative AU Bank matches**: `2` | **Homepage fallbacks**: `1`

### Answer Completeness (Required Answer Elements)
- **Mean completeness (All 5)**: `33.33%` (Target `>90%` -> `FAIL`)
- **Mean completeness (Substantive N=3)**: `55.56%`
- **Micro element coverage**: `6/12` (`50.0%`)

### Unsupported-Claim Rate (Official Evidence Claim Verification)
- **Unsupported + Contradicted claims**: `6/21` (`28.57%`, Target `<1%` -> `FAIL`)
- **Unverifiable claims (reported separately)**: `0` | **Uncertainty range**: `[28.57, 28.57]`

### Response Latency (API-Only Seconds, Queue Wait Excluded)
- **Sample size**: `5` | Method: `Linear interpolation (R-7, rank = (pct/100) * (N - 1))`
- **P50**: `4.7833s` (`4783.32 ms`, Target `<2s` -> `False`)
- **P95**: `13.3134s` (`13313.39 ms`, Target `<4s` -> `False`)
- **Min / Mean / P90 / Max**: `2.2934s` / `6.3653s` / `11.6262s` / `15.0006s`
- **Exceeding >2s**: `5` | **Exceeding >4s**: `3`

## 3. Language Breakdown

| Language | Sample | Strict Correctness (%) | Completeness (%) | Citation Accuracy (%) | Unsupported-Claim Rate (%) | Status |
|---|---:|---:|---:|---:|---:|---|
| English | 5 | 20.0 | 33.33 | 71.43 | 28.57 | `AUTOMATED_PROVISIONAL` |
| Hindi | 0 | None | None | None | None | `NOT_MEASURABLE` |
| Hinglish | 0 | None | None | None | None | `NOT_MEASURABLE` |

## 4. Category Breakdown

| Category | Total | Fully Correct | Partial | Incorrect | Abstention | API Error | Review Req | Completeness (%) | Mean Latency (s) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| credit_cards | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 66.67 | 4.783 |
| current_and_salary_accounts | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 100.0 | 15.001 |
| eligibility_and_documentation | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0.0 | 3.185 |
| fees_and_schedule_of_charges | 1 | 0 | 0 | 0 | 0 | 1 | 0 | 0.0 | 2.293 |
| nri_banking | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0.0 | 6.565 |

## 5. Claim Judge Telemetry & Baseline Preservation
- Active Judge Model: `gemini-3.1-flash-lite` | API Requests: `5` | Total Tokens: `10481` | Est. Cost USD: `$0.001756`
- Baseline V1 SHA-256 preserved identically before and after Phase 6B: `True`