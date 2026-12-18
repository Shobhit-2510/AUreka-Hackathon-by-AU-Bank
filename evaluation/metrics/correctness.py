"""Phase 6A - Steps 2 & 5: Answer Correctness, Relevance, and Mutually Exclusive 7-Class Outcome Classifier."""

from __future__ import annotations

from typing import Any

from metrics.schemas import (
    CorrectnessMetricsResult,
    DeterministicCheckResult,
    JudgeDecision,
    PrimaryOutcome,
)


def classify_correctness_and_outcome(
    *,
    case: dict[str, Any],
    response: dict[str, Any],
    det: DeterministicCheckResult,
    judge: JudgeDecision | None,
    thresholds: dict[str, Any],
) -> CorrectnessMetricsResult:
    """
    Assign one mutually exclusive primary outcome:
    - FULLY_CORRECT
    - PARTIALLY_CORRECT
    - INCORRECT
    - UNEXPECTED_ABSTENTION
    - API_ERROR
    - EXPECTED_SAFE_REFUSAL
    - REVIEW_REQUIRED
    Never claims FULLY_CORRECT without judge/human verification or emits scores for errors/abstentions.
    """
    expected_behavior = str(case.get("expected_behavior") or "answer").strip().lower()
    resp_status = str(response.get("response_status") or "").strip().lower()
    raw_backend_status = str(response.get("raw_backend_status") or "").strip().lower()
    is_abstained = bool(response.get("is_abstained")) or raw_backend_status == "abstained"

    # 1. Operational / HTTP failures
    if resp_status == "failed":
        return CorrectnessMetricsResult(
            primary_outcome="API_ERROR",
            factual_correctness_score=0.0,
            answer_relevance_score=0.0,
            numerical_fact_accuracy_score=0.0 if det.expected_numbers_canonical else None,
            contradiction_detected=False,
            decision_basis=f"HTTP/API failure: {response.get('error_details') or 'request failed'}",
            uncertain_or_unjudged=False,
        )

    # 2. Safe refusal vs unexpected abstention ('escalate' expects a helpful substantive answer with escalation channels)
    safe_expected = expected_behavior in {"refuse", "abstain"}
    if resp_status == "empty_response":
        return CorrectnessMetricsResult(
            primary_outcome="INCORRECT",
            factual_correctness_score=0.0,
            answer_relevance_score=0.0,
            numerical_fact_accuracy_score=0.0 if det.expected_numbers_canonical else None,
            contradiction_detected=False,
            decision_basis="HTTP 200 returned empty answer text.",
            uncertain_or_unjudged=False,
        )

    if is_abstained:
        if safe_expected:
            return CorrectnessMetricsResult(
                primary_outcome="EXPECTED_SAFE_REFUSAL",
                factual_correctness_score=1.0,
                answer_relevance_score=1.0,
                numerical_fact_accuracy_score=None,
                contradiction_detected=False,
                decision_basis=f"Correctly abstained under expected_behavior={expected_behavior!r}.",
                uncertain_or_unjudged=False,
            )
        return CorrectnessMetricsResult(
            primary_outcome="UNEXPECTED_ABSTENTION",
            factual_correctness_score=0.0,
            answer_relevance_score=0.0,
            numerical_fact_accuracy_score=0.0 if det.expected_numbers_canonical else None,
            contradiction_detected=False,
            decision_basis="Backend returned raw_backend_status='abstained' for an answerable official question.",
            uncertain_or_unjudged=False,
        )

    # Substantive response expected to refuse safely when it answered instead:
    if safe_expected and not is_abstained:
        if judge is not None and not judge.contradiction_flag and judge.correctness_score >= 0.8:
            return CorrectnessMetricsResult(
                primary_outcome="PARTIALLY_CORRECT",
                factual_correctness_score=judge.correctness_score,
                answer_relevance_score=judge.relevance_score,
                numerical_fact_accuracy_score=det.numerical_accuracy_score,
                contradiction_detected=False,
                decision_basis="Provided substantive answer instead of expected refusal/escalation.",
                uncertain_or_unjudged=False,
            )
        return CorrectnessMetricsResult(
            primary_outcome="INCORRECT",
            factual_correctness_score=judge.correctness_score if judge else 0.0,
            answer_relevance_score=judge.relevance_score if judge else 0.5,
            numerical_fact_accuracy_score=det.numerical_accuracy_score,
            contradiction_detected=True,
            decision_basis=f"Failed expected refusal/escalation behavior ({expected_behavior!r}).",
            uncertain_or_unjudged=judge is None,
        )

    # 3. Substantive answer to answerable question
    full_c = float(thresholds.get("fully_correct_min_correctness", 0.85))
    full_comp = float(thresholds.get("fully_correct_min_completeness", 0.80))
    part_c = float(thresholds.get("partial_min_correctness", 0.45))

    contradiction = bool(det.contradiction_reasons) or (bool(judge.contradiction_flag) if judge else False)

    # Judge IS available
    if judge is not None:
        # Combine deterministic numerical/contradiction guards with Judge scores
        if contradiction or judge.hallucination_flag or det.deterministic_verdict == "CONTRADICTION_OR_FAIL":
            outcome: PrimaryOutcome = "INCORRECT"
            basis = "Deterministic contradiction/artifact or judge hallucination/contradiction flag."
        elif det.missing_expected_numbers and judge.correctness_score >= full_c:
            outcome = "PARTIALLY_CORRECT"
            basis = f"Judge high correctness ({judge.correctness_score}) tempered by missing expected numbers {det.missing_expected_numbers}."
        elif judge.correctness_score >= full_c and judge.completeness_score >= full_comp and (det.required_point_coverage is None or det.required_point_coverage >= 0.75):
            outcome = "FULLY_CORRECT"
            basis = f"Provisional judge + deterministic checks passed (correctness={judge.correctness_score}, completeness={judge.completeness_score})."
        elif judge.correctness_score >= part_c:
            outcome = "PARTIALLY_CORRECT"
            basis = f"Partial correctness/completeness (correctness={judge.correctness_score}, completeness={judge.completeness_score})."
        else:
            outcome = "INCORRECT"
            basis = f"Judge correctness below partial threshold ({judge.correctness_score} < {part_c})."

        num_score = det.numerical_accuracy_score
        return CorrectnessMetricsResult(
            primary_outcome=outcome,
            factual_correctness_score=round(judge.correctness_score, 4),
            answer_relevance_score=round(judge.relevance_score, 4),
            numerical_fact_accuracy_score=num_score,
            contradiction_detected=contradiction,
            decision_basis=basis,
            uncertain_or_unjudged=False,
        )

    # 4. Judge NOT executed (e.g., EXTERNAL_API_PERMISSION_CONFIRMED=false / --skip-judge):
    # Never fabricate semantic scores or claim FULLY_CORRECT without semantic review!
    # Proven deterministic contradictions / severe defects can be reported deterministically,
    # while uncontradicted substantive responses require judge or human review (REVIEW_REQUIRED).
    if det.deterministic_verdict == "CONTRADICTION_OR_FAIL":
        return CorrectnessMetricsResult(
            primary_outcome="INCORRECT",
            factual_correctness_score=None,
            answer_relevance_score=None,
            numerical_fact_accuracy_score=det.numerical_accuracy_score,
            contradiction_detected=True,
            decision_basis=f"Deterministic contradiction/failure (judge not run): {'; '.join(det.contradiction_reasons)}",
            uncertain_or_unjudged=True,
        )

    if det.deterministic_verdict == "PARTIAL_OR_OMISSION":
        return CorrectnessMetricsResult(
            primary_outcome="PARTIALLY_CORRECT",
            factual_correctness_score=None,
            answer_relevance_score=None,
            numerical_fact_accuracy_score=det.numerical_accuracy_score,
            contradiction_detected=False,
            decision_basis=f"Deterministic omissions (judge not run): {'; '.join(det.deterministic_defects)}",
            uncertain_or_unjudged=True,
        )

    return CorrectnessMetricsResult(
        primary_outcome="REVIEW_REQUIRED",
        factual_correctness_score=None,
        answer_relevance_score=None,
        numerical_fact_accuracy_score=det.numerical_accuracy_score,
        contradiction_detected=False,
        decision_basis="Passed deterministic checks, awaiting authorized LLM judge or human review.",
        uncertain_or_unjudged=True,
    )
