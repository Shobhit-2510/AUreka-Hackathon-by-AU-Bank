# AUreka — Complete Retrieval Quality Evaluation Report

- **Generated at**: `2026-12-19T09:23:03+00:00`
- **Benchmark SHA-256**: `dd2c1812d970284cc96c2c72d9bf04efb3db8923f18c6516745ce3b8af1bba04` (`100` frozen scenarios; `5` eligible turn-queries across `93` scenarios; `7` refusal/OOS/adversarial scenarios excluded)
- **OpenSearch Index**: `website-documents` (`35704` active / `35751` total chunks, `metadata.is_active != False`)
- **Embedding & Vector Store**: `FrontiersMind/EmbeddingNandi-450M` (`dim=1024`, Lucene k-NN HNSW)
- **Production vs Evaluation Config**: Production `retrieval_k=15`, `final_top_k=5`, RRF weights `[0.5, 0.5]`, `c=60`, `RERANKER_MODEL=DISABLED`. Evaluation applied `eval_top_k=25` override per experiment.
- **Evaluator LLM Calls**: `0`

> **Index Coverage & Provisional Judgment Disclosure**: Only **5/5** unique benchmark expected URLs are currently present in OpenSearch active chunks. Pooled alternative AU Bank URLs with verified textual/evidence support were judged deterministically as provisional pooled positives (`review_required=True` in `retrieval_relevance_review_queue.csv`) while ambiguous hits remain `UNJUDGED`.

## 1. Ablation Comparison Across Configurations

| Metric | BM25 | Dense | Hybrid RRF | Hybrid + Reranker | Dense vs BM25 | Hybrid vs BM25 | Hybrid vs Dense | Target | Best |
|---|---:|---:|---:|---|---:|---:|---:|---|---|
| Recall@5 | 74.33 | 65.83 | 71.33 | UNAVAILABLE (Disabled) | -8.5 pp | -3.0 pp | +5.5 pp | >= 85% | `bm25` |
| Recall@10 | 78.33 | 74.83 | 84.33 | UNAVAILABLE (Disabled) | -3.5 pp | +6.0 pp | +9.5 pp | >= 90% | `hybrid_rrf` |
| Recall@25 | 78.33 | 81.33 | 88.33 | UNAVAILABLE (Disabled) | +3.0 pp | +10.0 pp | +7.0 pp | >= 95% | `hybrid_rrf` |
| Precision@5 | 48.0 | 44.0 | 48.0 | UNAVAILABLE (Disabled) | -4.0 pp | 0.0 pp | +4.0 pp | >= 80% | `bm25` |
| MRR@10 | 0.8 | 0.6786 | 0.75 | UNAVAILABLE (Disabled) | -0.1214 | -0.05 | +0.0714 | >= 0.85 | `bm25` |
| nDCG@10 | 0.7034 | 0.7038 | 0.7457 | UNAVAILABLE (Disabled) | +0.0004 | +0.0423 | +0.0419 | >= 0.85 | `hybrid_rrf` |

## 2. Index-Present Subset & Chunk-Level Diagnostics

| Experiment | All Queries R@5 | Index-Present R@5 | Index-Present R@25 | Chunk R@5 | Chunk P@5 | Chunk MRR@10 | Duplicate URL in Top-5 Chunks | Avg Latency |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `bm25` | 74.33% | 74.33% | 78.33% | 24.89% | 28.0% | 0.2833 | 4 | 165.21 ms |
| `dense` | 65.83% | 65.83% | 81.33% | 28.89% | 32.0% | 0.6422 | 5 | 2596.77 ms |
| `hybrid_rrf` | 71.33% | 71.33% | 88.33% | 40.67% | 36.0% | 0.6067 | 5 | 861.61 ms |

## 3. Category & Language Breakdown (Hybrid RRF)

| Category / Language | Queries | Recall@5 | Recall@10 | Recall@25 | Precision@5 | MRR@10 | nDCG@10 | Avg Latency (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Simple factual questions | 5 | 71.33% | 84.33% | 88.33% | 48.0% | 0.75 | 0.7457 | 861.61 |
| Language: English | 5 | 71.33% | 84.33% | 88.33% | 48.0% | 0.75 | 0.7457 | 861.61 |

## 4. Failure Modes & Root Causes

- `DUPLICATE_CHUNKS_REDUCED_DIVERSITY`: **5** queries
- `EVIDENCE_MISSING_IN_INDEXED_TEXT`: **1** queries
- `RRF_DEGRADED_RANK`: **1** queries

## 5. Actionable Retrieval Pipeline Recommendations

1. **Close OpenSearch Ingestion Gap (0/5 Missing Official URLs)**: Re-crawl/index missing core AU Bank product pages and PDFs (e.g., BSBDA, NRI Savings, Aarambh Savings product page, Preservation of Documents policy).
2. **Deduplicate Per-URL Chunks Before Final Top-K Cutoff**: Group/cap chunks per canonical URL (e.g. max 1–2 chunks per URL in top-5) so diverse supporting sources reach the generator.
3. **Upgrade Multi-Turn Query Contextualization**: `_contextualize_query` drops Turn 1 context on Turn 3+ because it only prepends the single immediately preceding human turn; retain conversation entity/product anchor across turns.
4. **Enable Lightweight Cross-Encoder Reranking & Quantized Embeddings**: Evaluate `BAAI/bge-reranker-base` (or distilled cross-encoder) once ingested URL coverage is fixed, while measuring memory vs P95 latency.