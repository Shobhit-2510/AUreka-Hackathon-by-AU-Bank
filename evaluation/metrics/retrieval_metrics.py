"""Phase 6A - Step 2: Retrieval Metrics with Strict Honest NOT_MEASURABLE Guards."""

from __future__ import annotations

import math
from typing import Any

from metrics.citation_accuracy import canonicalize_url
from metrics.schemas import RetrievalMetricsResult


def compute_retrieval_metrics(
    *,
    case: dict[str, Any],
    response: dict[str, Any],
    k: int = 5,
) -> RetrievalMetricsResult:
    """
    Compute Precision@K, Recall@K, Hit Rate@K, MRR, NDCG@K, Context Relevance, and
    Multi-document Coverage strictly from exposed ranked retrieval traces.

    When backend responses do not expose retrieved_source_urls / retrieved_chunks
    (as in Phase 5 POST /api/chat), ALL retrieval metrics MUST be marked NOT_MEASURABLE.
    Never substitute actual_citations URLs for retrieval recall.
    """
    retrieved_urls = response.get("retrieved_source_urls")
    retrieved_chunks = response.get("retrieved_chunks")
    gold_urls = [canonicalize_url(str(u)) for u in (case.get("expected_source_urls") or []) if str(u).strip()]

    if not isinstance(retrieved_urls, list) or not retrieved_urls or not gold_urls:
        return RetrievalMetricsResult(
            ranked_retrieval_traces_available=False,
            k_evaluated=k,
        )

    ranked_canon = [canonicalize_url(str(u)) for u in retrieved_urls[:k] if str(u).strip()]
    if not ranked_canon:
        return RetrievalMetricsResult(
            ranked_retrieval_traces_available=False,
            k_evaluated=k,
        )

    gold_set = set(gold_urls)
    rel_flags = [1 if u in gold_set else 0 for u in ranked_canon]
    relevant_hits = sum(rel_flags)
    distinct_relevant_found = len(gold_set & set(ranked_canon))

    precision_at_k = round(relevant_hits / len(ranked_canon), 4)
    recall_at_k = round(distinct_relevant_found / len(gold_set), 4)
    hit_rate_at_k = 1.0 if distinct_relevant_found > 0 else 0.0

    mrr = 0.0
    for rank_idx, rel in enumerate(rel_flags, start=1):
        if rel:
            mrr = round(1.0 / rank_idx, 4)
            break

    dcg = sum((rel / math.log2(rank_idx + 1)) for rank_idx, rel in enumerate(rel_flags, start=1) if rel)
    ideal_count = min(len(gold_set), len(ranked_canon))
    idcg = sum((1.0 / math.log2(rank_idx + 1)) for rank_idx in range(1, ideal_count + 1))
    ndcg_at_k = round(dcg / idcg, 4) if idcg > 0 else 0.0

    ctx_rel: float | None = None
    ctx_status = "NOT_MEASURABLE"
    if isinstance(retrieved_chunks, list) and retrieved_chunks:
        # Proportion of exposed top-k chunks whose URL matches gold relevance set
        ctx_rel = precision_at_k
        ctx_status = "MEASURED"

    is_multi_doc = bool(case.get("requires_multi_document")) or len(gold_set) > 1
    multi_doc_cov = recall_at_k if is_multi_doc else None
    multi_doc_status = "MEASURED" if is_multi_doc else "NOT_MEASURABLE"

    return RetrievalMetricsResult(
        ranked_retrieval_traces_available=True,
        precision_at_k_status="MEASURED",
        precision_at_k=precision_at_k,
        recall_at_k_status="MEASURED",
        recall_at_k=recall_at_k,
        hit_rate_at_k_status="MEASURED",
        hit_rate_at_k=hit_rate_at_k,
        mrr_status="MEASURED",
        mrr=mrr,
        ndcg_at_k_status="MEASURED",
        ndcg_at_k=ndcg_at_k,
        context_relevance_status=ctx_status,  # type: ignore[arg-type]
        context_relevance=ctx_rel,
        multi_doc_coverage_status=multi_doc_status,  # type: ignore[arg-type]
        multi_doc_coverage=multi_doc_cov,
        k_evaluated=len(ranked_canon),
        not_measurable_reason=(
            "Measured from exposed backend ranked retrieval URLs."
            if ctx_status == "MEASURED"
            else "Measured URL-level retrieval metrics; retrieved_chunks text unavailable for chunk-level context relevance."
        ),
    )
