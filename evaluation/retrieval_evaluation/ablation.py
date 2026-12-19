"""Step 8 — Retrieval Ablation Comparison & Improvement/Degradation Calculator."""

from __future__ import annotations

from typing import Any

PRIMARY_METRIC_SPECS: tuple[tuple[str, str, str, float, str], ...] = (
    ("Recall@5", "recall_at_5_pct", "pct", 85.0, ">= 85%"),
    ("Recall@10", "recall_at_10_pct", "pct", 90.0, ">= 90%"),
    ("Recall@25", "recall_at_25_pct", "pct", 95.0, ">= 95%"),
    ("Precision@5", "precision_at_5_pct", "pct", 80.0, ">= 80%"),
    ("MRR@10", "mrr_at_10", "abs", 0.85, ">= 0.85"),
    ("nDCG@10", "ndcg_at_10", "abs", 0.85, ">= 0.85"),
)


def _delta(a: float | None, b: float | None, unit: str) -> str:
    if a is None or b is None:
        return "N/A"
    diff = round(a - b, 2 if unit == "pct" else 4)
    sign = "+" if diff > 0 else ""
    suffix = " pp" if unit == "pct" else ""
    return f"{sign}{diff}{suffix}"


def compute_ablation_comparison(
    *,
    exp_metrics: dict[str, dict[str, Any]],
    exp_status: dict[str, dict[str, Any]],
    targets: dict[str, Any],
) -> dict[str, Any]:
    """Compare BM25 vs Dense vs Hybrid RRF vs Hybrid+Reranker across all six primary metrics."""
    target_overrides = {
        "Recall@5": float(targets.get("recall_at_5_pct", 85.0)),
        "Recall@10": float(targets.get("recall_at_10_pct", 90.0)),
        "Recall@25": float(targets.get("recall_at_25_pct", 95.0)),
        "Precision@5": float(targets.get("precision_at_5_pct", 80.0)),
        "MRR@10": float(targets.get("mrr_at_10", 0.85)),
        "nDCG@10": float(targets.get("ndcg_at_10", 0.85)),
    }

    comparison_rows: list[dict[str, Any]] = []
    best_wins: dict[str, int] = {"bm25": 0, "dense": 0, "hybrid_rrf": 0, "hybrid_reranked": 0}

    def _val(exp_name: str, field: str) -> float | None:
        if not exp_status.get(exp_name, {}).get("executed", False):
            return None
        return (exp_metrics.get(exp_name, {}).get("overall_all_queries") or {}).get(field)

    for label, field, unit, default_tgt, tgt_disp in PRIMARY_METRIC_SPECS:
        tgt = target_overrides.get(label, default_tgt)
        v_bm25 = _val("bm25", field)
        v_dense = _val("dense", field)
        v_hybrid = _val("hybrid_rrf", field)
        v_rerank = _val("hybrid_reranked", field)

        candidates = [
            (name, val)
            for name, val in (
                ("bm25", v_bm25),
                ("dense", v_dense),
                ("hybrid_rrf", v_hybrid),
                ("hybrid_reranked", v_rerank),
            )
            if val is not None
        ]
        best_name = max(candidates, key=lambda p: p[1])[0] if candidates else "NONE"
        best_val = max((p[1] for p in candidates), default=None)
        if best_name in best_wins:
            best_wins[best_name] += 1

        comparison_rows.append(
            {
                "metric": label,
                "field": field,
                "unit": unit,
                "target": tgt,
                "target_display": tgt_disp,
                "bm25": v_bm25,
                "dense": v_dense,
                "hybrid_rrf": v_hybrid,
                "hybrid_reranked": v_rerank if v_rerank is not None else "UNAVAILABLE (Disabled)",
                "dense_vs_bm25": _delta(v_dense, v_bm25, unit),
                "hybrid_vs_bm25": _delta(v_hybrid, v_bm25, unit),
                "hybrid_vs_dense": _delta(v_hybrid, v_dense, unit),
                "reranker_vs_hybrid": _delta(v_rerank, v_hybrid, unit),
                "best_configuration": best_name,
                "best_value": best_val,
                "target_met_by_best": (best_val is not None and float(best_val) >= tgt),
            }
        )

    best_overall = max(
        (k for k in best_wins if exp_status.get(k, {}).get("executed", False)),
        key=lambda k: (
            best_wins[k],
            (_val(k, "mrr_at_10") or 0.0),
            (_val(k, "recall_at_10_pct") or 0.0),
        ),
        default="NONE",
    )

    return {
        "comparison_rows": comparison_rows,
        "best_wins_per_metric": best_wins,
        "best_overall_configuration": best_overall,
    }
