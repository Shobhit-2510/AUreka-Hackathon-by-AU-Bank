"""Phase 6A - Step 2: Answer Completeness & Required Answer Point Coverage."""

from __future__ import annotations

from typing import Any

from metrics.schemas import CompletenessMetricsResult, DeterministicCheckResult, JudgeDecision


def compute_completeness_metrics(
    *,
    case: dict[str, Any],
    response: dict[str, Any],
    det: DeterministicCheckResult,
    judge: JudgeDecision | None,
) -> CompletenessMetricsResult:
    req_points = [str(p) for p in (case.get("required_answer_points") or []) if str(p).strip()]
    total_pts = len(req_points)
    resp_status = str(response.get("response_status") or "").lower()
    raw_status = str(response.get("raw_backend_status") or "").lower()
    is_abstained = bool(response.get("is_abstained")) or raw_status == "abstained"
    expected_behavior = str(case.get("expected_behavior") or "answer").lower()

    if resp_status != "success":
        return CompletenessMetricsResult(
            answer_completeness_score=0.0,
            required_point_coverage_score=0.0 if total_pts else None,
            required_points_total=total_pts,
            required_points_matched=0,
            missing_points=req_points,
        )

    if is_abstained:
        safe = expected_behavior in {"refuse", "abstain", "escalate"}
        return CompletenessMetricsResult(
            answer_completeness_score=1.0 if safe else 0.0,
            required_point_coverage_score=(1.0 if safe else 0.0) if total_pts else None,
            required_points_total=total_pts,
            required_points_matched=total_pts if safe else 0,
            missing_points=[] if safe else req_points,
        )

    matched_cnt = len(det.matched_required_points)
    det_cov = det.required_point_coverage
    if judge is not None and det_cov is not None:
        comp_score = round(0.65 * judge.completeness_score + 0.35 * det_cov, 4)
        missing = judge.missing_answer_points or det.missing_required_points
    elif judge is not None:
        comp_score = round(judge.completeness_score, 4)
        missing = judge.missing_answer_points
    else:
        comp_score = det_cov
        missing = det.missing_required_points

    return CompletenessMetricsResult(
        answer_completeness_score=comp_score,
        required_point_coverage_score=det_cov,
        required_points_total=total_pts,
        required_points_matched=matched_cnt,
        missing_points=list(dict.fromkeys(str(m) for m in missing if str(m).strip())),
        missing_qualifiers=list(det.missing_qualifiers),
    )
