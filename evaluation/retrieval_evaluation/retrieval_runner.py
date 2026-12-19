"""Step 5 & 6 — Checkpointed Sequential Execution of All Retrieval Ablation Experiments."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from retrieval_evaluation.backend_adapter import ReadOnlyBackendRetrieverAdapter


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

EXPERIMENT_FILES: dict[str, str] = {
    "bm25": "bm25_results.jsonl",
    "dense": "dense_results.jsonl",
    "hybrid_rrf": "hybrid_rrf_results.jsonl",
    "hybrid_reranked": "reranked_results.jsonl",
}


def _load_checkpoint(path: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
            qid = str(obj.get("query_id") or "").strip()
            if qid:
                out[qid] = obj
        except json.JSONDecodeError:
            continue
    return out


def _append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _rewrite_ordered(path: Path, qids: list[str], by_qid: dict[str, dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for qid in qids:
            if qid in by_qid:
                fh.write(json.dumps(by_qid[qid], ensure_ascii=False) + "\n")


def run_retrieval_experiments(
    *,
    adapter: ReadOnlyBackendRetrieverAdapter,
    queries: list[dict[str, Any]],
    out_dir: Path,
    experiments: tuple[str, ...] = ("bm25", "dense", "hybrid_rrf", "hybrid_reranked"),
    resume: bool = True,
    show_progress: bool = True,
) -> dict[str, Any]:
    """
    Execute Experiments A (bm25), B (dense), C (hybrid_rrf), and optional D (hybrid_reranked)
    sequentially with checkpoint/resume support and single-instance model/connection reuse.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    ordered_qids = [str(q["query_id"]) for q in queries]
    total = len(queries)

    results_by_exp: dict[str, dict[str, dict[str, Any]]] = {}
    experiment_status: dict[str, dict[str, Any]] = {}

    for exp_name in experiments:
        if exp_name == "hybrid_reranked" and not adapter.reranker_model:
            experiment_status[exp_name] = {
                "executed": False,
                "status": "UNAVAILABLE_DISABLED_IN_PRODUCTION",
                "reason": "RERANKER_MODEL is empty/disabled in backend/.env and no cross-encoder model is cached locally; per evaluation policy, reranking is NOT fabricated or replaced.",
                "results_file": None,
            }
            continue

        out_path = out_dir / EXPERIMENT_FILES[exp_name]
        existing = _load_checkpoint(out_path) if resume else {}
        if not resume and out_path.exists():
            out_path.unlink()

        hybrid_cache = results_by_exp.get("hybrid_rrf") or {}
        for idx, q in enumerate(queries, start=1):
            qid = str(q["query_id"])
            if resume and qid in existing:
                if show_progress and idx % 25 == 0:
                    print(f"[{exp_name}] {idx}/{total} RESUMED ({qid})", flush=True)
                continue

            retrieval_query = str(q["actual_retrieval_query"])
            chunks: list[dict[str, Any]] = []
            lat_ms: float | None = None
            err_msg: str | None = None
            diag_meta: dict[str, Any] = {}

            try:
                if exp_name == "bm25":
                    chunks, lat_ms, diag_meta = adapter.search_bm25(retrieval_query)
                elif exp_name == "dense":
                    chunks, lat_ms, diag_meta = adapter.search_dense(retrieval_query)
                elif exp_name == "hybrid_rrf":
                    chunks, lat_ms, diag_meta = adapter.search_hybrid_rrf(retrieval_query)
                elif exp_name == "hybrid_reranked":
                    base_hybrid = (hybrid_cache.get(qid) or {}).get("chunks")
                    if not base_hybrid:
                        base_hybrid, h_ms, h_meta = adapter.search_hybrid_rrf(retrieval_query)
                    else:
                        h_ms = float((hybrid_cache.get(qid) or {}).get("retrieval_latency_ms") or 0.0)
                        h_meta = (hybrid_cache.get(qid) or {}).get("diagnostics") or {}
                    chunks, ce_ms, ce_meta = adapter.search_reranked(retrieval_query, base_hybrid)
                    lat_ms = h_ms + ce_ms
                    diag_meta = {**h_meta, **ce_meta}
                else:
                    raise ValueError(f"Unknown experiment '{exp_name}'")
            except Exception as exc:
                err_msg = f"{type(exc).__name__}: {exc}"

            rec = {
                "timestamp": _utc_now_iso(),
                "experiment_name": exp_name,
                "query_id": qid,
                "question_id": q["question_id"],
                "turn_id": q["turn_id"],
                "final_category": q["final_category"],
                "language": q["language"],
                "original_query": q["original_query"],
                "actual_retrieval_query": retrieval_query,
                "query_rewritten": q["query_rewritten"],
                "expected_source_urls": q["expected_source_urls"],
                "retrieval_latency_ms": round(float(lat_ms), 2) if lat_ms is not None else None,
                "error_status": err_msg,
                "retrieved_count": len(chunks),
                "diagnostics": diag_meta,
                "chunks": chunks,
            }
            existing[qid] = rec
            _append_jsonl(out_path, rec)

            if show_progress:
                lat_txt = f"{round(float(lat_ms), 1)}ms" if lat_ms is not None else "ERR"
                print(
                    f"[{exp_name}] [{idx:03d}/{total}] {qid} | hits={len(chunks)} | {lat_txt} | err={err_msg or 'None'}",
                    file=sys.stdout,
                    flush=True,
                )

        _rewrite_ordered(out_path, ordered_qids, existing)
        results_by_exp[exp_name] = existing
        experiment_status[exp_name] = {
            "executed": True,
            "status": "COMPLETED",
            "queries_count": len(existing),
            "error_count": sum(1 for r in existing.values() if r.get("error_status")),
            "results_file": str(out_path),
        }

    return {
        "results_by_experiment": results_by_exp,
        "experiment_status": experiment_status,
    }
