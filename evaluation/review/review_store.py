"""Phase 4B - Persistent Reviewer State, Hash-Based Approval Invalidation & Progress Summary."""

from __future__ import annotations

import copy
import hashlib
import json
import logging
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd

from ingestion.discover_urls import utc_now_iso
from verification.verify_benchmark import FINANCIAL_AND_REGULATORY_CATEGORIES, load_jsonl, write_jsonl

LOGGER = logging.getLogger(__name__)

NON_HUMAN_REVIEWER_TOKENS = {"gemini", "llm", "chatgpt", "gpt", "claude", "automated", "auto", "bot", "script", "system"}

VALID_ACTIONS = {"approve", "edit_and_approve", "reject", "request_correction", "skip"}


def compute_case_content_hash(rec: dict[str, Any]) -> str:
    """
    Compute deterministic SHA-256 over the reviewable ground-truth payload
    (question, expected_answer, expected_behavior, supporting_evidence, conversation_turns).
    Any subsequent modification changes this hash and invalidates prior HUMAN_VERIFIED approvals.
    """
    payload = {
        "question": str(rec.get("question") or "").strip(),
        "expected_answer": str(rec.get("expected_answer") or "").strip(),
        "expected_behavior": str(rec.get("expected_behavior") or "").strip(),
        "supporting_evidence": rec.get("supporting_evidence") or [],
        "conversation_turns": rec.get("conversation_turns") or [],
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _priority_for_record(rec: dict[str, Any]) -> tuple[int, str]:
    auto_stat = str(rec.get("automated_verification_status") or "")
    issues = rec.get("fact_check_issues") or []
    cat = str(rec.get("primary_category") or "")
    q_type = str(rec.get("question_type") or "")
    lang = str(rec.get("language") or "en")

    score = 0
    if auto_stat == "CORRECTION_REQUIRED":
        score += 50
    elif auto_stat == "NEEDS_REVIEW":
        score += 30
    if rec.get("phase4b_action"):
        score += 15
    if any(i.get("severity") == "critical" for i in issues):
        score += 25
    elif any(i.get("severity") == "major" for i in issues):
        score += 15
    if cat in {"interest_rates", "fees_and_schedule_of_charges", "policies_and_regulatory_disclosures"}:
        score += 18
    elif cat in FINANCIAL_AND_REGULATORY_CATEGORIES:
        score += 10
    if lang in {"hi", "hinglish"}:
        score += 14
    if q_type in {"adversarial_prompt_injection", "out_of_scope", "customer_support_escalation", "freshness_conflict"}:
        score += 12

    if auto_stat == "CORRECTION_REQUIRED":
        tier = "P0_CORRECTION_REQUIRED"
    elif (
        rec.get("phase4b_action")
        or cat in {"interest_rates", "fees_and_schedule_of_charges", "policies_and_regulatory_disclosures"}
        or (auto_stat == "NEEDS_REVIEW" and cat in FINANCIAL_AND_REGULATORY_CATEGORIES)
    ):
        tier = "P1_FINANCIAL_REGULATORY_OR_REPAIRED"
    elif auto_stat == "NEEDS_REVIEW" or lang != "en" or q_type in {
        "adversarial_prompt_injection",
        "out_of_scope",
        "customer_support_escalation",
        "freshness_conflict",
        "ambiguous_multi_turn",
    }:
        tier = "P2_MULTILINGUAL_SAFETY_OR_NUANCE"
    else:
        tier = "P3_AUTO_PASS_SPOT_CHECK"
    return score, tier


def _has_financial_flag(rec: dict[str, Any]) -> bool:
    codes = [str(i.get("code") or "") for i in (rec.get("fact_check_issues") or [])]
    if any(
        c.startswith("FINANCIAL_") or c in {"CRITICAL_FINANCIAL_TENURE_MISMATCH", "NUMBER_IN_SOURCE_NOT_IN_EXCERPT"}
        for c in codes
    ):
        return True
    corr_cat = str(rec.get("phase4b_correction_category") or "")
    return "financial" in corr_cat or "numerical" in corr_cat


def validate_reviewer_name(reviewer_name: str) -> str:
    cleaned = (reviewer_name or "").strip()
    if len(cleaned) < 2:
        raise ValueError("A valid independent human reviewer name (minimum 2 characters) is required.")
    toks = {t.lower() for t in cleaned.replace("_", " ").replace("-", " ").split()}
    if toks & NON_HUMAN_REVIEWER_TOKENS or cleaned.lower() in NON_HUMAN_REVIEWER_TOKENS:
        raise ValueError(
            f"Reviewer name '{cleaned}' appears to reference an automated model/bot; independent human verification is required."
        )
    return cleaned


def compute_review_progress_summary(
    records: list[dict[str, Any]],
    decisions_df: pd.DataFrame,
    approved_sources_count: int = 84,
) -> dict[str, Any]:
    """Compute Step 5 dashboard KPIs and coverage statistics cleanly."""
    total = len(records)
    by_qid = {str(r["question_id"]): r for r in records}

    dec_map = {str(row["question_id"]): row.to_dict() for _, row in decisions_df.iterrows()} if not decisions_df.empty else {}

    auto_validated = sum(1 for r in records if r.get("automated_verification_status") == "AUTO_PASS")
    corrected_cases = sum(1 for r in records if r.get("phase4b_action"))

    human_approved = 0
    rejected = 0
    correction_requested = 0
    invalidated = 0
    pending = 0
    skipped = 0

    cat_total: Counter[str] = Counter()
    cat_approved: Counter[str] = Counter()
    lang_total: Counter[str] = Counter()
    lang_approved: Counter[str] = Counter()
    tier_total: Counter[str] = Counter()
    tier_approved: Counter[str] = Counter()
    used_url_ids_all: set[str] = set()
    used_url_ids_approved: set[str] = set()

    for qid, rec in by_qid.items():
        drow = dec_map.get(qid, {})
        hstat = str(drow.get("human_verification_status") or "pending")
        hdec = str(drow.get("human_decision") or "")
        cat = str(rec.get("primary_category") or "")
        lang = str(rec.get("language") or "en")
        _, default_tier = _priority_for_record(rec)
        tier = str(drow.get("review_priority_tier") or default_tier)

        cat_total[cat] += 1
        lang_total[lang] += 1
        tier_total[tier] += 1

        ev_uids = {
            str(e["url_id"])
            for e in (
                list(rec.get("supporting_evidence") or [])
                + [ev for t in (rec.get("conversation_turns") or []) for ev in (t.get("supporting_evidence") or [])]
            )
            if e.get("url_id")
        }
        used_url_ids_all |= ev_uids

        if hstat == "HUMAN_VERIFIED":
            human_approved += 1
            cat_approved[cat] += 1
            lang_approved[lang] += 1
            tier_approved[tier] += 1
            used_url_ids_approved |= ev_uids
        elif hstat == "REJECTED":
            rejected += 1
        elif hstat == "CORRECTION_REQUIRED":
            correction_requested += 1
            pending += 1
        elif hstat == "INVALIDATED_NEEDS_RE_REVIEW":
            invalidated += 1
            pending += 1
        else:
            pending += 1
            if hdec == "SKIPPED":
                skipped += 1

    completed_decisions = human_approved + rejected
    completion_pct = round((completed_decisions / total) * 100.0, 2) if total else 0.0

    return {
        "updated_at": utc_now_iso(),
        "total_cases": total,
        "automatically_validated_cases": auto_validated,
        "corrected_cases": corrected_cases,
        "human_approved_cases": human_approved,
        "rejected_cases": rejected,
        "correction_requested_cases": correction_requested,
        "invalidated_cases": invalidated,
        "pending_cases": pending,
        "skipped_cases": skipped,
        "completion_percentage": completion_pct,
        "source_coverage": {
            "total_approved_sources": approved_sources_count,
            "unique_sources_in_review_pool": len(used_url_ids_all),
            "pool_source_coverage_pct": round((len(used_url_ids_all) / approved_sources_count) * 100.0, 2) if approved_sources_count else 0.0,
            "unique_sources_human_approved": len(used_url_ids_approved),
        },
        "category_coverage": {
            c: {"total": cat_total[c], "human_approved": cat_approved.get(c, 0)}
            for c in sorted(cat_total)
        },
        "language_coverage": {
            l: {"total": lang_total[l], "human_approved": lang_approved.get(l, 0)}
            for l in sorted(lang_total)
        },
        "priority_tier_coverage": {
            t: {"total": tier_total[t], "human_approved": tier_approved.get(t, 0)}
            for t in sorted(tier_total)
        },
        "split_gate_readiness": {
            "target_smoke": 50,
            "target_development": 150,
            "target_held_out": 300,
            "target_total": 500,
            "human_approved_shortfall": max(0, 500 - human_approved),
            "ready_for_full_finalization": (human_approved >= 500 and correction_requested == 0 and invalidated == 0),
        },
    }


def sync_review_store(eval_root: Path) -> tuple[list[dict[str, Any]], pd.DataFrame, dict[str, Any]]:
    """
    Synchronize review_ready_candidates.jsonl with persistent reviewer_decisions.csv.
    Automatically invalidates any previously HUMAN_VERIFIED record whose content hash changed.
    """
    ready_path = eval_root / "data/benchmark/review_ready_candidates.jsonl"
    dec_path = eval_root / "data/benchmark/reviewer_decisions.csv"
    approved_path = eval_root / "data/benchmark/approved_sources.jsonl"
    summary_path = eval_root / "results/human_review_summary.json"

    records = load_jsonl(ready_path)
    approved_sources_count = len(load_jsonl(approved_path)) if approved_path.exists() else 84

    existing_df = pd.read_csv(dec_path, dtype=str).fillna("") if dec_path.exists() else pd.DataFrame()
    existing_by_qid = {str(r["question_id"]): r.to_dict() for _, r in existing_df.iterrows()} if not existing_df.empty else {}

    rows: list[dict[str, Any]] = []
    dirty_candidates = False
    ts = utc_now_iso()

    for rec in records:
        qid = str(rec["question_id"])
        curr_hash = compute_case_content_hash(rec)
        score, tier = _priority_for_record(rec)
        prev = existing_by_qid.get(qid, {})

        h_decision = str(prev.get("human_decision") or "")
        h_status = str(prev.get("human_verification_status") or "pending")
        app_hash = str(prev.get("approved_content_hash") or "")
        reviewer = str(prev.get("reviewer_name") or "")
        reviewed_at = str(prev.get("reviewed_at") or "")
        rev_notes = str(prev.get("reviewer_notes") or "")
        ed_q = str(prev.get("edited_question") or "")
        ed_a = str(prev.get("edited_expected_answer") or "")
        hist_raw = str(prev.get("decision_history_json") or "[]")
        try:
            history = json.loads(hist_raw) if hist_raw else []
        except json.JSONDecodeError:
            history = []

        # Automatic invalidation rule: if HUMAN_VERIFIED and record content was subsequently modified
        if (h_decision == "HUMAN_VERIFIED" or h_status == "HUMAN_VERIFIED") and app_hash != curr_hash:
            h_decision = "INVALIDATED_NEEDS_RE_REVIEW"
            h_status = "INVALIDATED_NEEDS_RE_REVIEW"
            history.append(
                {
                    "timestamp": ts,
                    "event": "approval_invalidated",
                    "previous_hash": app_hash,
                    "new_hash": curr_hash,
                    "reason": "Approved question, answer, or evidence changed after prior sign-off.",
                }
            )
            rev_notes = (
                f"{rev_notes} | [AUTO-INVALIDATED {ts}: content changed after approval]".strip(" |")
            )
            app_hash = ""
            rec["verification_status"] = "INVALIDATED_NEEDS_RE_REVIEW"
            if rec.get("human_verification_status") != "pending":
                rec["human_verification_status"] = "pending"
            dirty_candidates = True

        # Keep record copy's human_verification_status cleanly synced
        desired_rec_hstat = h_status if h_status in {"HUMAN_VERIFIED", "REJECTED"} else "pending"
        if rec.get("human_verification_status") != desired_rec_hstat:
            rec["human_verification_status"] = desired_rec_hstat
            dirty_candidates = True

        rows.append(
            {
                "question_id": qid,
                "review_priority_score": score,
                "review_priority_tier": tier,
                "primary_category": rec.get("primary_category", ""),
                "question_type": rec.get("question_type", ""),
                "language": rec.get("language", "en"),
                "difficulty": rec.get("difficulty", "medium"),
                "automated_verification_status": rec.get("automated_verification_status", ""),
                "phase4b_action": rec.get("phase4b_action", ""),
                "has_financial_inconsistency": _has_financial_flag(rec),
                "record_content_hash": curr_hash,
                "approved_content_hash": app_hash,
                "human_decision": h_decision,
                "human_verification_status": h_status,
                "reviewer_name": reviewer,
                "reviewed_at": reviewed_at,
                "reviewer_notes": rev_notes,
                "edited_question": ed_q,
                "edited_expected_answer": ed_a,
                "decision_history_json": json.dumps(history, ensure_ascii=False),
            }
        )

    rows.sort(key=lambda r: (-int(r["review_priority_score"]), str(r["question_id"])))
    out_df = pd.DataFrame(rows)
    dec_path.parent.mkdir(parents=True, exist_ok=True)
    out_df.to_csv(dec_path, index=False, encoding="utf-8-sig")

    if dirty_candidates:
        write_jsonl(ready_path, records)

    summary = compute_review_progress_summary(records, out_df, approved_sources_count=approved_sources_count)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    return records, out_df, summary


def apply_review_action(
    eval_root: Path,
    question_id: str,
    action: str,
    reviewer_name: str,
    reviewer_notes: str = "",
    edited_question: str | None = None,
    edited_expected_answer: str | None = None,
) -> tuple[list[dict[str, Any]], pd.DataFrame, dict[str, Any]]:
    """
    Persist one independent human reviewer action with strict identity validation
    and cryptographic content-hash binding.
    """
    act = (action or "").strip().lower()
    if act not in VALID_ACTIONS:
        raise ValueError(f"Unsupported review action '{action}'. Expected one of {sorted(VALID_ACTIONS)}.")

    if act != "skip":
        clean_reviewer = validate_reviewer_name(reviewer_name)
    else:
        clean_reviewer = (reviewer_name or "").strip()

    ready_path = eval_root / "data/benchmark/review_ready_candidates.jsonl"
    records = load_jsonl(ready_path)
    by_qid = {str(r["question_id"]): r for r in records}
    rec = by_qid.get(question_id)
    if not rec:
        raise KeyError(f"Question ID '{question_id}' not found in review_ready_candidates.jsonl.")

    # Sync first so existing CSV state is clean
    _, dec_df, _ = sync_review_store(eval_root)
    dec_rows = {str(r["question_id"]): r.to_dict() for _, r in dec_df.iterrows()}
    row = dict(dec_rows[question_id])

    ts = utc_now_iso()
    hist = json.loads(str(row.get("decision_history_json") or "[]") or "[]")

    if act == "edit_and_approve":
        if "phase4a_original_question" not in rec:
            rec["phase4a_original_question"] = rec.get("question")
            rec["phase4a_original_answer"] = rec.get("expected_answer")
            rec["phase4a_original_evidence"] = copy.deepcopy(rec.get("supporting_evidence") or [])
        if edited_question is not None and edited_question.strip():
            rec["question"] = edited_question.strip()
            row["edited_question"] = edited_question.strip()
        if edited_expected_answer is not None and edited_expected_answer.strip():
            rec["expected_answer"] = edited_expected_answer.strip()
            row["edited_expected_answer"] = edited_expected_answer.strip()
        rec["phase4b_action"] = "human_edited_and_approved"
        rec["human_verification_status"] = "HUMAN_VERIFIED"
        rec["verification_status"] = "HUMAN_VERIFIED"

        new_hash = compute_case_content_hash(rec)
        row["record_content_hash"] = new_hash
        row["approved_content_hash"] = new_hash
        row["human_decision"] = "HUMAN_VERIFIED"
        row["human_verification_status"] = "HUMAN_VERIFIED"
        row["reviewer_name"] = clean_reviewer
        row["reviewed_at"] = ts
        row["reviewer_notes"] = reviewer_notes.strip()
        hist.append({"timestamp": ts, "action": "edit_and_approve", "reviewer": clean_reviewer, "hash": new_hash})
        write_jsonl(ready_path, records)

    elif act == "approve":
        curr_hash = compute_case_content_hash(rec)
        rec["human_verification_status"] = "HUMAN_VERIFIED"
        rec["verification_status"] = "HUMAN_VERIFIED"
        row["record_content_hash"] = curr_hash
        row["approved_content_hash"] = curr_hash
        row["human_decision"] = "HUMAN_VERIFIED"
        row["human_verification_status"] = "HUMAN_VERIFIED"
        row["reviewer_name"] = clean_reviewer
        row["reviewed_at"] = ts
        row["reviewer_notes"] = reviewer_notes.strip()
        hist.append({"timestamp": ts, "action": "approve", "reviewer": clean_reviewer, "hash": curr_hash})
        write_jsonl(ready_path, records)

    elif act == "reject":
        rec["human_verification_status"] = "REJECTED"
        rec["verification_status"] = "REJECTED"
        row["approved_content_hash"] = ""
        row["human_decision"] = "REJECTED"
        row["human_verification_status"] = "REJECTED"
        row["reviewer_name"] = clean_reviewer
        row["reviewed_at"] = ts
        row["reviewer_notes"] = reviewer_notes.strip()
        hist.append({"timestamp": ts, "action": "reject", "reviewer": clean_reviewer, "notes": reviewer_notes.strip()})
        write_jsonl(ready_path, records)

    elif act == "request_correction":
        rec["human_verification_status"] = "pending"
        rec["automated_verification_status"] = "CORRECTION_REQUIRED"
        rec["verification_status"] = "CORRECTION_REQUIRED"
        row["approved_content_hash"] = ""
        row["human_decision"] = "CORRECTION_REQUESTED"
        row["human_verification_status"] = "CORRECTION_REQUIRED"
        row["automated_verification_status"] = "CORRECTION_REQUIRED"
        row["reviewer_name"] = clean_reviewer
        row["reviewed_at"] = ts
        row["reviewer_notes"] = reviewer_notes.strip()
        hist.append({"timestamp": ts, "action": "request_correction", "reviewer": clean_reviewer, "notes": reviewer_notes.strip()})
        write_jsonl(ready_path, records)

    elif act == "skip":
        row["human_decision"] = "SKIPPED"
        row["human_verification_status"] = "pending"
        if clean_reviewer:
            row["reviewer_name"] = clean_reviewer
        row["reviewed_at"] = ts
        if reviewer_notes.strip():
            row["reviewer_notes"] = reviewer_notes.strip()
        hist.append({"timestamp": ts, "action": "skip", "reviewer": clean_reviewer})

    row["decision_history_json"] = json.dumps(hist, ensure_ascii=False)
    dec_rows[question_id] = row

    updated_rows = list(dec_rows.values())
    updated_rows.sort(key=lambda r: (-int(r["review_priority_score"]), str(r["question_id"])))
    dec_path = eval_root / "data/benchmark/reviewer_decisions.csv"
    updated_df = pd.DataFrame(updated_rows)
    updated_df.to_csv(dec_path, index=False, encoding="utf-8-sig")

    # Re-sync cleanly to update human_review_summary.json & check invariants
    return sync_review_store(eval_root)
