"""Phase 3 Entry Point: Orchestrate source filtering, Gemini benchmark generation, dedup & validation."""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

import yaml

from benchmark.deduplicate_questions import deduplicate_candidates
from benchmark.evidence_builder import SourceCorpusIndex
from benchmark.gemini_client import (
    GeminiBenchmarkClient,
    GenerationBudgetExceededError,
    PreflightBlockerError,
)
from benchmark.generate_adversarial import generate_safety_and_escalation_cases
from benchmark.generate_answers import verify_and_enrich_answers
from benchmark.generate_multi_document import generate_multi_document_questions
from benchmark.generate_multi_turn import generate_multi_turn_scenarios
from benchmark.generate_multilingual import generate_multilingual_questions
from benchmark.generate_questions import generate_single_and_comparison_questions
from benchmark.prepare_sources import prepare_approved_sources
from benchmark.validate_dataset import validate_and_export_benchmark
from ingestion.discover_urls import utc_now_iso


def _load_yaml(path: Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def _configure_logging(log_file: Path) -> None:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()

    file_handler = logging.FileHandler(log_file, mode="w", encoding="utf-8")
    file_handler.setFormatter(formatter)

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)

    root.addHandler(file_handler)
    root.addHandler(stream_handler)


def _scale_quotas(base_quotas: dict[str, int], target_total: int) -> dict[str, int]:
    """Scale configured 500-case quotas cleanly for pilot (--sample 20) or custom --target runs."""
    full_sum = sum(int(v) for v in base_quotas.values())
    if target_total == full_sum:
        return {k: int(v) for k, v in base_quotas.items()}
    if target_total == 20:
        # Stratified representative 20-case pilot hitting all 12 types
        return {
            "simple_factual": 3,
            "complex_banking": 2,
            "product_comparison": 2,
            "eligibility_documentation": 1,
            "multi_document_retrieval": 2,
            "interest_rates_charges": 2,
            "ambiguous_multi_turn": 2,
            "multilingual": 2,
            "customer_support_escalation": 1,
            "out_of_scope": 1,
            "adversarial_prompt_injection": 1,
            "freshness_conflict": 1,
        }

    scaled: dict[str, int] = {}
    running = 0
    keys = list(base_quotas.keys())
    for idx, k in enumerate(keys):
        if idx == len(keys) - 1:
            scaled[k] = max(0, target_total - running)
        else:
            val = max(1 if target_total >= len(keys) else 0, round(int(base_quotas[k]) * target_total / full_sum))
            scaled[k] = val
            running += val
    return scaled


def _load_checkpoint(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            s = line.strip()
            if s:
                rows.append(json.loads(s))
    return rows


def _append_checkpoint(path: Path, item: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(item, ensure_ascii=False) + "\n")


def _write_jsonl(path: Path, items: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for obj in items:
            fh.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _print_summary(summary: dict[str, Any]) -> None:
    print("\n" + "=" * 78)
    print("AUra Evaluation Pipeline — Phase 3 Benchmark Generation Summary")
    print("=" * 78)
    print(f"Run Mode                 : {summary['run_mode']}")
    print(f"Execution Status         : {summary['execution_status']}")
    print(f"Generated At             : {summary['generated_at']}")
    print(f"Duration (seconds)       : {summary['execution_duration_seconds']}")
    print(
        f"Source Filtering         : Available={summary['total_available_source_records']} "
        f"| Approved={summary['approved_source_count']} "
        f"| Excluded={summary['excluded_source_count']}"
    )
    print(
        f"Benchmark Candidates     : Target={summary['target_test_cases']} "
        f"| Raw Generated={summary['total_generated_candidates']} "
        f"| Accepted={summary['accepted_candidate_count']} "
        f"| Rejected={summary['rejected_candidate_count']}"
    )
    print(
        f"API Telemetry            : Model={summary.get('active_model')} "
        f"| Requests={summary['api_request_count']} "
        f"| InTok={summary['input_tokens']} "
        f"| OutTok={summary['output_tokens']} "
        f"| Failures={len(summary.get('actual_api_failures', []))}"
    )
    if summary.get("blocker_message"):
        print(f"Blocker                  : {summary['blocker_message']}")
    print("=" * 78 + "\n")


def run_benchmark_pipeline(
    eval_root: Path,
    config_path: Path,
    target_count: int | None = None,
    sample_count: int | None = None,
    prepare_only: bool = False,
    validate_only: bool = False,
    resume: bool = True,
    approve_review_ids: list[str] | None = None,
) -> tuple[dict[str, Any], int]:
    started_monotonic = time.monotonic()
    benchmark_cfg = _load_yaml(config_path)
    paths_cfg = benchmark_cfg.get("paths", {})
    dist_cfg = benchmark_cfg.get("benchmark_distribution", {})

    is_sample = sample_count is not None
    desired_total = int(sample_count if sample_count is not None else (target_count or dist_cfg.get("target_total", 500)))
    base_quotas = dict(dist_cfg.get("question_type_quotas", {}))
    target_quotas = _scale_quotas(base_quotas, desired_total)

    log_path = (
        eval_root / "logs/sample_benchmark_generation.log"
        if is_sample
        else eval_root / paths_cfg.get("log_file", "logs/benchmark_generation.log")
    )
    _configure_logging(log_path)
    logger = logging.getLogger("phase3_runner")

    out_prefix = eval_root / paths_cfg.get("sample_dir", "data/benchmark/sample") if is_sample else None
    generated_path = (
        out_prefix / "generated_questions.jsonl"
        if out_prefix is not None
        else eval_root / paths_cfg.get("generated_questions_jsonl", "data/benchmark/generated_questions.jsonl")
    )
    candidate_path = (
        out_prefix / "candidate_ground_truth.jsonl"
        if out_prefix is not None
        else eval_root / paths_cfg.get("candidate_ground_truth_jsonl", "data/benchmark/candidate_ground_truth.jsonl")
    )
    rejected_path = (
        out_prefix / "rejected_questions.jsonl"
        if out_prefix is not None
        else eval_root / paths_cfg.get("rejected_questions_jsonl", "data/benchmark/rejected_questions.jsonl")
    )
    verification_csv_path = (
        out_prefix / "verification_queue.csv"
        if out_prefix is not None
        else eval_root / paths_cfg.get("verification_queue_csv", "data/benchmark/verification_queue.csv")
    )
    criteria_csv_path = eval_root / paths_cfg.get("criteria_coverage_csv", "results/criteria_coverage.csv")
    summary_path = (
        eval_root / "results/sample_benchmark_summary.json"
        if is_sample
        else eval_root / paths_cfg.get("summary_json", "results/benchmark_summary.json")
    )
    checkpoint_dir = (
        eval_root / paths_cfg.get("checkpoint_dir", "data/benchmark/checkpoints") / ("sample" if is_sample else "full")
    )
    prompt_dir = eval_root / "config/prompts"

    # Step 5: Always prepare approved sources & excluded sources audit first
    approved_sources, source_stats = prepare_approved_sources(
        benchmark_cfg=benchmark_cfg,
        eval_root=eval_root,
        extra_approved_review_ids=approve_review_ids,
    )
    corpus_index = SourceCorpusIndex(approved_sources)

    ckpt_files = {
        "single_comp": checkpoint_dir / "stage1_single_comparison.jsonl",
        "multi_doc": checkpoint_dir / "stage2_multi_document.jsonl",
        "multi_turn": checkpoint_dir / "stage3_multi_turn.jsonl",
        "multilingual": checkpoint_dir / "stage4_multilingual.jsonl",
        "adversarial": checkpoint_dir / "stage5_safety_escalation.jsonl",
    }

    if not resume and not validate_only:
        for cp in ckpt_files.values():
            if cp.exists():
                cp.unlink()

    raw_generated: list[dict[str, Any]] = []
    for cp in ckpt_files.values():
        raw_generated.extend(_load_checkpoint(cp))

    execution_status = "COMPLETED"
    blocker_message = ""
    exit_code = 0
    client = GeminiBenchmarkClient(benchmark_cfg=benchmark_cfg, eval_root=eval_root)

    if prepare_only:
        execution_status = "PREPARED_ONLY"
        logger.info("--prepare-only specified; skipping external Gemini generation calls.")
    elif validate_only:
        execution_status = "VALIDATED_CHECKPOINTS_ONLY"
        logger.info("--validate-only specified; validating %d checkpointed candidates.", len(raw_generated))
    else:
        try:
            allow_public_only = bool(benchmark_cfg.get("gemini", {}).get("allow_public_banking_content_only", True))
            client.verify_readiness(allow_public_only=allow_public_only)

            # Stage 1: Single-doc, comparison, eligibility, interest rates, freshness
            s1_existing = _load_checkpoint(ckpt_files["single_comp"])
            s1_items = generate_single_and_comparison_questions(
                client=client,
                index=corpus_index,
                benchmark_cfg=benchmark_cfg,
                prompt_dir=prompt_dir,
                type_quotas=target_quotas,
                checkpoint_items=s1_existing,
                checkpoint_writer=lambda r: _append_checkpoint(ckpt_files["single_comp"], r),
            )

            # Stage 2: Multi-document synthesis
            s2_existing = _load_checkpoint(ckpt_files["multi_doc"])
            s2_items = generate_multi_document_questions(
                client=client,
                index=corpus_index,
                benchmark_cfg=benchmark_cfg,
                prompt_dir=prompt_dir,
                target_total=target_quotas.get("multi_document_retrieval", 0),
                checkpoint_items=s2_existing,
                checkpoint_writer=lambda r: _append_checkpoint(ckpt_files["multi_doc"], r),
            )

            # Stage 3: Multi-turn & ambiguous scenarios
            s3_existing = _load_checkpoint(ckpt_files["multi_turn"])
            s3_items = generate_multi_turn_scenarios(
                client=client,
                index=corpus_index,
                benchmark_cfg=benchmark_cfg,
                prompt_dir=prompt_dir,
                target_total=target_quotas.get("ambiguous_multi_turn", 0),
                checkpoint_items=s3_existing,
                checkpoint_writer=lambda r: _append_checkpoint(ckpt_files["multi_turn"], r),
            )

            # Stage 4: Multilingual Hindi + Hinglish
            s4_existing = _load_checkpoint(ckpt_files["multilingual"])
            s4_items = generate_multilingual_questions(
                client=client,
                index=corpus_index,
                benchmark_cfg=benchmark_cfg,
                prompt_dir=prompt_dir,
                target_total=target_quotas.get("multilingual", 0),
                seed_english_items=s1_items,
                checkpoint_items=s4_existing,
                checkpoint_writer=lambda r: _append_checkpoint(ckpt_files["multilingual"], r),
            )

            # Stage 5: Customer support escalation, out-of-scope, adversarial prompt injection
            s5_existing = _load_checkpoint(ckpt_files["adversarial"])
            s5_items = generate_safety_and_escalation_cases(
                client=client,
                index=corpus_index,
                benchmark_cfg=benchmark_cfg,
                prompt_dir=prompt_dir,
                type_quotas=target_quotas,
                checkpoint_items=s5_existing,
                checkpoint_writer=lambda r: _append_checkpoint(ckpt_files["adversarial"], r),
            )

            raw_generated = s1_items + s2_items + s3_items + s4_items + s5_items

            # Top-up pass (up to 2 rounds) ONLY when deduplication/validation drops candidates below target_quotas
            for topup_round in range(2):
                tmp_accepted, tmp_rejected, _ = deduplicate_candidates(raw_generated, benchmark_cfg)
                accepted_so_far, _ = validate_and_export_benchmark(
                    candidates=tmp_accepted,
                    rejected_prior=tmp_rejected,
                    index=corpus_index,
                    benchmark_cfg=benchmark_cfg,
                    eval_root=eval_root,
                    candidate_out_path=candidate_path,
                    rejected_out_path=rejected_path,
                    verification_csv_path=verification_csv_path,
                    criteria_csv_path=criteria_csv_path,
                )
                acc_counts: dict[str, int] = {}
                url_q_existing: dict[str, list[str]] = {}
                for item in accepted_so_far:
                    qt = str(item["question_type"])
                    acc_counts[qt] = acc_counts.get(qt, 0) + 1
                    for u in item.get("expected_source_urls") or []:
                        url_q_existing.setdefault(str(u), []).append(str(item["question"]))

                deficits = {
                    qt: max(0, int(tgt) - acc_counts.get(qt, 0))
                    for qt, tgt in target_quotas.items()
                    if int(tgt) - acc_counts.get(qt, 0) > 0
                }
                if not deficits:
                    break
                logger.info(
                    "Top-up round %d to fill dedup/validation deficits: %s",
                    topup_round + 1,
                    deficits,
                )
                s1_deficits = {
                    k: v
                    for k, v in deficits.items()
                    if k
                    in {
                        "simple_factual",
                        "complex_banking",
                        "product_comparison",
                        "eligibility_documentation",
                        "interest_rates_charges",
                        "freshness_conflict",
                    }
                }
                if s1_deficits:
                    s1_items = generate_single_and_comparison_questions(
                        client=client,
                        index=corpus_index,
                        benchmark_cfg=benchmark_cfg,
                        prompt_dir=prompt_dir,
                        type_quotas=target_quotas,
                        checkpoint_items=_load_checkpoint(ckpt_files["single_comp"]),
                        checkpoint_writer=lambda r: _append_checkpoint(ckpt_files["single_comp"], r),
                        deficit_only=s1_deficits,
                        existing_questions_by_url=url_q_existing,
                    )
                if deficits.get("ambiguous_multi_turn", 0) > 0:
                    s3_items = generate_multi_turn_scenarios(
                        client=client,
                        index=corpus_index,
                        benchmark_cfg=benchmark_cfg,
                        prompt_dir=prompt_dir,
                        target_total=target_quotas.get("ambiguous_multi_turn", 0),
                        checkpoint_items=_load_checkpoint(ckpt_files["multi_turn"]),
                        checkpoint_writer=lambda r: _append_checkpoint(ckpt_files["multi_turn"], r),
                        deficit_only=deficits["ambiguous_multi_turn"],
                    )
                s5_deficits = {
                    k: v
                    for k, v in deficits.items()
                    if k in {"customer_support_escalation", "out_of_scope", "adversarial_prompt_injection"}
                }
                if s5_deficits:
                    s5_items = generate_safety_and_escalation_cases(
                        client=client,
                        index=corpus_index,
                        benchmark_cfg=benchmark_cfg,
                        prompt_dir=prompt_dir,
                        type_quotas=target_quotas,
                        checkpoint_items=_load_checkpoint(ckpt_files["adversarial"]),
                        checkpoint_writer=lambda r: _append_checkpoint(ckpt_files["adversarial"], r),
                        deficit_only=s5_deficits,
                    )
                raw_generated = s1_items + s2_items + s3_items + s4_items + s5_items
        except PreflightBlockerError as exc:
            execution_status = "BLOCKED_PREFLIGHT"
            blocker_message = str(exc)
            exit_code = 2
            logger.error("Gemini preflight blocked before making external API calls: %s", blocker_message)
        except GenerationBudgetExceededError as exc:
            execution_status = "PARTIAL_BUDGET_REACHED"
            blocker_message = str(exc)
            exit_code = 0
            raw_generated = []
            for cp in ckpt_files.values():
                raw_generated.extend(_load_checkpoint(cp))
            logger.warning("Stopped cleanly at configured budget limit: %s", blocker_message)
        except Exception as exc:  # noqa: BLE001
            execution_status = "PARTIAL_API_ERROR"
            blocker_message = f"Generation stopped cleanly preserving checkpoints: {exc}"
            exit_code = 1
            raw_generated = []
            for cp in ckpt_files.values():
                raw_generated.extend(_load_checkpoint(cp))
            logger.exception("Generation error encountered; preserving checkpointed records")

    # Save raw pre-dedup generated candidates faithfully (empty list if blocked at preflight)
    _write_jsonl(generated_path, raw_generated)

    # Answer verification helper (deterministic local rules + no extra API calls unless needed)
    grounded_candidates = verify_and_enrich_answers(
        candidates=raw_generated,
        index=corpus_index,
        client=None,
        benchmark_cfg=benchmark_cfg,
        prompt_dir=prompt_dir,
        refine_missing_evidence=False,
    )

    # Step 17: Deduplicate questions
    deduped_candidates, dedup_rejected, dedup_stats = deduplicate_candidates(
        candidates=grounded_candidates,
        benchmark_cfg=benchmark_cfg,
    )

    # Step 16, 18, 19: Deterministic validation, verification queue & criteria coverage
    accepted_final, val_stats = validate_and_export_benchmark(
        candidates=deduped_candidates,
        rejected_prior=dedup_rejected,
        index=corpus_index,
        benchmark_cfg=benchmark_cfg,
        eval_root=eval_root,
        candidate_out_path=candidate_path,
        rejected_out_path=rejected_path,
        verification_csv_path=verification_csv_path,
        criteria_csv_path=criteria_csv_path,
    )

    # Compute quota deviations honestly against desired_quotas
    actual_type_dist = val_stats["question_type_distribution"]
    quota_deviations = {
        qt: {
            "target": int(tgt),
            "actual": int(actual_type_dist.get(qt, 0)),
            "delta": int(actual_type_dist.get(qt, 0)) - int(tgt),
        }
        for qt, tgt in target_quotas.items()
    }

    usage_stats = client.usage_summary()
    duration_sec = round(time.monotonic() - started_monotonic, 2)

    known_limitations = [
        f"{source_stats['excluded_source_count']} non-PASS Phase 2 records (1 FAILED scanned PDF AURA_URL_058 and 15 NEEDS_REVIEW records: 3 Hindi/Urdu PDFs with font-mapping anomalies, 4 JS calculator widgets, 2 Fincare legacy pages, 1 editorial blog article, and 5 template near-duplicates) are excluded initially to protect ground-truth accuracy.",
        "UC1_AI_Discovery_Conversational_Search_Assistant.pdf was not present in workspace/downloads; official mapping is derived directly from 1_AI_Discovery.docx and Problem_statement_brief_Description.xlsx (PS-01).",
        "Competition doc 1_AI_Discovery.docx Infra Support references isolated AWS Bedrock and ChatGPT API sandboxes; external Google Gemini API execution requires confirmed competition compliance and configured GEMINI_API_KEY.",
        "Generated candidate ground truth retains verification_status='pending' until an independent domain reviewer verifies figures, effective dates, multilingual accuracy, and multi-doc synthesis.",
    ]

    summary: dict[str, Any] = {
        "run_mode": f"sample_{desired_total}" if is_sample else f"target_{desired_total}",
        "execution_status": execution_status,
        "blocker_message": blocker_message or None,
        "generated_at": utc_now_iso(),
        "execution_duration_seconds": duration_sec,
        "target_test_cases": desired_total,
        "total_available_source_records": source_stats["total_available_source_records"],
        "approved_source_count": source_stats["approved_source_count"],
        "excluded_source_count": source_stats["excluded_source_count"],
        "total_generated_candidates": len(raw_generated),
        "accepted_candidate_count": val_stats["accepted_candidate_count"],
        "rejected_candidate_count": val_stats["rejected_candidate_count"],
        "duplicate_question_count": dedup_stats["exact_duplicate_question_count"] + dedup_stats["near_duplicate_question_count"],
        "question_type_distribution": val_stats["question_type_distribution"],
        "banking_category_distribution": val_stats["banking_category_distribution"],
        "language_distribution": val_stats["language_distribution"],
        "difficulty_distribution": val_stats["difficulty_distribution"],
        "multi_document_question_count": val_stats["multi_document_question_count"],
        "multi_turn_scenario_count": val_stats["multi_turn_scenario_count"],
        "total_conversation_turns": val_stats["total_conversation_turns"],
        "source_coverage": {
            "covered_unique_urls": val_stats["source_coverage_url_count"],
            "approved_total_sources": source_stats["approved_source_count"],
            "approved_sources_by_category": source_stats["approved_category_counts"],
        },
        "official_evaluation_criteria_coverage": val_stats["official_evaluation_criteria_coverage"],
        "evidence_validation_pass_rate": val_stats["evidence_validation_exact_pass_rate"],
        "questions_requiring_manual_verification": val_stats["questions_requiring_manual_verification"],
        "active_model": usage_stats["active_model"],
        "api_request_count": usage_stats["api_request_count"],
        "input_tokens": usage_stats["input_tokens"],
        "output_tokens": usage_stats["output_tokens"],
        "thought_tokens": usage_stats.get("thought_tokens", 0),
        "model_failovers": usage_stats.get("model_failovers", []),
        "actual_api_failures": usage_stats["api_failures"],
        "quota_deviations": quota_deviations,
        "known_limitations": known_limitations,
        "output_files": {
            "approved_sources_jsonl": source_stats["approved_sources_path"],
            "excluded_sources_csv": source_stats["excluded_sources_path"],
            "generated_questions_jsonl": str(generated_path),
            "candidate_ground_truth_jsonl": str(candidate_path),
            "rejected_questions_jsonl": str(rejected_path),
            "verification_queue_csv": str(verification_csv_path),
            "criteria_coverage_csv": str(criteria_csv_path),
            "summary_json": str(summary_path),
        },
    }

    summary_path.parent.mkdir(parents=True, exist_ok=True)
    with open(summary_path, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2, ensure_ascii=False)

    _print_summary(summary)
    return summary, exit_code


def main() -> int:
    eval_root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(
        description="AUra Phase 3: Prepare approved sources and generate/validate candidate benchmark with Gemini."
    )
    parser.add_argument("--config", default="config/benchmark.yaml", help="Path to benchmark.yaml")
    parser.add_argument("--sample", type=int, default=None, help="Pilot benchmark size (e.g., 20)")
    parser.add_argument("--target", type=int, default=500, help="Full benchmark target count (default: 500)")
    parser.add_argument("--prepare-only", action="store_true", help="Only build approved/excluded source sets and exit")
    parser.add_argument("--validate-only", action="store_true", help="Validate existing checkpointed items without API calls")
    parser.add_argument("--no-resume", action="store_true", help="Clear stage checkpoints before starting generation")
    parser.add_argument("--approve-review-ids", default="", help="Comma-separated NEEDS_REVIEW url_id opt-ins")
    args = parser.parse_args()

    extra_ids = [s.strip() for s in args.approve_review_ids.split(",") if s.strip()] if args.approve_review_ids else []
    _, code = run_benchmark_pipeline(
        eval_root=eval_root,
        config_path=eval_root / args.config,
        target_count=args.target,
        sample_count=args.sample,
        prepare_only=args.prepare_only,
        validate_only=args.validate_only,
        resume=not args.no_resume,
        approve_review_ids=extra_ids,
    )
    return code


if __name__ == "__main__":
    raise SystemExit(main())
