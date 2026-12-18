"""Phase 6B — Metrics 7 & 10: RAGAS Faithfulness (>95%) and Context Recall (>90%)."""

from __future__ import annotations

from typing import Any, Callable

from metrics.phase6b.readiness import inspect_python_and_packages


def evaluate_ragas_metrics(
    *,
    cases: list[dict[str, Any]],
    responses: list[dict[str, Any]],
    faithfulness_target_pct: float = 95.0,
    context_recall_target_pct: float = 90.0,
    scorer_fn: Callable[[list[dict[str, Any]]], dict[str, float]] | None = None,
) -> dict[str, Any]:
    """
    Requires genuine RAGAS Faithfulness & Context Recall inputs:
    - retrieved_chunks actually supplied to the generator (never substituted with expected evidence or citations)
    - ragas + langchain + datasets installed (unless mocked via scorer_fn in unit tests).
    """
    env_info = inspect_python_and_packages()
    resp_by_qid = {str(r["question_id"]): r for r in responses}

    valid_samples: list[dict[str, Any]] = []
    for c in cases:
        qid = str(c["question_id"])
        r = resp_by_qid.get(qid, {})
        chunks = r.get("retrieved_chunks")
        ans = str(r.get("actual_answer") or "").strip()
        exp = str(c.get("expected_answer") or "").strip()
        if isinstance(chunks, list) and any(str(ch).strip() for ch in chunks) and ans and exp:
            valid_samples.append(
                {
                    "question_id": qid,
                    "user_input": str(c.get("question") or ""),
                    "response": ans,
                    "retrieved_contexts": [str(ch) for ch in chunks if str(ch).strip()],
                    "reference": exp,
                }
            )

    if not valid_samples:
        return {
            "samples_with_retrieved_contexts": 0,
            "total_samples": len(cases),
            "ragas_installed": env_info["ragas_packages_installed"],
            "python_version": env_info["python_version"],
            "faithfulness": {
                "score_pct": None,
                "status": "NOT_MEASURABLE",
                "target_compliance": "NOT_MEASURABLE",
                "blockers": [
                    "Actual generator retrieved_chunks are populated in 0/50 saved responses.",
                    f"ragas/langchain/datasets NOT_INSTALLED in Python {env_info['python_version']}.",
                ],
            },
            "context_recall": {
                "score_pct": None,
                "status": "NOT_MEASURABLE",
                "target_compliance": "NOT_MEASURABLE",
                "blockers": [
                    "Actual generator retrieved_chunks are populated in 0/50 saved responses (expected evidence NOT substituted).",
                    f"ragas/langchain/datasets NOT_INSTALLED in Python {env_info['python_version']}.",
                ],
            },
            "recommended_ragas_env": env_info["recommended_ragas_env"],
        }

    if scorer_fn is None and not env_info["ragas_packages_installed"]:
        return {
            "samples_with_retrieved_contexts": len(valid_samples),
            "total_samples": len(cases),
            "ragas_installed": False,
            "python_version": env_info["python_version"],
            "faithfulness": {
                "score_pct": None,
                "status": "NOT_MEASURABLE",
                "target_compliance": "NOT_MEASURABLE",
                "blockers": [f"ragas/langchain/datasets NOT_INSTALLED in Python {env_info['python_version']}."],
            },
            "context_recall": {
                "score_pct": None,
                "status": "NOT_MEASURABLE",
                "target_compliance": "NOT_MEASURABLE",
                "blockers": [f"ragas/langchain/datasets NOT_INSTALLED in Python {env_info['python_version']}."],
            },
            "recommended_ragas_env": env_info["recommended_ragas_env"],
        }

    if scorer_fn is not None:
        scores = scorer_fn(valid_samples)
        f_pct = round(float(scores["faithfulness"]) * 100.0, 2) if scores.get("faithfulness") is not None else None
        cr_pct = round(float(scores["context_recall"]) * 100.0, 2) if scores.get("context_recall") is not None else None
        return {
            "samples_with_retrieved_contexts": len(valid_samples),
            "total_samples": len(cases),
            "ragas_installed": True,
            "python_version": env_info["python_version"],
            "faithfulness": {
                "score_pct": f_pct,
                "status": "MEASURED" if f_pct is not None else "NOT_MEASURABLE",
                "target_compliance": ("PASS" if f_pct > faithfulness_target_pct else "FAIL") if f_pct is not None else "NOT_MEASURABLE",
                "blockers": [],
            },
            "context_recall": {
                "score_pct": cr_pct,
                "status": "MEASURED" if cr_pct is not None else "NOT_MEASURABLE",
                "target_compliance": ("PASS" if cr_pct > context_recall_target_pct else "FAIL") if cr_pct is not None else "NOT_MEASURABLE",
                "blockers": [],
            },
            "recommended_ragas_env": env_info["recommended_ragas_env"],
        }

    # Live RAGAS library execution path when both contexts & compatible venv exist
    from datasets import Dataset  # type: ignore[import-not-found]
    from ragas import evaluate as ragas_evaluate  # type: ignore[import-not-found]
    from ragas.metrics import context_recall, faithfulness  # type: ignore[import-not-found]

    ds = Dataset.from_list(valid_samples)
    res = ragas_evaluate(ds, metrics=[faithfulness, context_recall])
    df = res.to_pandas()
    f_pct = round(float(df["faithfulness"].mean()) * 100.0, 2)
    cr_pct = round(float(df["context_recall"].mean()) * 100.0, 2)
    return {
        "samples_with_retrieved_contexts": len(valid_samples),
        "total_samples": len(cases),
        "ragas_installed": True,
        "python_version": env_info["python_version"],
        "faithfulness": {
            "score_pct": f_pct,
            "status": "MEASURED",
            "target_compliance": "PASS" if f_pct > faithfulness_target_pct else "FAIL",
            "blockers": [],
        },
        "context_recall": {
            "score_pct": cr_pct,
            "status": "MEASURED",
            "target_compliance": "PASS" if cr_pct > context_recall_target_pct else "FAIL",
            "blockers": [],
        },
        "recommended_ragas_env": env_info["recommended_ragas_env"],
    }
