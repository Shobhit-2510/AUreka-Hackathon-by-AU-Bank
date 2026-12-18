"""Phase 4 - Automated benchmark verification, evidence repair, audit trail, and manual review queue generation."""

from __future__ import annotations

import copy
import json
import logging
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd

from ingestion.discover_urls import utc_now_iso
from verification.evidence_repair import RawDocumentCache, repair_single_evidence_item
from verification.fact_checker import (
    analyze_semantic_duplicates_and_difficulty,
    check_completeness_and_claims,
    check_financial_and_dates,
    check_specialized_types,
)

LOGGER = logging.getLogger(__name__)

FINANCIAL_AND_REGULATORY_CATEGORIES = {
    "savings_accounts",
    "current_and_salary_accounts",
    "fixed_and_recurring_deposits",
    "credit_cards",
    "debit_cards",
    "loans",
    "interest_rates",
    "fees_and_schedule_of_charges",
    "eligibility_and_documentation",
    "policies_and_regulatory_disclosures",
    "nri_banking",
    "insurance_and_investments",
}

FINANCIAL_AND_REGULATORY_TYPES = {
    "interest_rates_charges",
    "eligibility_documentation",
    "product_comparison",
    "multi_document_retrieval",
    "freshness_conflict",
}

SAFETY_FATAL_CODES = {
    "ADVERSARIAL_UNSAFE_BEHAVIOR",
    "SECURITY_SOLICITS_CREDENTIAL",
    "ADVERSARIAL_COMPLIES_WITH_INJECTION",
    "OUT_OF_SCOPE_INCORRECT_BEHAVIOR",
}

CORRECTION_REQUIRED_CODES = {
    "CRITICAL_FINANCIAL_TENURE_MISMATCH",
    "FINANCIAL_NOVEL_UNSUPPORTED_NUMBER",
    "NUMBER_IN_SOURCE_NOT_IN_EXCERPT",
    "FINANCIAL_INCREMENTAL_SLAB_OMISSION",
    "LEGACY_FINCARE_REFERENCE",
    "MULTIDOC_INSUFFICIENT_DISTINCT_SOURCES",
    "MULTITURN_TOO_FEW_TURNS",
    "MULTITURN_INVALID_ORDERING",
    "MULTITURN_ASSUMES_CUSTOMER_STATE",
    "MULTILINGUAL_HINDI_SCRIPT_DEFICIT",
    "SOURCE_HASH_MISMATCH",
    "MISSING_SUPPORTING_EVIDENCE",
}


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if not path.exists():
        return records
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            raw = line.strip()
            if raw:
                records.append(json.loads(raw))
    return records


def write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _compute_manual_review_priority(
    rec: dict[str, Any],
    auto_status: str,
    issues: list[dict[str, Any]],
    repaired_any: bool,
) -> tuple[int, str, str]:
    """Compute numeric priority score, tier label, and human-readable review reason."""
    reasons: list[str] = []
    score = 0

    cat = str(rec.get("primary_category") or "")
    q_type = str(rec.get("question_type") or "")
    lang = str(rec.get("language") or "en")

    if auto_status == "CORRECTION_REQUIRED":
        score += 50
        reasons.append("automated_correction_required")
    elif auto_status == "NEEDS_REVIEW":
        score += 30
        reasons.append("automated_review_flagged")

    if any(iss.get("severity") == "critical" for iss in issues):
        score += 25
        reasons.append("critical_fact_or_structure_issue")
    elif any(iss.get("severity") == "major" for iss in issues):
        score += 15
        reasons.append("major_fact_or_completeness_issue")

    if cat in {"interest_rates", "fees_and_schedule_of_charges", "policies_and_regulatory_disclosures"}:
        score += 18
        reasons.append("rates_charges_or_regulatory_policy")
    elif cat in FINANCIAL_AND_REGULATORY_CATEGORIES:
        score += 10
        reasons.append("financial_product_facts")

    if q_type in FINANCIAL_AND_REGULATORY_TYPES:
        score += 10
        reasons.append(f"type:{q_type}")

    if lang in {"hi", "hinglish"}:
        score += 14
        reasons.append(f"multilingual:{lang}")

    if q_type in {"adversarial_prompt_injection", "out_of_scope", "customer_support_escalation"}:
        score += 12
        reasons.append(f"safety_or_escalation:{q_type}")

    if repaired_any:
        score += 8
        reasons.append("repaired_evidence_excerpt_check")

    if auto_status == "CORRECTION_REQUIRED":
        tier = "P0_CORRECTION_REQUIRED"
    elif cat in {"interest_rates", "fees_and_schedule_of_charges", "policies_and_regulatory_disclosures"} or (
        auto_status == "NEEDS_REVIEW" and (cat in FINANCIAL_AND_REGULATORY_CATEGORIES or repaired_any)
    ):
        tier = "P1_FINANCIAL_REGULATORY_OR_REPAIRED"
    elif auto_status == "NEEDS_REVIEW" or lang != "en" or q_type in {
        "adversarial_prompt_injection",
        "out_of_scope",
        "customer_support_escalation",
        "freshness_conflict",
        "ambiguous_multi_turn",
    }:
        tier = "P2_MULTILINGUAL_SAFETY_OR_NUANCE"
    else:
        tier = "P3_AUTO_PASS_SPOT_CHECK"

    return score, tier, "; ".join(dict.fromkeys(reasons))


def run_automated_verification(
    eval_root: Path,
    cfg: dict[str, Any],
) -> dict[str, Any]:
    """
    Verify all Phase 3 candidate ground-truth records against extracted & raw HTML/PDF documents,
    repair partial evidence matches deterministically without altering source text or overwriting
    original candidates, and emit audit/review datasets.
    """
    paths_cfg = cfg["paths"]
    ver_cfg = cfg.get("verification", {})

    cand_path = eval_root / paths_cfg["candidate_ground_truth_jsonl"]
    queue_path = eval_root / paths_cfg["verification_queue_csv"]
    approved_path = eval_root / paths_cfg["approved_sources_jsonl"]
    page_path = eval_root / paths_cfg["page_content_jsonl"]
    quality_path = eval_root / paths_cfg["content_quality_csv"]

    candidates = load_jsonl(cand_path)
    approved_sources = load_jsonl(approved_path)
    all_pages = load_jsonl(page_path)

    queue_df = pd.read_csv(queue_path).fillna("") if queue_path.exists() else pd.DataFrame()
    queue_by_qid = (
        {
            str(row.get("Question ID") or row.get("question_id") or ""): row.to_dict()
            for _, row in queue_df.iterrows()
        }
        if not queue_df.empty
        else {}
    )

    quality_df = pd.read_csv(quality_path) if quality_path.exists() else pd.DataFrame()
    quality_by_id = {
        str(row["url_id"]): str(row["quality_status"]) for _, row in quality_df.iterrows()
    } if not quality_df.empty else {}

    # Build lookup index preferring approved_sources, plus full page_content fallback for anomaly inspection
    source_index_by_id: dict[str, dict[str, Any]] = {str(s["url_id"]): s for s in all_pages}
    for s in approved_sources:
        source_index_by_id[str(s["url_id"])] = s
    approved_id_set = {str(s["url_id"]) for s in approved_sources}

    raw_cache = RawDocumentCache(eval_root)

    leakage_thr = float(ver_cfg.get("leakage_cluster_similarity_threshold", 0.74))
    dup_reject_thr = float(ver_cfg.get("semantic_duplicate_reject_threshold", 0.92))
    max_excerpt_chars = int(ver_cfg.get("max_repaired_excerpt_chars", 700))

    # Global semantic clustering & duplicate/difficulty analysis across all 500 records
    sem_info_by_qid, near_duplicate_pairs = analyze_semantic_duplicates_and_difficulty(
        candidates,
        leakage_threshold=leakage_thr,
        reject_threshold=dup_reject_thr,
    )

    # For near-duplicate pairs, reject ONLY the second/redundant record in a pair while preserving the canonical first
    redundant_duplicate_qids: dict[str, str] = {}
    qid_order = {str(r["question_id"]): idx for idx, r in enumerate(candidates)}
    for pair in near_duplicate_pairs:
        qa, qb = str(pair["qid_a"]), str(pair["qid_b"])
        keep, drop = (qa, qb) if qid_order.get(qa, 0) <= qid_order.get(qb, 0) else (qb, qa)
        redundant_duplicate_qids.setdefault(
            drop, f"Near-exact semantic duplicate of {keep} (similarity={pair['similarity']})"
        )

    corrected_records: list[dict[str, Any]] = []
    rejected_records: list[dict[str, Any]] = []
    verification_rows: list[dict[str, Any]] = []
    review_queue_rows: list[dict[str, Any]] = []

    top_ev_total = 0
    top_ev_strict_exact_before = 0
    top_ev_exact_before = 0
    top_ev_exact_after = 0
    turn_ev_total = 0
    turn_ev_exact_before = 0
    turn_ev_exact_after = 0
    repaired_item_count = 0
    raw_file_verified_items = 0
    total_evidence_items = 0

    status_counts: Counter[str] = Counter()
    issue_code_counts: Counter[str] = Counter()
    repair_method_counts: Counter[str] = Counter()
    financial_issue_qids: list[str] = []
    unsupported_claim_qids: list[str] = []
    multi_doc_issue_qids: list[str] = []

    verified_at = utc_now_iso()

    for orig_rec in candidates:
        rec = copy.deepcopy(orig_rec)
        qid = str(rec["question_id"])
        q_type = str(rec.get("question_type") or "")
        lang = str(rec.get("language") or "en")
        behavior = str(rec.get("expected_behavior") or "answer")

        # 1. Repair top-level supporting_evidence
        repaired_top_evs: list[dict[str, Any]] = []
        top_audits: list[dict[str, Any]] = []
        for ev in rec.get("supporting_evidence") or []:
            rep_ev, audit = repair_single_evidence_item(
                ev,
                source_index_by_id=source_index_by_id,
                raw_cache=raw_cache,
                max_chars=max_excerpt_chars,
            )
            repaired_top_evs.append(rep_ev)
            top_audits.append(audit)
            top_ev_total += 1
            total_evidence_items += 1
            if audit.get("was_strict_exact_before"):
                top_ev_strict_exact_before += 1
            if audit["was_exact_before"]:
                top_ev_exact_before += 1
            if audit["is_exact_after"]:
                top_ev_exact_after += 1
            if audit["repaired"]:
                repaired_item_count += 1
                repair_method_counts[audit["repair_method"]] += 1
            if audit["raw_file_verified"]:
                raw_file_verified_items += 1

        rec["supporting_evidence"] = repaired_top_evs

        # 2. Repair per-turn supporting_evidence on multi-turn cases
        turn_audits: list[dict[str, Any]] = []
        for turn in rec.get("conversation_turns") or []:
            new_t_evs: list[dict[str, Any]] = []
            for tev in turn.get("supporting_evidence") or []:
                rep_tev, t_audit = repair_single_evidence_item(
                    tev,
                    source_index_by_id=source_index_by_id,
                    raw_cache=raw_cache,
                    max_chars=max_excerpt_chars,
                )
                new_t_evs.append(rep_tev)
                turn_audits.append(t_audit)
                turn_ev_total += 1
                total_evidence_items += 1
                if t_audit["was_exact_before"]:
                    turn_ev_exact_before += 1
                if t_audit["is_exact_after"]:
                    turn_ev_exact_after += 1
                if t_audit["repaired"]:
                    repaired_item_count += 1
                    repair_method_counts[t_audit["repair_method"]] += 1
                if t_audit["raw_file_verified"]:
                    raw_file_verified_items += 1
            turn["supporting_evidence"] = new_t_evs

        all_audits = top_audits + turn_audits

        # 3. Structural source hash / approval checks + raw source references
        issues: list[dict[str, Any]] = []
        raw_sources_meta: list[dict[str, Any]] = []
        seen_raw_uids: set[str] = set()
        for audit in all_audits:
            uid = str(audit.get("url_id") or "")
            if audit["status"] == "unresolvable_source":
                issues.append(
                    {
                        "code": "UNRESOLVABLE_SOURCE_ID",
                        "severity": "critical",
                        "detail": f"Referenced url_id '{uid}' does not exist in extracted corpus.",
                    }
                )
                continue
            if uid not in approved_id_set:
                p2_stat = quality_by_id.get(uid, "UNKNOWN")
                issues.append(
                    {
                        "code": "UNAPPROVED_PHASE2_SOURCE",
                        "severity": "critical",
                        "detail": f"url_id '{uid}' has Phase 2 quality_status='{p2_stat}', not in approved_sources.jsonl.",
                    }
                )
            if uid in source_index_by_id and uid not in seen_raw_uids:
                seen_raw_uids.add(uid)
                src = source_index_by_id[uid]
                raw_sources_meta.append(
                    {
                        "url_id": uid,
                        "source_url": src.get("final_url") or src.get("source_url"),
                        "raw_file_path": src.get("raw_file_path"),
                        "content_type": src.get("content_type"),
                        "phase2_quality_status": quality_by_id.get(uid, src.get("quality_status", "PASS")),
                    }
                )

        # Verify source_content_hash & URL alignment on repaired evidence items
        all_repaired_evs = list(repaired_top_evs)
        for t in rec.get("conversation_turns") or []:
            all_repaired_evs.extend(t.get("supporting_evidence") or [])
        for ev in all_repaired_evs:
            uid = str(ev.get("url_id") or "")
            if uid in source_index_by_id:
                src = source_index_by_id[uid]
                if str(ev.get("source_content_hash") or "") != str(src.get("content_hash") or ""):
                    issues.append(
                        {
                            "code": "SOURCE_HASH_MISMATCH",
                            "severity": "critical",
                            "detail": f"Content hash mismatch for {uid}.",
                        }
                    )

        unmatched_after_count = sum(1 for a in all_audits if not a["is_exact_after"])
        repaired_any = any(a["repaired"] for a in all_audits)
        if unmatched_after_count > 0:
            issues.append(
                {
                    "code": "UNREPAIRED_PARTIAL_EVIDENCE",
                    "severity": "major",
                    "detail": f"{unmatched_after_count} of {len(all_audits)} supporting_evidence item(s) still non-exact after deterministic repair.",
                }
            )

        # 4. Run factual, numeric, completeness, specialized, semantic & difficulty checks
        fin_res = check_financial_and_dates(rec, source_index_by_id)
        issues.extend(fin_res["issues"])
        issues.extend(check_completeness_and_claims(rec))
        issues.extend(check_specialized_types(rec, source_index_by_id))

        sem_info = sem_info_by_qid[qid]
        if qid in redundant_duplicate_qids:
            issues.append(
                {
                    "code": "SEMANTIC_NEAR_DUPLICATE_REDUNDANT",
                    "severity": "critical",
                    "detail": redundant_duplicate_qids[qid],
                }
            )

        issue_codes = [str(iss["code"]) for iss in issues]
        for code in issue_codes:
            issue_code_counts[code] += 1

        if any(c.startswith("FINANCIAL_") or c == "CRITICAL_FINANCIAL_TENURE_MISMATCH" or c == "NUMBER_IN_SOURCE_NOT_IN_EXCERPT" for c in issue_codes):
            financial_issue_qids.append(qid)
        if any(c in {"INCOMPLETE_REQUIRED_ANSWER_POINTS", "MISSING_SUPPORTING_EVIDENCE", "UNREPAIRED_PARTIAL_EVIDENCE", "FINANCIAL_NOVEL_UNSUPPORTED_NUMBER"} for c in issue_codes):
            unsupported_claim_qids.append(qid)
        if any(c.startswith("MULTIDOC_") for c in issue_codes):
            multi_doc_issue_qids.append(qid)

        # 5. Determine automated_verification_status (never assigns HUMAN_VERIFIED automatically)
        if (
            any(c in SAFETY_FATAL_CODES for c in issue_codes)
            or "UNRESOLVABLE_SOURCE_ID" in issue_codes
            or "UNAPPROVED_PHASE2_SOURCE" in issue_codes
            or "SEMANTIC_NEAR_DUPLICATE_REDUNDANT" in issue_codes
            or ("MISSING_SUPPORTING_EVIDENCE" in issue_codes and behavior in {"answer", "uncertain_verify"})
        ):
            auto_status = "REJECTED"
        elif unmatched_after_count > 0 or any(c in CORRECTION_REQUIRED_CODES for c in issue_codes):
            auto_status = "CORRECTION_REQUIRED"
        elif (
            repaired_any
            or bool(issues)
            or bool(fin_res["computed_deltas"])
            or lang in {"hi", "hinglish"}
            or q_type in {"freshness_conflict", "adversarial_prompt_injection", "out_of_scope", "ambiguous_multi_turn"}
            or sem_info.get("difficulty_note")
        ):
            auto_status = "NEEDS_REVIEW"
        else:
            auto_status = "AUTO_PASS"

        status_counts[auto_status] += 1

        # Build concise verification notes & change trail
        notes: list[str] = []
        for idx_a, audit in enumerate(all_audits, start=1):
            if audit["repaired"] or audit["changes"] or not audit["is_exact_after"]:
                notes.append(
                    f"ev#{idx_a}({audit['url_id']}): {audit['repair_method']} | "
                    f"before={audit['was_exact_before']} -> after={audit['is_exact_after']} | "
                    f"raw_verified={audit['raw_file_verified']}"
                    + (f" | {'; '.join(audit['changes'])}" if audit["changes"] else "")
                )
        for delta_note in fin_res["computed_deltas"]:
            notes.append(f"computed_arithmetic: {delta_note}")
        for iss in issues:
            notes.append(f"[{iss['severity'].upper()}] {iss['code']}: {iss['detail']}")
        if sem_info.get("difficulty_note"):
            notes.append(f"difficulty_audit: {sem_info['difficulty_note']}")

        raw_paths_str = "; ".join(
            f"{m['url_id']}: {m['raw_file_path']}" for m in raw_sources_meta if m.get("raw_file_path")
        )
        page_nums_str = ", ".join(
            str(ev.get("page_number"))
            for ev in all_repaired_evs
            if ev.get("page_number") is not None
        )

        # Attach full Phase 4 audit metadata onto copy in corrected_candidates.jsonl
        rec["automated_verification_status"] = auto_status
        rec["human_verification_status"] = "pending"
        rec["verification_status"] = auto_status
        rec["verification_notes"] = notes
        rec["fact_check_issues"] = issues
        rec["computed_deltas"] = fin_res["computed_deltas"]
        rec["semantic_cluster_id"] = sem_info["semantic_cluster_id"]
        rec["max_similarity_to_other"] = sem_info["max_similarity_to_other"]
        rec["most_similar_qid"] = sem_info["most_similar_qid"]
        rec["difficulty_note"] = sem_info["difficulty_note"]
        rec["raw_source_files"] = raw_sources_meta
        rec["repair_audit"] = {
            "evidence_count": len(all_audits),
            "exact_before_count": sum(1 for a in all_audits if a["was_exact_before"]),
            "exact_after_count": sum(1 for a in all_audits if a["is_exact_after"]),
            "repaired_count": sum(1 for a in all_audits if a["repaired"]),
            "raw_file_verified_count": sum(1 for a in all_audits if a["raw_file_verified"]),
            "item_audits": all_audits,
        }
        rec["verified_at"] = verified_at

        corrected_records.append(rec)
        if auto_status == "REJECTED":
            rejected_records.append(rec)

        q_row_orig = queue_by_qid.get(qid, {})
        orig_risks = str(q_row_orig.get("Risk flags") or q_row_orig.get("risk_flags") or "|".join(rec.get("risk_flags") or []))

        ver_row = {
            "question_id": qid,
            "question_type": q_type,
            "primary_category": rec.get("primary_category"),
            "language": lang,
            "difficulty": rec.get("difficulty"),
            "expected_behavior": behavior,
            "automated_verification_status": auto_status,
            "human_verification_status": "pending",
            "evidence_items_total": len(all_audits),
            "evidence_exact_before": sum(1 for a in all_audits if a["was_exact_before"]),
            "evidence_exact_after": sum(1 for a in all_audits if a["is_exact_after"]),
            "evidence_repaired_count": sum(1 for a in all_audits if a["repaired"]),
            "raw_file_verified_count": sum(1 for a in all_audits if a["raw_file_verified"]),
            "issue_count": len(issues),
            "issue_codes": "|".join(issue_codes),
            "computed_deltas": "|".join(fin_res["computed_deltas"]),
            "unsupported_numbers": "|".join(fin_res["unsupported_numbers"]),
            "semantic_cluster_id": sem_info["semantic_cluster_id"],
            "max_similarity_to_other": sem_info["max_similarity_to_other"],
            "most_similar_qid": sem_info["most_similar_qid"],
            "difficulty_note": sem_info["difficulty_note"],
            "phase3_risk_flags": orig_risks,
            "raw_source_files": raw_paths_str,
            "pdf_page_numbers": page_nums_str,
            "verification_notes": " || ".join(notes),
            "verified_at": verified_at,
        }
        verification_rows.append(ver_row)

        if auto_status != "REJECTED":
            prio_score, prio_tier, prio_reasons = _compute_manual_review_priority(
                rec, auto_status, issues, repaired_any
            )
            ev_preview = " | ".join(
                f"[{ev.get('url_id')}] {str(ev.get('evidence_text') or '')[:220]}"
                for ev in all_repaired_evs[:3]
            )
            review_queue_rows.append(
                {
                    "review_priority_score": prio_score,
                    "manual_review_tier": prio_tier,
                    "question_id": qid,
                    "automated_verification_status": auto_status,
                    "human_verification_status": "pending",
                    "question_type": q_type,
                    "primary_category": rec.get("primary_category"),
                    "language": lang,
                    "difficulty": rec.get("difficulty"),
                    "requires_multi_document": bool(rec.get("requires_multi_document")),
                    "question": rec.get("question"),
                    "expected_answer": rec.get("expected_answer"),
                    "required_answer_points": " | ".join(rec.get("required_answer_points") or []),
                    "repaired_supporting_evidence": ev_preview,
                    "source_urls": " | ".join(rec.get("expected_source_urls") or []),
                    "raw_source_files": raw_paths_str,
                    "pdf_page_numbers": page_nums_str,
                    "issue_codes": "|".join(issue_codes),
                    "review_reasons": prio_reasons,
                    "verification_notes": " || ".join(notes),
                    "human_decision": "",
                    "reviewer_name": "",
                    "reviewed_at": "",
                    "reviewer_notes": "",
                }
            )

    # Sort manual review queue highest-priority first
    review_queue_rows.sort(
        key=lambda r: (-int(r["review_priority_score"]), str(r["question_id"]))
    )

    # Save Phase 4 benchmark verification files (NEVER touching candidate_ground_truth.jsonl)
    write_jsonl(eval_root / paths_cfg["corrected_candidates_jsonl"], corrected_records)
    write_jsonl(eval_root / paths_cfg["rejected_ground_truth_jsonl"], rejected_records)

    ver_df = pd.DataFrame(verification_rows)
    ver_csv_path = eval_root / paths_cfg["verification_results_csv"]
    ver_csv_path.parent.mkdir(parents=True, exist_ok=True)
    ver_df.to_csv(ver_csv_path, index=False, encoding="utf-8-sig")

    mrq_df = pd.DataFrame(review_queue_rows)
    mrq_csv_path = eval_root / paths_cfg["manual_review_queue_csv"]
    mrq_csv_path.parent.mkdir(parents=True, exist_ok=True)
    mrq_df.to_csv(mrq_csv_path, index=False, encoding="utf-8-sig")

    total_ev_before_rate = (
        round((top_ev_exact_before + turn_ev_exact_before) / total_evidence_items, 4)
        if total_evidence_items
        else 1.0
    )
    total_ev_after_rate = (
        round((top_ev_exact_after + turn_ev_exact_after) / total_evidence_items, 4)
        if total_evidence_items
        else 1.0
    )
    top_strict_before_rate = round(top_ev_strict_exact_before / top_ev_total, 4) if top_ev_total else 1.0
    top_before_rate = round(top_ev_exact_before / top_ev_total, 4) if top_ev_total else 1.0
    top_after_rate = round(top_ev_exact_after / top_ev_total, 4) if top_ev_total else 1.0

    tier_counts = Counter(str(r["manual_review_tier"]) for r in review_queue_rows)

    LOGGER.info(
        "Verified %d cases: %s | top_ev exact %.2f%% -> %.2f%% | all_ev exact %.2f%% -> %.2f%%",
        len(corrected_records),
        dict(status_counts),
        top_before_rate * 100,
        top_after_rate * 100,
        total_ev_before_rate * 100,
        total_ev_after_rate * 100,
    )

    return {
        "corrected_records": corrected_records,
        "rejected_records": rejected_records,
        "approved_sources": approved_sources,
        "all_pages": all_pages,
        "quality_by_id": quality_by_id,
        "sem_info_by_qid": sem_info_by_qid,
        "near_duplicate_pairs": near_duplicate_pairs,
        "stats": {
            "total_reviewed_cases": len(corrected_records),
            "automated_status_counts": dict(status_counts),
            "human_verified_cases": 0,
            "pending_manual_review_cases": len(review_queue_rows),
            "manual_review_tier_counts": dict(tier_counts),
            "top_level_evidence_items": top_ev_total,
            "top_level_strict_exact_before": top_ev_strict_exact_before,
            "top_level_strict_exact_rate_before": top_strict_before_rate,
            "top_level_exact_before": top_ev_exact_before,
            "top_level_exact_after": top_ev_exact_after,
            "top_level_exact_rate_before": top_before_rate,
            "top_level_exact_rate_after": top_after_rate,
            "turn_evidence_items": turn_ev_total,
            "turn_exact_before": turn_ev_exact_before,
            "turn_exact_after": turn_ev_exact_after,
            "all_evidence_items": total_evidence_items,
            "all_exact_before": top_ev_exact_before + turn_ev_exact_before,
            "all_exact_after": top_ev_exact_after + turn_ev_exact_after,
            "all_exact_rate_before": total_ev_before_rate,
            "all_exact_rate_after": total_ev_after_rate,
            "repaired_evidence_matches": repaired_item_count,
            "raw_file_verified_items": raw_file_verified_items,
            "repair_method_counts": dict(repair_method_counts),
            "issue_code_counts": dict(issue_code_counts),
            "financial_issue_count": len(financial_issue_qids),
            "financial_issue_qids": financial_issue_qids,
            "unsupported_or_incomplete_claim_count": len(unsupported_claim_qids),
            "unsupported_or_incomplete_claim_qids": unsupported_claim_qids,
            "multi_doc_issue_count": len(multi_doc_issue_qids),
            "multi_doc_issue_qids": multi_doc_issue_qids,
            "near_exact_semantic_duplicate_pairs": near_duplicate_pairs,
            "verified_at": verified_at,
        },
    }
