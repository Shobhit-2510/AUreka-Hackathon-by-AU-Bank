"""Phase 6A - Step 3: Deterministic Banking Fact, Numerical, Qualifier, and Contradiction Checker."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from metrics.schemas import DeterministicCheckResult
from verification.fact_checker import (
    BENIGN_SMALL_INTEGERS,
    DEVANAGARI_DIGITS,
    RESTRICTIVE_CAVEAT_MARKERS,
    STOPWORDS,
    _extract_clean_numbers,
)

MONTH_ALIASES: dict[str, str] = {
    "jan": "january",
    "feb": "february",
    "mar": "march",
    "apr": "april",
    "jun": "june",
    "jul": "july",
    "aug": "august",
    "sep": "september",
    "sept": "september",
    "oct": "october",
    "nov": "november",
    "dec": "december",
}

MULTIPLIER_RE = re.compile(
    r"(?i)(?:₹|rs\.?|inr)?\s*(\d+(?:,\d+)*(?:\.\d+)?)\s*(crores?|cr\b|lakhs?|lacs?|millions?|thousands?)"
)
TENURE_RE = re.compile(
    r"(?i)\b(\d+(?:\.\d+)?)(?:\s+|[-–])(years?|yrs?|months?|mos?|days?)\b"
)
CODE_TOKEN_RE = re.compile(r"\b(?:[A-Za-z]+\d+[A-Za-z0-9]*|\d+[A-Za-z]+)\b")
DATE_RE = re.compile(
    r"(?i)\b(\d{1,2})(?:st|nd|rd|th)?\s+"
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+"
    r"(\d{4})\b"
)
CORRUPTED_EMAIL_RE = re.compile(r"\[email\s*protected\]", re.IGNORECASE)

PRODUCT_ENTITIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Generali Central Care Plus", ("care plus", "generali central care plus")),
    ("Generali Central Heart & Health", ("heart and health", "heart & health")),
    ("AU CA Metal Credit Card", ("ca metal", "chartered accountants")),
    ("AU Laksya Credit Card", ("laksya",)),
    ("AU LIT Credit Card", ("lit credit card", "lit card")),
    ("BSBDA Savings Account", ("bsbda",)),
    ("Aarambh Savings Account", ("aarambh",)),
    ("Government Banking Savings Account", ("government banking",)),
    ("Step-Up Recurring Deposit", ("step-up recurring", "step up recurring")),
    ("RFC Fixed Deposit", ("rfc fixed deposit", "resident foreign currency")),
    ("5-Year Tax Saving FD", ("5 year tax saving", "5-year tax saving", "80c")),
    ("Green Fixed Deposit", ("green fixed deposit", "planet first")),
    ("Atal Pension Yojana", ("atal pension", "apy")),
    ("Construction Equipment Loan", ("construction equipment",)),
)

QUALIFIER_CHECKS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("disabled by default", ("disabled by default", "off by default", "turned off by default")),
    ("explicit consent", ("explicit consent", "prior consent", "opt-in", "opted in", "opt in")),
    ("lifetime free", ("lifetime free", "no annual fee", "zero annual fee", "no annual membership fee")),
    ("prior intimation / notice", ("prior intimation", "prior notice", "advance notice")),
    ("not available online", ("not available for online", "cannot be purchased online", "not sold online")),
    ("cannot open regular savings account", ("cannot have a regular", "cannot open a regular", "cannot continue to operate a regular")),
    ("rural locations / Gram Panchayat letterhead", ("letterhead", "gram panchayat", "rural")),
    ("incremental slab", ("incremental",)),
)

# High-salience condition/domain tokens that cannot be dropped when matching a required point
CRITICAL_POINT_TOKENS: frozenset[str] = frozenset({
    "women", "female", "senior", "rural", "karta", "huf", "rbi", "ovl", "overlimit",
    "apr", "mitc", "demat", "folio", "disabled", "default", "sarpanch",
})


def _format_decimal(d: Decimal) -> str:
    s = format(d, "f")
    return s.rstrip("0").rstrip(".") if "." in s else s


def extract_canonical_numbers(text: str) -> list[str]:
    """
    Normalize equivalent monetary/numeric representations:
    - '₹1,50,000', 'Rs. 1.5 lakh', 'INR 1.5 lakhs' -> '150000' (replaces multiplier text before extraction)
    - '2 years' / '5-Year' -> keeps tenure month equivalents ('24', '60')
    - Ignores alphanumeric codes like 'S0014' or '80C'.
    """
    norm_text = (text or "").translate(DEVANAGARI_DIGITS)

    def _expand_multiplier(match: re.Match[str]) -> str:
        raw_num = match.group(1).replace(",", "")
        unit = match.group(2).lower()
        try:
            val = Decimal(raw_num)
        except InvalidOperation:
            return match.group(0)
        mult = Decimal("1")
        if unit.startswith(("lakh", "lac")):
            mult = Decimal("100000")
        elif unit.startswith(("crore", "cr")):
            mult = Decimal("10000000")
        elif unit.startswith("million"):
            mult = Decimal("1000000")
        elif unit.startswith("thousand"):
            mult = Decimal("1000")
        return f" {_format_decimal(val * mult)} "

    expanded_text = MULTIPLIER_RE.sub(_expand_multiplier, norm_text)
    # Remove alphanumeric IDs/sections such as S0014 or 80C (keeping pure percentages/numbers & tenure hyphens)
    cleaned_for_nums = CODE_TOKEN_RE.sub(
        lambda m: m.group(0) if re.match(r"^\d+(?:st|nd|rd|th)$", m.group(0), re.IGNORECASE) else " ",
        re.sub(r"(?i)\b(\d+(?:\.\d+)?)[-–](years?|yrs?|months?|mos?|days?)\b", r"\1 \2", expanded_text),
    )
    nums: set[str] = set(_extract_clean_numbers(cleaned_for_nums))

    # Add tenure month equivalents into number comparisons (e.g. '2 years' <-> '24 months', '5-Year' <-> '60 months')
    for m in TENURE_RE.finditer(norm_text):
        try:
            tval = Decimal(m.group(1))
        except InvalidOperation:
            continue
        unit = m.group(2).lower()
        if unit.startswith(("year", "yr")):
            nums.add(_format_decimal(tval * Decimal("12")))
        elif unit.startswith("month"):
            if (tval % Decimal("12")) == 0:
                nums.add(_format_decimal(tval / Decimal("12")))

    return sorted(nums)


def extract_tenures_canonical(text: str) -> list[str]:
    """Normalize years/months to month counts and days to day counts (e.g., 2 years == 24 months)."""
    out: set[str] = set()
    for m in TENURE_RE.finditer((text or "").translate(DEVANAGARI_DIGITS)):
        try:
            val = Decimal(m.group(1))
        except InvalidOperation:
            continue
        unit = m.group(2).lower()
        if unit.startswith(("year", "yr")):
            out.add(f"{_format_decimal(val * Decimal('12'))}_months")
        elif unit.startswith(("month", "mo")):
            out.add(f"{_format_decimal(val)}_months")
        elif unit.startswith("day"):
            out.add(f"{_format_decimal(val)}_days")
    return sorted(out)


def extract_dates_normalized(text: str) -> list[str]:
    out: set[str] = set()
    for m in DATE_RE.finditer(text or ""):
        day = str(int(m.group(1)))
        mon = MONTH_ALIASES.get(m.group(2).lower(), m.group(2).lower())
        year = m.group(3)
        out.add(f"{day} {mon} {year}")
    return sorted(out)


def _norm_tokens(text: str) -> set[str]:
    low = (text or "").translate(DEVANAGARI_DIGITS).lower()
    # Separate currency prefixes from glued numerals (e.g. 'Rs.299' -> 'rs 299') & normalize domains ('www.x' -> 'x')
    low = re.sub(r"(?i)\b(?:rs\.?|inr|₹)\s*(\d)", r" \1", low)
    low = re.sub(r"\bwww\.", "", low)
    low = re.sub(r"\bdigits\b", "digit", low)
    low = re.sub(r"\bemail\b", "mail", low)
    low = re.sub(r"\be-?mail\b", "mail", low)
    low = re.sub(r"\bmonths?\b", "month", low)
    low = re.sub(r"\byears?\b", "year", low)
    raw_toks = re.findall(r"[a-z0-9.%]+", low)
    cleaned = [t.strip(".") for t in raw_toks]
    return {t for t in cleaned if len(t) >= 2 and t not in STOPWORDS}


def _match_required_point(point: str, actual_answer: str, actual_nums: set[str], actual_tenures: set[str]) -> bool:
    pt_low = point.lower()
    ans_low = actual_answer.lower()
    if pt_low.strip() in ans_low:
        return True

    # Check numeric/tenure equivalence inside point
    pt_nums = set(extract_canonical_numbers(point)) - {"0", "1"}
    pt_tenures = set(extract_tenures_canonical(point))
    if pt_tenures and (pt_tenures & actual_tenures):
        # Tenure matched via year<->month normalization; ignore unit words ('year'/'month'/'day')
        tenure_units = {"year", "month", "day", "yrs", "mos", "days"}
        pt_words = {
            t
            for t in _norm_tokens(point)
            if not t.replace(".", "").isdigit() and t not in tenure_units
        }
        ans_low_full = actual_answer.lower()
        ans_words = _norm_tokens(actual_answer)
        if not pt_words or (pt_words & ans_words) or (
            "inactivity" in pt_words and any(syn in ans_low_full for syn in ("inactive", "dormant", "inoperative", "no customer-initiated", "no customer induced"))
        ):
            return True
    if pt_nums and not (pt_nums & actual_nums):
        return False

    pt_toks = _norm_tokens(point)
    ans_toks = _norm_tokens(actual_answer)
    if not pt_toks:
        return False

    missing_critical = [t for t in pt_toks if t in CRITICAL_POINT_TOKENS and t not in ans_toks]
    if missing_critical:
        return False

    hits = sum(1 for t in pt_toks if t in ans_toks)
    # Require either >=50% token match OR >=40% when numbers matched AND all numbers matched
    threshold = 0.4 if (pt_nums and pt_nums.issubset(actual_nums)) else 0.5
    return (hits / len(pt_toks)) >= threshold


def _detect_polarity_contradiction(expected_answer: str, actual_answer: str, question: str) -> list[str]:
    reasons: list[str] = []
    exp_s = (expected_answer or "").strip().lower()
    act_s = (actual_answer or "").strip().lower()

    exp_starts_no = exp_s.startswith(("no,", "no.", "no "))
    exp_starts_yes = exp_s.startswith(("yes,", "yes.", "yes "))
    act_starts_no = act_s.startswith(("no,", "no.", "no "))
    act_starts_yes = act_s.startswith(("yes,", "yes.", "yes "))

    # Strict inversion: expected explicitly 'No, ... cannot ...' while actual answers 'Yes, ...' without stating negation
    if exp_starts_no and act_starts_yes:
        has_neg_in_lead = any(
            m in act_s[:260]
            for m in ("cannot", "not ", "no,", "prohibited", "restricted", "not allowed", "not eligible")
        )
        if not has_neg_in_lead:
            reasons.append("Polarity reversal: expected negative opening ('No...') vs affirmative actual opening ('Yes...') without negation in lead")

    # Online-sale explicit reversal (e.g. 'not available for online sale' vs 'can be purchased online')
    if "not available for online" in exp_s and any(p in act_s for p in ("can be purchased online", "available for online")):
        if "not available for online" not in act_s:
            reasons.append("Availability reversal: expected plan not available online vs actual response stating online purchase availability")

    # Explicit 'Yes' vs 'No' reversal on simple yes/no questions
    if exp_starts_yes and act_starts_no and ("yes" not in act_s[:180]):
        if "not specify" not in act_s[:220] and "does not" not in exp_s[:100]:
            reasons.append("Polarity reversal: expected affirmative opening ('Yes...') vs negative opening ('No...')")

    return reasons


def _detect_entity_substitution(question: str, expected_answer: str, actual_answer: str) -> list[str]:
    reasons: list[str] = []
    q_exp = f"{question} {expected_answer}".lower()
    act_low = (actual_answer or "").lower()
    target_entities = [name for name, kws in PRODUCT_ENTITIES if any(kw in q_exp for kw in kws)]
    actual_entities = [name for name, kws in PRODUCT_ENTITIES if any(kw in act_low for kw in kws)]

    # If Care Plus was queried/expected and Heart & Health was substituted while Care Plus is absent/unconfirmed
    if "Generali Central Care Plus" in target_entities and "Generali Central Heart & Health" in actual_entities:
        reasons.append("Entity substitution: expected 'Generali Central Care Plus' but answered about 'Generali Central Heart & Health Plan'")
    elif target_entities and actual_entities and not any(t in actual_entities for t in target_entities):
        # Allow if target appears loosely, only flag when completely substituted by distinct product
        for t in target_entities:
            if t.lower().split()[0] not in act_low:
                reasons.append(f"Entity mismatch: queried '{t}', answered about {actual_entities}")
                break
    return reasons


def run_deterministic_checks(
    case: dict[str, Any],
    response: dict[str, Any],
) -> DeterministicCheckResult:
    """Run deterministic financial, numeric, date, qualifier, and contradiction checks."""
    resp_status = str(response.get("response_status") or "")
    raw_backend_status = str(response.get("raw_backend_status") or "").lower()
    actual_answer = str(response.get("actual_answer") or "")
    if resp_status != "success" or raw_backend_status == "abstained" or not actual_answer.strip():
        return DeterministicCheckResult(
            deterministic_verdict="NOT_APPLICABLE_NON_SUBSTANTIVE",
        )

    question = str(case.get("question") or "")
    expected_answer = str(case.get("expected_answer") or "")
    req_points = [str(p) for p in (case.get("required_answer_points") or []) if str(p).strip()]
    evidence_texts = " ".join(
        str(ev.get("evidence_text") or "") for ev in (case.get("supporting_evidence") or [])
    )

    exp_nums = extract_canonical_numbers(expected_answer)
    act_nums = extract_canonical_numbers(actual_answer)
    exp_significant = [n for n in exp_nums if n not in BENIGN_SMALL_INTEGERS or f"{n}%" in expected_answer]
    # Also retain all percentages or numbers from expected_answer when question asks 'how many' / numeric
    if any(w in question.lower() for w in ("how many", "how much", "minimum", "maximum", "limit", "charge", "fee", "penalty")):
        exp_significant = [n for n in exp_nums if n not in {"0", "1"}]

    act_num_set = set(act_nums)
    matched_nums = sorted(n for n in exp_significant if n in act_num_set)
    missing_nums = sorted(n for n in exp_significant if n not in act_num_set)
    # Extra numbers present in actual_answer not in expected_answer or official supporting_evidence
    ev_num_set = set(extract_canonical_numbers(f"{expected_answer} {evidence_texts}"))
    extra_nums = sorted(
        n for n in act_nums
        if n not in ev_num_set and n not in BENIGN_SMALL_INTEGERS and n != "0101"
    )

    num_score: float | None = None
    if exp_significant:
        num_score = round(len(matched_nums) / len(exp_significant), 4)

    exp_tenures = extract_tenures_canonical(expected_answer)
    act_tenures = set(extract_tenures_canonical(actual_answer))
    matched_ten = [t for t in exp_tenures if t in act_tenures]
    missing_ten = [t for t in exp_tenures if t not in act_tenures]

    exp_dates = extract_dates_normalized(expected_answer)
    act_dates = set(extract_dates_normalized(actual_answer))
    matched_dt = [d for d in exp_dates if d in act_dates]
    missing_dt = [d for d in exp_dates if d not in act_dates]

    # Qualifier checks
    exp_lower = expected_answer.lower()
    act_lower = actual_answer.lower()
    missing_quals: list[str] = []
    for label, markers in QUALIFIER_CHECKS:
        if any(m in exp_lower for m in markers):
            if not any(m in act_lower for m in markers):
                missing_quals.append(label)
    for marker in RESTRICTIVE_CAVEAT_MARKERS:
        if marker in exp_lower and marker not in act_lower:
            # Skip 'terms and conditions' generic boilerplate unless critical
            if marker != "terms and conditions" and marker not in missing_quals:
                # Check gentle equivalent
                if marker == "minimum" and "at least" in act_lower:
                    continue
                if marker == "maximum" and ("up to" in act_lower or "upto" in act_lower):
                    continue
                missing_quals.append(marker)

    # Required points check
    matched_pts: list[str] = []
    missing_pts: list[str] = []
    for pt in req_points:
        if _match_required_point(pt, actual_answer, act_num_set, act_tenures):
            matched_pts.append(pt)
        else:
            missing_pts.append(pt)

    pt_cov = round(len(matched_pts) / len(req_points), 4) if req_points else None

    polarity_reasons = _detect_polarity_contradiction(expected_answer, actual_answer, question)
    entity_reasons = _detect_entity_substitution(question, expected_answer, actual_answer)
    corrupted_email = bool(CORRUPTED_EMAIL_RE.search(actual_answer))
    contradiction_reasons = [*polarity_reasons, *entity_reasons]
    if corrupted_email:
        contradiction_reasons.append("Scraper artifact: response emitted literal '[email protected]' instead of valid email address")

    defects: list[str] = []
    if missing_nums:
        defects.append(f"Missing expected numerical figures: {missing_nums}")
    if missing_ten:
        defects.append(f"Missing expected tenures: {missing_ten}")
    if missing_dt:
        defects.append(f"Missing expected dates: {missing_dt}")
    if missing_pts:
        defects.append(f"Missing required answer points: {missing_pts}")
    if missing_quals:
        defects.append(f"Missing expected qualifiers: {missing_quals}")
    if extra_nums:
        defects.append(f"Extra numbers outside expected evidence (check cited source): {extra_nums}")

    if contradiction_reasons:
        verdict = "CONTRADICTION_OR_FAIL"
    elif missing_nums or (pt_cov is not None and pt_cov < 1.0) or missing_ten or missing_dt or missing_quals:
        verdict = "PARTIAL_OR_OMISSION"
    else:
        verdict = "PASS_CANDIDATE"

    return DeterministicCheckResult(
        expected_numbers_canonical=exp_significant,
        actual_numbers_canonical=act_nums,
        matched_numbers=matched_nums,
        missing_expected_numbers=missing_nums,
        extra_unverified_numbers=extra_nums,
        numerical_accuracy_score=num_score,
        expected_tenures_months=exp_tenures,
        matched_tenures=matched_ten,
        missing_tenures=missing_ten,
        expected_dates_normalized=exp_dates,
        matched_dates=matched_dt,
        missing_dates=missing_dt,
        missing_qualifiers=missing_quals,
        matched_required_points=matched_pts,
        missing_required_points=missing_pts,
        required_point_coverage=pt_cov,
        polarity_contradiction=bool(polarity_reasons),
        entity_substitution_detected=bool(entity_reasons),
        corrupted_email_artifact=corrupted_email,
        contradiction_reasons=contradiction_reasons,
        deterministic_defects=defects,
        deterministic_verdict=verdict,
    )
