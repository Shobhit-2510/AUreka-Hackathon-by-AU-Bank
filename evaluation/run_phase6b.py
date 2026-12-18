"""CLI entry point for AUreka Phase 6B — Target-Based RAG Evaluation."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import yaml

EVAL_ROOT = Path(__file__).resolve().parent
if str(EVAL_ROOT) not in sys.path:
    sys.path.insert(0, str(EVAL_ROOT))

from metrics.phase6b.aggregate import run_phase6b_evaluation  # noqa: E402
from metrics.phase6b.claim_extraction import extract_atomic_factual_claims  # noqa: E402
from metrics.phase6b.readiness import run_stage_a_readiness  # noqa: E402
from verification.verify_benchmark import load_jsonl  # noqa: E402


def _estimate_judge_workload(eval_root: Path, cfg: dict[str, Any], qids_filter: list[str] | None) -> dict[str, Any]:
    paths = dict(cfg.get("paths", {}) or {})
    resp_path = eval_root / str(paths.get("smoke_responses_jsonl", "data/responses/smoke_test_responses.jsonl"))
    responses = load_jsonl(resp_path)
    if qids_filter:
        fset = set(qids_filter)
        responses = [r for r in responses if str(r.get("question_id")) in fset]

    substantive = [
        r
        for r in responses
        if str(r.get("response_status") or "").lower() == "success"
        and not (bool(r.get("is_abstained")) or str(r.get("raw_backend_status") or "").lower() == "abstained")
        and str(r.get("actual_answer") or "").strip()
    ]
    total_claims = sum(len(extract_atomic_factual_claims(str(r.get("actual_answer") or ""))) for r in substantive)
    # Approximate prompt+evidence input ~2,600 tokens & structured claim output ~450 tokens per substantive question
    est_in_tokens = len(substantive) * 2600
    est_out_tokens = len(substantive) * 450
    llm_cfg = dict(cfg.get("llm_judge", {}) or {})
    in_rate = float(llm_cfg.get("estimated_cost_per_1m_input_usd", 0.10))
    out_rate = float(llm_cfg.get("estimated_cost_per_1m_output_usd", 0.40))
    est_cost = round((est_in_tokens / 1_000_000.0) * in_rate + (est_out_tokens / 1_000_000.0) * out_rate, 6)
    return {
        "questions_in_scope": len(responses),
        "substantive_judge_calls_required": len(substantive),
        "non_substantive_skipped_no_llm_call": len(responses) - len(substantive),
        "extracted_factual_claims": total_claims,
        "estimated_input_tokens": est_in_tokens,
        "estimated_output_tokens": est_out_tokens,
        "estimated_total_tokens": est_in_tokens + est_out_tokens,
        "estimated_cost_usd": est_cost,
        "rubric_version": cfg.get("rubric_version", "phase6b_claim_rubric_v1.0"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="AUreka Phase 6B Target-Based RAG Evaluation CLI")
    parser.add_argument(
        "--config",
        type=str,
        default=str(EVAL_ROOT / "config" / "phase6b_evaluation.yaml"),
        help="Path to phase6b_evaluation.yaml configuration file.",
    )
    parser.add_argument(
        "--stage",
        choices=["readiness", "pilot", "full"],
        default="readiness",
        help="Execution stage: readiness (Stage A, 0 LLM calls), pilot (Stage C, 5 representative cases), or full (Stage D, all 50 smoke cases).",
    )
    parser.add_argument(
        "--skip-judge",
        action="store_true",
        help="Run offline without external Gemini claim-judge API calls (leaves unjudged semantic claims honestly UNVERIFIABLE).",
    )
    parser.add_argument(
        "--estimate-only",
        action="store_true",
        help="Print judge call & token estimate for Stage C / Stage D without making external API calls.",
    )
    args = parser.parse_args()

    cfg_path = Path(args.config)
    if not cfg_path.is_absolute():
        cfg_path = EVAL_ROOT / cfg_path
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))

    if args.stage == "readiness":
        readiness = run_stage_a_readiness(EVAL_ROOT, cfg)
        pilot_qids = list((cfg.get("llm_judge") or {}).get("pilot_question_ids") or [])
        est_pilot = _estimate_judge_workload(EVAL_ROOT, cfg, pilot_qids)
        est_full = _estimate_judge_workload(EVAL_ROOT, cfg, None)
        print("Phase 6B Stage A Readiness Inspection Completed (0 external LLM calls)")
        print(f"Alignment Valid            : {readiness['dataset_alignment']['alignment_valid']}")
        print(f"Smoke / Response Match     : {readiness['dataset_alignment']['smoke_questions_count']} / {readiness['dataset_alignment']['saved_responses_count']}")
        print(f"Dataset Version Match      : {readiness['dataset_alignment']['dataset_version_match']} ({readiness['dataset_alignment']['manifest_dataset_version']})")
        print(f"Baseline V1 Strict Acc (%) : {round(float(readiness['baseline_v1_preserved']['strict_fully_correct_rate'] or 0.0) * 100.0, 2)}% (PRESERVED)")
        print(f"Languages                  : {readiness['dataset_alignment']['language_distribution']}")
        print(f"Retrieval Traces Available : {readiness['retrieval_readiness']['field_population_counts']}")
        print(f"RAGAS Installed            : {readiness['environment']['ragas_packages_installed']} (Python {readiness['environment']['python_version']})")
        print(f"Pilot Judge Estimate (N=5) : {est_pilot['substantive_judge_calls_required']} API calls, {est_pilot['extracted_factual_claims']} claims, ~{est_pilot['estimated_total_tokens']} tokens (~${est_pilot['estimated_cost_usd']})")
        print(f"Full Judge Estimate (N=50) : {est_full['substantive_judge_calls_required']} API calls, {est_full['extracted_factual_claims']} claims, ~{est_full['estimated_total_tokens']} tokens (~${est_full['estimated_cost_usd']})")
        return 0

    pilot_qids = list((cfg.get("llm_judge") or {}).get("pilot_question_ids") or []) if args.stage == "pilot" else None

    if args.estimate_only:
        print(json.dumps(_estimate_judge_workload(EVAL_ROOT, cfg, pilot_qids), indent=2))
        return 0

    out_dir_override = (EVAL_ROOT / str((cfg.get("paths") or {}).get("output_dir", "results/phase6b")) / "pilot") if args.stage == "pilot" else None

    summary = run_phase6b_evaluation(
        eval_root=EVAL_ROOT,
        cfg=cfg,
        question_ids_filter=pilot_qids,
        allow_external_calls=not args.skip_judge,
        stage_label=f"{args.stage}{'_offline' if args.skip_judge else ''}",
        output_dir_override=out_dir_override,
    )
    print(f"Phase 6B Evaluation ({summary['stage']}) Completed")
    print(f"Total Questions            : {summary['total_questions']}")
    print(f"Baseline V1 Preserved      : {summary['baseline_v1_preserved']}")
    print(f"Provisional Strict Acc (%) : {summary['metrics']['answer_correctness']['provisional_automated_strict_correctness_pct']}%")
    print(f"Citation Accuracy (%)      : {summary['metrics']['citation_and_source_accuracy']['citation_source_accuracy_pct']}%")
    print(f"Completeness Mean (%)      : {summary['metrics']['answer_completeness']['mean_completeness_all_50_pct']}%")
    print(f"Unsupported Claim Rate (%) : {summary['metrics']['unsupported_claim_rate']['unsupported_claim_rate_pct']}%")
    print(f"Latency P50 / P95 (s)      : {summary['metrics']['response_latency']['p50_latency_seconds']}s / {summary['metrics']['response_latency']['p95_latency_seconds']}s")
    print(f"Judge Requests / Cost USD  : {summary['judge_telemetry']['api_request_count']} / ${summary['judge_telemetry']['estimated_cost_usd']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
