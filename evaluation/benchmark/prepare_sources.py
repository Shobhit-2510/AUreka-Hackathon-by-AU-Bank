"""Phase 3 - Step 5: Filter approved PASS sources and document excluded records."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

import pandas as pd

from benchmark.schemas import normalize_category_slug


logger = logging.getLogger(__name__)

FINANCIAL_SIGNAL_RE = re.compile(
    r"(?:₹\s*\d|\b(?:rs\.?|inr)\s*\d|\d+(?:\.\d+)?\s*%|\b(?:lakh|lac|crore)\b)",
    re.IGNORECASE,
)


def _safe_str(val: Any) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    s = str(val).strip()
    return "" if s.lower() in {"nan", "none", "nat"} else s


def prepare_approved_sources(
    benchmark_cfg: dict[str, Any],
    eval_root: Path,
    extra_approved_review_ids: list[str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Filter extracted Phase 2 records using content_quality.csv and explicit review rules.

    Default policy:
      - Include only PASS records meeting minimum word count & valid content_hash.
      - Exclude FAILED records (e.g., AURA_URL_058 scanned PDF) and NEEDS_REVIEW records
        (Hindi/Urdu PDF font issues, JS calculators, Fincare legacy pages, editorial blog,
        near-duplicate templates) unless explicitly opted in via approved_review_url_ids.
      - Never modifies original Phase 2 files.

    Outputs:
      - evaluation/data/benchmark/approved_sources.jsonl
      - evaluation/data/benchmark/excluded_sources.csv
    """
    paths_cfg = benchmark_cfg.get("paths", {})
    filter_cfg = benchmark_cfg.get("source_filtering", {})

    page_content_path = eval_root / paths_cfg.get("page_content_jsonl", "data/processed/page_content.jsonl")
    quality_csv_path = eval_root / paths_cfg.get("content_quality_csv", "data/processed/content_quality.csv")
    duplicate_csv_path = eval_root / paths_cfg.get("duplicate_content_csv", "data/processed/duplicate_content.csv")

    approved_out_path = eval_root / paths_cfg.get("approved_sources_jsonl", "data/benchmark/approved_sources.jsonl")
    excluded_out_path = eval_root / paths_cfg.get("excluded_sources_csv", "data/benchmark/excluded_sources.csv")

    allowed_statuses = {s.upper() for s in filter_cfg.get("allowed_quality_statuses", ["PASS"])}
    opt_in_review_ids = set(filter_cfg.get("approved_review_url_ids", []) or [])
    if extra_approved_review_ids:
        opt_in_review_ids.update(extra_approved_review_ids)
    explicit_exclude_ids = set(filter_cfg.get("exclude_url_ids", []) or [])
    min_words = int(filter_cfg.get("min_word_count_for_generation", 40))

    if not page_content_path.exists():
        raise FileNotFoundError(f"Missing Phase 2 dataset: {page_content_path}")
    if not quality_csv_path.exists():
        raise FileNotFoundError(f"Missing Phase 2 quality report: {quality_csv_path}")

    quality_df = pd.read_csv(quality_csv_path)
    quality_by_id: dict[str, dict[str, Any]] = {
        str(row["url_id"]): row for row in quality_df.to_dict(orient="records")
    }

    near_dup_map: dict[str, list[str]] = {}
    if duplicate_csv_path.exists():
        dup_df = pd.read_csv(duplicate_csv_path)
        for row in dup_df.to_dict(orient="records"):
            a = str(row.get("url_id_a", ""))
            b = str(row.get("url_id_b", ""))
            if a and b:
                near_dup_map.setdefault(a, []).append(b)
                near_dup_map.setdefault(b, []).append(a)

    raw_records: list[dict[str, Any]] = []
    with open(page_content_path, "r", encoding="utf-8") as fh:
        for line in fh:
            line_stripped = line.strip()
            if line_stripped:
                raw_records.append(json.loads(line_stripped))

    approved_sources: list[dict[str, Any]] = []
    excluded_rows: list[dict[str, Any]] = []

    for rec in raw_records:
        uid = str(rec.get("url_id", ""))
        q_row = quality_by_id.get(uid, {})
        q_status = _safe_str(q_row.get("quality_status") or "FAILED").upper()
        q_flags_str = _safe_str(q_row.get("quality_flags"))
        q_reasons = _safe_str(q_row.get("reasons"))
        word_count = int(rec.get("word_count") or 0)
        extraction_status = str(rec.get("extraction_status") or "failed")
        content_hash = str(rec.get("content_hash") or "")

        excluded_reason = ""
        manual_opt_in_eligible = q_status == "NEEDS_REVIEW" and extraction_status == "success" and word_count > 0

        if uid in explicit_exclude_ids:
            excluded_reason = "Explicitly listed in source_filtering.exclude_url_ids."
        elif q_status == "FAILED" or extraction_status != "success" or not content_hash:
            excluded_reason = f"Phase 2 FAILED/incomplete record ({q_reasons or q_flags_str or 'no extracted text'})."
        elif q_status not in allowed_statuses and uid not in opt_in_review_ids:
            excluded_reason = (
                f"Quality status '{q_status}' excluded from initial benchmark generation pool "
                f"({q_flags_str}: {q_reasons})."
            )
        elif word_count < min_words:
            excluded_reason = f"Word count ({word_count}) below min_word_count_for_generation ({min_words})."

        if excluded_reason:
            excluded_rows.append(
                {
                    "url_id": uid,
                    "final_url": rec.get("final_url", ""),
                    "page_title": rec.get("page_title", ""),
                    "primary_category": normalize_category_slug(str(rec.get("primary_category", ""))),
                    "content_type": rec.get("content_type", ""),
                    "quality_status": q_status,
                    "word_count": word_count,
                    "quality_flags": q_flags_str,
                    "exclusion_reason": excluded_reason,
                    "manual_opt_in_eligible": manual_opt_in_eligible,
                }
            )
            continue

        content_text = str(rec.get("content") or "")
        fin_matches = FINANCIAL_SIGNAL_RE.findall(content_text)
        snapshot_date = _safe_str(rec.get("last_modified")) or _safe_str(rec.get("extracted_at"))
        category_slug = normalize_category_slug(str(rec.get("primary_category", "")))

        enriched = dict(rec)
        enriched["primary_category_slug"] = category_slug
        enriched["secondary_category_slugs"] = [
            normalize_category_slug(str(c)) for c in (rec.get("secondary_categories") or [])
        ]
        enriched["quality_status"] = q_status
        enriched["approved_via_review_opt_in"] = uid in opt_in_review_ids
        enriched["source_snapshot_date"] = snapshot_date
        enriched["financial_signal_count"] = len(fin_matches)
        enriched["near_duplicate_peers"] = near_dup_map.get(uid, [])
        approved_sources.append(enriched)

    approved_out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(approved_out_path, "w", encoding="utf-8") as fh:
        for item in approved_sources:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")

    excluded_out_path.parent.mkdir(parents=True, exist_ok=True)
    excl_cols = [
        "url_id",
        "final_url",
        "page_title",
        "primary_category",
        "content_type",
        "quality_status",
        "word_count",
        "quality_flags",
        "exclusion_reason",
        "manual_opt_in_eligible",
    ]
    pd.DataFrame(excluded_rows, columns=excl_cols).to_csv(
        excluded_out_path, index=False, encoding="utf-8"
    )

    cat_counts: dict[str, int] = {}
    for src in approved_sources:
        c = str(src["primary_category_slug"])
        cat_counts[c] = cat_counts.get(c, 0) + 1

    summary = {
        "total_available_source_records": len(raw_records),
        "approved_source_count": len(approved_sources),
        "excluded_source_count": len(excluded_rows),
        "approved_html_count": sum(1 for s in approved_sources if s.get("content_type") == "html"),
        "approved_pdf_count": sum(1 for s in approved_sources if s.get("content_type") == "pdf"),
        "approved_category_counts": dict(sorted(cat_counts.items())),
        "opt_in_review_count": sum(1 for s in approved_sources if s.get("approved_via_review_opt_in")),
        "approved_sources_path": str(approved_out_path),
        "excluded_sources_path": str(excluded_out_path),
    }
    logger.info(
        "Prepared approved sources: %d/%d approved (%d HTML, %d PDF), %d excluded across %d categories",
        summary["approved_source_count"],
        summary["total_available_source_records"],
        summary["approved_html_count"],
        summary["approved_pdf_count"],
        summary["excluded_source_count"],
        len(cat_counts),
    )
    return approved_sources, summary
