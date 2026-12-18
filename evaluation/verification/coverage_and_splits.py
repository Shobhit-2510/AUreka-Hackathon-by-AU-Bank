"""Phase 4 - Source coverage gap analysis, leakage-safe stratified split proposal, summary JSON, and review report."""

from __future__ import annotations

import json
import logging
import random
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import pandas as pd

from ingestion.discover_urls import utc_now_iso

LOGGER = logging.getLogger(__name__)


def _infer_unused_source_gap(src: dict[str, Any]) -> tuple[str, str]:
    """Produce a factual assessment and test-generation recommendation for an unused approved URL."""
    cat = str(src.get("primary_category_slug") or src.get("primary_category") or "")
    wc = int(src.get("word_count") or 0)
    t_count = len(src.get("tables") or [])
    fin_sigs = int(src.get("financial_signal_count") or 0)
    title = str(src.get("page_title") or "")

    highlights: list[str] = []
    if fin_sigs > 0:
        highlights.append(f"{fin_sigs} financial signals")
    if t_count > 0:
        highlights.append(f"{t_count} table(s)")
    highlights.append(f"{wc} words")
    meta_str = ", ".join(highlights)

    if cat in {"credit_cards", "debit_cards", "savings_accounts", "loans", "fixed_and_recurring_deposits", "current_and_salary_accounts"}:
        return (
            f"Unused approved product page ({meta_str}); Phase 3 quota satisfied using peer products in '{cat}'.",
            f"Add product-specific factual, comparison, or multi-doc eligibility+SOC questions for '{title[:60]}'.",
        )
    if cat in {"policies_and_regulatory_disclosures", "customer_support_and_grievances", "faqs"}:
        return (
            f"Unused approved policy/FAQ/support resource ({meta_str}); regulatory and help-center diversity gap.",
            f"Add regulatory disclosure, grievance escalation, or FAQ accuracy test cases citing '{title[:60]}'.",
        )
    if cat in {"nri_banking", "insurance_and_investments", "digital_banking_and_upi"}:
        return (
            f"Unused specialized banking page ({meta_str}); underrepresented sub-domain in Phase 3 candidate pool.",
            f"Add domain-specific eligibility, tax/repatriation, or digital workflow test cases for '{title[:60]}'.",
        )
    return (
        f"Unused approved source ({meta_str}); omitted due to category quota distribution.",
        f"Evaluate adding candidate test cases from '{title[:60]}'.",
    )


def analyze_source_coverage(
    eval_root: Path,
    cfg: dict[str, Any],
    corrected_records: list[dict[str, Any]],
    approved_sources: list[dict[str, Any]],
    all_pages: list[dict[str, Any]],
) -> dict[str, Any]:
    """
    Task 12: Account for all 100 selected Phase 2 sources (used vs 30 unused approved vs 16 excluded)
    and write evaluation/results/source_coverage_analysis.csv.
    """
    paths_cfg = cfg["paths"]
    excl_path = eval_root / "data/benchmark/excluded_sources.csv"
    failed_path = eval_root / "data/processed/failed_extractions.csv"
    excl_df = pd.read_csv(excl_path) if excl_path.exists() else pd.DataFrame()
    failed_df = pd.read_csv(failed_path) if failed_path.exists() else pd.DataFrame()

    excl_by_id = {str(r["url_id"]): r.to_dict() for _, r in excl_df.iterrows()} if not excl_df.empty else {}
    failed_by_id = {str(r["url_id"]): r.to_dict() for _, r in failed_df.iterrows()} if not failed_df.empty else {}
    approved_by_id = {str(s["url_id"]): s for s in approved_sources}
    page_by_id = {str(s["url_id"]): s for s in all_pages}

    all_url_ids = sorted(set(page_by_id) | set(excl_by_id) | set(failed_by_id))

    cited_active_qids: dict[str, list[str]] = defaultdict(list)
    cited_rejected_qids: dict[str, list[str]] = defaultdict(list)
    cited_categories: dict[str, Counter[str]] = defaultdict(Counter)

    for rec in corrected_records:
        qid = str(rec["question_id"])
        auto_stat = str(rec.get("automated_verification_status") or "")
        q_type = str(rec.get("question_type") or "")
        seen_uids: set[str] = set()
        for ev in rec.get("supporting_evidence") or []:
            if ev.get("url_id"):
                seen_uids.add(str(ev["url_id"]))
        for turn in rec.get("conversation_turns") or []:
            for ev in turn.get("supporting_evidence") or []:
                if ev.get("url_id"):
                    seen_uids.add(str(ev["url_id"]))
        for uid in seen_uids:
            if auto_stat == "REJECTED":
                cited_rejected_qids[uid].append(qid)
            else:
                cited_active_qids[uid].append(qid)
                cited_categories[uid][q_type] += 1

    rows: list[dict[str, Any]] = []
    status_counter: Counter[str] = Counter()
    unused_approved_by_cat: Counter[str] = Counter()
    used_approved_by_cat: Counter[str] = Counter()
    excluded_by_cat: Counter[str] = Counter()
    unused_high_value: list[dict[str, Any]] = []

    for uid in all_url_ids:
        src = approved_by_id.get(uid) or page_by_id.get(uid) or excl_by_id.get(uid) or failed_by_id.get(uid) or {}
        cat = str(src.get("primary_category_slug") or src.get("primary_category") or "").lower().replace(" & ", "_and_").replace(" ", "_")
        title = str(src.get("page_title") or "")
        url = str(src.get("final_url") or src.get("source_url") or "")
        ctype = str(src.get("content_type") or "")
        wc = int(src.get("word_count") or 0) if str(src.get("word_count") or "").isdigit() else 0
        t_count = len(src.get("tables") or [])
        fin_sigs = int(src.get("financial_signal_count") or 0)
        q_stat = str(src.get("quality_status") or ("PASS" if uid in approved_by_id else "EXCLUDED"))

        active_qids = cited_active_qids.get(uid, [])
        rej_qids = cited_rejected_qids.get(uid, [])

        if uid in approved_by_id:
            if active_qids:
                cov_status = "USED_IN_BENCHMARK"
                used_approved_by_cat[cat] += 1
                gap_reason = "Covered in verified candidate benchmark."
                recommendation = "Prioritize manual verification for financial/regulatory Q&A pairs citing this source."
            else:
                cov_status = "UNUSED_APPROVED"
                unused_approved_by_cat[cat] += 1
                gap_reason, recommendation = _infer_unused_source_gap(src)
                unused_high_value.append(
                    {
                        "url_id": uid,
                        "primary_category": cat,
                        "page_title": title,
                        "word_count": wc,
                        "table_count": t_count,
                        "financial_signal_count": fin_sigs,
                        "final_url": url,
                    }
                )
        else:
            cov_status = "EXCLUDED_PHASE2"
            excluded_by_cat[cat] += 1
            excl_row = excl_by_id.get(uid, {})
            fail_row = failed_by_id.get(uid, {})
            gap_reason = str(excl_row.get("exclusion_reason") or fail_row.get("failure_reason") or "Excluded due to Phase 2 quality gate.")
            opt_in = bool(excl_row.get("manual_opt_in_eligible", False))
            recommendation = (
                "Optionally review manually before enabling opt-in; do not auto-include (OCR/font/calculator/legacy/near-dup risks)."
                if opt_in
                else "Keep excluded unless manual OCR transcription of source PDF is performed."
            )

        status_counter[cov_status] += 1
        rows.append(
            {
                "url_id": uid,
                "coverage_status": cov_status,
                "phase2_quality_status": q_stat,
                "primary_category": cat,
                "content_type": ctype,
                "page_title": title,
                "final_url": url,
                "raw_file_path": src.get("raw_file_path", ""),
                "word_count": wc,
                "table_count": t_count,
                "financial_signal_count": fin_sigs,
                "active_cited_case_count": len(active_qids),
                "rejected_cited_case_count": len(rej_qids),
                "sample_question_ids": " | ".join(active_qids[:6]),
                "question_types_covered": ", ".join(f"{k}:{v}" for k, v in sorted(cited_categories[uid].items())),
                "coverage_gap_analysis": gap_reason,
                "recommended_action": recommendation,
            }
        )

    order_map = {"USED_IN_BENCHMARK": 1, "UNUSED_APPROVED": 2, "EXCLUDED_PHASE2": 3}
    rows.sort(key=lambda r: (order_map.get(str(r["coverage_status"]), 9), -int(r["financial_signal_count"]), str(r["url_id"])))

    out_csv = eval_root / paths_cfg["source_coverage_csv"]
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(out_csv, index=False, encoding="utf-8-sig")

    unused_high_value.sort(key=lambda x: (-x["financial_signal_count"], -x["table_count"], -x["word_count"]))

    return {
        "total_phase1_selected_urls": len(all_url_ids),
        "coverage_status_counts": dict(status_counter),
        "approved_used_urls": status_counter.get("USED_IN_BENCHMARK", 0),
        "approved_unused_urls": status_counter.get("UNUSED_APPROVED", 0),
        "excluded_phase2_urls": status_counter.get("EXCLUDED_PHASE2", 0),
        "used_approved_by_category": dict(sorted(used_approved_by_cat.items())),
        "unused_approved_by_category": dict(sorted(unused_approved_by_cat.items())),
        "excluded_by_category": dict(sorted(excluded_by_cat.items())),
        "top_unused_high_signal_sources": unused_high_value[:15],
    }


def build_split_proposal(
    eval_root: Path,
    cfg: dict[str, Any],
    corrected_records: list[dict[str, Any]],
) -> dict[str, Any]:
    """
    Create reproducible, leakage-safe stratified split proposal (smoke=50, development=150, held_out=300).
    Explicitly reports 0 HUMAN_VERIFIED records currently available and keeps final_splits_created=False.
    """
    split_cfg = cfg.get("split_proposal", {})
    seed = int(split_cfg.get("random_seed", 42))
    targets = split_cfg.get("targets", {"smoke": 50, "development": 150, "held_out": 300})
    target_total = sum(int(v) for v in targets.values())

    rng = random.Random(seed)

    # Separate active (non-rejected) vs rejected records
    active_records = [r for r in corrected_records if r.get("automated_verification_status") != "REJECTED"]
    rejected_count = len(corrected_records) - len(active_records)

    # Group active records into atomic leakage clusters by semantic_cluster_id
    clusters_by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in active_records:
        cid = str(rec.get("semantic_cluster_id") or rec["question_id"])
        clusters_by_id[cid].append(rec)

    # Build cluster descriptors sorted deterministically by (primary_question_type, primary_category, language, -size, cid)
    clusters: list[dict[str, Any]] = []
    for cid, members in sorted(clusters_by_id.items()):
        q_type = Counter(str(m.get("question_type") or "") for m in members).most_common(1)[0][0]
        cat = Counter(str(m.get("primary_category") or "") for m in members).most_common(1)[0][0]
        lang = Counter(str(m.get("language") or "en") for m in members).most_common(1)[0][0]
        clusters.append(
            {
                "cluster_id": cid,
                "members": sorted(members, key=lambda x: str(x["question_id"])),
                "size": len(members),
                "stratum_key": f"{q_type}::{cat}::{lang}",
                "question_type": q_type,
                "primary_category": cat,
                "language": lang,
            }
        )

    # Group by (question_type, language) and shuffle deterministically inside stratum to preserve balance
    by_stratum: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for cl in clusters:
        by_stratum[f"{cl['question_type']}::{cl['language']}"].append(cl)
    for key in sorted(by_stratum):
        by_stratum[key].sort(key=lambda c: (-c["size"], c["cluster_id"]))
        # Mild deterministic tie-break permutation within identical sizes
        rng.shuffle(by_stratum[key])
        by_stratum[key].sort(key=lambda c: -c["size"])

    ordered_clusters: list[dict[str, Any]] = []
    for key in sorted(by_stratum):
        ordered_clusters.extend(by_stratum[key])

    # Compute scaled target proportions for active pool (respecting exact split ratios 50:150:300 = 1:3:6)
    split_names = ("smoke", "development", "held_out")
    scaled_targets = {
        name: round(int(targets[name]) * len(active_records) / max(1, target_total))
        for name in split_names
    }
    # Adjust rounding drift to match len(active_records) exactly
    drift = len(active_records) - sum(scaled_targets.values())
    if drift != 0:
        scaled_targets["held_out"] += drift

    split_buckets: dict[str, list[dict[str, Any]]] = {name: [] for name in split_names}
    split_counts: dict[str, int] = {name: 0 for name in split_names}
    split_type_counts: dict[str, Counter[str]] = {name: Counter() for name in split_names}
    split_lang_counts: dict[str, Counter[str]] = {name: Counter() for name in split_names}

    # Greedy constrained stratum balancing keeping entire clusters together
    for cl in ordered_clusters:
        q_type = cl["question_type"]
        sz = cl["size"]
        best_split = min(
            split_names,
            key=lambda sp: (
                # First prioritize keeping fill ratio below scaled target, then per-question_type balance
                split_counts[sp] / max(1, scaled_targets[sp]),
                split_type_counts[sp][q_type] / max(1, scaled_targets[sp]),
                abs((split_counts[sp] + sz) - scaled_targets[sp]),
                sp,
            ),
        )
        split_buckets[best_split].extend(cl["members"])
        split_counts[best_split] += sz
        for m in cl["members"]:
            split_type_counts[best_split][str(m.get("question_type") or "")] += 1
            split_lang_counts[best_split][str(m.get("language") or "en")] += 1

    # Verify zero leakage across clusters and parent_question_id links
    qid_to_split: dict[str, str] = {}
    for sp, members in split_buckets.items():
        for m in members:
            qid_to_split[str(m["question_id"])] = sp

    cross_cluster_leaks = 0
    cluster_split_map: dict[str, set[str]] = defaultdict(set)
    parent_link_leaks = 0
    for rec in active_records:
        qid = str(rec["question_id"])
        cid = str(rec.get("semantic_cluster_id") or qid)
        cluster_split_map[cid].add(qid_to_split[qid])
        p_qid = rec.get("parent_question_id")
        if p_qid and str(p_qid) in qid_to_split and qid_to_split[str(p_qid)] != qid_to_split[qid]:
            parent_link_leaks += 1
    for sps in cluster_split_map.values():
        if len(sps) > 1:
            cross_cluster_leaks += 1

    human_verified_count = sum(
        1 for r in corrected_records if r.get("human_verification_status") == "HUMAN_VERIFIED"
    )
    auto_pass_only_count = sum(
        1 for r in active_records if r.get("automated_verification_status") == "AUTO_PASS"
    )

    plan = {
        "generated_at": utc_now_iso(),
        "random_seed": seed,
        "final_splits_created": False,
        "human_approval_gate_status": "PENDING_INDEPENDENT_HUMAN_VERIFICATION",
        "blocking_note": (
            "Zero records currently carry HUMAN_VERIFIED status. Final ground_truth.jsonl and "
            "smoke/development/held_out split files will NOT be generated until independent human "
            "verification sign-offs are recorded via manual_review_queue.csv and --apply-human-approvals."
        ),
        "requested_target_sizes": {k: int(v) for k, v in targets.items()},
        "requested_total": target_total,
        "current_human_verified_count": human_verified_count,
        "current_human_verified_shortfalls": {k: int(v) for k, v in targets.items()},
        "current_human_verified_total_shortfall": target_total,
        "candidate_pool_status": {
            "total_candidates": len(corrected_records),
            "rejected_excluded_from_splits": rejected_count,
            "active_non_rejected_pool": len(active_records),
            "shortfall_below_500_if_all_active_approved": max(0, target_total - len(active_records)),
            "currently_auto_pass_only_count": auto_pass_only_count,
            "unique_leakage_clusters": len(clusters),
            "multi_member_leakage_clusters": sum(1 for c in clusters if c["size"] > 1),
        },
        "leakage_checks": {
            "cross_split_semantic_clusters": cross_cluster_leaks,
            "cross_split_parent_question_links": parent_link_leaks,
            "leakage_free": (cross_cluster_leaks == 0 and parent_link_leaks == 0),
        },
        "proposed_allocation_over_active_pool": {
            sp: {
                "target_at_full_500": int(targets[sp]),
                "proposed_count_on_active_pool": split_counts[sp],
                "human_verified_ready_count": 0,
                "shortfall_to_target": int(targets[sp]),
                "question_type_distribution": dict(sorted(split_type_counts[sp].items())),
                "language_distribution": dict(sorted(split_lang_counts[sp].items())),
                "question_ids": sorted(str(m["question_id"]) for m in split_buckets[sp]),
            }
            for sp in split_names
        },
    }

    plan_path = eval_root / cfg["paths"]["dataset_split_plan_json"]
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    plan_path.write_text(json.dumps(plan, indent=2, ensure_ascii=False), encoding="utf-8")
    return plan


def export_summary_and_report(
    eval_root: Path,
    cfg: dict[str, Any],
    ver_result: dict[str, Any],
    coverage_summary: dict[str, Any],
    split_plan: dict[str, Any],
) -> dict[str, Any]:
    """Generate evaluation/results/ground_truth_verification_summary.json and evaluation/reports/ground_truth_review.md."""
    stats = ver_result["stats"]
    status_counts = stats["automated_status_counts"]
    corrected_records = ver_result["corrected_records"]

    # Difficulty & category breakdowns
    diff_counts = Counter(str(r.get("difficulty") or "") for r in corrected_records)
    cat_counts = Counter(str(r.get("primary_category") or "") for r in corrected_records)
    qtype_counts = Counter(str(r.get("question_type") or "") for r in corrected_records)

    summary = {
        "phase": "Phase 4 - Ground-Truth Verification",
        "generated_at": stats["verified_at"],
        "ground_truth_finalized": False,
        "total_reviewed_cases": stats["total_reviewed_cases"],
        "automatically_validated_cases": status_counts.get("AUTO_PASS", 0),
        "cases_requiring_review": status_counts.get("NEEDS_REVIEW", 0),
        "cases_requiring_correction": status_counts.get("CORRECTION_REQUIRED", 0),
        "rejected_cases": status_counts.get("REJECTED", 0),
        "human_verified_cases": stats["human_verified_cases"],
        "pending_manual_review_cases": stats["pending_manual_review_cases"],
        "automated_status_counts": status_counts,
        "manual_review_tier_counts": stats["manual_review_tier_counts"],
        "evidence_verification": {
            "top_level_evidence_items": stats["top_level_evidence_items"],
            "phase3_strict_exact_before": stats["top_level_strict_exact_before"],
            "phase3_strict_exact_rate_before": stats["top_level_strict_exact_rate_before"],
            "top_level_exact_before": stats["top_level_exact_before"],
            "top_level_exact_after": stats["top_level_exact_after"],
            "evidence_matching_rate_before": stats["top_level_strict_exact_rate_before"],
            "table_normalized_matching_rate_before": stats["top_level_exact_rate_before"],
            "evidence_matching_rate_after": stats["top_level_exact_rate_after"],
            "all_evidence_items_including_turns": stats["all_evidence_items"],
            "all_exact_before": stats["all_exact_before"],
            "all_exact_after": stats["all_exact_after"],
            "all_evidence_matching_rate_before": stats["all_exact_rate_before"],
            "all_evidence_matching_rate_after": stats["all_exact_rate_after"],
            "corrected_evidence_matches": stats["repaired_evidence_matches"],
            "raw_file_verified_items": stats["raw_file_verified_items"],
            "repair_method_counts": stats["repair_method_counts"],
        },
        "quality_and_factual_findings": {
            "issue_code_counts": stats["issue_code_counts"],
            "financial_numerical_inconsistencies_count": stats["financial_issue_count"],
            "financial_numerical_inconsistency_qids": stats["financial_issue_qids"],
            "remaining_unsupported_or_incomplete_claims_count": stats["unsupported_or_incomplete_claim_count"],
            "remaining_unsupported_or_incomplete_claim_qids": stats["unsupported_or_incomplete_claim_qids"],
            "multi_doc_issue_count": stats["multi_doc_issue_count"],
            "multi_doc_issue_qids": stats["multi_doc_issue_qids"],
            "near_exact_semantic_duplicate_pair_count": len(stats["near_exact_semantic_duplicate_pairs"]),
            "near_exact_semantic_duplicate_pairs": stats["near_exact_semantic_duplicate_pairs"],
        },
        "distribution_audit": {
            "difficulty_counts": dict(sorted(diff_counts.items())),
            "question_type_counts": dict(sorted(qtype_counts.items())),
            "primary_category_counts": dict(sorted(cat_counts.items())),
        },
        "source_coverage_gaps": coverage_summary,
        "dataset_split_proposal": {
            "final_splits_created": split_plan["final_splits_created"],
            "requested_target_sizes": split_plan["requested_target_sizes"],
            "current_human_verified_count": split_plan["current_human_verified_count"],
            "current_human_verified_total_shortfall": split_plan["current_human_verified_total_shortfall"],
            "active_non_rejected_pool": split_plan["candidate_pool_status"]["active_non_rejected_pool"],
            "leakage_checks": split_plan["leakage_checks"],
        },
        "known_limitations": [
            "Zero candidate records currently have independent human approval (HUMAN_VERIFIED = 0); automated validation never substitutes for human banking sign-off.",
            "Hindi and Hinglish semantic faithfulness beyond Devanagari script presence, loanword markers, and numeric equality requires a bilingual human reviewer.",
            "16 original Phase 2 sources remain excluded (1 scanned PDF AURA_URL_058 failure, 3 non-English font-mapping PDFs, 4 JS calculator pages, 4 near-duplicate support pages, 2 legacy Fincare docs, 1 editorial blog).",
            "30 of 84 approved Phase 2 URLs remain unused in the 500-case candidate pool due to Phase 3 category quotas and random sampling skew.",
            "Freshness and legacy Fincare applicability rely on static source snapshot dates captured at crawl time rather than live production portal checks.",
        ],
    }

    summary_path = eval_root / cfg["paths"]["verification_summary_json"]
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    # Render detailed human review report
    issue_lines = "\n".join(
        f"| `{code}` | {cnt} |"
        for code, cnt in sorted(stats["issue_code_counts"].items(), key=lambda x: (-x[1], x[0]))
    ) or "| (none) | 0 |"

    repair_lines = "\n".join(
        f"| `{method}` | {cnt} |"
        for method, cnt in sorted(stats["repair_method_counts"].items(), key=lambda x: (-x[1], x[0]))
    ) or "| (none) | 0 |"

    unused_cat_lines = "\n".join(
        f"| `{cat}` | {cnt} |"
        for cat, cnt in sorted(coverage_summary["unused_approved_by_category"].items(), key=lambda x: (-x[1], x[0]))
    ) or "| (none) | 0 |"

    top_unused_lines = "\n".join(
        f"| `{s['url_id']}` | `{s['primary_category']}` | {s['word_count']} | {s['table_count']} | {s['financial_signal_count']} | {s['page_title'][:70]} |"
        for s in coverage_summary["top_unused_high_signal_sources"][:12]
    )

    sample_corr = [
        r for r in corrected_records if r.get("automated_verification_status") == "CORRECTION_REQUIRED"
    ][:12]
    corr_lines = "\n".join(
        f"- **`{r['question_id']}`** (`{r['question_type']}`, `{r['primary_category']}`): "
        + "; ".join(f"`{i['code']}` — {i['detail']}" for i in r.get("fact_check_issues") or [])
        for r in sample_corr
    ) or "- None."

    rej_recs = ver_result["rejected_records"]
    rej_lines = "\n".join(
        f"- **`{r['question_id']}`** (`{r['question_type']}`): "
        + "; ".join(f"`{i['code']}` — {i['detail']}" for i in r.get("fact_check_issues") or [])
        for r in rej_recs[:15]
    ) or "- None."

    md = f"""# AUreka Phase 4 — Ground-Truth Verification Review Report

Generated at: `{stats['verified_at']}`

> [!IMPORTANT]
> **Human Approval Gate Active:** Automated checks cannot grant `HUMAN_VERIFIED` status. Currently **`0` of `{stats['total_reviewed_cases']}`** cases are human-verified. Therefore, final `ground_truth.jsonl` and finalized `smoke` / `development` / `held_out` dataset splits have **not** been emitted yet (`final_splits_created = false`).

---

## 1. Executive Verification Summary

| Metric | Count / Value |
|---|---:|
| Total reviewed candidate cases | **{stats['total_reviewed_cases']}** |
| Automated `AUTO_PASS` | **{status_counts.get('AUTO_PASS', 0)}** |
| Automated `NEEDS_REVIEW` | **{status_counts.get('NEEDS_REVIEW', 0)}** |
| Automated `CORRECTION_REQUIRED` | **{status_counts.get('CORRECTION_REQUIRED', 0)}** |
| Automated `REJECTED` | **{status_counts.get('REJECTED', 0)}** |
| Independent `HUMAN_VERIFIED` | **{stats['human_verified_cases']}** |
| Pending manual review (`non-REJECTED`) | **{stats['pending_manual_review_cases']}** |
| Top-level exact evidence match rate **before** repair (Phase 3 baseline) | **{stats['top_level_strict_exact_before']} / {stats['top_level_evidence_items']} ({stats['top_level_strict_exact_rate_before'] * 100:.2f}%)** |
| Top-level exact match rate **before** repair (with pipe-delimited table rows) | **{stats['top_level_exact_before']} / {stats['top_level_evidence_items']} ({stats['top_level_exact_rate_before'] * 100:.2f}%)** |
| Top-level exact evidence match rate **after** repair | **{stats['top_level_exact_after']} / {stats['top_level_evidence_items']} ({stats['top_level_exact_rate_after'] * 100:.2f}%)** |
| Combined (top-level + conversation turn) exact rate **before** -> **after** | **{stats['all_exact_before']}/{stats['all_evidence_items']} ({stats['all_exact_rate_before'] * 100:.2f}%) -> {stats['all_exact_after']}/{stats['all_evidence_items']} ({stats['all_exact_rate_after'] * 100:.2f}%)** |
| Evidence items repaired deterministically (copied safely to `corrected_candidates.jsonl`) | **{stats['repaired_evidence_matches']}** |
| Evidence items cross-verified in raw downloaded HTML / PDF files | **{stats['raw_file_verified_items']} / {stats['all_evidence_items']}** |
| Financial / numerical inconsistency cases | **{stats['financial_issue_count']}** |
| Remaining unsupported / incomplete claim cases | **{stats['unsupported_or_incomplete_claim_count']}** |
| Near-exact semantic duplicate pairs (`>= 0.92`) | **{len(stats['near_exact_semantic_duplicate_pairs'])}** |

---

## 2. Evidence Repair Audit (Preserving Original Candidates)

Original Phase 3 records in `evaluation/data/benchmark/candidate_ground_truth.jsonl` remain **completely unmodified**. All repaired excerpts, resolved table IDs, and PDF page synchronizations are saved separately in `evaluation/data/benchmark/corrected_candidates.jsonl`.

| Repair Method Applied | Items Repaired |
|---|---:|
{repair_lines}

---

## 3. Factual, Financial, Multi-Doc, Multi-Turn & Safety Findings

| Automated Issue Code | Triggered Cases |
|---|---:|
{issue_lines}

### Representative `CORRECTION_REQUIRED` Cases (Up to 12)
{corr_lines}

### `REJECTED` Cases (Up to 15)
{rej_lines}

---

## 4. Source Coverage Gap Analysis (100 Selected URLs)

- **Used in active candidate benchmark:** `{coverage_summary['approved_used_urls']}` approved sources
- **Unused approved (`PASS`) sources:** `{coverage_summary['approved_unused_urls']}` approved sources
- **Excluded in Phase 2 (`NEEDS_REVIEW` / `FAILED`):** `{coverage_summary['excluded_phase2_urls']}` sources (`15 NEEDS_REVIEW` + `1 FAILED` scanned PDF `AURA_URL_058`)

### Unused Approved Sources by Category
| Category | Unused Approved Count |
|---|---:|
{unused_cat_lines}

### High-Signal Unused Approved Sources Recommended for Next Expansion Batch
| `url_id` | Category | Words | Tables | Financial Signals | Page Title |
|---|---|---:|---:|---:|---|
{top_unused_lines}

See full 100-row breakdown in `evaluation/results/source_coverage_analysis.csv`.

---

## 5. Stratified Leakage-Safe Split Proposal (`50 / 150 / 300`)

- **Requested targets:** Smoke `50` | Development `150` | Held-out `300` (Total `500`)
- **Currently eligible (`HUMAN_VERIFIED`):** **`0`** (Shortfall: **`500`** total — `50` smoke, `150` dev, `300` held-out)
- **Active non-rejected candidate pool:** `{split_plan['candidate_pool_status']['active_non_rejected_pool']}` across `{split_plan['candidate_pool_status']['unique_leakage_clusters']}` atomic leakage clusters (`{split_plan['candidate_pool_status']['multi_member_leakage_clusters']}` multi-case clusters keeping paraphrases and Hindi/Hinglish variants together)
- **Cross-split leakage check:** `cross_split_semantic_clusters = {split_plan['leakage_checks']['cross_split_semantic_clusters']}`, `cross_split_parent_question_links = {split_plan['leakage_checks']['cross_split_parent_question_links']}` (`leakage_free = {split_plan['leakage_checks']['leakage_free']}`)

| Split | Target (Full 500) | Proposed Count (Active Pool) | Currently `HUMAN_VERIFIED` | Shortfall |
|---|---:|---:|---:|---:|
| `smoke` | 50 | {split_plan['proposed_allocation_over_active_pool']['smoke']['proposed_count_on_active_pool']} | 0 | 50 |
| `development` | 150 | {split_plan['proposed_allocation_over_active_pool']['development']['proposed_count_on_active_pool']} | 0 | 150 |
| `held_out` | 300 | {split_plan['proposed_allocation_over_active_pool']['held_out']['proposed_count_on_active_pool']} | 0 | 300 |

---

## 6. Independent Human Verification Instructions

1. Open `evaluation/data/benchmark/manual_review_queue.csv` (sorted highest risk/financial/regulatory/correction priority first).
2. Inspect each candidate against its cited `source_urls`, `raw_source_files` (HTML/PDF in `evaluation/data/raw/`), and `pdf_page_numbers`.
3. Fill in `human_decision` (`HUMAN_VERIFIED` or `REJECTED`), `reviewer_name`, `reviewed_at`, and `reviewer_notes`.
4. After independent human sign-offs reach required thresholds, apply them cleanly with:
   ```bash
   python run_verification.py --apply-human-approvals data/benchmark/manual_review_queue.csv
   ```
   which emits `data/benchmark/ground_truth.jsonl` and finalized stratified splits ONLY for `HUMAN_VERIFIED` records.
"""

    report_path = eval_root / cfg["paths"]["review_report_md"]
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(md, encoding="utf-8")

    return summary
