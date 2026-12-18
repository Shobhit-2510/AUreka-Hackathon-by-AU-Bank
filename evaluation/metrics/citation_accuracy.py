"""Phase 6A - Step 2: Grounding & Citation Accuracy, Validity, Authority, and Alternative-URL Tolerance."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from metrics.deterministic_checker import extract_canonical_numbers
from metrics.schemas import CitationMetricsResult
from verification.fact_checker import STOPWORDS


def canonicalize_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return ""
    parsed = urlsplit(raw)
    scheme = (parsed.scheme or "https").lower()
    netloc = parsed.netloc.lower()
    if netloc.endswith(":80") and scheme == "http":
        netloc = netloc[:-3]
    elif netloc.endswith(":443") and scheme == "https":
        netloc = netloc[:-4]
    path = parsed.path.rstrip("/") or "/"
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{scheme}://{netloc}{path}{query}"


def is_official_au_url(url: str, allowed_domains: tuple[str, ...] = ("au.bank.in", "aubank.in")) -> bool:
    parsed = urlsplit((url or "").strip())
    if parsed.scheme.lower() not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").lower()
    return any(host == d or host.endswith(f".{d}") for d in allowed_domains)


def is_homepage_url(url: str) -> bool:
    parsed = urlsplit((url or "").strip())
    if not is_official_au_url(url):
        return False
    path = (parsed.path or "").strip().lower()
    return path in {"", "/", "/home", "/index.html"}


def _authority_score_for_url(url: str) -> float:
    """Rank AU Bank official page types without penalizing valid deep links purely for URL differences."""
    if not is_official_au_url(url):
        return 0.0
    if is_homepage_url(url):
        return 0.2
    low = url.lower()
    if "/old/" in low:
        return 0.4
    if "/blogs/" in low:
        return 0.65
    if ".pdf" in low or "/service-fee" in low or "/interest-rates" in low or "/terms-and-conditions" in low:
        return 1.0
    if "/personal-banking/" in low or "/business-banking/" in low or "/nri-banking/" in low or "/officially-valid-documents" in low or "/investor-grievance" in low or "/report-unauthorised" in low or "/safe-banking" in low:
        return 0.95
    return 0.85


def _text_overlap_support(text_a: str, text_b: str) -> float:
    toks_a = {t for t in re.findall(r"[a-z0-9.%]+", (text_a or "").lower()) if len(t) >= 3 and t not in STOPWORDS}
    if not toks_a:
        return 0.0
    low_b = (text_b or "").lower()
    toks_b = set(re.findall(r"[a-z0-9.%]+", low_b))
    tok_hits = sum(1 for t in toks_a if t in toks_b or t in low_b)
    nums_a = [n for n in extract_canonical_numbers(text_a) if len(n) >= 2]
    nums_b = set(extract_canonical_numbers(text_b))
    num_ratio = (sum(1 for n in nums_a if n in nums_b) / len(nums_a)) if nums_a else 1.0
    tok_ratio = tok_hits / len(toks_a)
    return round(min(1.0, 0.7 * tok_ratio + 0.3 * num_ratio), 4)


def compute_citation_metrics(
    *,
    case: dict[str, Any],
    response: dict[str, Any],
    cited_evidence_text: str | None,
    judge_citation_score: float | None = None,
    allowed_domains: tuple[str, ...] = ("au.bank.in", "aubank.in"),
) -> CitationMetricsResult:
    """
    Evaluate citation validity, source authority, evidence support, and completeness.
    Alternative official AU Bank URLs are NEVER penalized merely for differing from expected_source_urls.
    """
    raw_cits = [c for c in (response.get("actual_citations") or []) if isinstance(c, dict) and c.get("url")]
    cited_urls = [str(c["url"]).strip() for c in raw_cits]
    if not cited_urls:
        return CitationMetricsResult(citation_classification="NONE")

    official_flags = [is_official_au_url(u, allowed_domains) for u in cited_urls]
    homepage_flags = [is_homepage_url(u) for u in cited_urls]
    official_all = all(official_flags)
    homepage_only = all(homepage_flags)

    exp_urls = [str(u).strip() for u in (case.get("expected_source_urls") or []) if str(u).strip()]
    exp_canon = {canonicalize_url(u) for u in exp_urls}
    cited_canon = {canonicalize_url(u) for u in cited_urls}
    exact_match = bool(exp_canon and (exp_canon & cited_canon))

    deep_urls = [u for u in cited_urls if is_official_au_url(u, allowed_domains) and not is_homepage_url(u)]
    contains_old_pdf = any("/old/" in u.lower() for u in deep_urls)
    contains_blog = any("/blogs/" in u.lower() for u in deep_urls)

    # Validity: 1.0 if official deep links exist, 0.3 if homepage-only fallback on abstention, 0.0 if external
    if not official_all:
        validity = 0.0
    elif homepage_only:
        validity = 0.3
    else:
        validity = 1.0

    # Source authority across deep links (or fallback)
    authority = round(max(_authority_score_for_url(u) for u in cited_urls), 4)

    # Evidence support: combine cited page evidence overlap & judge citation support without punishing alternative URLs
    expected_answer = str(case.get("expected_answer") or "")
    actual_answer = str(response.get("actual_answer") or "")
    raw_status = str(response.get("raw_backend_status") or "").lower()

    lexical_support: float | None = None
    if homepage_only or raw_status == "abstained":
        lexical_support = 0.2 if raw_status == "abstained" else 0.0
    elif cited_evidence_text:
        ans_sup = _text_overlap_support(actual_answer, cited_evidence_text)
        exp_sup = _text_overlap_support(expected_answer, cited_evidence_text)
        lexical_support = round(0.5 * ans_sup + 0.5 * exp_sup, 4)

    if judge_citation_score is not None and lexical_support is not None:
        support_score = round(0.6 * judge_citation_score + 0.4 * lexical_support, 4)
    elif judge_citation_score is not None:
        support_score = round(judge_citation_score, 4)
    else:
        support_score = lexical_support

    valid_alt = bool(
        not exact_match
        and not homepage_only
        and raw_status != "abstained"
        and official_all
        and ((support_score is not None and support_score >= 0.55) or bool(deep_urls and not contains_old_pdf))
    )

    # Citation completeness (multi-document expects >= min(len(exp_urls), 2) distinct deep links if single URL doesn't cover both)
    if homepage_only or not official_all:
        cit_completeness = 0.0
    elif len(exp_urls) > 1:
        matched_distinct = len(exp_canon & cited_canon)
        cit_completeness = round(min(1.0, max(matched_distinct, len(deep_urls)) / len(exp_urls)), 4)
    else:
        cit_completeness = 1.0 if deep_urls else 0.0

    if homepage_only and raw_status == "abstained":
        cit_class = "ABSTAINED_HOMEPAGE_FALLBACK"
    elif homepage_only:
        cit_class = "HOMEPAGE_FALLBACK_NON_ABSTAINED"
    elif not official_all:
        cit_class = "UNOFFICIAL_OR_INVALID_URL"
    elif exact_match:
        cit_class = "EXACT_EXPECTED_OFFICIAL_URL"
    elif contains_old_pdf:
        cit_class = "OFFICIAL_ALTERNATIVE_CONTAINS_LEGACY_PDF"
    elif valid_alt and support_score is not None and support_score >= 0.55:
        cit_class = "VALID_OFFICIAL_ALTERNATIVE"
    else:
        cit_class = "OFFICIAL_ALTERNATIVE_UNVERIFIED_OR_WEAK"

    return CitationMetricsResult(
        citations_present=True,
        citation_count=len(cited_urls),
        citation_urls=cited_urls,
        is_homepage_fallback_only=homepage_only,
        citation_validity_score=validity,
        citation_evidence_support_score=support_score,
        citation_completeness_score=cit_completeness,
        source_authority_score=authority,
        official_domain_all_valid=official_all,
        exact_expected_url_match=exact_match,
        valid_alternative_official_citation=valid_alt and (support_score is None or support_score >= 0.55),
        contains_legacy_old_pdf=contains_old_pdf,
        contains_blog_citation=contains_blog,
        citation_classification=cit_class,
    )
