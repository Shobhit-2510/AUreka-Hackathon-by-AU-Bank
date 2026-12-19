"""Step 7 — Exact Document-Level & Chunk-Level Retrieval Quality Metrics."""

from __future__ import annotations

import math
from typing import Any

from metrics.citation_accuracy import canonicalize_url


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    rank = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = int(math.floor(rank))
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = rank - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def deduplicate_docs_by_url(ranked_chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Collapse chunk-level ranked list into unique document-level canonical URL rankings,
    preserving first-seen rank order (1, 2, ...).
    """
    seen: set[str] = set()
    docs: list[dict[str, Any]] = []
    for chunk in ranked_chunks:
        url = canonicalize_url(str(chunk.get("source_url") or ""))
        if not url or url in seen:
            continue
        seen.add(url)
        docs.append(
            {
                **chunk,
                "canonical_url": url,
                "doc_rank": len(docs) + 1,
                "first_chunk_rank": chunk.get("rank"),
            }
        )
    return docs


def score_single_query_docs(
    *,
    query_record: dict[str, Any],
    doc_results: list[dict[str, Any]],
    qrels_by_url: dict[str, dict[str, Any]],
    positive_qrel_grades: list[int],
    in_index_expected_urls: set[str],
    had_error: bool,
) -> dict[str, Any]:
    """
    Compute Recall@5/10/25, Precision@5, MRR@10, nDCG@10, Hit Rate@5/10, and diagnostic coverage
    for a single retrieval query using binary relevance (>= 2) and graded nDCG (2^rel - 1).
    """
    qid = str(query_record["query_id"])
    # Relevant docs denominator: all known docs with grade >= 2 (binary relevant)
    relevant_urls = {url for url, q in qrels_by_url.items() if int(q.get("relevance_grade", -1)) >= 2}
    total_relevant = len(relevant_urls)

    ordered_urls = [str(d["canonical_url"]) for d in doc_results]
    grades_in_order: list[int | None] = []
    judged_count = 0
    unjudged_count = 0

    for url in ordered_urls[:25]:
        qrec = qrels_by_url.get(url)
        if qrec is None or str(qrec.get("judgment_status") or "").startswith("UNJUDGED"):
            grades_in_order.append(None)
            unjudged_count += 1
        else:
            g = int(qrec["relevance_grade"])
            grades_in_order.append(g if g >= 0 else None)
            if g >= 0:
                judged_count += 1
            else:
                unjudged_count += 1

    def _rel_at(k: int) -> int:
        return sum(1 for g in grades_in_order[:k] if g is not None and g >= 2)

    r5_hits = _rel_at(5)
    r10_hits = _rel_at(10)
    r25_hits = _rel_at(25)

    recall_5 = (r5_hits / total_relevant) * 100.0 if total_relevant > 0 else None
    recall_10 = (r10_hits / total_relevant) * 100.0 if total_relevant > 0 else None
    recall_25 = (r25_hits / total_relevant) * 100.0 if total_relevant > 0 else None
    precision_5 = (r5_hits / 5.0) * 100.0

    hit_5 = 100.0 if r5_hits > 0 else 0.0
    hit_10 = 100.0 if r10_hits > 0 else 0.0

    mrr_10 = 0.0
    first_rel_rank: int | None = None
    for rank, g in enumerate(grades_in_order[:10], start=1):
        if g is not None and g >= 2:
            mrr_10 = 1.0 / rank
            first_rel_rank = rank
            break
    if first_rel_rank is None:
        for rank, g in enumerate(grades_in_order[:25], start=1):
            if g is not None and g >= 2:
                first_rel_rank = rank
                break

    # Graded nDCG@10 with gain = (2^rel - 1) and log2(rank + 1) discount
    dcg_10 = 0.0
    for rank, g in enumerate(grades_in_order[:10], start=1):
        if g is not None and g > 0:
            dcg_10 += ((2 ** g) - 1) / math.log2(rank + 1)

    ideal_grades = sorted([g for g in positive_qrel_grades if g > 0], reverse=True)[:10]
    idcg_10 = sum(((2 ** g) - 1) / math.log2(rank + 1) for rank, g in enumerate(ideal_grades, start=1))
    ndcg_10 = (dcg_10 / idcg_10) if idcg_10 > 0 else 0.0

    exp_urls = [canonicalize_url(str(u)) for u in (query_record.get("expected_source_urls") or []) if str(u).strip()]
    exp_retrieved_25 = sum(1 for u in exp_urls if u in set(ordered_urls[:25]))
    exp_in_index = sum(1 for u in exp_urls if u in in_index_expected_urls)

    retrieved_n = min(len(ordered_urls), 25)
    judgment_cov = (judged_count / retrieved_n) * 100.0 if retrieved_n > 0 else 100.0

    return {
        "query_id": qid,
        "question_id": query_record["question_id"],
        "turn_id": query_record["turn_id"],
        "final_category": query_record["final_category"],
        "language": query_record["language"],
        "is_multi_turn": query_record["is_multi_turn"],
        "query_rewritten": query_record["query_rewritten"],
        "had_error": had_error,
        "zero_result": len(ordered_urls) == 0,
        "retrieved_docs_count": retrieved_n,
        "total_relevant_docs": total_relevant,
        "relevant_in_top_5": r5_hits,
        "relevant_in_top_10": r10_hits,
        "relevant_in_top_25": r25_hits,
        "recall_at_5_pct": round(recall_5, 4) if recall_5 is not None else None,
        "recall_at_10_pct": round(recall_10, 4) if recall_10 is not None else None,
        "recall_at_25_pct": round(recall_25, 4) if recall_25 is not None else None,
        "precision_at_5_pct": round(precision_5, 4),
        "mrr_at_10": round(mrr_10, 6),
        "ndcg_at_10": round(ndcg_10, 6),
        "hit_rate_at_5_pct": hit_5,
        "hit_rate_at_10_pct": hit_10,
        "first_relevant_rank": first_rel_rank,
        "judged_docs_in_top_25": judged_count,
        "unjudged_docs_in_top_25": unjudged_count,
        "judgment_coverage_pct": round(judgment_cov, 2),
        "expected_urls_total": len(exp_urls),
        "expected_urls_in_index": exp_in_index,
        "expected_urls_retrieved_top_25": exp_retrieved_25,
    }


def _aggregate_query_rows(
    rows: list[dict[str, Any]],
    latencies_ms: list[float],
) -> dict[str, Any]:
    n = len(rows)
    if n == 0:
        return {"query_count": 0}

    def _mean(vals: list[float | None], decimals: int = 2) -> float | None:
        clean = [float(v) for v in vals if v is not None]
        return round(sum(clean) / len(clean), decimals) if clean else None

    sorted_lats = sorted(latencies_ms)
    err_cnt = sum(1 for r in rows if r["had_error"])
    zero_cnt = sum(1 for r in rows if r["zero_result"])

    tot_ret_pairs = sum(int(r["retrieved_docs_count"]) for r in rows)
    tot_judged_pairs = sum(int(r["judged_docs_in_top_25"]) for r in rows)
    tot_exp_urls = sum(int(r["expected_urls_total"]) for r in rows)
    tot_exp_in_idx = sum(int(r["expected_urls_in_index"]) for r in rows)
    tot_exp_ret_25 = sum(int(r["expected_urls_retrieved_top_25"]) for r in rows)

    return {
        "query_count": n,
        "error_count": err_cnt,
        "retrieval_error_rate_pct": round((err_cnt / n) * 100.0, 2),
        "zero_result_count": zero_cnt,
        "zero_result_rate_pct": round((zero_cnt / n) * 100.0, 2),
        "recall_at_5_pct": _mean([r["recall_at_5_pct"] for r in rows], 2),
        "recall_at_10_pct": _mean([r["recall_at_10_pct"] for r in rows], 2),
        "recall_at_25_pct": _mean([r["recall_at_25_pct"] for r in rows], 2),
        "precision_at_5_pct": _mean([r["precision_at_5_pct"] for r in rows], 2),
        "mrr_at_10": _mean([r["mrr_at_10"] for r in rows], 4),
        "ndcg_at_10": _mean([r["ndcg_at_10"] for r in rows], 4),
        "hit_rate_at_5_pct": _mean([r["hit_rate_at_5_pct"] for r in rows], 2),
        "hit_rate_at_10_pct": _mean([r["hit_rate_at_10_pct"] for r in rows], 2),
        "relevance_judgment_coverage_pct": round((tot_judged_pairs / tot_ret_pairs) * 100.0, 2) if tot_ret_pairs else 100.0,
        "judged_retrieved_pairs": tot_judged_pairs,
        "total_retrieved_pairs": tot_ret_pairs,
        "expected_source_url_index_coverage_pct": round((tot_exp_in_idx / tot_exp_urls) * 100.0, 2) if tot_exp_urls else 0.0,
        "expected_source_url_retrieval_coverage_pct": round((tot_exp_ret_25 / tot_exp_urls) * 100.0, 2) if tot_exp_urls else 0.0,
        "avg_latency_ms": round(sum(sorted_lats) / len(sorted_lats), 2) if sorted_lats else None,
        "p50_latency_ms": round(_percentile(sorted_lats, 50.0), 2) if sorted_lats else None,
        "p95_latency_ms": round(_percentile(sorted_lats, 95.0), 2) if sorted_lats else None,
    }


def compute_chunk_level_metrics(
    *,
    queries: list[dict[str, Any]],
    results_by_qid: dict[str, dict[str, Any]],
    chunk_qrels_by_qid: dict[str, dict[str, int]],
) -> dict[str, Any]:
    """
    Evaluate chunk-level retrieval quality separately from document-level metrics.
    Only chunks matching verified evidence excerpts or strong point evidence count as grade >= 2;
    chunks from a relevant URL without supporting evidence are not automatically marked relevant.
    """
    r5_vals: list[float] = []
    r10_vals: list[float] = []
    r25_vals: list[float] = []
    p5_vals: list[float] = []
    mrr_vals: list[float] = []
    duplicate_chunk_url_queries = 0
    queries_with_chunk_qrels = 0

    for q in queries:
        qid = str(q["query_id"])
        res = results_by_qid.get(qid, {})
        chunks = res.get("chunks") or []
        urls_top5 = [canonicalize_url(str(c.get("source_url") or "")) for c in chunks[:5] if c.get("source_url")]
        if len(urls_top5) > len(set(urls_top5)):
            duplicate_chunk_url_queries += 1

        q_c_qrels = chunk_qrels_by_qid.get(qid) or {}
        rel_ids = {cid for cid, g in q_c_qrels.items() if g >= 2}
        if not rel_ids:
            continue
        queries_with_chunk_qrels += 1

        ordered_cids = [str(c.get("chunk_id") or "") for c in chunks[:25]]
        h5 = sum(1 for cid in ordered_cids[:5] if cid in rel_ids)
        h10 = sum(1 for cid in ordered_cids[:10] if cid in rel_ids)
        h25 = sum(1 for cid in ordered_cids[:25] if cid in rel_ids)
        r5_vals.append((h5 / len(rel_ids)) * 100.0)
        r10_vals.append((h10 / len(rel_ids)) * 100.0)
        r25_vals.append((h25 / len(rel_ids)) * 100.0)
        p5_vals.append((h5 / 5.0) * 100.0)
        rr = 0.0
        for rk, cid in enumerate(ordered_cids[:10], start=1):
            if cid in rel_ids:
                rr = 1.0 / rk
                break
        mrr_vals.append(rr)

    n = len(r5_vals)
    return {
        "evaluated_queries_count": queries_with_chunk_qrels,
        "total_eligible_queries": len(queries),
        "queries_with_duplicate_url_in_top_5_chunks": duplicate_chunk_url_queries,
        "chunk_recall_at_5_pct": round(sum(r5_vals) / n, 2) if n else None,
        "chunk_recall_at_10_pct": round(sum(r10_vals) / n, 2) if n else None,
        "chunk_recall_at_25_pct": round(sum(r25_vals) / n, 2) if n else None,
        "chunk_precision_at_5_pct": round(sum(p5_vals) / n, 2) if n else None,
        "chunk_mrr_at_10": round(sum(mrr_vals) / n, 4) if n else None,
    }


def compute_experiment_metrics(
    *,
    experiment_name: str,
    queries: list[dict[str, Any]],
    results_by_qid: dict[str, dict[str, Any]],
    doc_qrels_by_qid: dict[str, dict[str, dict[str, Any]]],
    chunk_qrels_by_qid: dict[str, dict[str, int]],
    in_index_expected_urls: set[str],
) -> dict[str, Any]:
    """Compute document-level, successful-query-only, index-available-only, and chunk-level metrics."""
    per_query_rows: list[dict[str, Any]] = []
    latencies_ms: list[float] = []
    ok_rows: list[dict[str, Any]] = []
    ok_latencies: list[float] = []

    for q in queries:
        qid = str(q["query_id"])
        rec = results_by_qid.get(qid, {})
        had_err = bool(rec.get("error_status"))
        chunks = rec.get("chunks") or []
        docs = deduplicate_docs_by_url(chunks)
        q_qrels = doc_qrels_by_qid.get(qid) or {}
        pos_grades = [int(v["relevance_grade"]) for v in q_qrels.values() if int(v.get("relevance_grade", -1)) > 0]

        row = score_single_query_docs(
            query_record=q,
            doc_results=docs,
            qrels_by_url=q_qrels,
            positive_qrel_grades=pos_grades,
            in_index_expected_urls=in_index_expected_urls,
            had_error=had_err,
        )
        per_query_rows.append(row)
        lat = rec.get("retrieval_latency_ms")
        if lat is not None:
            latencies_ms.append(float(lat))
        if not had_err:
            ok_rows.append(row)
            if lat is not None:
                ok_latencies.append(float(lat))

    overall = _aggregate_query_rows(per_query_rows, latencies_ms)
    successful_only = _aggregate_query_rows(ok_rows, ok_latencies)
    index_present_rows = [r for r in per_query_rows if int(r["expected_urls_in_index"]) > 0]
    index_present_only = _aggregate_query_rows(index_present_rows, latencies_ms[: len(index_present_rows)])

    chunk_metrics = compute_chunk_level_metrics(
        queries=queries,
        results_by_qid=results_by_qid,
        chunk_qrels_by_qid=chunk_qrels_by_qid,
    )

    return {
        "experiment_name": experiment_name,
        "overall_all_queries": overall,
        "successful_queries_only": successful_only,
        "expected_url_in_index_only": index_present_only,
        "chunk_level": chunk_metrics,
        "per_query_rows": per_query_rows,
    }
