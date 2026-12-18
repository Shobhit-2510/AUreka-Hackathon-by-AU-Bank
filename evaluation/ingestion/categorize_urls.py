"""Phase 1 - Step 5: Multi-signal URL categorization using URL, title, metadata, and limited body inspection."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pandas as pd
import requests
from bs4 import BeautifulSoup

from ingestion.discover_urls import build_http_session


logger = logging.getLogger(__name__)


# Structural URL prefix boosts for unambiguous AU Bank hierarchy paths
PATH_ANCHOR_BOOSTS: list[tuple[str, str, float]] = [
    ("/interest-rates", "Interest rates", 9.0),
    ("/interest-rate", "Interest rates", 9.0),
    ("/service-fee", "Fees and schedule of charges", 9.0),
    ("/fincare-service-fee", "Fees and schedule of charges", 9.0),
    ("schedule-of-charges", "Fees and schedule of charges", 9.0),
    ("service-fees/", "Fees and schedule of charges", 8.5),
    ("-soc.pdf", "Fees and schedule of charges", 8.5),
    ("/officially-valid-documents-for-kyc", "Eligibility and documentation", 9.0),
    ("/documents", "Eligibility and documentation", 7.5),
    ("kyc-and-re-kyc", "Eligibility and documentation", 7.0),
    ("/nri-banking", "NRI banking", 8.5),
    ("nri-savings", "NRI banking", 7.5),
    ("upi-for-nris", "NRI banking", 7.5),
    ("/reports/regulatory-disclosures", "Policies and regulatory disclosures", 9.0),
    ("/regulatory-disclosures/", "Policies and regulatory disclosures", 9.0),
    ("/privacy-policy", "Policies and regulatory disclosures", 9.0),
    ("/terms-and-conditions", "Policies and regulatory disclosures", 8.5),
    ("/investors/secretarial-policies", "Policies and regulatory disclosures", 8.5),
    ("/sustainability-disclosures", "Policies and regulatory disclosures", 8.0),
    ("product-disclosure-statement", "Policies and regulatory disclosures", 8.5),
    ("/faqs", "FAQs", 8.0),
    ("/faq", "FAQs", 7.5),
    ("/safe-banking", "Customer support and grievances", 8.0),
    ("grievance", "Customer support and grievances", 8.5),
    ("/support/contact-us", "Customer support and grievances", 5.5),
    ("/savings-account", "Savings accounts", 7.0),
    ("/current-account", "Current and salary accounts", 7.0),
    ("/salary-account", "Current and salary accounts", 7.0),
    ("/term-deposits/fixed-deposits", "Fixed and recurring deposits", 7.5),
    ("/term-deposits/recurring-deposits", "Fixed and recurring deposits", 7.5),
    ("/credit-cards", "Credit cards", 7.0),
    ("/debit-cards", "Debit cards", 7.5),
    ("/home-loan", "Loans", 7.5),
    ("/personal-loan", "Loans", 7.5),
    ("/vehicle-loan", "Loans", 7.5),
    ("/gold-loan", "Loans", 7.5),
    ("/loans", "Loans", 7.0),
    ("/digital-banking", "Digital banking and UPI", 6.5),
    ("/digital-payments", "Digital banking and UPI", 6.5),
    ("/digital-banking-units", "Digital banking and UPI", 7.0),
    ("/insurance-service", "Insurance and investments", 7.0),
    ("/life-insurance", "Insurance and investments", 7.0),
    ("/health-insurance", "Insurance and investments", 7.0),
    ("/mutual-funds", "Insurance and investments", 7.0),
    ("/investment", "Insurance and investments", 6.5),
]


def _extract_body_snippet(
    session: requests.Session, url: str, timeout: int
) -> str:
    """Fetch a lightweight visible-text snippet only for low-confidence HTML pages."""
    try:
        resp = session.get(url, timeout=timeout, allow_redirects=True)
        if resp.status_code != 200 or "html" not in (
            resp.headers.get("Content-Type", "").lower()
        ):
            return ""
        soup = BeautifulSoup(resp.text[:250000], "lxml")
        for tag in soup(["script", "style", "noscript", "nav", "footer"]):
            tag.decompose()
        main = soup.find("main") or soup.body
        if not main:
            return ""
        text = " ".join(main.get_text(" ", strip=True).split())
        return text[:2000]
    except requests.RequestException:
        return ""


def _term_matches(term: str, text: str) -> bool:
    """Match keywords safely using word boundaries for short tokens (e.g., fd, rd, kyc)."""
    term_l = term.strip().lower()
    if not term_l or not text:
        return False
    if len(term_l) <= 4 and term_l.isalnum():
        return bool(re.search(rf"\b{re.escape(term_l)}\b", text))
    return term_l in text


def _score_categories_for_row(
    url: str,
    title: str,
    meta_desc: str,
    meta_kw: str,
    h1_text: str,
    body_snippet: str,
    categories_cfg: dict[str, Any],
) -> tuple[dict[str, float], dict[str, list[str]]]:
    """Compute weighted scores per category across URL, title, metadata, and optional body."""
    parsed = urlparse(url)
    path_lower = f"{parsed.path or '/'}".lower()
    title_h1_lower = f"{title} {h1_text}".lower()
    meta_lower = f"{meta_desc} {meta_kw}".lower()
    body_lower = body_snippet.lower()

    scores: dict[str, float] = {}
    signals: dict[str, list[str]] = {}

    for cat_name, cat_def in categories_cfg.items():
        score = 0.0
        cat_signals: list[str] = []

        for anchor, anchor_cat, weight in PATH_ANCHOR_BOOSTS:
            if anchor_cat == cat_name and anchor in path_lower:
                score += weight
                cat_signals.append(f"anchor:{anchor}")

        for kw in cat_def.get("url_keywords", []):
            kw_l = kw.lower()
            if _term_matches(kw_l, path_lower):
                score += 3.0
                cat_signals.append(f"url:{kw_l}")

        for kw in cat_def.get("title_meta_keywords", []):
            kw_l = kw.lower()
            if _term_matches(kw_l, title_h1_lower):
                score += 3.5
                cat_signals.append(f"title:{kw_l}")
            elif _term_matches(kw_l, meta_lower):
                score += 2.0
                cat_signals.append(f"meta:{kw_l}")
            elif body_lower and _term_matches(kw_l, body_lower):
                score += 1.2
                cat_signals.append(f"body:{kw_l}")

        for neg in cat_def.get("negative_keywords", []):
            neg_l = neg.lower()
            if _term_matches(neg_l, path_lower) or _term_matches(neg_l, title_h1_lower):
                score -= 2.5

        # Support Q&A pages whose question text explicitly targets FAQs vs topic
        if cat_name == "FAQs" and path_lower.startswith("/support/contact-us/"):
            if re.search(r"/(how|what|which|when|where|can|why|is)-", path_lower):
                score += 4.5
                cat_signals.append("url:support_qa_slug")

        scores[cat_name] = round(max(score, 0.0), 2)
        signals[cat_name] = cat_signals[:6]

    return scores, signals


def categorize_urls(
    df_valid: pd.DataFrame,
    settings: dict[str, Any],
    categories_cfg: dict[str, Any],
    base_dir: Path,
) -> pd.DataFrame:
    """
    Classify valid URLs into one primary category and optional secondary categories
    using URL paths, HTML titles, metadata, and limited content inspection for ties/low confidence.
    """
    cat_cfg = settings.get("categorization", {})
    http_cfg = settings.get("http", {})
    inspect_ambiguous = bool(cat_cfg.get("ambiguous_content_inspection", True))
    max_ambiguous_fetches = int(cat_cfg.get("max_ambiguous_fetches", 80))
    ambiguous_threshold = float(cat_cfg.get("ambiguous_score_threshold", 4.0))
    timeout = int(http_cfg.get("timeout_seconds", 15))

    session = build_http_session(http_cfg, pool_size=4) if inspect_ambiguous else None
    ambiguous_fetches_done = 0

    categorized_rows: list[dict[str, Any]] = []

    for _, row in df_valid.iterrows():
        final_url = str(row.get("final_url", ""))
        title = str(row.get("page_title", "") or "")
        meta_desc = str(row.get("meta_description", "") or "")
        meta_kw = str(row.get("meta_keywords", "") or "")
        h1_text = str(row.get("h1_text", "") or "")
        content_type = str(row.get("content_type", "") or "")

        scores, signals = _score_categories_for_row(
            url=final_url,
            title=title,
            meta_desc=meta_desc,
            meta_kw=meta_kw,
            h1_text=h1_text,
            body_snippet="",
            categories_cfg=categories_cfg,
        )

        ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
        top_cat, top_score = ranked[0]
        second_score = ranked[1][1] if len(ranked) > 1 else 0.0

        # Limited content inspection only when signals are weak/tied on non-blog HTML pages
        is_blog = "/blogs/" in final_url.lower()
        is_non_core_corporate = any(
            seg in final_url.lower()
            for seg in ("/events/", "/careers", "/about-us/board-of-directors", "/brand-campaign/")
        )
        is_ambiguous = (top_score < ambiguous_threshold) or (
            top_score > 0 and abs(top_score - second_score) <= 1.0 and top_score < 7.0
        )

        body_inspected = False
        if (
            inspect_ambiguous
            and session is not None
            and is_ambiguous
            and not is_blog
            and not is_non_core_corporate
            and "html" in content_type.lower()
            and ambiguous_fetches_done < max_ambiguous_fetches
        ):
            snippet = _extract_body_snippet(session, final_url, timeout)
            ambiguous_fetches_done += 1
            if snippet:
                body_inspected = True
                scores, signals = _score_categories_for_row(
                    url=final_url,
                    title=title,
                    meta_desc=meta_desc,
                    meta_kw=meta_kw,
                    h1_text=h1_text,
                    body_snippet=snippet,
                    categories_cfg=categories_cfg,
                )
                ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
                top_cat, top_score = ranked[0]

        if top_score < 2.0:
            primary_category = "Other / General Banking"
            secondary_categories: list[str] = []
            matched_signals = "low_signal_fallback"
        else:
            primary_category = top_cat
            secondary_categories = [
                cat_name
                for cat_name, sc in ranked[1:]
                if sc >= 3.0 and sc >= (top_score * 0.45)
            ][:3]
            matched_signals = "; ".join(signals.get(primary_category, []))

        record = dict(row)
        record["primary_category"] = primary_category
        record["secondary_categories"] = "; ".join(secondary_categories)
        record["category_confidence"] = top_score
        record["matched_signals"] = matched_signals
        record["body_inspected"] = body_inspected
        categorized_rows.append(record)

    df_categorized = pd.DataFrame(categorized_rows)
    out_path = base_dir / settings["paths"]["categorized_urls_csv"]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    df_categorized.to_csv(out_path, index=False, encoding="utf-8")

    logger.info(
        "Categorized %d valid URLs (body inspections performed: %d) -> %s",
        len(df_categorized),
        ambiguous_fetches_done,
        out_path,
    )
    return df_categorized
