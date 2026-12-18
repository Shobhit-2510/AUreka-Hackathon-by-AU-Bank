"""CLI Entry Point for Phase 6A — RAG Evaluation Framework and Baseline Accuracy Measurement."""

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

from metrics.aggregate_metrics import compare_baselines
from metrics.evaluator import Phase6Evaluator


def _configure_logging(log_file: Path) -> None:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
        force=True,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="AUreka Phase 6A — Offline/Judge-Assisted RAG Evaluation Baseline Runner"
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=EVAL_ROOT / "config" / "evaluation.yaml",
        help="Path to evaluation.yaml configuration.",
    )
    parser.add_argument(
        "--baseline",
        type=str,
        default="v1",
        help="Baseline snapshot identifier (e.g. 'v1' before fixes, 'v2' after fixes).",
    )
    parser.add_argument(
        "--responses",
        type=Path,
        default=None,
        help="Optional override JSONL path of saved responses to evaluate (default: smoke_test_responses.jsonl).",
    )
    parser.add_argument(
        "--pilot",
        type=int,
        default=None,
        help="Run LLM judge on only N uncached substantive responses as a pilot before full run.",
    )
    parser.add_argument(
        "--skip-judge",
        action="store_true",
        help="Run deterministic, citation, hallucination, and operational evaluation without invoking Gemini judge.",
    )
    parser.add_argument(
        "--compare",
        nargs=2,
        metavar=("BASELINE_A", "BASELINE_B"),
        default=None,
        help="Compare two saved baseline archives (e.g. --compare v1 v2).",
    )
    return parser.parse_args()


def print_powershell_summary(summary: dict[str, Any]) -> None:
    out = summary["primary_outcomes"]
    e2e = summary["end_to_end_rates_all_cases"]
    sub = summary["substantive_response_rates"]
    aq = summary["answer_quality_metrics"]
    cit = summary["grounding_and_citation_metrics"]
    op = summary["operational_metrics"]
    cov = summary["scoring_coverage"]
    ret = summary["retrieval_metrics"]
    judge = summary["judge_telemetry_and_cost"]

    print("\n=== AUreka Phase 6 Baseline Evaluation Summary ===")
    print(f"Baseline ID                : {summary['baseline_id']} (Run: {summary['source_run_id']})")
    print(f"Ground Truth Status        : {summary['ground_truth_status']} (human_verified={summary['human_verified_cases']})")
    print(f"Deterministic Coverage     : {cov['deterministic_evaluated_cases']}/{cov['total_smoke_cases']}")
    print(f"LLM Judge Coverage         : {cov['judge_evaluated_substantive_cases']}/{cov['substantive_responses_total']} ({cov['judge_authorization_status']})")
    if cov.get("judge_authorization_blocker"):
        print(f"Judge Permission Notice    : {cov['judge_authorization_blocker']}")
    print("--------------------------------------------------")
    print(f"Overall Strict Correctness : {e2e['strict_fully_correct_rate']} (denominator={e2e['denominator']})")
    print(f"Substantive Correctness    : {sub['fully_correct_rate_among_substantive']} (denominator={sub['denominator']})")
    print(f"Fully Correct Answers      : {out['FULLY_CORRECT']}")
    print(f"Partially Correct Answers  : {out['PARTIALLY_CORRECT']}")
    print(f"Incorrect Answers          : {out['INCORRECT']}")
    print(f"Unexpected Abstentions     : {out['UNEXPECTED_ABSTENTION']}")
    print(f"Server Errors (API_ERROR)  : {out['API_ERROR']}")
    print(f"Review Required (Unjudged) : {out['REVIEW_REQUIRED']}")
    print("--------------------------------------------------")
    print(f"Completeness (All / Sub)   : {aq['mean_answer_completeness_all']} / {aq['mean_answer_completeness_substantive']}")
    print(f"Citation Validity (All/Sub): {cit['mean_citation_validity_all']} / {cit['mean_citation_validity_substantive']}")
    print(f"Citation Support (Sub)     : {cit['mean_citation_evidence_support_substantive']}")
    print(f"Valid Citations (Exact/Alt): {cit['exact_expected_url_match_count']} / {cit['valid_alternative_official_citation_count']} (rate={cit['effective_valid_citation_rate_substantive']})")
    print(f"Hallucination Rate (All/Sub): {aq['hallucination_rate_all']} / {aq['hallucination_rate_substantive']} (count={aq['hallucination_count']})")
    print(f"Latency Mean / P50 / P95   : {op['mean_latency_ms']} / {op['median_latency_ms']} / {op['p95_latency_ms']} ms")
    print(f"Retrieval Metrics          : {ret['status']} (Precision@K/Recall@K/HitRate/MRR/NDCG = NOT_MEASURABLE)")
    print(f"Judge Calls / Est Cost USD : {judge.get('api_request_count')} / ${judge.get('estimated_cost_usd')}")
    print("\nCategory Breakdown:")
    for row in summary["category_breakdown"]:
        print(
            f"  - {row['primary_category']:<36} n={row['total_questions']:<2} sub={row['substantive_count']:<2} "
            f"full={row['fully_correct']} part={row['partially_correct']} inc={row['incorrect']} "
            f"abs={row['unexpected_abstention']} err={row['api_error']} rev={row['review_required']} "
            f"comp={row['mean_completeness_substantive']}"
        )


def main() -> int:
    args = parse_args()
    with args.config.open("r", encoding="utf-8") as fh:
        eval_cfg = yaml.safe_load(fh) or {}

    log_rel = str(eval_cfg.get("paths", {}).get("log_file", "logs/phase6_evaluation.log"))
    _configure_logging(EVAL_ROOT / log_rel)

    if args.compare:
        comp = compare_baselines(EVAL_ROOT, eval_cfg, args.compare[0], args.compare[1])
        print(json.dumps(comp, indent=2))
        return 0

    evaluator = Phase6Evaluator(EVAL_ROOT, eval_cfg)
    summary = evaluator.evaluate_saved_responses(
        baseline_id=args.baseline,
        responses_path_override=args.responses,
        run_judge=not args.skip_judge,
        judge_pilot_only=args.pilot,
    )
    print_powershell_summary(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
