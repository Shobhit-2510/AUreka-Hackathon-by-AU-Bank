"""Phase 4 CLI entrypoint: Automated Ground-Truth Verification & Reviewer Gate."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from ingestion.discover_urls import utc_now_iso
from verification.coverage_and_splits import (
    analyze_source_coverage,
    build_split_proposal,
    export_summary_and_report,
)
from verification.verify_benchmark import load_jsonl, run_automated_verification, write_jsonl

LOGGER = logging.getLogger("phase4_verification")


def _configure_logging(log_path: Path) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(log_path, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )


def apply_human_approvals_gate(
    eval_root: Path,
    cfg: dict[str, Any],
    reviewed_csv: Path,
) -> None:
    """
    Create ground_truth.jsonl and final splits ONLY from records explicitly signed off as
    HUMAN_VERIFIED by an independent human reviewer in reviewed_csv.
    """
    if not reviewed_csv.exists():
        raise FileNotFoundError(f"Reviewed approval CSV not found: {reviewed_csv}")

    corrected_path = eval_root / cfg["paths"]["corrected_candidates_jsonl"]
    split_plan_path = eval_root / cfg["paths"]["dataset_split_plan_json"]
    if not corrected_path.exists() or not split_plan_path.exists():
        raise RuntimeError("Run automated verification first to generate corrected_candidates.jsonl and dataset_split_plan.json.")

    df = pd.read_csv(reviewed_csv).fillna("")
    approvals: dict[str, dict[str, str]] = {}
    for _, row in df.iterrows():
        qid = str(row.get("question_id") or "").strip()
        decision = str(row.get("human_decision") or "").strip().upper()
        reviewer = str(row.get("reviewer_name") or "").strip()
        if qid and decision == "HUMAN_VERIFIED" and reviewer:
            approvals[qid] = {
                "human_decision": "HUMAN_VERIFIED",
                "reviewer_name": reviewer,
                "reviewed_at": str(row.get("reviewed_at") or utc_now_iso()),
                "reviewer_notes": str(row.get("reviewer_notes") or ""),
            }

    if not approvals:
        raise ValueError(
            "No valid HUMAN_VERIFIED records with non-empty reviewer_name found in CSV; "
            "refusing to create ground_truth.jsonl or final splits."
        )

    corrected = load_jsonl(corrected_path)
    split_plan = json.loads(split_plan_path.read_text(encoding="utf-8"))
    proposed_alloc = split_plan.get("proposed_allocation_over_active_pool", {})
    qid_to_split = {
        qid: sp_name
        for sp_name, sp_info in proposed_alloc.items()
        for qid in sp_info.get("question_ids", [])
    }

    verified_records: list[dict[str, Any]] = []
    by_split: dict[str, list[dict[str, Any]]] = {"smoke": [], "development": [], "held_out": []}
    for rec in corrected:
        qid = str(rec["question_id"])
        if qid in approvals and rec.get("automated_verification_status") != "REJECTED":
            rec_out = dict(rec)
            rec_out["human_verification_status"] = "HUMAN_VERIFIED"
            rec_out["verification_status"] = "HUMAN_VERIFIED"
            rec_out["human_review_signoff"] = approvals[qid]
            verified_records.append(rec_out)
            sp = qid_to_split.get(qid, "held_out")
            by_split.setdefault(sp, []).append(rec_out)

    gt_path = eval_root / "data/benchmark/ground_truth.jsonl"
    write_jsonl(gt_path, verified_records)
    for sp_name, recs in by_split.items():
        write_jsonl(eval_root / f"data/benchmark/ground_truth_{sp_name}.jsonl", recs)

    print(
        f"Applied {len(verified_records)} independent HUMAN_VERIFIED approvals -> {gt_path} "
        f"(smoke={len(by_split['smoke'])}, development={len(by_split['development'])}, held_out={len(by_split['held_out'])})."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="AUreka Phase 4 Ground-Truth Verification Pipeline")
    parser.add_argument("--config", default="config/verification.yaml", help="Path to verification YAML config")
    parser.add_argument(
        "--apply-human-approvals",
        default="",
        help="Optional path to signed-off manual_review_queue.csv to emit ground_truth.jsonl cleanly.",
    )
    args = parser.parse_args()

    eval_root = Path(__file__).resolve().parent
    cfg_path = eval_root / args.config
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))

    _configure_logging(eval_root / cfg["paths"]["log_file"])

    if args.apply_human_approvals:
        apply_human_approvals_gate(eval_root, cfg, eval_root / args.apply_human_approvals)
        return

    LOGGER.info("Starting AUreka Phase 4 automated ground-truth verification pipeline...")
    ver_result = run_automated_verification(eval_root, cfg)
    coverage_summary = analyze_source_coverage(
        eval_root=eval_root,
        cfg=cfg,
        corrected_records=ver_result["corrected_records"],
        approved_sources=ver_result["approved_sources"],
        all_pages=ver_result["all_pages"],
    )
    split_plan = build_split_proposal(
        eval_root=eval_root,
        cfg=cfg,
        corrected_records=ver_result["corrected_records"],
    )
    summary = export_summary_and_report(
        eval_root=eval_root,
        cfg=cfg,
        ver_result=ver_result,
        coverage_summary=coverage_summary,
        split_plan=split_plan,
    )

    ev = summary["evidence_verification"]
    cov = summary["source_coverage_gaps"]
    print("\n=== AUreka Phase 4 Ground-Truth Verification Summary ===")
    print(f"Total reviewed cases               : {summary['total_reviewed_cases']}")
    print(f"AUTO_PASS (automated)              : {summary['automatically_validated_cases']}")
    print(f"NEEDS_REVIEW (automated)           : {summary['cases_requiring_review']}")
    print(f"CORRECTION_REQUIRED (automated)    : {summary['cases_requiring_correction']}")
    print(f"REJECTED (automated)               : {summary['rejected_cases']}")
    print(f"HUMAN_VERIFIED                     : {summary['human_verified_cases']}")
    print(f"Pending manual review              : {summary['pending_manual_review_cases']}")
    print(
        f"Top-level evidence exact match     : {ev['phase3_strict_exact_before']}/{ev['top_level_evidence_items']} "
        f"({ev['evidence_matching_rate_before']*100:.2f}%) -> "
        f"{ev['top_level_exact_after']}/{ev['top_level_evidence_items']} "
        f"({ev['evidence_matching_rate_after']*100:.2f}%)"
    )
    print(
        f"All evidence (incl. turns) exact   : {ev['all_exact_before']}/{ev['all_evidence_items_including_turns']} "
        f"({ev['all_evidence_matching_rate_before']*100:.2f}%) -> "
        f"{ev['all_exact_after']}/{ev['all_evidence_items_including_turns']} "
        f"({ev['all_evidence_matching_rate_after']*100:.2f}%)"
    )
    print(f"Corrected evidence items           : {ev['corrected_evidence_matches']}")
    print(f"Raw HTML/PDF verified items        : {ev['raw_file_verified_items']}/{ev['all_evidence_items_including_turns']}")
    print(
        f"Financial issue cases / Claim gaps : {summary['quality_and_factual_findings']['financial_numerical_inconsistencies_count']} / "
        f"{summary['quality_and_factual_findings']['remaining_unsupported_or_incomplete_claims_count']}"
    )
    print(
        f"Source coverage (100 total URLs)   : {cov['approved_used_urls']} used / "
        f"{cov['approved_unused_urls']} unused approved / {cov['excluded_phase2_urls']} excluded"
    )
    print(f"Final splits created               : {summary['dataset_split_proposal']['final_splits_created']} (awaiting HUMAN_VERIFIED gate)")
    print("======================================================\n")


if __name__ == "__main__":
    main()
