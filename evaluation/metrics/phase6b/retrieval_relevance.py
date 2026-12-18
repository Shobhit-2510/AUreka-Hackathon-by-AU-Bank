"""Phase 6B — Metric 6: Retrieval Relevance (Precision@5 >80%, Recall@25 >90%)."""

from __future__ import annotations

from typing import Any

from metrics.citation_accuracy import canonicalize_url


def compute_retrieval_relevance_case(
    *,
    case: dict[str, Any],
    response: dict[str, Any],
    precision_k: int = 5,
    recall_k: int = 25,
    evaluation_unit: str = "document_url",
) -> dict[str, Any]:
    """
    Precision@5 = Relevant documents among the first 5 retrieved documents / 5.
    Recall@25 = Relevant documents retrieved within the first 25 results / Total relevant documents.
    Never substitutes answer citations for ranked retrieval results.
    """
    retrieved_raw = response.get("retrieved_source_urls")
    gold_raw = case.get("expected_source_urls")

    if not isinstance(retrieved_raw, list) or not retrieved_raw:
        return {
            "evaluation_unit": evaluation_unit,
            "precision_at_5_status": "NOT_MEASURABLE",
            "precision_at_5_pct": None,
            "recall_at_25_status": "NOT_MEASURABLE",
            "recall_at_25_pct": None,
            "actual_retrieval_depth": 0,
            "reason": "Missing ranked retrieved_source_urls in response record.",
        }

    if not isinstance(gold_raw, list) or not [u for u in gold_raw if str(u).strip()]:
        return {
            "evaluation_unit": evaluation_unit,
            "precision_at_5_status": "NOT_MEASURABLE",
            "precision_at_5_pct": None,
            "recall_at_25_status": "NOT_MEASURABLE",
            "recall_at_25_pct": None,
            "actual_retrieval_depth": len(retrieved_raw),
            "reason": "Missing independent relevance labels (expected_source_urls).",
        }

    gold_set = {canonicalize_url(str(u)) for u in gold_raw if str(u).strip()}
    ranked = [canonicalize_url(str(u)) for u in retrieved_raw if str(u).strip()]
    actual_depth = len(ranked)

    top5 = ranked[:precision_k]
    hits_in_5 = sum(1 for u in top5 if u in gold_set)
    # Prompt formula strictly divides by 5
    p_at_5 = round((hits_in_5 / float(precision_k)) * 100.0, 2)

    top25 = ranked[:recall_k]
    distinct_hits_25 = len(gold_set & set(top25))
    r_at_25 = round((distinct_hits_25 / float(len(gold_set))) * 100.0, 2)

    # Guard: do not claim a complete Recall@25 evaluation when retrieval depth < 25
    recall_complete = actual_depth >= recall_k

    return {
        "evaluation_unit": evaluation_unit,
        "precision_at_5_status": "MEASURED",
        "precision_at_5_pct": p_at_5,
        "recall_at_25_status": "MEASURED" if recall_complete else "PARTIALLY_MEASURED",
        "recall_at_25_pct": r_at_25,
        "recall_at_25_complete_depth": recall_complete,
        "actual_retrieval_depth": actual_depth,
        "reason": (
            "Measured from ranked retrieval traces."
            if recall_complete
            else f"Backend returned only {actual_depth} ranked results (< {recall_k}); incomplete Recall@25 depth."
        ),
    }


def aggregate_retrieval_relevance(
    *,
    cases: list[dict[str, Any]],
    responses: list[dict[str, Any]],
    precision_target_pct: float = 80.0,
    recall_target_pct: float = 90.0,
) -> dict[str, Any]:
    resp_by_qid = {str(r["question_id"]): r for r in responses}
    per_case = [
        compute_retrieval_relevance_case(case=c, response=resp_by_qid.get(str(c["question_id"]), {}))
        for c in cases
    ]
    p5_vals = [x["precision_at_5_pct"] for x in per_case if x["precision_at_5_pct"] is not None]
    r25_full = [x["recall_at_25_pct"] for x in per_case if x["recall_at_25_status"] == "MEASURED" and x["recall_at_25_pct"] is not None]
    r25_any = [x["recall_at_25_pct"] for x in per_case if x["recall_at_25_pct"] is not None]

    if not p5_vals:
        return {
            "evaluation_unit": "document_url",
            "measured_cases": 0,
            "total_cases": len(cases),
            "precision_at_5_pct": None,
            "recall_at_25_pct": None,
            "actual_retrieval_depth_max": 0,
            "evaluation_status": "NOT_MEASURABLE",
            "precision_at_5_compliance": "NOT_MEASURABLE",
            "recall_at_25_compliance": "NOT_MEASURABLE",
            "combined_compliance": "NOT_MEASURABLE",
            "reason": "NOT_MEASURABLE: 0/50 saved responses expose ranked retrieval_source_urls/retrieved_document_ids.",
        }

    mean_p5 = round(sum(p5_vals) / len(p5_vals), 2)
    max_depth = max(int(x["actual_retrieval_depth"]) for x in per_case)
    p5_pass = mean_p5 > precision_target_pct

    if r25_full:
        mean_r25 = round(sum(r25_full) / len(r25_full), 2)
        r25_status = "MEASURED"
        r25_comp = "PASS" if mean_r25 > recall_target_pct else "FAIL"
    else:
        mean_r25 = round(sum(r25_any) / len(r25_any), 2) if r25_any else None
        r25_status = "PARTIALLY_MEASURED"
        r25_comp = "NOT_MEASURABLE"

    return {
        "evaluation_unit": "document_url",
        "measured_cases": len(p5_vals),
        "total_cases": len(cases),
        "precision_at_5_pct": mean_p5,
        "recall_at_25_pct": mean_r25,
        "actual_retrieval_depth_max": max_depth,
        "evaluation_status": "MEASURED" if r25_status == "MEASURED" else "PARTIALLY_MEASURED",
        "precision_at_5_compliance": "PASS" if p5_pass else "FAIL",
        "recall_at_25_compliance": r25_comp,
        "combined_compliance": ("PASS" if (p5_pass and r25_comp == "PASS") else ("FAIL" if r25_comp == "FAIL" or not p5_pass else "NOT_MEASURABLE")),
        "reason": "Computed from exposed ranked retrieval traces." if r25_status == "MEASURED" else f"Actual retrieval depth {max_depth} < 25.",
    }
