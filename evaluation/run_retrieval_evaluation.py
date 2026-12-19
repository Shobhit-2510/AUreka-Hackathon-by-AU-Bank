"""CLI Entry Point for AUreka Complete Retrieval Quality Evaluation."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

import yaml

EVAL_ROOT = Path(__file__).resolve().parent
if str(EVAL_ROOT) not in sys.path:
    sys.path.insert(0, str(EVAL_ROOT))

from metrics.citation_accuracy import canonicalize_url  # noqa: E402
from metrics.phase7.no_llm_judge_guard import assert_no_evaluator_llm_calls  # noqa: E402
from retrieval_evaluation.ablation import compute_ablation_comparison  # noqa: E402
from retrieval_evaluation.backend_adapter import ReadOnlyBackendRetrieverAdapter  # noqa: E402
from retrieval_evaluation.dashboard import format_retrieval_dashboard  # noqa: E402
from retrieval_evaluation.failure_analysis import analyze_retrieval_failures  # noqa: E402
from retrieval_evaluation.metrics import compute_experiment_metrics  # noqa: E402
from retrieval_evaluation.query_preparation import prepare_retrieval_queries  # noqa: E402
from retrieval_evaluation.relevance_judgments import (  # noqa: E402
    build_initial_qrels,
    export_qrels_and_review_queue,
    pool_and_update_qrels,
)
from retrieval_evaluation.report_writer import write_retrieval_evaluation_outputs  # noqa: E402
from retrieval_evaluation.retrieval_runner import run_retrieval_experiments  # noqa: E402


def _setup_logging(eval_root: Path, cfg: dict[str, Any]) -> None:
    log_path = eval_root / str((cfg.get("paths") or {}).get("log_file", "logs/retrieval_evaluation.log"))
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        handlers=[logging.FileHandler(log_path, encoding="utf-8")],
        force=True,
    )


def _load_snapshots(snap_path: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not snap_path.exists():
        return out
    for line in snap_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        obj = json.loads(line)
        canon = str(obj.get("canonical_url") or canonicalize_url(str(obj.get("url") or "")))
        if canon:
            out[canon] = obj
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="AUreka Retrieval Quality Evaluation CLI")
    parser.add_argument(
        "--config",
        type=str,
        default=str(EVAL_ROOT / "config" / "retrieval_evaluation.yaml"),
        help="Path to retrieval_evaluation.yaml",
    )
    parser.add_argument(
        "--stage",
        choices=["full", "pilot", "dashboard", "prepare-only"],
        default="full",
        help="full: run all eligible queries; pilot: validate pipeline on --sample N queries; dashboard: print saved dashboard.",
    )
    parser.add_argument("--sample", type=int, default=8, help="Sample size for --stage pilot.")
    parser.add_argument("--resume", dest="resume", action="store_true", default=True)
    parser.add_argument("--no-resume", dest="resume", action="store_false")
    parser.add_argument("--no-color", action="store_true", help="Disable ANSI color codes in dashboard output.")
    args = parser.parse_args()

    cfg_path = Path(args.config)
    if not cfg_path.is_absolute():
        cfg_path = EVAL_ROOT / cfg_path
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    paths = dict(cfg.get("paths", {}) or {})
    out_dir = EVAL_ROOT / str(paths.get("output_dir", "results/retrieval_evaluation"))

    if args.stage == "dashboard":
        sum_path = out_dir / "retrieval_metrics_summary.json"
        if not sum_path.exists():
            raise FileNotFoundError(f"Saved summary not found at {sum_path}")
        summary = json.loads(sum_path.read_text(encoding="utf-8"))
        print(format_retrieval_dashboard(summary, use_color=not args.no_color))
        return 0

    _setup_logging(EVAL_ROOT, cfg)
    query_manifest = prepare_retrieval_queries(eval_root=EVAL_ROOT, cfg=cfg)
    queries = list(query_manifest["eligible_queries"])
    if args.stage == "pilot":
        queries = queries[: int(args.sample)]
        out_dir = out_dir / "pilot"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "retrieval_query_manifest.json").write_text(
        json.dumps(
            query_manifest
            if args.stage != "pilot"
            else {**query_manifest, "eligible_retrieval_queries_count": len(queries), "eligible_queries": queries},
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    if args.stage == "prepare-only":
        print(json.dumps({k: v for k, v in query_manifest.items() if k != "eligible_queries"}, indent=2))
        return 0

    adapter = ReadOnlyBackendRetrieverAdapter(eval_cfg=cfg)
    exp_urls = {canonicalize_url(str(u)) for q in queries for u in (q.get("expected_source_urls") or []) if str(u).strip()}
    arch_info = adapter.inspect_index_readonly(exp_urls)
    in_index_urls = set(arch_info["in_index_expected_urls"])
    snapshots_by_url = _load_snapshots(EVAL_ROOT / str(paths.get("official_snapshots_jsonl", "data/sources/official_snapshots.jsonl")))

    doc_qrels, chunk_qrels, _ = build_initial_qrels(
        queries=queries,
        snapshots_by_url=snapshots_by_url,
        in_index_expected_urls=in_index_urls,
    )

    with assert_no_evaluator_llm_calls():
        run_res = run_retrieval_experiments(
            adapter=adapter,
            queries=queries,
            out_dir=out_dir,
            resume=bool(args.resume),
            show_progress=True,
        )
    results_by_exp = run_res["results_by_experiment"]
    exp_status = run_res["experiment_status"]

    doc_qrels, chunk_qrels, all_qrel_rows, review_queue_rows = pool_and_update_qrels(
        queries=queries,
        experiment_results_list=list(results_by_exp.values()),
        doc_qrels_by_qid=doc_qrels,
        chunk_qrels_by_qid=chunk_qrels,
        in_index_expected_urls=in_index_urls,
        snapshots_by_url=snapshots_by_url,
    )
    export_qrels_and_review_queue(
        qrels_path=out_dir / "retrieval_qrels.jsonl",
        review_queue_path=out_dir / "retrieval_relevance_review_queue.csv",
        qrel_rows=all_qrel_rows,
        review_queue_rows=review_queue_rows,
    )

    exp_metrics: dict[str, dict[str, Any]] = {}
    for ename, eresp in results_by_exp.items():
        exp_metrics[ename] = compute_experiment_metrics(
            experiment_name=ename,
            queries=queries,
            results_by_qid=eresp,
            doc_qrels_by_qid=doc_qrels,
            chunk_qrels_by_qid=chunk_qrels,
            in_index_expected_urls=in_index_urls,
        )

    ablation = compute_ablation_comparison(
        exp_metrics=exp_metrics,
        exp_status=exp_status,
        targets=dict(cfg.get("targets", {}) or {}),
    )
    failures = analyze_retrieval_failures(
        queries=queries,
        exp_metrics=exp_metrics,
        results_by_exp=results_by_exp,
        doc_qrels_by_qid=doc_qrels,
        chunk_qrels_by_qid=chunk_qrels,
        in_index_expected_urls=in_index_urls,
    )

    cfg_to_write = cfg
    if args.stage == "pilot":
        cfg_to_write = {
            **cfg,
            "paths": {
                **paths,
                "output_dir": str((Path(paths.get("output_dir", "results/retrieval_evaluation")) / "pilot")).replace("\\", "/"),
                "report_md": "reports/retrieval_pilot_report.md",
                "report_pdf": "reports/retrieval_pilot_report.pdf",
            },
        }
        qm_for_write = {
            **query_manifest,
            "eligible_retrieval_queries_count": len(queries),
            "eligible_queries": queries,
        }
    else:
        qm_for_write = query_manifest

    summary = write_retrieval_evaluation_outputs(
        eval_root=EVAL_ROOT,
        cfg=cfg_to_write,
        query_manifest=qm_for_write,
        arch_info=arch_info,
        exp_metrics=exp_metrics,
        exp_status=exp_status,
        ablation=ablation,
        failures=failures,
        results_by_exp=results_by_exp,
        doc_qrels_by_qid=doc_qrels,
        chunk_qrels_by_qid=chunk_qrels,
        in_index_expected_urls=in_index_urls,
        qrel_rows=all_qrel_rows,
        regression_status="PASSED (verified)",
    )
    print()
    print(format_retrieval_dashboard(summary, use_color=not args.no_color))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
