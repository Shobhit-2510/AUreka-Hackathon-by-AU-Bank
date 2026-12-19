# AUreka — Complete Retrieval Quality Evaluation Report

- **Generated at**: `2026-12-19T09:28:46+00:00`
- **Benchmark SHA-256**: `dd2c1812d970284cc96c2c72d9bf04efb3db8923f18c6516745ce3b8af1bba04` (`100` frozen scenarios; `105` eligible turn-queries across `93` scenarios; `7` refusal/OOS/adversarial scenarios excluded)
- **OpenSearch Index**: `website-documents` (`35770` active / `35763` total chunks, `metadata.is_active != False`)
- **Embedding & Vector Store**: `FrontiersMind/EmbeddingNandi-450M` (`dim=1024`, Lucene k-NN HNSW)
- **Production vs Evaluation Config**: Production `retrieval_k=15`, `final_top_k=5`, RRF weights `[0.5, 0.5]`, `c=60`, `RERANKER_MODEL=DISABLED`. Evaluation applied `eval_top_k=25` override per experiment.
- **Evaluator LLM Calls**: `0`

> **Index Coverage & Provisional Judgment Disclosure**: Only **17/40** unique benchmark expected URLs are currently present in OpenSearch active chunks. Pooled alternative AU Bank URLs with verified textual/evidence support were judged deterministically as provisional pooled positives (`review_required=True` in `retrieval_relevance_review_queue.csv`) while ambiguous hits remain `UNJUDGED`.

## 1. Ablation Comparison Across Configurations

| Metric | BM25 | Dense | Hybrid RRF | Hybrid + Reranker | Dense vs BM25 | Hybrid vs BM25 | Hybrid vs Dense | Target | Best |
|---|---:|---:|---:|---|---:|---:|---:|---|---|
| Recall@5 | 21.79 | 44.57 | 41.57 | UNAVAILABLE (Disabled) | +22.78 pp | +19.78 pp | -3.0 pp | >= 85% | `dense` |
| Recall@10 | 29.1 | 54.98 | 51.7 | UNAVAILABLE (Disabled) | +25.88 pp | +22.6 pp | -3.28 pp | >= 90% | `dense` |
| Recall@25 | 31.17 | 58.05 | 52.95 | UNAVAILABLE (Disabled) | +26.88 pp | +21.78 pp | -5.1 pp | >= 95% | `dense` |
| Precision@5 | 12.57 | 25.71 | 23.05 | UNAVAILABLE (Disabled) | +13.14 pp | +10.48 pp | -2.66 pp | >= 80% | `dense` |
| MRR@10 | 0.3005 | 0.5299 | 0.488 | UNAVAILABLE (Disabled) | +0.2294 | +0.1875 | -0.0419 | >= 0.85 | `dense` |
| nDCG@10 | 0.3241 | 0.5439 | 0.4984 | UNAVAILABLE (Disabled) | +0.2198 | +0.1743 | -0.0455 | >= 0.85 | `dense` |

## 2. Index-Present Subset & Chunk-Level Diagnostics

| Experiment | All Queries R@5 | Index-Present R@5 | Index-Present R@25 | Chunk R@5 | Chunk P@5 | Chunk MRR@10 | Duplicate URL in Top-5 Chunks | Avg Latency |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `bm25` | 21.79% | 30.1% | 42.08% | 16.56% | 9.85% | 0.2124 | 96 | 144.85 ms |
| `dense` | 44.57% | 56.91% | 74.56% | 39.25% | 21.54% | 0.4528 | 83 | 1183.42 ms |
| `hybrid_rrf` | 41.57% | 56.41% | 68.57% | 32.12% | 20.0% | 0.446 | 95 | 1312.65 ms |

## 3. Category & Language Breakdown (Hybrid RRF)

| Category / Language | Queries | Recall@5 | Recall@10 | Recall@25 | Precision@5 | MRR@10 | nDCG@10 | Avg Latency (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Simple factual questions | 20 | 51.17% | 61.5% | 62.5% | 33.0% | 0.5687 | 0.5918 | 1358.29 |
| Complex banking questions | 10 | 41.71% | 52.5% | 52.5% | 24.0% | 0.2867 | 0.4485 | 5083.48 |
| Product comparison | 8 | 48.44% | 55.0% | 55.0% | 30.0% | 0.7054 | 0.5568 | 1755.1 |
| Eligibility and documentation | 10 | 40.67% | 57.67% | 57.67% | 16.0% | 0.4343 | 0.5142 | 631.0 |
| Interest rates, fees and charges | 10 | 32.53% | 44.66% | 46.88% | 28.0% | 0.5243 | 0.4605 | 757.24 |
| Multi-document questions | 8 | 35.42% | 43.75% | 43.75% | 17.5% | 0.7812 | 0.5668 | 594.6 |
| Ambiguous and multi-turn questions | 18 | 45.28% | 52.22% | 52.22% | 17.78% | 0.4176 | 0.4953 | 579.9 |
| Hindi questions | 7 | 4.08% | 10.2% | 12.24% | 5.71% | 0.1429 | 0.1964 | 546.53 |
| Hinglish questions | 7 | 57.14% | 71.43% | 78.57% | 20.0% | 0.5238 | 0.5355 | 610.08 |
| Spelling mistakes and colloquial queries | 4 | 41.67% | 50.0% | 50.0% | 20.0% | 0.375 | 0.472 | 1351.27 |
| Customer support and escalation | 3 | 37.22% | 49.44% | 57.78% | 40.0% | 0.6111 | 0.4505 | 1069.46 |
| Language: English | 91 | 43.26% | 53.37% | 54.11% | 24.62% | 0.5118 | 0.5188 | 1425.63 |
| Language: Hindi | 7 | 4.08% | 10.2% | 12.24% | 5.71% | 0.1429 | 0.1964 | 546.53 |
| Language: Hinglish | 7 | 57.14% | 71.43% | 78.57% | 20.0% | 0.5238 | 0.5355 | 610.08 |

## 4. Failure Modes & Root Causes

- `BM25_FAILED_DENSE_SUCCEEDED`: **33** queries
- `DENSE_FAILED_BM25_SUCCEEDED`: **2** queries
- `DUPLICATE_CHUNKS_REDUCED_DIVERSITY`: **95** queries
- `EVIDENCE_MISSING_IN_INDEXED_TEXT`: **6** queries
- `MISSING_FROM_INDEX`: **45** queries
- `MULTI_DOC_INCOMPLETE`: **13** queries
- `NO_RELEVANT_RETRIEVED`: **28** queries
- `OUTSIDE_TOP_5`: **10** queries
- `QUERY_REWRITING_DRIFT`: **6** queries
- `RRF_DEGRADED_RANK`: **42** queries
- `RRF_IMPROVED_RANK`: **9** queries

## 5. Actionable Retrieval Pipeline Recommendations

1. **Close OpenSearch Ingestion Gap (23/40 Missing Official URLs)**: Re-crawl/index missing core AU Bank product pages and PDFs (e.g., BSBDA, NRI Savings, Aarambh Savings product page, Preservation of Documents policy).
2. **Deduplicate Per-URL Chunks Before Final Top-K Cutoff**: Group/cap chunks per canonical URL (e.g. max 1–2 chunks per URL in top-5) so diverse supporting sources reach the generator.
3. **Upgrade Multi-Turn Query Contextualization**: `_contextualize_query` drops Turn 1 context on Turn 3+ because it only prepends the single immediately preceding human turn; retain conversation entity/product anchor across turns.
4. **Enable Lightweight Cross-Encoder Reranking & Quantized Embeddings**: Evaluate `BAAI/bge-reranker-base` (or distilled cross-encoder) once ingested URL coverage is fixed, while measuring memory vs P95 latency.