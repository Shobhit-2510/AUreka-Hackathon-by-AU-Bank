"""Phase 1 - Steps 6, 7 & 8: Deterministic selection of 100 high-value URLs and summary output."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pandas as pd

from ingestion.discover_urls import utc_now_iso


logger = logging.getLogger(__name__)


EVALUATION_CRITERIA = [
    "simple_factual",
    "complex_banking",
    "product_comparison",
    "eligibility_documentation",
    "multi_document_retrieval",
    "interest_rates_charges",
    "ambiguous_multi_turn",
    "multilingual",
    "customer_support_escalation",
    "regulatory_policy",
    "freshness_conflict",
]

NOISE_PATH_SEGMENTS = (
    "/events/",
    "/events",
    "/careers",
    "/about-us/board-of-directors",
    "/brand-campaign",
    "/consent-for-",
    "/nri-po-box",
)


def _parse_year(last_modified: str) -> int | None:
    text = (last_modified or "").strip()
    if not text:
        return None
    m = re.match(r"^(20\d{2})-", text)
    if m:
        return int(m.group(1))
    try:
        dt = parsedate_to_datetime(text)
        return dt.year
    except (TypeError, ValueError):
        return None


def _is_noise_page(url: str) -> bool:
    path_lower = (urlparse(url).path or "/").lower()
    if path_lower == "/events":
        return True
    return any(seg in path_lower for seg in NOISE_PATH_SEGMENTS if seg != "/events")


def _infer_evaluation_types(
    row: dict[str, Any], categories_cfg: dict[str, Any]
) -> list[str]:
    primary_cat = str(row.get("primary_category", ""))
    secondary_cats = str(row.get("secondary_categories", ""))
    url_l = str(row.get("final_url", "")).lower()
    title_l = str(row.get("page_title", "")).lower()
    combined = f"{url_l} {title_l} {row.get('meta_description', '')}".lower()

    types: set[str] = set(
        categories_cfg.get(primary_cat, {}).get("evaluation_types", [])
    )
    for sec in [s.strip() for s in secondary_cats.split(";") if s.strip()]:
        types.update(categories_cfg.get(sec, {}).get("evaluation_types", []))

    types.add("simple_factual")

    if any(
        k in combined
        for k in ("compare", "variants", "royale", "zenith", "altura", "vetta", "savings-account", "credit-cards")
    ):
        types.add("product_comparison")
    if any(k in combined for k in ("eligib", "document", "kyc", "aadhaar", "pan")):
        types.add("eligibility_documentation")
    if any(k in combined for k in ("interest", "rate", "mclr", "fee", "charge", "tariff", "soc", "mitc")):
        types.add("interest_rates_charges")
    if "pdf" in str(row.get("content_type", "")).lower() or any(
        k in combined for k in ("schedule", "disclosure", "terms", "service-fee")
    ):
        types.add("multi_document_retrieval")
    if any(k in combined for k in ("faq", "how ", "what ", "which ", "support")):
        types.add("ambiguous_multi_turn")
    if any(k in combined for k in ("support", "grievance", "contact", "fraud", "scam", "ombudsman", "complaint")):
        types.add("customer_support_escalation")
    if any(k in combined for k in ("policy", "disclosure", "regulatory", "terms-and-conditions", "pillar")):
        types.add("regulatory_policy")
    if any(k in combined for k in ("previous-quarter", "2026", "2025", "rates", "schedule", "fincare")):
        types.add("freshness_conflict")
    if primary_cat in {
        "Savings accounts",
        "Loans",
        "Eligibility and documentation",
        "Customer support and grievances",
        "FAQs",
        "Digital banking and UPI",
    }:
        types.add("multilingual")

    return [c for c in EVALUATION_CRITERIA if c in types]


def _compute_priority_score(
    row: dict[str, Any], eval_types: list[str]
) -> tuple[float, str]:
    """Compute a deterministic 0-100 priority score and clear human-readable selection reason."""
    url = str(row.get("final_url", ""))
    path_lower = (urlparse(url).path or "/").lower()
    title = str(row.get("page_title", "") or "")
    meta_desc = str(row.get("meta_description", "") or "")
    content_type = str(row.get("content_type", "")).lower()
    combined = f"{path_lower} {title} {meta_desc}".lower()

    reasons: list[str] = []

    # 1. Source & structural authority (0-30)
    is_blog = "/blogs/" in path_lower or path_lower == "/blogs"
    is_campaign = "/campaign/" in path_lower or "/campaigns/" in path_lower
    is_pdf = "pdf" in content_type
    regional_langs = (
        "gujarati",
        "marathi",
        "bengali",
        "kannada",
        "odia",
        "tamil",
        "telugu",
        "malayalam",
        "assamese",
        "panjabi",
        "punjabi",
    )
    is_regional_translation = any(lang in path_lower for lang in regional_langs)
    is_old_archive = "/old/" in path_lower or "-old." in path_lower

    if is_pdf:
        if is_regional_translation:
            authority = 12.0
            reasons.append("Regional language translation PDF")
        elif is_old_archive:
            authority = 15.0
            reasons.append("Archived AU Bank PDF document")
        else:
            authority = 28.0
            reasons.append("Official AU Bank PDF document")
    elif any(
        path_lower.startswith(prefix)
        for prefix in (
            "/interest-rates",
            "/service-fee",
            "/fincare-service-fee",
            "/reports/regulatory-disclosures",
            "/privacy-policy",
            "/terms-and-conditions",
            "/officially-valid-documents-for-kyc",
            "/safe-banking",
            "/investor-grievance",
        )
    ):
        authority = 29.0
        reasons.append("Authoritative rate/fee/policy/support hub page")
    elif any(
        path_lower.startswith(prefix)
        for prefix in (
            "/personal-banking/",
            "/premium-banking/",
            "/nri-banking",
            "/digital-banking-units",
            "/cards/",
        )
    ):
        authority = 26.0
        reasons.append("Core retail/premium product or service page")
    elif path_lower.startswith("/support/contact-us"):
        authority = 22.0
        reasons.append("Official customer support / FAQ knowledge article")
    elif path_lower.startswith("/business-banking/"):
        authority = 20.0
        reasons.append("Official business banking resource")
    elif is_campaign:
        authority = 11.0 if "/tnc" in path_lower else 5.0
        reasons.append("Campaign terms/offer page")
    elif is_blog:
        authority = 8.0
        reasons.append("Educational AU Bank blog guide")
    else:
        authority = 16.0
        reasons.append("Authorized AU Bank informational page")

    # 2. Customer usefulness & factual keyword density (0-25)
    high_value_terms = [
        ("features", 2.0),
        ("benefits", 2.0),
        ("eligibility", 3.0),
        ("documents", 3.0),
        ("kyc", 2.5),
        ("interest", 3.0),
        ("minimum balance", 3.0),
        ("schedule of charges", 3.5),
        ("service fee", 3.0),
        ("charges", 2.5),
        ("tariff", 2.5),
        ("terms", 2.0),
        ("faq", 2.5),
        ("customer care", 2.5),
        ("grievance", 3.0),
        ("fraud", 2.5),
        ("disclosure", 3.0),
        ("policy", 2.5),
        ("calculator", 2.0),
    ]
    usefulness = 0.0
    matched_facets: list[str] = []
    for term, weight in high_value_terms:
        if term in combined:
            usefulness += weight
            matched_facets.append(term)
    usefulness = min(usefulness, 25.0)
    if matched_facets:
        reasons.append(f"covers {', '.join(matched_facets[:3])}")

    # 3. Evaluation criteria breadth (0-25)
    eval_breadth = min(len(eval_types) * 3.8, 25.0)
    if len(eval_types) >= 4:
        reasons.append(f"supports {len(eval_types)} evaluation criteria")

    # 4. Freshness (0-12)
    year = _parse_year(str(row.get("last_modified", "")))
    current_year = datetime.now(timezone.utc).year
    if year is not None:
        if year >= current_year:
            freshness = 12.0
            reasons.append(f"fresh {year} update")
        elif year == current_year - 1:
            freshness = 9.0
        elif year >= current_year - 2:
            freshness = 6.0
        else:
            freshness = 3.0
    else:
        freshness = 4.0

    # 5. URL cleanliness & metadata quality (0-8)
    depth = len([p for p in path_lower.split("/") if p])
    cleanliness = 0.0
    if title:
        cleanliness += 3.0
    if meta_desc:
        cleanliness += 2.0
    if depth <= 3:
        cleanliness += 3.0
    elif depth <= 5:
        cleanliness += 1.5

    total_score = round(authority + usefulness + eval_breadth + freshness + cleanliness, 2)
    reason_text = "; ".join(reasons)
    return total_score, reason_text


def select_urls(
    df_categorized: pd.DataFrame,
    settings: dict[str, Any],
    categories_cfg: dict[str, Any],
    base_dir: Path,
    discovery_meta: dict[str, Any],
    validation_stats: dict[str, Any],
    df_all: pd.DataFrame,
    df_rejected: pd.DataFrame,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """
    Deterministically select up to target_total (100) authoritative, diverse URLs
    respecting category quotas, PDF coverage, and quota redistribution if needed.
    """
    sel_cfg = settings.get("selection", {})
    target_total = int(sel_cfg.get("target_total", 100))
    max_blog_urls = int(sel_cfg.get("max_blog_urls", 10))
    max_campaign_urls = int(sel_cfg.get("max_campaign_urls", 4))
    preferred_pdf_min = int(sel_cfg.get("preferred_pdf_minimum", 8))
    redistribution_order: list[str] = sel_cfg.get(
        "redistribution_priority", list(categories_cfg.keys())
    )

    scored_rows: list[dict[str, Any]] = []
    for _, raw in df_categorized.iterrows():
        row = dict(raw)
        url = str(row.get("final_url", ""))
        if _is_noise_page(url):
            continue
        if str(row.get("primary_category", "")) not in categories_cfg:
            continue

        eval_types = _infer_evaluation_types(row, categories_cfg)
        priority_score, selection_reason = _compute_priority_score(row, eval_types)

        path_lower = (urlparse(url).path or "/").lower()
        row["evaluation_types_list"] = eval_types
        row["evaluation_types"] = "; ".join(eval_types)
        row["priority_score"] = priority_score
        row["selection_reason"] = selection_reason
        row["_is_blog"] = 1 if ("/blogs/" in path_lower or path_lower == "/blogs") else 0
        row["_is_campaign"] = 1 if ("/campaign/" in path_lower or "/campaigns/" in path_lower) else 0
        row["_is_pdf"] = 1 if "pdf" in str(row.get("content_type", "")).lower() else 0
        row["_is_regional_pdf"] = 1 if (
            row["_is_pdf"]
            and any(
                lang in path_lower
                for lang in (
                    "gujarati",
                    "marathi",
                    "bengali",
                    "kannada",
                    "odia",
                    "tamil",
                    "telugu",
                    "malayalam",
                    "assamese",
                    "panjabi",
                    "punjabi",
                )
            )
        ) else 0
        scored_rows.append(row)

    # Sort globally deterministically
    scored_rows.sort(
        key=lambda r: (
            r["_is_regional_pdf"],
            -r["priority_score"],
            r["_is_blog"],
            r["_is_campaign"],
            len(str(r["final_url"])),
            str(r["final_url"]),
        )
    )

    selected_by_url: dict[str, dict[str, Any]] = {}
    selected_per_category: dict[str, list[dict[str, Any]]] = {
        cat: [] for cat in categories_cfg
    }
    blog_count = 0
    campaign_count = 0
    pdf_count = 0
    pdf_per_category: dict[str, int] = {cat: 0 for cat in categories_cfg}

    def _can_pick(row: dict[str, Any], allow_over_soft_caps: bool = False) -> bool:
        if row["final_url"] in selected_by_url:
            return False
        cat = str(row["primary_category"])
        quota = int(categories_cfg[cat]["target_quota"])
        if not allow_over_soft_caps:
            if row["_is_blog"] and blog_count >= max_blog_urls:
                return False
            if row["_is_campaign"] and campaign_count >= max_campaign_urls:
                return False
            if row["_is_regional_pdf"]:
                return False
            # Keep balanced HTML vs PDF mix per category (allow more PDFs in Fees/Policies)
            max_cat_pdfs = quota if cat in ("Fees and schedule of charges", "Policies and regulatory disclosures") else max(2, quota // 3)
            if row["_is_pdf"] and pdf_per_category.get(cat, 0) >= max_cat_pdfs:
                return False
        return True

    def _pick(row: dict[str, Any], note: str = "") -> None:
        nonlocal blog_count, campaign_count, pdf_count
        url = str(row["final_url"])
        cat = str(row["primary_category"])
        chosen = dict(row)
        if note:
            chosen["selection_reason"] = f"{chosen['selection_reason']} ({note})"
        selected_by_url[url] = chosen
        selected_per_category[cat].append(chosen)
        if row["_is_blog"]:
            blog_count += 1
        if row["_is_campaign"]:
            campaign_count += 1
        if row["_is_pdf"]:
            pdf_count += 1
            pdf_per_category[cat] = pdf_per_category.get(cat, 0) + 1

    # Pass 1: Reserve top authoritative PDFs (if available) within their category quotas
    if preferred_pdf_min > 0:
        pdf_candidates = [r for r in scored_rows if r["_is_pdf"]]
        for r in pdf_candidates:
            if pdf_count >= preferred_pdf_min or len(selected_by_url) >= target_total:
                break
            cat = str(r["primary_category"])
            quota = int(categories_cfg[cat]["target_quota"])
            if len(selected_per_category[cat]) < quota and _can_pick(r):
                _pick(r, "PDF quota coverage")

    # Pass 2: Fill each category up to its target_quota (core pages prioritized first)
    quota_deviations: list[dict[str, Any]] = []
    for cat_name, cat_def in categories_cfg.items():
        quota = int(cat_def["target_quota"])
        cat_candidates = [r for r in scored_rows if r["primary_category"] == cat_name]

        for r in cat_candidates:
            if len(selected_per_category[cat_name]) >= quota or len(selected_by_url) >= target_total:
                break
            if _can_pick(r, allow_over_soft_caps=False):
                _pick(r, f"Primary quota: {cat_name}")

        # If category still short due to blog/campaign soft cap, allow remaining valid non-noise candidates in that category
        if len(selected_per_category[cat_name]) < quota:
            for r in cat_candidates:
                if len(selected_per_category[cat_name]) >= quota or len(selected_by_url) >= target_total:
                    break
                if _can_pick(r, allow_over_soft_caps=True):
                    _pick(r, f"Primary quota fallback: {cat_name}")

        selected_cnt = len(selected_per_category[cat_name])
        if selected_cnt < quota:
            quota_deviations.append(
                {
                    "category": cat_name,
                    "target_quota": quota,
                    "selected_count": selected_cnt,
                    "shortfall": quota - selected_cnt,
                    "reason": (
                        f"Only {selected_cnt} valid authorized non-noise URLs available "
                        f"in '{cat_name}' (target {quota}); remaining {quota - selected_cnt} "
                        "slot(s) eligible for deterministic redistribution."
                    ),
                }
            )

    # Pass 3: Deterministic redistribution if total < target_total
    if len(selected_by_url) < target_total:
        for allow_soft_cap in (False, True):
            for cat_name in redistribution_order:
                if len(selected_by_url) >= target_total:
                    break
                cat_candidates = [
                    r for r in scored_rows if r["primary_category"] == cat_name
                ]
                for r in cat_candidates:
                    if len(selected_by_url) >= target_total:
                        break
                    if _can_pick(r, allow_over_soft_caps=allow_soft_cap):
                        _pick(r, f"Redistributed slot -> {cat_name}")
                        break  # Round-robin 1 extra slot per priority category at a time

        # Fill any final remaining slots across highest scoring candidates overall
        for allow_soft_cap in (False, True):
            for r in scored_rows:
                if len(selected_by_url) >= target_total:
                    break
                if _can_pick(r, allow_over_soft_caps=allow_soft_cap):
                    _pick(r, "Redistributed top-priority pool")

    # Order final selection cleanly by category order and descending priority score
    cat_order_idx = {name: idx for idx, name in enumerate(categories_cfg.keys())}
    final_list = sorted(
        selected_by_url.values(),
        key=lambda r: (
            cat_order_idx.get(str(r["primary_category"]), 999),
            -float(r["priority_score"]),
            str(r["final_url"]),
        ),
    )

    output_rows: list[dict[str, Any]] = []
    for idx, r in enumerate(final_list, start=1):
        output_rows.append(
            {
                "url_id": f"AURA_URL_{idx:03d}",
                "source_url": r["source_url"],
                "final_url": r["final_url"],
                "page_title": r.get("page_title", ""),
                "primary_category": r["primary_category"],
                "secondary_categories": r.get("secondary_categories", ""),
                "content_type": r["content_type"],
                "http_status": r["http_status"],
                "last_modified": r.get("last_modified", ""),
                "validated_at": r["validated_at"],
                "priority_score": r["priority_score"],
                "evaluation_types": r["evaluation_types"],
                "selection_reason": r["selection_reason"],
            }
        )

    final_cols = [
        "url_id",
        "source_url",
        "final_url",
        "page_title",
        "primary_category",
        "secondary_categories",
        "content_type",
        "http_status",
        "last_modified",
        "validated_at",
        "priority_score",
        "evaluation_types",
        "selection_reason",
    ]
    df_selected = pd.DataFrame(output_rows, columns=final_cols)

    selected_path = base_dir / settings["paths"]["selected_urls_csv"]
    selected_path.parent.mkdir(parents=True, exist_ok=True)
    df_selected.to_csv(selected_path, index=False, encoding="utf-8")

    # Build summary JSON
    valid_cat_counts = (
        df_categorized["primary_category"].value_counts().to_dict()
        if not df_categorized.empty
        else {}
    )
    selected_cat_counts = (
        df_selected["primary_category"].value_counts().to_dict()
        if not df_selected.empty
        else {}
    )

    category_summary: dict[str, dict[str, int]] = {}
    for cat_name, cat_def in categories_cfg.items():
        category_summary[cat_name] = {
            "target_quota": int(cat_def["target_quota"]),
            "valid_count": int(valid_cat_counts.get(cat_name, 0)),
            "selected_count": int(selected_cat_counts.get(cat_name, 0)),
        }
    if "Other / General Banking" in valid_cat_counts:
        category_summary["Other / General Banking"] = {
            "target_quota": 0,
            "valid_count": int(valid_cat_counts.get("Other / General Banking", 0)),
            "selected_count": 0,
        }

    valid_html_count = int(
        df_categorized["content_type"].str.contains("html", case=False, na=False).sum()
    )
    valid_pdf_count = int(
        df_categorized["content_type"].str.contains("pdf", case=False, na=False).sum()
    )
    selected_html_count = int(
        df_selected["content_type"].str.contains("html", case=False, na=False).sum()
    )
    selected_pdf_count = int(
        df_selected["content_type"].str.contains("pdf", case=False, na=False).sum()
    )

    eval_coverage = {crit: 0 for crit in EVALUATION_CRITERIA}
    for row in final_list:
        for crit in row.get("evaluation_types_list", []):
            if crit in eval_coverage:
                eval_coverage[crit] += 1

    total_duplicates = int(
        discovery_meta.get("exact_duplicates_removed", 0)
        + validation_stats.get("duplicate_count", 0)
    )

    known_limitations: list[str] = []
    if discovery_meta.get("failed_sitemaps"):
        known_limitations.append(
            "One or more candidate sitemap endpoints (e.g., www.aubank.in/sitemap.xml) "
            "returned Cloudflare HTTP 403 Forbidden; AU Bank's robots.txt officially points "
            "to https://www.au.bank.in/sitemap-index.xml, which served the authorized sitemaps."
        )
    if discovery_meta.get("aem_publish_host_anomalies", 0) > 0:
        known_limitations.append(
            "Some AEM edge cache nodes intermittently served internal publish hostname "
            "'publish-p132277-e1338590.adobeaemcloud.com' inside XML sitemaps; the pipeline "
            "retried healthy edges to retain only approved www.au.bank.in URLs."
        )
    known_limitations.append(
        "Phase 1 categorizes pages via URLs, HTML titles, meta tags, and limited body "
        "inspection for ambiguous pages; full PDF text extraction and webpage chunking "
        "are deferred to Phase 2."
    )
    known_limitations.append(
        "Multilingual evaluation coverage tags pages supporting English/Hindi/Hinglish "
        "customer queries; AU Bank's public sitemaps publish primary pages in English."
    )

    summary = {
        "generated_at": utc_now_iso(),
        "primary_source": settings.get("primary_site"),
        "discovered_sitemaps": discovery_meta.get("discovered_sitemaps", []),
        "total_discovered_urls": int(len(df_all)),
        "total_valid_urls": int(len(df_categorized)),
        "total_rejected_urls": int(len(df_rejected)),
        "total_duplicate_urls": total_duplicates,
        "total_selected_urls": int(len(df_selected)),
        "category_counts": category_summary,
        "content_type_counts": {
            "valid": {"html": valid_html_count, "pdf": valid_pdf_count},
            "selected": {"html": selected_html_count, "pdf": selected_pdf_count},
        },
        "evaluation_criteria_coverage": eval_coverage,
        "failed_sitemap_requests": discovery_meta.get("failed_sitemaps", []),
        "quota_deviations": quota_deviations,
        "known_limitations": known_limitations,
    }

    summary_path = base_dir / settings["paths"]["summary_json"]
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    with open(summary_path, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2, ensure_ascii=False)

    logger.info(
        "Selected %d URLs -> %s; Summary written -> %s",
        len(df_selected),
        selected_path,
        summary_path,
    )
    return df_selected, summary
