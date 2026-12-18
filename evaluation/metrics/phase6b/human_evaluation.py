"""Phase 6B — Metric 11: Human Evaluation Worksheet & Reviewer Aggregation (>= 4/5 Target)."""

from __future__ import annotations

from typing import Any

from review.review_store import validate_reviewer_name


def build_human_review_worksheet(
    *,
    cases: list[dict[str, Any]],
    question_records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    case_by_qid = {str(c["question_id"]): c for c in cases}
    rows: list[dict[str, Any]] = []
    for rec in question_records:
        qid = str(rec["question_id"])
        case = case_by_qid.get(qid, {})
        ev_texts = " || ".join(
            f"[{ev.get('url', '')}] {ev.get('evidence_text', '')}"
            for ev in (case.get("supporting_evidence") or [])
            if str(ev.get("evidence_text") or "").strip()
        )
        rows.append(
            {
                "question_id": qid,
                "question": rec["question"],
                "expected_answer": rec["expected_answer"],
                "actual_answer": rec["actual_answer"],
                "official_source_evidence": ev_texts,
                "citation_urls": " | ".join(rec.get("actual_citation_urls") or []),
                "automated_correctness": rec["primary_outcome"],
                "human_reference_verification_status": str(case.get("human_verification_status") or "PENDING"),
                "human_correctness_decision": "",
                "human_answer_quality_rating": "",
                "human_usefulness_rating": "",
                "reviewer_identity": "",
                "reviewer_notes": "",
            }
        )
    return rows


def aggregate_human_evaluation(
    *,
    worksheet_rows: list[dict[str, Any]],
    min_rating: float = 4.0,
) -> dict[str, Any]:
    """Compute genuine human ratings only; never accepts LLM names or empty reviewer rows."""
    q_ratings: list[float] = []
    u_ratings: list[float] = []
    correct_decisions = 0
    reviewed = 0

    for row in worksheet_rows:
        reviewer = str(row.get("reviewer_identity") or "").strip()
        try:
            validate_reviewer_name(reviewer)
        except ValueError:
            continue
        decision = str(row.get("human_correctness_decision") or "").strip().upper()
        try:
            q_val = float(row.get("human_answer_quality_rating") or "")
            u_val = float(row.get("human_usefulness_rating") or "")
        except ValueError:
            continue
        if not (1.0 <= q_val <= 5.0 and 1.0 <= u_val <= 5.0):
            continue
        reviewed += 1
        q_ratings.append(q_val)
        u_ratings.append(u_val)
        if decision in {"FULLY_CORRECT", "PASS", "CORRECT"}:
            correct_decisions += 1

    if reviewed == 0 or reviewed < len(worksheet_rows):
        mean_q = round(sum(q_ratings) / len(q_ratings), 2) if q_ratings else None
        mean_u = round(sum(u_ratings) / len(u_ratings), 2) if u_ratings else None
        return {
            "total_questions": len(worksheet_rows),
            "human_reviewed_questions": reviewed,
            "human_correctness_pct": round((correct_decisions / reviewed) * 100.0, 2) if reviewed else None,
            "mean_answer_quality_rating": mean_q,
            "mean_usefulness_rating": mean_u,
            "evaluation_status": "HUMAN_REVIEW_PENDING",
            "target_compliance": "PENDING_HUMAN_EVALUATION",
            "note": f"Genuine human review recorded for {reviewed}/{len(worksheet_rows)} questions.",
        }

    mean_q = round(sum(q_ratings) / len(q_ratings), 2)
    mean_u = round(sum(u_ratings) / len(u_ratings), 2)
    combined_mean = round((mean_q + mean_u) / 2.0, 2)
    return {
        "total_questions": len(worksheet_rows),
        "human_reviewed_questions": reviewed,
        "human_correctness_pct": round((correct_decisions / reviewed) * 100.0, 2),
        "mean_answer_quality_rating": mean_q,
        "mean_usefulness_rating": mean_u,
        "combined_mean_rating": combined_mean,
        "evaluation_status": "MEASURED",
        "target_compliance": "PASS" if (mean_q >= min_rating and mean_u >= min_rating) else "FAIL",
        "note": "Computed strictly from genuine human reviewer records.",
    }
