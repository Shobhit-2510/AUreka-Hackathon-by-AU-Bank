"""Phase 6B — Metric 2: Claim-to-Source Citation & Source Accuracy (>95% Target)."""

from __future__ import annotations

from typing import Any

from metrics.citation_accuracy import canonicalize_url, is_homepage_url, is_official_au_url
from metrics.phase6b.schemas import VerifiedClaimRecord


def summarize_question_citations(
    *,
    case: dict[str, Any],
    response: dict[str, Any],
    verified_claims: list[VerifiedClaimRecord],
    allowed_domains: tuple[str, ...] = ("au.bank.in", "aubank.in"),
) -> dict[str, Any]:
    raw_cits = [c for c in (response.get("actual_citations") or []) if isinstance(c, dict) and c.get("url")]
    cited_urls = [str(c["url"]).strip() for c in raw_cits]
    exp_urls = [str(u).strip() for u in (case.get("expected_source_urls") or []) if str(u).strip()]

    official_all = bool(cited_urls and all(is_official_au_url(u, allowed_domains) for u in cited_urls))
    homepage_only = bool(cited_urls and all(is_homepage_url(u) for u in cited_urls))

    exp_canon = {canonicalize_url(u) for u in exp_urls}
    cited_canon = {canonicalize_url(u) for u in cited_urls}
    exact_match = bool(exp_canon and (exp_canon & cited_canon))

    total_claims = len(verified_claims)
    supported = sum(1 for c in verified_claims if c.cited_source_status == "SUPPORTED")
    unsupported = sum(1 for c in verified_claims if c.cited_source_status == "UNSUPPORTED")
    contradicted = sum(1 for c in verified_claims if c.cited_source_status == "CONTRADICTED")
    unverifiable = sum(1 for c in verified_claims if c.cited_source_status == "UNVERIFIABLE")
    missing_cits = sum(1 for c in verified_claims if not c.citation_present)

    valid_alt = bool(
        official_all
        and not homepage_only
        and not exact_match
        and (supported > 0 or total_claims == 0)
    )

    acc_pct = round((supported / total_claims) * 100.0, 2) if total_claims > 0 else None

    if not cited_urls:
        ver_result = "MISSING_CITATION"
    elif not official_all:
        ver_result = "UNOFFICIAL_URL"
    elif homepage_only:
        ver_result = "HOMEPAGE_FALLBACK_ONLY"
    elif contradicted > 0:
        ver_result = "CONTRADICTED_BY_SOURCE"
    elif total_claims == 0:
        ver_result = "NON_SUBSTANTIVE_OR_NO_CLAIMS"
    elif unverifiable == total_claims:
        ver_result = "UNVERIFIABLE_PENDING_CHECK"
    elif supported == total_claims:
        ver_result = "EXACT_SOURCE_SUPPORTED" if exact_match else "ALTERNATIVE_OFFICIAL_SOURCE_SUPPORTED"
    elif supported > 0:
        ver_result = "PARTIALLY_SUPPORTED_BY_CITATIONS"
    else:
        ver_result = "UNSUPPORTED_BY_CITATIONS"

    return {
        "cited_urls": cited_urls,
        "official_url_valid": official_all,
        "deep_official_url_present": bool(official_all and not homepage_only),
        "homepage_fallback_only": homepage_only,
        "exact_expected_source_match": exact_match,
        "valid_alternative_source_match": valid_alt,
        "total_factual_claims": total_claims,
        "supported_claims": supported,
        "unsupported_claims": unsupported,
        "contradicted_claims": contradicted,
        "unverifiable_claims": unverifiable,
        "missing_citation_claims": missing_cits,
        "citation_source_accuracy_pct": acc_pct,
        "citation_verification_result": ver_result,
    }


def aggregate_citation_source_accuracy(
    *,
    question_summaries: list[dict[str, Any]],
    all_claims: list[VerifiedClaimRecord],
    responses: list[dict[str, Any]],
    target_pct: float = 95.0,
) -> dict[str, Any]:
    total_claims = len(all_claims)
    supported = sum(1 for c in all_claims if c.cited_source_status == "SUPPORTED")
    unsupported = sum(1 for c in all_claims if c.cited_source_status == "UNSUPPORTED")
    contradicted = sum(1 for c in all_claims if c.cited_source_status == "CONTRADICTED")
    unverifiable = sum(1 for c in all_claims if c.cited_source_status == "UNVERIFIABLE")
    missing_citation = sum(1 for c in all_claims if not c.citation_present)
    claims_with_cited_evidence = sum(1 for c in all_claims if c.cited_evidence_available)

    url_present_responses = sum(1 for s in question_summaries if s["cited_urls"])
    official_valid_responses = sum(1 for s in question_summaries if s["official_url_valid"])
    deep_official_responses = sum(1 for s in question_summaries if s["deep_official_url_present"])
    homepage_fallback_responses = sum(1 for s in question_summaries if s["homepage_fallback_only"])
    exact_matches = sum(1 for s in question_summaries if s["exact_expected_source_match"])
    alt_matches = sum(1 for s in question_summaries if s["valid_alternative_source_match"])
    irrelevant_responses = sum(
        1
        for s in question_summaries
        if s["citation_verification_result"] in {"UNSUPPORTED_BY_CITATIONS", "CONTRADICTED_BY_SOURCE"}
    )

    acc_pct = round((supported / total_claims) * 100.0, 2) if total_claims > 0 else None
    worst_case_pct = round((supported / total_claims) * 100.0, 2) if total_claims > 0 else None
    best_case_pct = round(((supported + unverifiable) / total_claims) * 100.0, 2) if total_claims > 0 else None

    if total_claims == 0:
        eval_status = "NOT_MEASURABLE"
        compliance = "NOT_MEASURABLE"
    elif unverifiable > 0 and supported == 0 and unsupported == 0 and contradicted == 0:
        eval_status = "PARTIALLY_MEASURED"
        compliance = "NOT_MEASURABLE"
    elif unverifiable > 0:
        eval_status = "PARTIALLY_MEASURED"
        # If even best case fails > 95%, we already know target failed; otherwise NOT_MEASURABLE due to unverifiable share
        if best_case_pct is not None and not (best_case_pct > target_pct):
            compliance = "FAIL"
        elif acc_pct is not None and (acc_pct > target_pct):
            compliance = "PASS"
        else:
            compliance = "NOT_MEASURABLE"
    else:
        eval_status = "MEASURED"
        compliance = "PASS" if (acc_pct is not None and acc_pct > target_pct) else "FAIL"

    return {
        "total_factual_claims": total_claims,
        "supported_claim_count": supported,
        "unsupported_claim_count": unsupported,
        "contradicted_claim_count": contradicted,
        "unverifiable_claim_count": unverifiable,
        "missing_citation_claim_count": missing_citation,
        "claims_with_cited_evidence": claims_with_cited_evidence,
        "citation_source_accuracy_pct": acc_pct,
        "uncertainty_range_pct": [worst_case_pct, best_case_pct],
        "valid_official_url_rate_all_50_pct": round((official_valid_responses / max(1, len(responses))) * 100.0, 2),
        "deep_official_url_rate_all_50_pct": round((deep_official_responses / max(1, len(responses))) * 100.0, 2),
        "citations_present_responses": url_present_responses,
        "homepage_fallback_only_responses": homepage_fallback_responses,
        "exact_expected_source_matches": exact_matches,
        "valid_alternative_source_matches": alt_matches,
        "irrelevant_or_unsupported_citation_responses": irrelevant_responses,
        "evaluation_status": eval_status,
        "target_compliance": compliance,
        "denominator_description": "Total verifiable atomic factual claims extracted across substantive responses (excluding greetings/filler).",
    }
