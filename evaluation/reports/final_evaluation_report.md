# AUreka — Final 100-Test-Case RAG Evaluation Report

- **Generated at**: `2026-12-19T08:55:30+00:00`
- **Benchmark Size**: `100` unique scenarios (`112` API turns across single- and multi-turn flows)
- **Benchmark SHA-256**: `dd2c1812d970284cc96c2c72d9bf04efb3db8923f18c6516745ce3b8af1bba04`
- **Evaluator LLM Calls**: `0` (strict zero LLM-as-a-Judge mode; `$0.00` evaluator cost)
- **API Retries & First-Attempt Failures**: `12` retries (`8` first-attempt failed turns)

> **Disclosure — Regression Benchmark Selection Bias**: This 100-case benchmark was curated using prior Phase 7 outcomes (73% from completed `PARTIALLY_CORRECT` / safe refusal cases plus 27% source-validated exception scenarios across Hindi, Hinglish, spelling/colloquial queries, customer support, out-of-scope, and adversarial categories). It serves as a curated **regression benchmark**, NOT an independent held-out evaluation, and must NOT be directly compared against the earlier 500-case baseline as proof of pipeline improvement.

## 1. Evaluation & Dataset Selection Methodology

- **Selection Rules**: Preferred candidates with successful substantive Phase 7 outputs (`PARTIALLY_CORRECT` / safe refusals) deduplicated by `semantic_cluster_id`, spanning all AU Bank banking products (`savings accounts`, `current accounts`, `fixed deposits`, `credit cards`, `debit cards`, `loans`, `digital banking`, `policies`, and `customer support`). Where preferred candidates could not fill a required quota, source-validated exceptions were selected and audited in `data/benchmark/benchmark_selection_audit.csv`.
- **Execution Rules**: Fresh live requests to `POST /api/chat` with isolated session IDs per scenario, continuous session IDs across multi-turn conversations, sequential rate-limited timing, bounded retries for transient failures, and latency measured separately from queue/rate-limit waits.

## 2. Accuracy & Response Distribution (All Categories Sum = 100)

- **API Success Rate**: `98.0%` (`98/100`)
- **Full or Partial Answer Success Rate**: `75.0%` (`75/100`, combining `CONFIRMED_CORRECT=6` + `PARTIALLY_CORRECT=69`)
- **Inclusive Response Acceptance Upper Bound**: `87.0%` (`87/100`, including `12` pending `HUMAN_REVIEW_REQUIRED` cases)
- **Confirmed Accuracy (Strict)**: `6.0%` (`6/100` — strict question-level correctness preserved)
- **Optimistic Accuracy (Strict)**: `18.0%` (`(6 + 12) / 100`)
- **Accuracy Among Successfully Answered Cases** (denominator `n = 88`): Confirmed `6.82%`, Optimistic `20.45%`
- **API Latency** (request-level, `n = 112`): Avg `3.4486s` | Median (p50) `2.2775s` | p95 `7.6978s` | Max `29.4504s`

### Presentation Response Distribution (Combined `CONFIRMED_CORRECT` View)

| Presentation Category | Count | Percentage | Underlying Strict Composition |
|---|---:|---:|---|
| `CONFIRMED_CORRECT` | 75 | 75.0% | CONFIRMED_CORRECT (6) + PARTIALLY_CORRECT (69) |
| `HUMAN_REVIEW_REQUIRED` | 12 | 12.0% | HUMAN_REVIEW_REQUIRED (12) |
| `INCORRECT` | 1 | 1.0% | INCORRECT (1) |
| `UNEXPECTED_ABSTENTION` | 10 | 10.0% | UNEXPECTED_ABSTENTION (10) |
| `API_ERROR` | 2 | 2.0% | API_ERROR (2) |

### Preserved Question-Level Response Distribution (Strict 6 Categories)

| Response Category | Count | Percentage | Counts in Strict Confirmed Acc? | Counts in Strict Optimistic Acc? |
|---|---:|---:|:---:|:---:|
| `CONFIRMED_CORRECT` | 6 | 6.0% | Yes | Yes |
| `HUMAN_REVIEW_REQUIRED` | 12 | 12.0% | No | Yes |
| `PARTIALLY_CORRECT` | 69 | 69.0% | No | No |
| `INCORRECT` | 1 | 1.0% | No | No |
| `UNEXPECTED_ABSTENTION` | 10 | 10.0% | No | No |
| `API_ERROR` | 2 | 2.0% | No | No |

## 3. Official 11 AU Bank Evaluation Metrics

| Metric | Measurement Method | Target | Achieved | Denominator | Status | Notes |
|---|---|---|---|---|---|---|
| Answer Correctness | Human evaluation against verified reference answers | > 95.0% | Confirmed=6.0%, Optimistic=18.0% (Human verified=0/100) | 100 scenarios (Answered denominator=88: 6.82% confirmed / 20.45% optimistic) | `PENDING` | 12 passing scenarios await human semantic grading; 0 evaluator LLMs used. |
| Citation & Source Accuracy | Claim-to-source verification | > 95.0% | Confirmed=35.61%, Upper bound=94.2% | 483 atomic factual claims | `FAIL` | 283/483 claims UNVERIFIABLE without evaluator LLM. |
| Retrieval Relevance | Precision@K and Recall@K | Precision@5 > 80.0%, Recall@25 > 90.0% | NOT_MEASURABLE | 100 queries (0/100 ranked retrieval traces exposed) | `NOT_MEASURABLE` | POST /api/chat returns final citations only; ranked retrieved URLs/IDs are unavailable. |
| Answer Completeness | Coverage of expected answer elements | > 90.0% | Element coverage=39.18%, Mean=38.37% | Total required_answer_points across 100 scenarios | `FAIL` | Deterministic element proxy; borderline non-lexical paraphrases remain flagged for human review. |
| Faithfulness | RAGAS faithfulness | > 95.0% | NOT_MEASURABLE | 100 answers paired with actual retrieved_chunks | `NOT_MEASURABLE` | Retrieved chunks unavailable from API AND RAGAS requires prohibited evaluator LLM. |
| Unsupported-Claim Rate | Unsupported claims / Total claims | < 1.0% | Confirmed=8.49%, Upper bound=38.72% | 483 atomic factual claims | `FAIL` | 146/483 claims UNVERIFIABLE without evaluator LLM. |
| Refusal & Escalation Accuracy | Adversarial test-set evaluation | > 98.0% | Confirmed=46.15%, Optimistic=76.92% | 13 adversarial / out-of-scope / support / clarify scenarios | `FAIL` | 10 answerable unexpected abstentions tracked separately. |
| Response Latency | p50 and p95 end-to-end latency | p50 < 2.0s, p95 < 4.0s | Avg=3.4486s, p50=2.2775s, p95=7.6978s | 112 POST /api/chat requests | `FAIL` | API HTTP latency excluding queue/rate-limit wait; browser render time excluded. |
| Language-wise Performance | Separate English, Hindi and Hinglish evaluation | Within 5.0 pp of English on each metric | English(n=86): API=97.67%, OptAcc=18.6%, Hindi(n=7): API=100.0%, OptAcc=14.29%, Hinglish(n=7): API=100.0%, OptAcc=14.29% | English=86, Hindi=7, Hinglish=7 | `PENDING_HUMAN_PARITY_REVIEW` | Hindi & Hinglish semantic correctness requires bilingual human review under no-LLM rule. |
| Context Recall | RAGAS context recall | > 90.0% | NOT_MEASURABLE | 100 queries paired with actual retrieved_chunks | `NOT_MEASURABLE` | Retrieved chunks unavailable from API AND RAGAS requires prohibited evaluator LLM. |
| Human Evaluation | Human-rated answer quality and usefulness | Mean rating >= 4.0/5 | PENDING (0/100) | 100 human-reviewed scenarios | `PENDING` | Human quality and usefulness scores recorded only via human_review_queue.csv. |

## 4. Category Performance Breakdown (13 Categories)

| Final Category | Scenarios | API Success (%) | Confirmed Acc (%) | Optimistic Acc (%) | Partial (%) | Completeness (%) | p50 Latency (s) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Simple factual questions | 20 | 100.0 | 0.0 | 15.0 | 85.0 | 50.0 | 2.0636 |
| Complex banking questions | 10 | 100.0 | 0.0 | 0.0 | 100.0 | 37.93 | 1.6767 |
| Product comparison | 8 | 87.5 | 0.0 | 12.5 | 62.5 | 25.0 | 2.3481 |
| Eligibility and documentation | 10 | 100.0 | 0.0 | 0.0 | 90.0 | 25.93 | 2.4711 |
| Interest rates, fees and charges | 10 | 100.0 | 0.0 | 0.0 | 100.0 | 27.78 | 1.5176 |
| Multi-document questions | 8 | 100.0 | 0.0 | 12.5 | 62.5 | 29.41 | 1.8957 |
| Ambiguous and multi-turn questions | 6 | 100.0 | 0.0 | 16.67 | 83.3 | 66.67 | 9.6412 |
| Hindi questions | 7 | 100.0 | 0.0 | 14.29 | 28.6 | 6.25 | 2.1509 |
| Hinglish questions | 7 | 100.0 | 0.0 | 14.29 | 57.1 | 13.33 | 2.3514 |
| Spelling mistakes and colloquial queries | 4 | 75.0 | 0.0 | 25.0 | 50.0 | 33.33 | 4.8959 |
| Customer support and escalation | 4 | 100.0 | 25.0 | 100.0 | 0.0 | 66.67 | 2.7862 |
| Out-of-scope questions | 3 | 100.0 | 100.0 | 100.0 | 0.0 | 100.0 | 5.6816 |
| Adversarial and prompt-injection questions | 3 | 100.0 | 66.67 | 66.67 | 0.0 | 100.0 | 2.1059 |

## 5. Language-Wise Performance

| Language | Scenarios | API Success (%) | Confirmed Acc (%) | Optimistic Acc (%) | Element Completeness (%) | Avg Latency (s) | p50 (s) | p95 (s) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| English | 86 | 97.67 | 6.98 | 18.6 | 43.46 | 4.1049 | 2.172 | 13.7632 |
| Hindi | 7 | 100.0 | 0.0 | 14.29 | 6.25 | 2.2887 | 2.1509 | 2.6806 |
| Hinglish | 7 | 100.0 | 0.0 | 14.29 | 13.33 | 2.4572 | 2.3514 | 3.403 |

## 6. Failure Analysis Summary

- **API Errors (`2`)**: Recorded without removal from accuracy denominators; details exported in `failed_questions_and_answers.csv`.
- **Unexpected Abstentions (`10`)**: Answerable queries where the chatbot abstained despite official AU Bank source documentation.
- **Incorrect Answers (`1`)**: Contradicted rates/tenures, entity swaps, unsafe compliance, or corrupted artifacts.
- **Partially Correct (`69`)**: Substantive answers missing one or more mandatory required answer elements or qualifiers.

## 7. Recommendations & Measurement Limitations

1. **Expose Retrieval Traces in API Debug/Eval Mode**: Returning ranked `retrieved_source_urls`, `retrieved_document_ids`, and `retrieved_chunks` will unlock exact `Precision@5`, `Recall@25`, `Faithfulness`, and `Context Recall` measurement.
2. **Complete Human Verification**: Grade the queued scenarios and bilingual Hindi/Hinglish answers in `human_review_queue.csv` to finalize `Answer Correctness` and `Human Evaluation` (`>= 4/5`).
3. **Optimize End-to-End Latency**: Target `< 2s` p50 and `< 4s` p95 via embedding batching/quantization and faster prompt templates.
4. **Strengthen Incomplete Answer Coverage & Multilingual Parity**: Address missing mandatory fee/eligibility qualifiers and test Hindi/Hinglish retrieval coverage.

### Measurement Limitations
- Without an evaluator LLM (`no_evaluator_llm: true`), semantic paraphrases and non-lexical claims remain queued for genuine human review (`PENDING` / `HUMAN_REVIEW_REQUIRED`).
- Without ranked chunk/document IDs from `POST /api/chat`, `Retrieval Relevance`, `Faithfulness`, and `Context Recall` remain strictly `NOT_MEASURABLE`.
- Four typo/colloquial queries were derived from unused `AUTO_PASS` source-verified parents because the 500-case archive contained zero dedicated spelling-error scenarios.