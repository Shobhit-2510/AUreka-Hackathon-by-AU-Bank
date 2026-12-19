"""Step 10 — Automated Retrieval Failure Mode Attribution & Root Cause Analysis."""

from __future__ import annotations

from collections import Counter
from typing import Any

from metrics.citation_accuracy import canonicalize_url


def analyze_retrieval_failures(
    *,
    queries: list[dict[str, Any]],
    exp_metrics: dict[str, dict[str, Any]],
    results_by_exp: dict[str, dict[str, dict[str, Any]]],
    doc_qrels_by_qid: dict[str, dict[str, dict[str, Any]]],
    chunk_qrels_by_qid: dict[str, dict[str, int]],
    in_index_expected_urls: set[str],
) -> dict[str, Any]:
    """Identify Section 10 failure modes across BM25, Dense, Hybrid RRF, and optional Reranker."""
    by_qid_bm25 = {r["query_id"]: r for r in (exp_metrics.get("bm25", {}).get("per_query_rows") or [])}
    by_qid_dense = {r["query_id"]: r for r in (exp_metrics.get("dense", {}).get("per_query_rows") or [])}
    by_qid_hybrid = {r["query_id"]: r for r in (exp_metrics.get("hybrid_rrf", {}).get("per_query_rows") or [])}
    by_qid_rerank = {r["query_id"]: r for r in (exp_metrics.get("hybrid_reranked", {}).get("per_query_rows") or [])}

    raw_hybrid = results_by_exp.get("hybrid_rrf") or {}
    failure_rows: list[dict[str, Any]] = []
    mode_counts: Counter[str] = Counter()

    for q in queries:
        qid = str(q["query_id"])
        rb = by_qid_bm25.get(qid) or {}
        rd = by_qid_dense.get(qid) or {}
        rh = by_qid_hybrid.get(qid) or {}
        rr = by_qid_rerank.get(qid) or {}

        # Select primary reference row (hybrid if run, else dense, else bm25)
        ref = rh or rd or rb
        rank_b = rb.get("first_relevant_rank")
        rank_d = rd.get("first_relevant_rank")
        rank_h = rh.get("first_relevant_rank")
        rank_ce = rr.get("first_relevant_rank")

        exp_urls = [canonicalize_url(str(u)) for u in (q.get("expected_source_urls") or []) if str(u).strip()]
        exp_missing_idx = [u for u in exp_urls if u not in in_index_expected_urls]

        tags: list[str] = []
        confirmed: list[str] = []
        suspected: list[str] = []

        if exp_missing_idx:
            tags.append("MISSING_FROM_INDEX")
            confirmed.append(f"Expected URL(s) absent from OpenSearch active index: {exp_missing_idx}")

        if (ref.get("relevant_in_top_25") or 0) == 0:
            tags.append("NO_RELEVANT_RETRIEVED")
            if exp_missing_idx:
                confirmed.append("Zero relevant docs retrieved in top-25 while primary URL is missing from index.")
            else:
                suspected.append("Relevant URL is indexed but failed top-25 lexical/vector matching (chunking or query vocabulary mismatch).")
        elif (ref.get("relevant_in_top_5") or 0) == 0:
            tags.append("OUTSIDE_TOP_5")
            confirmed.append(f"First relevant document ranked at position {ref.get('first_relevant_rank')} (>5, missed production final_top_k=5 window).")

        if (rb.get("relevant_in_top_25") or 0) == 0 and (rd.get("relevant_in_top_25") or 0) > 0:
            tags.append("BM25_FAILED_DENSE_SUCCEEDED")
            confirmed.append(f"BM25 retrieved 0 relevant docs in top-25 while Dense ranked relevant at #{rank_d}.")

        if (rd.get("relevant_in_top_25") or 0) == 0 and (rb.get("relevant_in_top_25") or 0) > 0:
            tags.append("DENSE_FAILED_BM25_SUCCEEDED")
            confirmed.append(f"Dense retrieved 0 relevant docs in top-25 while BM25 ranked relevant at #{rank_b}.")

        if rank_h is not None:
            best_single = min([x for x in (rank_b, rank_d) if x is not None], default=None)
            if best_single is not None and rank_h < best_single:
                tags.append("RRF_IMPROVED_RANK")
                confirmed.append(f"Hybrid RRF improved first relevant rank from #{best_single} to #{rank_h}.")
            elif best_single is not None and rank_h > best_single:
                tags.append("RRF_DEGRADED_RANK")
                confirmed.append(f"Hybrid RRF degraded first relevant rank from #{best_single} to #{rank_h}.")
        elif rank_b is not None or rank_d is not None:
            tags.append("RRF_DEGRADED_RANK")
            confirmed.append(f"RRF dropped relevant doc below top-25 (BM25=#{rank_b}, Dense=#{rank_d}).")

        if rr:
            if rank_ce is not None and rank_h is not None:
                if rank_ce < rank_h:
                    tags.append("RERANKER_IMPROVED_RANK")
                    confirmed.append(f"Reranker improved rank from #{rank_h} to #{rank_ce}.")
                elif rank_ce > rank_h:
                    tags.append("RERANKER_DEGRADED_RANK")
                    confirmed.append(f"Reranker degraded rank from #{rank_h} to #{rank_ce}.")

        if len(exp_urls) > 1 and (ref.get("expected_urls_retrieved_top_25") or 0) < len(exp_urls):
            tags.append("MULTI_DOC_INCOMPLETE")
            confirmed.append(f"Retrieved {ref.get('expected_urls_retrieved_top_25')}/{len(exp_urls)} expected source URLs.")

        # Check duplicate chunks in top-5 hybrid results reducing document diversity
        h_chunks = (raw_hybrid.get(qid) or {}).get("chunks") or []
        top5_urls = [canonicalize_url(str(c.get("source_url") or "")) for c in h_chunks[:5] if c.get("source_url")]
        if len(top5_urls) > len(set(top5_urls)):
            tags.append("DUPLICATE_CHUNKS_REDUCED_DIVERSITY")
            confirmed.append(f"Top-5 chunks collapsed into {len(set(top5_urls))} unique URL(s) due to same-page duplicate chunks.")

        # Check whether retrieved chunks of expected URLs still missed required evidence (evidence gap or wrong chunk)
        c_qrels = chunk_qrels_by_qid.get(qid) or {}
        if h_chunks and any(canonicalize_url(str(c.get("source_url") or "")) in set(exp_urls) for c in h_chunks[:25]):
            has_chunk_ev = any(
                c_qrels.get(str(c.get("chunk_id") or ""), -1) >= 2
                for c in h_chunks[:25]
                if canonicalize_url(str(c.get("source_url") or "")) in set(exp_urls)
            )
            if not has_chunk_ev:
                tags.append("EVIDENCE_MISSING_IN_INDEXED_TEXT")
                suspected.append("Expected URL appeared in top-25 chunks, but retrieved chunks did not directly match supporting evidence.")

        # Check backend query rewriting context loss on turn >= 2
        if q.get("is_multi_turn") and int(q.get("turn_id", 1)) >= 3 and q.get("query_rewritten"):
            t1 = (q.get("prior_user_turns") or [""])[0]
            if t1 and t1 not in str(q.get("actual_retrieval_query") or ""):
                tags.append("QUERY_REWRITING_DRIFT")
                suspected.append("_contextualize_query dropped Turn 1 topic when prepending only previous user turn.")

        for t in tags:
            mode_counts[t] += 1

        failure_rows.append(
            {
                "query_id": qid,
                "question_id": q["question_id"],
                "turn_id": q["turn_id"],
                "final_category": q["final_category"],
                "language": q["language"],
                "original_query": q["original_query"],
                "actual_retrieval_query": q["actual_retrieval_query"],
                "bm25_first_rel_rank": rank_b if rank_b is not None else "NONE",
                "dense_first_rel_rank": rank_d if rank_d is not None else "NONE",
                "hybrid_first_rel_rank": rank_h if rank_h is not None else "NONE",
                "expected_urls_in_index": f"{ref.get('expected_urls_in_index', 0)}/{len(exp_urls)}",
                "failure_and_diagnostic_tags": " | ".join(tags),
                "confirmed_findings": " ; ".join(confirmed),
                "suspected_root_causes": " ; ".join(suspected),
            }
        )

    return {
        "mode_counts": dict(sorted(mode_counts.items())),
        "failure_rows": failure_rows,
    }
