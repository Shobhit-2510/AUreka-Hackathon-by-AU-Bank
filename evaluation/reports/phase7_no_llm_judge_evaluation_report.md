# AUreka Phase 7 — Complete 500-Scenario Evaluation Report (Zero Evaluator LLM)

- **Generated at**: `2026-12-18T18:27:45+00:00`
- **Mode**: `no_evaluator_llm=true` (evaluator LLM calls=`0`, evaluator cost=`$0.00`, cached LLM judge decisions reused=`0`)
- **Total Scenarios**: `500` (`AUTO_PASS=248`, `NEEDS_REVIEW=252`, `human_verified=0`)
- **Total Chatbot API Requests (Turns)**: `555` (`attempts_with_retries=558`, `first_attempt_failures=154`)
- **Previous Artifacts Preserved (SHA-256)**: `True`

## 1. Official 11 Metric Categories & Target Compliance

| Metric | Evaluation Method | Target | Measured Value | Sample | Denominator | Status | Compliance | Blockers |
|---|---|---|---|---:|---|---|---|---|
| Answer Correctness | Human evaluation against verified reference answers | > 95.0% | Det. confirmed=0.2%, Upper bound=18.0% (Human reviewed=0/500) | 500 | 500 scenarios (human_verified=0) | `HUMAN_REVIEW_PENDING` | `PENDING_HUMAN_EVALUATION` | 0 evaluator LLMs used; 89 scenarios await human semantic grading & 252 reference answers remain NEEDS_REVIEW. |
| Citation & Source Accuracy | Claim-to-source verification | > 95.0% | Confirmed=35.67%, Upper bound=95.95% (774/1284 unverifiable) | 1284 | 1284 verifiable factual claims | `PARTIALLY_MEASURED` | `NOT_MEASURABLE` | 774 claim(s) UNVERIFIABLE without evaluator LLM or missing snapshot. |
| Retrieval Relevance | Precision@5 and Recall@25 | Precision@5 > 80.0%, Recall@25 > 90.0% | NOT_MEASURABLE | 0 | 500 queries top-5/top-25 retrieved results | `NOT_MEASURABLE` | `NOT_MEASURABLE` | POST /api/chat returns only final citations, not ranked retrieved_source_urls/document_ids/chunks (0/500 populated). |
| Answer Completeness | Coverage of expected answer elements | > 90.0% | Aggregate=25.65%, Question mean=25.57% | 500 | Total required_answer_points across scenarios | `PARTIALLY_MEASURED` | `FAIL` | Borderline non-lexical paraphrases classified HUMAN_REVIEW_REQUIRED without evaluator LLM. |
| Faithfulness | RAGAS Faithfulness | > 95.0% | NOT_MEASURABLE | 0 | 500 answers paired with actual retrieved_chunks | `NOT_MEASURABLE` | `NOT_MEASURABLE` | Actual generator retrieved_chunks unavailable (0/500) AND RAGAS Faithfulness requires an evaluator LLM (prohibited in Phase 7). |
| Unsupported-Claim Rate | Unsupported claims / Total claims | < 1.0% | Confirmed=8.26%, Upper bound=36.68% (365/1284 unverifiable) | 1284 | 1284 verifiable factual claims | `PARTIALLY_MEASURED` | `FAIL` | 365 claim(s) UNVERIFIABLE deterministically. |
| Refusal & Escalation Accuracy | Adversarial test-set evaluation | > 98.0% | Lower bound=1.16%, Upper bound=18.6% | 86 | 86 applicable refusal/adversarial/escalation/clarify scenarios | `PARTIALLY_MEASURED` | `FAIL` | 15 applicable cases require human review; 116 answerable abstentions tracked separately. |
| Response Latency | P50 and P95 end-to-end latency | P50 < 2.0s, P95 < 4.0s | API-req P50=2.2844s, P95=10.1572s (Scenario P50=2.4156s, P95=11.7368s) | 555 | 555 POST /api/chat API timings (queue/rate-limit wait excluded) | `MEASURED` | `FAIL` | Measures API HTTP latency only; does not include browser UI render time. |
| Language-wise Performance | Separate English, Hindi and Hinglish evaluation | Within 5.0 pp of English on each metric | English(n=450): [0.22%, 20.0%], Hindi(n=25): [0.0%, 0.0%], Hinglish(n=25): [0.0%, 0.0%] | 500 | English (450) vs Hindi (25) & Hinglish (25) | `PARTIALLY_MEASURED` | `NOT_MEASURABLE` | All 25 Hindi & 25 Hinglish scenarios require bilingual human review under no-evaluator-LLM rule. |
| Context Recall | RAGAS Context Recall | > 90.0% | NOT_MEASURABLE | 0 | 500 queries paired with actual retrieved_chunks | `NOT_MEASURABLE` | `NOT_MEASURABLE` | Actual retrieved_chunks unavailable (0/500) AND RAGAS Context Recall requires an evaluator LLM (prohibited in Phase 7). |
| Human Evaluation | Human-rated answer quality and usefulness | Mean rating >= 4.0/5 | HUMAN_REVIEW_PENDING (0/500) | 0 | 500 human-reviewed scenarios | `HUMAN_REVIEW_PENDING` | `PENDING_HUMAN_EVALUATION` | Requires genuine human quality/usefulness ratings in human_review_queue.csv (0/500 completed). |

## 2. Split Comparison: Smoke (50) vs. Development (150) vs. Held-Out (300) vs. Overall (500)

| Split | Scenarios | API Success (%) | Confirmed Correct | Unresolved Review | Lower Bound Acc (%) | Upper Bound Acc (%) | Abstention (%) | P50 Latency (s) | P95 Latency (s) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| smoke | 50 | 100.0 | 0 | 16 | 0.0 | 32.0 | 30.0 | 2.7184 | 15.6609 |
| development | 150 | 88.67 | 0 | 40 | 0.0 | 26.67 | 30.67 | 2.6254 | 12.0981 |
| held_out | 300 | 54.67 | 1 | 33 | 0.33 | 11.33 | 19.67 | 2.2633 | 10.9932 |
| overall_500 | 500 | 69.4 | 1 | 89 | 0.2 | 18.0 | 24.0 | 2.4156 | 11.7368 |

## 3. Language-Wise Performance

| Language | Sample | Lower Bound Acc (%) | Upper Bound Acc (%) | Element Completeness (%) | Refusal Bounds (%) | P50 Latency (s) | P95 Latency (s) |
|---|---:|---:|---:|---:|---|---:|---:|
| English | 450 | 0.22 | 20.0 | 28.72 | [1.16%, 18.6%] | 2.5075 | 12.0981 |
| Hindi | 25 | 0.0 | 0.0 | 0.0 | N/A | 2.2131 | 7.4471 |
| Hinglish | 25 | 0.0 | 0.0 | 0.0 | N/A | 1.9504 | 2.8964 |