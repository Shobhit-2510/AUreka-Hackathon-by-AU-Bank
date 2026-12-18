"""Phase 6B — Metric 4: Claim-Level Unsupported-Claim Rate (<1% Target)."""

from __future__ import annotations

from typing import Any

from metrics.phase6b.schemas import VerifiedClaimRecord


def aggregate_unsupported_claim_rate(
    *,
    all_claims: list[VerifiedClaimRecord],
    target_pct: float = 1.0,
) -> dict[str, Any]:
    total = len(all_claims)
    if total == 0:
        return {
            "total_factual_claims": 0,
            "supported_claims": 0,
            "unsupported_claims": 0,
            "contradicted_claims": 0,
            "unverifiable_claims": 0,
            "unsupported_plus_contradicted_claims": 0,
            "evidence_coverage_pct": 0.0,
            "unsupported_claim_rate_pct": None,
            "uncertainty_range_pct": None,
            "evaluation_status": "NOT_MEASURABLE",
            "target_compliance": "NOT_APPLICABLE",
            "note": "NOT_APPLICABLE: zero verifiable factual claims available.",
        }

    supported = sum(1 for c in all_claims if c.official_evidence_status == "SUPPORTED")
    unsupported = sum(1 for c in all_claims if c.official_evidence_status == "UNSUPPORTED")
    contradicted = sum(1 for c in all_claims if c.official_evidence_status == "CONTRADICTED")
    unverifiable = sum(1 for c in all_claims if c.official_evidence_status == "UNVERIFIABLE")
    with_evidence = sum(1 for c in all_claims if c.official_evidence_available)

    numer = unsupported + contradicted
    confirmed_rate = round((numer / total) * 100.0, 2)
    worst_case_rate = round(((numer + unverifiable) / total) * 100.0, 2)
    ev_cov = round((with_evidence / total) * 100.0, 2)

    # Strict '< 1%' comparison
    if unverifiable == 0:
        eval_status = "MEASURED"
        compliance = "PASS" if confirmed_rate < target_pct else "FAIL"
    else:
        eval_status = "PARTIALLY_MEASURED"
        if not (confirmed_rate < target_pct):
            # Already >= 1% even before resolving unverifiable claims
            compliance = "FAIL"
        else:
            compliance = "NOT_MEASURABLE"

    return {
        "total_factual_claims": total,
        "supported_claims": supported,
        "unsupported_claims": unsupported,
        "contradicted_claims": contradicted,
        "unverifiable_claims": unverifiable,
        "unsupported_plus_contradicted_claims": numer,
        "evidence_coverage_pct": ev_cov,
        "unsupported_claim_rate_pct": confirmed_rate,
        "uncertainty_range_pct": [confirmed_rate, worst_case_rate],
        "evaluation_status": eval_status,
        "target_compliance": compliance,
        "note": (
            f"Confirmed rate excludes {unverifiable} UNVERIFIABLE claim(s); "
            f"if all UNVERIFIABLE claims were unsupported, rate rises to {worst_case_rate}%."
            if unverifiable > 0
            else "All extracted factual claims verified against official evidence."
        ),
    }
