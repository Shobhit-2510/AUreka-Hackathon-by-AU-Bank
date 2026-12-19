"""AUreka — Final 100-Test-Case RAG Evaluation Entry Point (Zero Evaluator LLM)."""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import logging
import sys
from pathlib import Path
from typing import Any

import yaml

EVAL_ROOT = Path(__file__).resolve().parent
if str(EVAL_ROOT) not in sys.path:
    sys.path.insert(0, str(EVAL_ROOT))

from ingestion.discover_urls import utc_now_iso  # noqa: E402
from metrics.final_eval.archiver import archive_historical_evaluation  # noqa: E402
from metrics.final_eval.curator import curate_final_100_benchmark  # noqa: E402
from metrics.final_eval.dashboard import format_final_dashboard  # noqa: E402
from metrics.final_eval.evaluator import (  # noqa: E402
    _load_existing_responses_by_qid,
    collect_final_100_live_responses,
    evaluate_final_100_benchmark,
)
from metrics.final_eval.report_writer import write_final_evaluation_outputs  # noqa: E402
from metrics.final_eval.validator import _load_snapshots, validate_final_100_benchmark  # noqa: E402


def _setup_logging(eval_root: Path, cfg: dict[str, Any]) -> None:
    log_rel = str((cfg.get("paths") or {}).get("log_file", "logs/final_evaluation.log"))
    log_path = eval_root / log_rel
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        handlers=[logging.FileHandler(log_path, encoding="utf-8")],
        force=True,
    )


def _load_cases(bench_path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in bench_path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _load_human_reviews(path: Path | None) -> dict[str, dict[str, Any]]:
    if path is None or not path.exists():
        return {}
    out: dict[str, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            qid = str(row.get("question_id") or "").strip()
            if qid:
                out[qid] = dict(row)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="AUreka Final 100-Test-Case RAG Evaluation CLI")
    parser.add_argument(
        "--config",
        type=str,
        default=str(EVAL_ROOT / "config" / "final_evaluation.yaml"),
        help="Path to final_evaluation.yaml configuration.",
    )
    parser.add_argument(
        "--stage",
        choices=["curate", "archive", "validate", "run-all", "evaluate-saved", "dashboard"],
        default="run-all",
        help="Execution stage for the simplified 100-case evaluation workflow.",
    )
    parser.add_argument(
        "--resume",
        dest="resume",
        action="store_true",
        default=True,
        help="Resume interrupted run from data/responses/final_100_responses.jsonl (default: enabled).",
    )
    parser.add_argument(
        "--no-resume",
        dest="resume",
        action="store_false",
        help="Discard partial response checkpoint and run all 100 scenarios fresh.",
    )
    parser.add_argument("--run-id", type=str, default=None, help="Explicit run identifier.")
    parser.add_argument("--human-reviews-csv", type=str, default=None, help="Optional completed human review CSV.")
    args = parser.parse_args()

    cfg_path = Path(args.config)
    if not cfg_path.is_absolute():
        cfg_path = EVAL_ROOT / cfg_path
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))

    if not cfg.get("no_evaluator_llm", True):
        raise ValueError("LLM-as-a-Judge is strictly prohibited (`no_evaluator_llm` must remain true).")

    _setup_logging(EVAL_ROOT, cfg)
    paths = dict(cfg.get("paths", {}) or {})

    if args.stage == "curate":
        manifest = curate_final_100_benchmark(eval_root=EVAL_ROOT, cfg=cfg)
        val = validate_final_100_benchmark(eval_root=EVAL_ROOT, cfg=cfg, verify_frozen_hash=True)
        print(json.dumps({"manifest": manifest, "validation": val}, indent=2, ensure_ascii=False))
        return 0 if val["valid"] else 1

    if args.stage == "archive":
        arch_root = Path(str((cfg.get("archive") or {}).get("external_archive_dir", "C:/Users/HI/Desktop/AUreka-Evaluation-Archive")))
        res = archive_historical_evaluation(eval_root=EVAL_ROOT, archive_root=arch_root, remove_obsolete_active=True)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    if args.stage == "validate":
        val = validate_final_100_benchmark(eval_root=EVAL_ROOT, cfg=cfg, verify_frozen_hash=True)
        print(json.dumps(val, indent=2, ensure_ascii=False))
        return 0 if val["valid"] else 1

    if args.stage == "dashboard":
        summary_path = EVAL_ROOT / str(paths.get("output_dir", "results/final_evaluation")) / "evaluation_summary.json"
        if not summary_path.exists():
            raise FileNotFoundError(f"Evaluation summary not found at {summary_path}")
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        print(format_final_dashboard(summary))
        return 0

    # run-all or evaluate-saved: strictly verify frozen 100-case dataset first
    val = validate_final_100_benchmark(eval_root=EVAL_ROOT, cfg=cfg, verify_frozen_hash=True)
    if not val["valid"]:
        raise ValueError(f"Final 100 benchmark failed validation: {val['errors']}")

    bench_path = EVAL_ROOT / str(paths.get("benchmark_jsonl", "data/benchmark/final_benchmark_100.jsonl"))
    manifest_path = EVAL_ROOT / str(paths.get("benchmark_manifest_json", "data/benchmark/benchmark_manifest.json"))
    snap_path = EVAL_ROOT / str(paths.get("official_snapshots_jsonl", "data/sources/official_snapshots.jsonl"))
    resp_path = EVAL_ROOT / str(paths.get("responses_jsonl", "data/responses/final_100_responses.jsonl"))

    cases = _load_cases(bench_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    dataset_version = str(manifest.get("benchmark_version") or cfg.get("evaluation_version") or "final-100-v1.0")
    run_id = args.run_id or f"final100_{utc_now_iso().replace(':', '').replace('-', '')}"
    human_reviews = _load_human_reviews(Path(args.human_reviews_csv)) if args.human_reviews_csv else {}

    if args.stage == "run-all":
        collection_meta = asyncio.run(
            collect_final_100_live_responses(
                eval_root=EVAL_ROOT,
                cfg=cfg,
                cases=cases,
                dataset_version=dataset_version,
                run_id=run_id,
                resume=bool(args.resume),
                show_progress=True,
            )
        )
    else:
        collection_meta = {
            "collected_at": utc_now_iso(),
            "run_id": run_id,
            "dataset_version": dataset_version,
            "mode": "evaluate-saved",
            "responses_file": str(resp_path),
        }

    responses_by_qid = _load_existing_responses_by_qid(resp_path)
    missing = [str(c["question_id"]) for c in cases if str(c["question_id"]) not in responses_by_qid]
    if missing:
        raise ValueError(f"Cannot compute 100-case metrics: {len(missing)} responses missing (first: {missing[:5]}).")

    snapshots = _load_snapshots(snap_path)
    eval_results = evaluate_final_100_benchmark(
        cases=cases,
        responses_by_qid=responses_by_qid,
        snapshot_by_url=snapshots,
        cfg=cfg,
        human_reviews_by_qid=human_reviews,
    )
    summary = write_final_evaluation_outputs(
        eval_root=EVAL_ROOT,
        cfg=cfg,
        benchmark_manifest=manifest,
        validation_report=val,
        collection_meta=collection_meta,
        eval_results=eval_results,
    )
    print()
    print(format_final_dashboard(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
