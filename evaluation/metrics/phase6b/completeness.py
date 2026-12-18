"""Phase 6B — Metric 3: Answer Completeness (>90% Target)."""

from __future__ import annotations

import re
from typing import Any

from metrics.deterministic_checker import (
    extract_canonical_numbers,
    extract_tenures_canonical,
    run_deterministic_checks,
)
from metrics.phase6b.schemas import ClaimJudgeDecision
from verification.fact_checker import BENIGN_SMALL_INTEGERS, STOPWORDS

_SYNONYM_GROUPS: tuple[tuple[str, ...], ...] = (
    ("amb", "average monthly balance", "minimum balance", "monthly average balance"),
    ("ovl", "overlimit", "over limit", "above limit"),
    ("fee", "fees", "charge", "charges", "tariff"),
    ("free", "nil", "zero fee", "no charge", "waived", "without any charges"),
    ("maximum", "up to", "upto", "max", "limit"),
    ("deposit", "invest", "investment", "amount"),
    ("senior", "senior citizen", "elderly"),
    ("women", "woman", "female", "mahila"),
    ("prior", "advance", "beforehand"),
    ("intimation", "notice", "notification"),
    ("disabled", "turned off", "off by default", "deactivated"),
    ("rta", "registrar and share transfer agent"),
    ("demat", "dematerialised", "16 digit", "16-digit", "sixteen-digit"),
    ("rural", "gram panchayat", "village"),
)

_EXTRA_POINT_STOPWORDS: frozenset[str] = frozenset({
    "required", "changes", "change", "before", "after", "details", "detail",
    "mentioned", "applicable", "process", "steps", "method", "status", "rule", "rules",
})


def _norm_semantic_point(point: str, actual_answer: str, act_nums: set[str], act_tenures: set[str]) -> bool:
    pt_nums = [n for n in extract_canonical_numbers(point) if n not in BENIGN_SMALL_INTEGERS]
    if pt_nums and any(n not in act_nums for n in pt_nums):
        return False

    pt_tens = extract_tenures_canonical(point)
    if pt_tens and any(t not in act_tenures for t in pt_tens):
        return False

    act_low = re.sub(r"\s+", " ", (actual_answer or "").lower())
    pt_low = re.sub(r"\s+", " ", (point or "").lower())

    # Strip boilerplate instructions cleanly
    cleaned = re.sub(
        r"(?i)\b(?:must mention|state that|mention|identify|clarify that|include|note that|specify|highlight)\b",
        " ",
        pt_low,
    )
    toks = [
        t
        for t in re.findall(r"[a-z0-9.%]+", cleaned)
        if len(t) >= 3 and t not in STOPWORDS and t not in _EXTRA_POINT_STOPWORDS
    ]
    if not toks:
        return True

    # Exclude raw punctuation/number formatting tokens already verified by extract_canonical_numbers above
    alpha_toks = [t for t in toks if any(ch.isalpha() for ch in t)]
    if not alpha_toks:
        return True

    matched_toks = 0
    for tok in alpha_toks:
        if tok in act_low:
            matched_toks += 1
            continue
        matched_via_syn = False
        for grp in _SYNONYM_GROUPS:
            if tok in grp or any(tok in g for g in grp):
                if any(alias in act_low for alias in grp):
                    matched_via_syn = True
                    break
        if matched_via_syn:
            matched_toks += 1

    return (matched_toks / len(alpha_toks)) >= 0.50


def compute_phase6b_completeness(
    *,
    case: dict[str, Any],
    response: dict[str, Any],
    judge_decision: ClaimJudgeDecision | None = None,
) -> dict[str, Any]:
    """
    Completeness = Correctly covered required answer elements / Total required answer elements * 100.
    Unexpected abstentions and API errors receive 0.0% end-to-end completeness for answerable questions.
    Missing or contradicted numerical/required elements cannot earn full credit.
    """
    req_points = [str(p).strip() for p in (case.get("required_answer_points") or []) if str(p).strip()]
    total_pts = len(req_points)
    resp_status = str(response.get("response_status") or "").lower()
    raw_status = str(response.get("raw_backend_status") or "").lower()
    is_abstained = bool(response.get("is_abstained")) or raw_status == "abstained"
    expected_behavior = str(case.get("expected_behavior") or "answer").lower()
    actual_answer = str(response.get("actual_answer") or "")

    if resp_status != "success" or not actual_answer.strip():
        return {
            "completeness_pct": 0.0,
            "required_elements_total": total_pts,
            "required_elements_covered": 0,
            "covered_required_elements": [],
            "missing_required_elements": req_points,
            "missing_qualifiers": [],
            "method": "non_substantive_api_failure",
        }

    if is_abstained:
        safe = expected_behavior in {"refuse", "abstain"}
        return {
            "completeness_pct": 100.0 if safe else 0.0,
            "required_elements_total": total_pts,
            "required_elements_covered": total_pts if safe else 0,
            "covered_required_elements": req_points if safe else [],
            "missing_required_elements": [] if safe else req_points,
            "missing_qualifiers": [],
            "method": "expected_safe_refusal" if safe else "unexpected_abstention",
        }

    det = run_deterministic_checks(case, response)
    act_nums = set(det.actual_numbers_canonical)
    act_tens = set(extract_tenures_canonical(actual_answer))

    if total_pts == 0:
        if det.contradiction_reasons:
            pct = 0.0
        elif judge_decision is not None:
            pct = round(judge_decision.completeness_score * 100.0, 2)
        else:
            pct = 100.0 if not det.missing_expected_numbers and not det.missing_qualifiers else 50.0
        return {
            "completeness_pct": pct,
            "required_elements_total": 0,
            "required_elements_covered": 0,
            "covered_required_elements": [],
            "missing_required_elements": [],
            "missing_qualifiers": list(det.missing_qualifiers),
            "method": "no_explicit_points_fallback",
        }

    # Combine semantic element match + claim judge missing/covered points, while denying credit if numbers/contradictions fail
    covered: list[str] = []
    missing: list[str] = []
    judge_missing_low = " | ".join(m.lower() for m in (judge_decision.missing_required_points if judge_decision else []))
    judge_covered_set = {m.strip().lower() for m in (judge_decision.covered_required_points if judge_decision else [])}

    for pt in req_points:
        det_ok = _norm_semantic_point(pt, actual_answer, act_nums, act_tens)
        pt_nums = [n for n in extract_canonical_numbers(pt) if n not in BENIGN_SMALL_INTEGERS]
        num_fail = any(n not in act_nums for n in pt_nums)

        if det.corrupted_email_artifact and any(w in pt.lower() for w in ("email", "contact", "investorrelations", "@")):
            missing.append(pt)
        elif det.entity_substitution_detected and any(w in pt.lower() for w in ("care plus", "online", "product")):
            missing.append(pt)
        elif det.polarity_contradiction:
            missing.append(pt)
        elif num_fail:
            missing.append(pt)
        elif judge_decision is not None:
            if pt.lower() in judge_covered_set:
                covered.append(pt)
            elif any(tok in judge_missing_low for tok in re.findall(r"[a-z0-9]{4,}", pt.lower())[:2]) and not det_ok:
                missing.append(pt)
            elif det_ok:
                covered.append(pt)
            else:
                missing.append(pt)
        else:
            if det_ok:
                covered.append(pt)
            else:
                missing.append(pt)

    pct = round((len(covered) / total_pts) * 100.0, 2)
    # Missing mandatory qualifier or uncaptured expected number caps completeness below 100%
    if (det.missing_qualifiers or det.missing_expected_numbers) and pct >= 100.0:
        pct = round(max(0.0, ((len(covered) - 0.5) / total_pts) * 100.0), 2)

    return {
        "completeness_pct": pct,
        "required_elements_total": total_pts,
        "required_elements_covered": len(covered),
        "covered_required_elements": covered,
        "missing_required_elements": missing,
        "missing_qualifiers": list(det.missing_qualifiers),
        "method": "semantic_judge_plus_deterministic" if judge_decision else "semantic_token_numeric_deterministic",
    }


def aggregate_completeness(
    *,
    records: list[dict[str, Any]],
    target_pct: float = 90.0,
) -> dict[str, Any]:
    all_scores = [float(r["completeness_pct"]) for r in records]
    substantive_outcomes = {"FULLY_CORRECT", "PARTIALLY_CORRECT", "INCORRECT", "REVIEW_REQUIRED"}
    sub_scores = [
        float(r["completeness_pct"])
        for r in records
        if r["primary_outcome"] in substantive_outcomes
    ]
    mean_all = round(sum(all_scores) / len(all_scores), 2) if all_scores else 0.0
    mean_sub = round(sum(sub_scores) / len(sub_scores), 2) if sub_scores else None
    total_elements = sum(int(r["required_elements_total"]) for r in records)
    covered_elements = sum(int(r["required_elements_covered"]) for r in records)

    return {
        "mean_completeness_all_50_pct": mean_all,
        "mean_completeness_substantive_pct": mean_sub,
        "micro_elements_coverage_pct": round((covered_elements / total_elements) * 100.0, 2) if total_elements else None,
        "total_required_elements": total_elements,
        "covered_required_elements": covered_elements,
        "sample_size_all": len(all_scores),
        "sample_size_substantive": len(sub_scores),
        "evaluation_status": "MEASURED",
        "target_compliance": "PASS" if mean_all > target_pct else "FAIL",
    }
