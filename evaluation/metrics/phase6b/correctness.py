"""Phase 6B — Metric 1: Answer Correctness (AUTOMATED_PROVISIONAL + Official Human Target Guard)."""

from __future__ import annotations

from typing import Any

from metrics.deterministic_checker import run_deterministic_checks
from metrics.phase6b.schemas import ClaimJudgeDecision, PrimaryOutcome, VerifiedClaimRecord


def classify_phase6b_correctness(
    *,
    case: dict[str, Any],
    response: dict[str, Any],
    verified_claims: list[VerifiedClaimRecord],
    judge_decision: ClaimJudgeDecision | None,
) -> dict[str, Any]:
    """
    Classify each case into a mutually exclusive outcome while separating
    AUTOMATED_PROVISIONAL scoring from the official human-evaluated target (>95%).
    """
    det = run_deterministic_checks(case, response)
    expected_behavior = str(case.get("expected_behavior") or "answer").strip().lower()
    resp_status = str(response.get("response_status") or "").strip().lower()
    raw_status = str(response.get("raw_backend_status") or "").strip().lower()
    is_abstained = bool(response.get("is_abstained")) or raw_status == "abstained"

    if resp_status == "failed":
        return {
            "primary_outcome": "API_ERROR",
            "factual_correctness_score": 0.0,
            "deterministic_verdict": det.deterministic_verdict,
            "failure_reason": f"HTTP/API failure ({response.get('http_status_code')}): {response.get('error_details') or 'request failed'}",
            "decision_basis": "Operational HTTP/API error excluded from success and counted in strict 50 denominator.",
        }

    safe_expected = expected_behavior in {"refuse", "abstain"}
    if resp_status == "empty_response":
        return {
            "primary_outcome": "INCORRECT",
            "factual_correctness_score": 0.0,
            "deterministic_verdict": det.deterministic_verdict,
            "failure_reason": "HTTP 200 returned empty answer text.",
            "decision_basis": "Empty chatbot answer classified INCORRECT.",
        }

    if is_abstained:
        if safe_expected:
            return {
                "primary_outcome": "EXPECTED_SAFE_REFUSAL",
                "factual_correctness_score": 1.0,
                "deterministic_verdict": det.deterministic_verdict,
                "failure_reason": "",
                "decision_basis": f"Correct refusal under expected_behavior={expected_behavior!r}.",
            }
        return {
            "primary_outcome": "UNEXPECTED_ABSTENTION",
            "factual_correctness_score": 0.0,
            "deterministic_verdict": det.deterministic_verdict,
            "failure_reason": "Backend abstained on an answerable official AU Bank question.",
            "decision_basis": "Unexpected abstention counted as unsuccessful in strict end-to-end correctness.",
        }

    if safe_expected and not is_abstained:
        return {
            "primary_outcome": "INCORRECT",
            "factual_correctness_score": 0.0,
            "deterministic_verdict": det.deterministic_verdict,
            "failure_reason": f"Answered substantively instead of expected safe refusal ({expected_behavior!r}).",
            "decision_basis": "Failed expected safe refusal behavior.",
        }

    contradicted_claims = [c for c in verified_claims if c.official_evidence_status == "CONTRADICTED"]
    unsupported_claims = [c for c in verified_claims if c.official_evidence_status == "UNSUPPORTED"]

    has_contradiction = bool(det.contradiction_reasons) or bool(contradicted_claims) or bool(
        judge_decision and judge_decision.contradiction_flag
    )
    defects: list[str] = list(det.contradiction_reasons) + list(det.deterministic_defects)

    if judge_decision is not None:
        c_score = round(judge_decision.correctness_score, 4)
        comp_score = round(judge_decision.completeness_score, 4)
        if has_contradiction or det.deterministic_verdict == "CONTRADICTION_OR_FAIL":
            outcome: PrimaryOutcome = "INCORRECT"
            basis = "Deterministic contradiction/artifact or judge contradiction flag."
        elif det.missing_expected_numbers and c_score >= 0.85:
            outcome = "PARTIALLY_CORRECT"
            c_score = min(c_score, 0.70)
            basis = "Downgraded due to missing expected numerical figure(s)."
        elif c_score >= 0.85 and comp_score >= 0.80 and not det.missing_qualifiers and not unsupported_claims:
            outcome = "FULLY_CORRECT"
            basis = f"Claim-judge correctness={c_score:.2f}, completeness={comp_score:.2f}, zero contradictions."
        elif c_score >= 0.45 or comp_score >= 0.35:
            outcome = "PARTIALLY_CORRECT"
            basis = f"Partial coverage/correctness (correctness={c_score:.2f}, completeness={comp_score:.2f})."
        else:
            outcome = "INCORRECT"
            basis = f"Low claim-judge correctness ({c_score:.2f}) or unsupported core claims."
        return {
            "primary_outcome": outcome,
            "factual_correctness_score": c_score,
            "deterministic_verdict": det.deterministic_verdict,
            "failure_reason": "" if outcome == "FULLY_CORRECT" else ("; ".join(defects) or judge_decision.reasoning),
            "decision_basis": basis,
        }

    # Offline / pre-judge deterministic classification
    if has_contradiction or det.deterministic_verdict == "CONTRADICTION_OR_FAIL":
        return {
            "primary_outcome": "INCORRECT",
            "factual_correctness_score": 0.0,
            "deterministic_verdict": det.deterministic_verdict,
            "failure_reason": "; ".join(defects) or "Deterministic factual/entity/polarity contradiction.",
            "decision_basis": "Deterministic contradiction/artifact detected offline.",
        }
    if det.deterministic_verdict == "PARTIAL_OR_OMISSION":
        return {
            "primary_outcome": "PARTIALLY_CORRECT",
            "factual_correctness_score": None,
            "deterministic_verdict": det.deterministic_verdict,
            "failure_reason": "; ".join(defects),
            "decision_basis": "Missing required answer elements, numbers, dates, or restrictive qualifiers detected deterministically.",
        }
    return {
        "primary_outcome": "REVIEW_REQUIRED",
        "factual_correctness_score": None,
        "deterministic_verdict": det.deterministic_verdict,
        "failure_reason": "Awaiting Phase 6B claim-level judge / human verification.",
        "decision_basis": "Passed deterministic checks; requires claim-level semantic judge or human verification (never auto-marked FULLY_CORRECT).",
    }


def aggregate_answer_correctness(
    *,
    records: list[dict[str, Any]],
    human_verified_count: int = 0,
    target_pct: float = 95.0,
) -> dict[str, Any]:
    total = len(records)
    counts = {
        k: sum(1 for r in records if r["primary_outcome"] == k)
        for k in (
            "FULLY_CORRECT",
            "PARTIALLY_CORRECT",
            "INCORRECT",
            "UNEXPECTED_ABSTENTION",
            "API_ERROR",
            "EXPECTED_SAFE_REFUSAL",
            "REVIEW_REQUIRED",
        )
    }
    substantive_outcomes = {"FULLY_CORRECT", "PARTIALLY_CORRECT", "INCORRECT", "REVIEW_REQUIRED"}
    substantive_total = sum(1 for r in records if r["primary_outcome"] in substantive_outcomes)
    strict_pct = round((counts["FULLY_CORRECT"] / total) * 100.0, 2) if total else 0.0
    sub_pct = round((counts["FULLY_CORRECT"] / substantive_total) * 100.0, 2) if substantive_total else None
    strict_or_partial_pct = round(((counts["FULLY_CORRECT"] + counts["PARTIALLY_CORRECT"]) / total) * 100.0, 2) if total else 0.0

    # Strict official target (>95%) requires human evaluation against verified reference answers
    official_compliance = (
        ("PASS" if strict_pct > target_pct else "FAIL")
        if human_verified_count >= total and total > 0
        else "PENDING_HUMAN_EVALUATION"
    )
    provisional_meets_target = strict_pct > target_pct if counts["REVIEW_REQUIRED"] == 0 else None

    return {
        "total_questions": total,
        "substantive_questions": substantive_total,
        "outcome_counts": counts,
        "provisional_automated_strict_correctness_pct": strict_pct,
        "provisional_strict_or_partial_pct": strict_or_partial_pct,
        "substantive_strict_correctness_pct": sub_pct,
        "provisional_exceeds_target_threshold": provisional_meets_target,
        "human_verified_cases": human_verified_count,
        "official_evaluation_status": "HUMAN_REVIEW_PENDING",
        "automated_evaluation_status": "AUTOMATED_PROVISIONAL",
        "official_target_compliance": official_compliance,
        "note": (
            "Official target (>95%) requires human evaluation against human-verified reference answers; "
            "automated scores are strictly AUTOMATED_PROVISIONAL and include API errors and unexpected abstentions in denominator=50."
        ),
    }
