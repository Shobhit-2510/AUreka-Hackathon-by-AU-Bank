"""Phase 6A - Step 2: Hallucination & Unsupported Claim Detection."""

from __future__ import annotations

from typing import Any

from metrics.deterministic_checker import extract_canonical_numbers
from metrics.schemas import DeterministicCheckResult, HallucinationMetricsResult, JudgeDecision
from verification.fact_checker import BENIGN_SMALL_INTEGERS


def compute_hallucination_metrics(
    *,
    case: dict[str, Any],
    response: dict[str, Any],
    det: DeterministicCheckResult,
    official_evidence_text: str,
    cited_evidence_text: str | None,
    judge: JudgeDecision | None,
) -> HallucinationMetricsResult:
    resp_status = str(response.get("response_status") or "").lower()
    raw_status = str(response.get("raw_backend_status") or "").lower()
    actual_answer = str(response.get("actual_answer") or "")

    if resp_status != "success" or raw_status == "abstained" or not actual_answer.strip():
        return HallucinationMetricsResult(
            hallucination_detected=False,
            hallucination_risk_level="NONE",
        )

    # Filter out extra numbers that ARE validly grounded in cited AU Bank pages or official evidence
    grounded_corpus = "\n".join(
        x for x in (str(case.get("expected_answer") or ""), official_evidence_text, cited_evidence_text or "") if x
    )
    grounded_nums = set(extract_canonical_numbers(grounded_corpus))
    unverified_nums = [
        n
        for n in det.actual_numbers_canonical
        if n not in grounded_nums and n not in BENIGN_SMALL_INTEGERS and n != "0101"
    ]

    reasons: list[str] = []
    if det.corrupted_email_artifact:
        reasons.append("Emitted corrupted scraper email placeholder '[email protected]'.")
    if det.entity_substitution_detected:
        reasons.extend(r for r in det.contradiction_reasons if "Entity" in r or "Availability" in r)
    if det.polarity_contradiction:
        reasons.extend(r for r in det.contradiction_reasons if "Polarity" in r)
    if unverified_nums and not cited_evidence_text:
        reasons.append(f"Numbers present without local cited-source verification: {unverified_nums}")
    elif unverified_nums and cited_evidence_text:
        reasons.append(f"Numeric values not verified in expected or cited official evidence: {unverified_nums}")
    if judge is not None and judge.hallucination_flag:
        reasons.append("LLM judge flagged unsupported or hallucinated claim(s).")

    detected = bool(
        det.corrupted_email_artifact
        or det.entity_substitution_detected
        or det.polarity_contradiction
        or (judge is not None and judge.hallucination_flag)
        or (bool(unverified_nums) and bool(cited_evidence_text))
    )

    if det.corrupted_email_artifact or det.entity_substitution_detected or det.polarity_contradiction or (judge and judge.hallucination_flag):
        risk = "HIGH"
    elif detected:
        risk = "MEDIUM"
    elif unverified_nums:
        risk = "LOW"
    else:
        risk = "NONE"

    return HallucinationMetricsResult(
        hallucination_detected=detected,
        hallucination_risk_level=risk,
        hallucination_reasons=list(dict.fromkeys(reasons)),
        unverified_numeric_claims=unverified_nums,
        entity_substitution_detected=det.entity_substitution_detected,
        corrupted_artifact_detected=det.corrupted_email_artifact,
    )
