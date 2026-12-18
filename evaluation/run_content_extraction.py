"""Phase 2 Entry Point: Download, extract, clean, deduplicate, and validate content."""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from ingestion.crawler import crawl_selected_urls, review_selected_urls
from ingestion.deduplicate import analyze_duplicates
from ingestion.discover_urls import utc_now_iso
from ingestion.html_parser import parse_html_document
from ingestion.pdf_parser import parse_pdf_document
from ingestion.validate_content import validate_extracted_records


# Default representative 10-URL sample covering product, rates, charges, FAQ, calculator, policy, HTML & PDFs
DEFAULT_SAMPLE_URL_IDS = [
    "AURA_URL_001",  # Savings account HTML
    "AURA_URL_028",  # Hindi Credit Card MITC PDF (multilingual / font encoding test)
    "AURA_URL_034",  # Xpress Loan EMI calculator HTML (JS-heavy page test)
    "AURA_URL_049",  # Personal Loan HTML (product features & eligibility)
    "AURA_URL_055",  # FD/RD Interest Rates Press Note PDF
    "AURA_URL_057",  # Credit Card MITC + Schedule of Charges PDF
    "AURA_URL_065",  # Business Term Loan Eligibility & Documentation HTML
    "AURA_URL_082",  # Send Money Abroad / Forex FAQs HTML
    "AURA_URL_087",  # Terms and Conditions HTML
    "AURA_URL_091",  # Teacher Savings Account T&C PDF
]


def _load_yaml(path: Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def _configure_logging(log_file: Path) -> None:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()

    file_handler = logging.FileHandler(log_file, mode="w", encoding="utf-8")
    file_handler.setFormatter(formatter)

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)

    root.addHandler(file_handler)
    root.addHandler(stream_handler)


def _parse_pipe_or_list(value: Any) -> list[str]:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    raw = str(value).strip()
    if not raw or raw.lower() in {"nan", "none"}:
        return []
    return [part.strip() for part in re.split(r"\s*[|;]\s*", raw) if part.strip()]


def _select_sample_rows(
    selected_df: pd.DataFrame,
    sample_n: int,
    explicit_ids: list[str] | None,
) -> pd.DataFrame:
    if explicit_ids:
        subset = selected_df[selected_df["url_id"].isin(explicit_ids)].copy()
        if subset.empty:
            raise ValueError(f"No rows matched explicit --sample-ids: {explicit_ids}")
        return subset

    # Use default representative IDs first when sample_n == 10 and they exist, else stratify HTML + PDF
    available_ids = set(selected_df["url_id"].astype(str))
    if sample_n == len(DEFAULT_SAMPLE_URL_IDS) and all(uid in available_ids for uid in DEFAULT_SAMPLE_URL_IDS):
        return selected_df[selected_df["url_id"].isin(DEFAULT_SAMPLE_URL_IDS)].copy()

    pdf_rows = selected_df[selected_df["content_type"].astype(str).str.contains("pdf", case=False, na=False)]
    html_rows = selected_df[~selected_df["content_type"].astype(str).str.contains("pdf", case=False, na=False)]
    n_pdf = min(len(pdf_rows), max(1, round(sample_n * 0.3)))
    n_html = max(0, min(len(html_rows), sample_n - n_pdf))
    sampled = pd.concat([html_rows.head(n_html), pdf_rows.head(n_pdf)], ignore_index=True)
    return sampled.sort_values("url_id").reset_index(drop=True)


def _write_jsonl(path: Path, items: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for obj in items:
            fh.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _build_page_record(
    csv_row: dict[str, Any],
    dl_rec: dict[str, Any],
    parsed: dict[str, Any] | None,
) -> dict[str, Any]:
    """Assemble standardized schema record compatible with evaluation/data/processed/page_content.jsonl."""
    url_id = str(csv_row.get("url_id", ""))
    source_url = str(csv_row.get("source_url", "") or dl_rec.get("source_url", ""))
    final_url = str(dl_rec.get("final_url") or csv_row.get("final_url") or source_url)
    primary_category = str(csv_row.get("primary_category", ""))
    secondary_categories = _parse_pipe_or_list(csv_row.get("secondary_categories"))
    evaluation_types = _parse_pipe_or_list(csv_row.get("evaluation_types"))
    content_type = str(dl_rec.get("detected_content_type") or ("pdf" if "pdf" in str(csv_row.get("content_type", "")).lower() else "html"))

    csv_title = "" if pd.isna(csv_row.get("page_title")) else str(csv_row.get("page_title", "")).strip()
    last_mod = dl_rec.get("last_modified")
    if not last_mod and not pd.isna(csv_row.get("last_modified")):
        val = str(csv_row.get("last_modified")).strip()
        last_mod = val if val and val.lower() not in {"nan", "none"} else None

    if parsed is None or dl_rec.get("download_status") != "success":
        return {
            "url_id": url_id,
            "source_url": source_url,
            "final_url": final_url,
            "page_title": csv_title or None,
            "primary_category": primary_category,
            "secondary_categories": secondary_categories,
            "content_type": content_type,
            "language": "en",
            "content": "",
            "sections": [],
            "tables": [],
            "effective_dates": [],
            "related_urls": [],
            "evaluation_types": evaluation_types,
            "raw_file_path": dl_rec.get("raw_file_path"),
            "raw_file_hash": dl_rec.get("raw_file_hash"),
            "content_hash": "",
            "http_status": dl_rec.get("http_status"),
            "last_modified": last_mod,
            "extracted_at": utc_now_iso(),
            "word_count": 0,
            "extraction_method": "none",
            "extraction_status": "failed",
            "quality_flags": [],
            # Runtime tracking fields carried until metadata split
            "download_status": dl_rec.get("download_status", "failed"),
            "failure_reason": dl_rec.get("failure_reason", "Download failed"),
            "disclaimers": [],
            "extraction_metrics": {},
        }

    return {
        "url_id": url_id,
        "source_url": source_url,
        "final_url": final_url,
        "page_title": parsed.get("page_title") or csv_title or None,
        "primary_category": primary_category,
        "secondary_categories": secondary_categories,
        "content_type": content_type,
        "language": parsed.get("language", "en"),
        "content": parsed.get("content", ""),
        "sections": parsed.get("sections", []),
        "tables": parsed.get("tables", []),
        "effective_dates": parsed.get("effective_dates", []),
        "related_urls": parsed.get("related_urls", []),
        "evaluation_types": evaluation_types,
        "raw_file_path": dl_rec.get("raw_file_path"),
        "raw_file_hash": dl_rec.get("raw_file_hash"),
        "content_hash": "",
        "http_status": dl_rec.get("http_status"),
        "last_modified": last_mod,
        "extracted_at": utc_now_iso(),
        "word_count": int(parsed.get("word_count", 0)),
        "extraction_method": parsed.get("extraction_method", ""),
        "extraction_status": parsed.get("extraction_status", "failed"),
        "quality_flags": [],
        "download_status": dl_rec.get("download_status", "success"),
        "failure_reason": parsed.get("failure_reason", ""),
        "disclaimers": parsed.get("disclaimers", []),
        "extraction_metrics": parsed.get("extraction_metrics", {}),
    }


def _strip_internal_fields_for_page_content(rec: dict[str, Any]) -> dict[str, Any]:
    """Produce the strict clean JSONL schema for page_content.jsonl."""
    base_keys = (
        "url_id",
        "source_url",
        "final_url",
        "page_title",
        "primary_category",
        "secondary_categories",
        "content_type",
        "language",
        "content",
        "sections",
        "tables",
        "effective_dates",
        "related_urls",
        "evaluation_types",
        "raw_file_path",
        "raw_file_hash",
        "content_hash",
        "http_status",
        "last_modified",
        "extracted_at",
        "word_count",
        "extraction_method",
        "extraction_status",
        "quality_flags",
    )
    out = {k: rec.get(k) for k in base_keys}
    if rec.get("content_type") == "pdf":
        metrics = rec.get("extraction_metrics", {}) or {}
        out["pdf_page_count"] = int(metrics.get("pdf_page_count", 0))
        out["pdf_pages_extracted"] = int(metrics.get("pdf_pages_extracted", 0))
        out["ocr_used"] = bool(metrics.get("ocr_used", False))
    return out


def _build_metadata_record(rec: dict[str, Any], dl_rec: dict[str, Any]) -> dict[str, Any]:
    """Build lightweight metadata.jsonl record without heavy page prose."""
    metrics = rec.get("extraction_metrics", {}) or {}
    return {
        "url_id": rec.get("url_id"),
        "source_url": rec.get("source_url"),
        "final_url": rec.get("final_url"),
        "redirect_chain": dl_rec.get("redirect_chain", []),
        "page_title": rec.get("page_title"),
        "primary_category": rec.get("primary_category"),
        "secondary_categories": rec.get("secondary_categories", []),
        "content_type": rec.get("content_type"),
        "response_content_type": dl_rec.get("response_content_type", ""),
        "language": rec.get("language"),
        "http_status": rec.get("http_status"),
        "etag": dl_rec.get("etag"),
        "last_modified": rec.get("last_modified"),
        "downloaded_at": dl_rec.get("downloaded_at"),
        "extracted_at": rec.get("extracted_at"),
        "byte_length": dl_rec.get("byte_length", 0),
        "raw_file_path": rec.get("raw_file_path"),
        "raw_file_hash": rec.get("raw_file_hash"),
        "content_hash": rec.get("content_hash"),
        "word_count": rec.get("word_count", 0),
        "section_count": len(rec.get("sections", [])),
        "table_count": len(rec.get("tables", [])),
        "disclaimer_count": len(rec.get("disclaimers", [])),
        "effective_dates": rec.get("effective_dates", []),
        "related_urls_count": len(rec.get("related_urls", [])),
        "evaluation_types": rec.get("evaluation_types", []),
        "extraction_method": rec.get("extraction_method"),
        "extraction_status": rec.get("extraction_status"),
        "quality_status": rec.get("quality_status"),
        "quality_flags": rec.get("quality_flags", []),
        "pdf_page_count": int(metrics.get("pdf_page_count", 0)),
        "pdf_pages_extracted": int(metrics.get("pdf_pages_extracted", 0)),
        "ocr_used": bool(metrics.get("ocr_used", False)),
        "scanned_pdf_low_text": bool(metrics.get("scanned_pdf_low_text", False)),
        "font_mapping_issue": bool(metrics.get("font_mapping_issue", False)),
        "download_status": dl_rec.get("download_status"),
        "failure_reason": rec.get("failure_reason") or dl_rec.get("failure_reason") or "",
    }


def _print_summary(summary: dict[str, Any]) -> None:
    print("\n" + "=" * 76)
    print("AUra Evaluation Pipeline — Phase 2 Content Extraction & Preprocessing")
    print("=" * 76)
    print(f"Run Mode                 : {summary['run_mode']}")
    print(f"Generated At             : {summary['generated_at']}")
    print(f"Execution Duration (s)   : {summary['execution_duration_seconds']}")
    print(f"Total Input URLs         : {summary['total_input_urls']}")
    print(
        f"Downloads                : Success={summary['successful_downloads']} "
        f"| Failed={summary['failed_downloads']} "
        f"| Resumed={summary['downloads_resumed_from_cache']}"
    )
    print(
        f"Extractions              : HTML={summary['successful_html_extractions']} "
        f"| PDF={summary['successful_pdf_extractions']} "
        f"| Failed={summary['failed_extractions']} "
        f"| Success Rate={summary['extraction_success_rate']:.1%}"
    )
    print(
        f"Unique / Duplicates      : Unique={summary['total_unique_content_records']} "
        f"| Exact Dups={summary['exact_duplicate_count']} "
        f"| Near-Dup Pairs={summary['potential_near_duplicate_count']}"
    )
    print(
        f"Corpus Volume            : Words={summary['total_extracted_words']:,} "
        f"| Tables={summary['total_extracted_tables']} "
        f"| PDF Pages={summary['total_pdf_pages_processed']}"
    )
    print(
        f"Quality Validation       : PASS={summary['pass_count']} "
        f"| NEEDS_REVIEW={summary['needs_review_count']} "
        f"| FAILED={summary['failed_count']}"
    )
    print("\nCategory Extraction Coverage:")
    print(f"  {'Category':<38} {'Total':>5} {'Extracted':>9} {'Tables':>6} {'Words':>8}")
    print("  " + "-" * 70)
    for cat, stats in sorted(summary["category_wise_extraction_coverage"].items()):
        print(
            f"  {cat:<38} {stats['total']:>5} {stats['extracted']:>9} "
            f"{stats['tables']:>6} {stats['words']:>8,}"
        )
    print("=" * 76 + "\n")


def run_pipeline(
    eval_root: Path,
    extraction_cfg_path: Path,
    settings_cfg_path: Path,
    sample_n: int | None = None,
    sample_ids: list[str] | None = None,
    force_download: bool = False,
) -> dict[str, Any]:
    started_monotonic = time.monotonic()

    extraction_cfg = _load_yaml(extraction_cfg_path)
    settings_cfg = _load_yaml(settings_cfg_path)
    paths_cfg = extraction_cfg.get("paths", {})

    is_sample = sample_n is not None or bool(sample_ids)
    log_path = (
        eval_root / "logs/sample_content_extraction.log"
        if is_sample
        else eval_root / paths_cfg.get("log_file", "logs/content_extraction.log")
    )
    _configure_logging(log_path)
    logger = logging.getLogger("phase2_runner")

    selected_csv = eval_root / paths_cfg.get("selected_urls_csv", "data/urls/selected_100_urls.csv")
    if not selected_csv.exists():
        raise FileNotFoundError(f"Missing Phase 1 selected URLs dataset: {selected_csv}")

    selected_df = pd.read_csv(selected_csv)
    if is_sample:
        target_df = _select_sample_rows(
            selected_df,
            sample_n=sample_n or len(sample_ids or []),
            explicit_ids=sample_ids,
        )
        out_dir = eval_root / "data/processed/sample"
        page_content_path = out_dir / "page_content.jsonl"
        metadata_path = out_dir / "metadata.jsonl"
        duplicate_csv_path = out_dir / "duplicate_content.csv"
        failed_csv_path = out_dir / "failed_extractions.csv"
        quality_csv_path = out_dir / "content_quality.csv"
        summary_path = eval_root / "results/sample_content_extraction_summary.json"
    else:
        target_df = selected_df
        page_content_path = eval_root / paths_cfg.get("page_content_jsonl", "data/processed/page_content.jsonl")
        metadata_path = eval_root / paths_cfg.get("metadata_jsonl", "data/processed/metadata.jsonl")
        duplicate_csv_path = eval_root / paths_cfg.get("duplicate_content_csv", "data/processed/duplicate_content.csv")
        failed_csv_path = eval_root / paths_cfg.get("failed_extractions_csv", "data/processed/failed_extractions.csv")
        quality_csv_path = eval_root / paths_cfg.get("content_quality_csv", "data/processed/content_quality.csv")
        summary_path = eval_root / paths_cfg.get("summary_json", "results/content_extraction_summary.json")

    approved_domains = list(
        settings_cfg.get(
            "approved_domains",
            ["www.au.bank.in", "au.bank.in", "www.aubank.in", "aubank.in"],
        )
    )

    logger.info("Step 4: Auditing %d selected URLs from %s", len(target_df), selected_csv)
    url_audit = review_selected_urls(target_df, approved_domains=approved_domains)
    logger.info(
        "Audit complete: unique_ids=%s, approved_domains=%s, flagged_for_review=%d",
        url_audit["all_ids_unique"],
        url_audit["all_domains_approved"],
        url_audit["flagged_for_review_count"],
    )

    logger.info("Step 5: Crawling/verifying raw HTML and PDF files")
    download_records, crawl_stats = crawl_selected_urls(
        selected_df=target_df,
        settings_cfg=settings_cfg,
        extraction_cfg=extraction_cfg,
        eval_root=eval_root,
        force_download=force_download,
    )
    dl_by_id = {str(r["url_id"]): r for r in download_records}

    logger.info("Step 6-8: Parsing and cleaning HTML and PDF documents")
    assembled_records: list[dict[str, Any]] = []
    for csv_row in target_df.to_dict(orient="records"):
        uid = str(csv_row.get("url_id", ""))
        dl_rec = dl_by_id[uid]
        if dl_rec.get("download_status") != "success" or not dl_rec.get("raw_file_path"):
            assembled_records.append(_build_page_record(csv_row, dl_rec, None))
            continue

        raw_path = eval_root / str(dl_rec["raw_file_path"])
        fallback_title = "" if pd.isna(csv_row.get("page_title")) else str(csv_row.get("page_title", "")).strip()
        final_url = str(dl_rec.get("final_url") or csv_row.get("final_url") or csv_row.get("source_url") or "")
        source_url = str(csv_row.get("source_url") or "")

        if dl_rec.get("detected_content_type") == "pdf":
            parsed = parse_pdf_document(
                raw_path=raw_path,
                url_id=uid,
                final_url=final_url,
                extraction_cfg=extraction_cfg,
                fallback_title=fallback_title,
            )
        else:
            parsed = parse_html_document(
                raw_path=raw_path,
                url_id=uid,
                source_url=source_url,
                final_url=final_url,
                extraction_cfg=extraction_cfg,
                approved_domains=approved_domains,
                fallback_title=fallback_title,
            )
        assembled_records.append(_build_page_record(csv_row, dl_rec, parsed))

    logger.info("Step 9: Running exact & financial-aware near-duplicate analysis")
    dedup_stats = analyze_duplicates(
        records=assembled_records,
        extraction_cfg=extraction_cfg,
        duplicate_csv_path=duplicate_csv_path,
    )

    logger.info("Step 11: Running content quality validation across all records")
    quality_stats = validate_extracted_records(
        records=assembled_records,
        url_audit=url_audit,
        extraction_cfg=extraction_cfg,
        approved_domains=approved_domains,
        quality_csv_path=quality_csv_path,
        failed_csv_path=failed_csv_path,
    )

    logger.info("Step 10: Writing page_content.jsonl and metadata.jsonl")
    clean_jsonl_records = [_strip_internal_fields_for_page_content(r) for r in assembled_records]
    meta_jsonl_records = [_build_metadata_record(r, dl_by_id[str(r["url_id"])]) for r in assembled_records]
    _write_jsonl(page_content_path, clean_jsonl_records)
    _write_jsonl(metadata_path, meta_jsonl_records)

    # Step 12: Build grounded summary JSON from actual results
    successful_html = sum(
        1 for r in assembled_records if r["extraction_status"] == "success" and r["content_type"] == "html"
    )
    successful_pdf = sum(
        1 for r in assembled_records if r["extraction_status"] == "success" and r["content_type"] == "pdf"
    )
    failed_extractions = sum(1 for r in assembled_records if r["extraction_status"] != "success")

    total_words = sum(int(r.get("word_count", 0)) for r in assembled_records if r["extraction_status"] == "success")
    total_tables = sum(len(r.get("tables", [])) for r in assembled_records if r["extraction_status"] == "success")
    total_pdf_pages = sum(
        int((r.get("extraction_metrics") or {}).get("pdf_page_count", 0))
        for r in assembled_records
        if r["content_type"] == "pdf"
    )

    cat_cov: dict[str, dict[str, Any]] = {}
    eval_cov: Counter[str] = Counter()
    lang_counts: Counter[str] = Counter()
    restrictions: list[str] = []

    for r in assembled_records:
        cat = r.get("primary_category") or "uncategorized"
        bucket = cat_cov.setdefault(
            cat,
            {"total": 0, "extracted": 0, "failed": 0, "tables": 0, "words": 0},
        )
        bucket["total"] += 1
        if r["extraction_status"] == "success":
            bucket["extracted"] += 1
            bucket["tables"] += len(r.get("tables", []))
            bucket["words"] += int(r.get("word_count", 0))
            lang_counts[str(r.get("language", "unknown"))] += 1
            for et in r.get("evaluation_types", []):
                eval_cov[et] += 1
        else:
            bucket["failed"] += 1
            dl_reason = dl_by_id[str(r["url_id"])].get("failure_reason") or ""
            if "403" in dl_reason or "waf" in dl_reason.lower() or "captcha" in dl_reason.lower():
                restrictions.append(f"{r['url_id']}: {dl_reason}")

    known_limitations = [
        "Interactive JS calculator pages (e.g., EMI/SIP calculators) execute calculations client-side; static HTML text excludes dynamic runtime formulas without Playwright.",
        "Non-English PDFs (Hindi/Urdu MITC & Schedule of Charges) depend on embedded Unicode fonts; scanned or custom-encoded PDFs without local Tesseract OCR are flagged rather than guessed.",
        "Domain www.aubank.in sitemap/robots may present Cloudflare 403 WAF responses; crawler respectfully uses validated https://www.au.bank.in/ destinations without attempting WAF bypass.",
    ]

    duration_sec = round(time.monotonic() - started_monotonic, 2)
    total_input = len(assembled_records)
    success_rate = round((successful_html + successful_pdf) / total_input, 4) if total_input else 0.0

    summary: dict[str, Any] = {
        "run_mode": f"sample_{total_input}" if is_sample else "full_100",
        "generated_at": utc_now_iso(),
        "execution_duration_seconds": duration_sec,
        "total_input_urls": total_input,
        "successful_downloads": crawl_stats["successful_downloads"],
        "failed_downloads": crawl_stats["failed_downloads"],
        "downloads_resumed_from_cache": crawl_stats["resumed_from_cache"],
        "successful_html_extractions": successful_html,
        "successful_pdf_extractions": successful_pdf,
        "failed_extractions": failed_extractions,
        "total_unique_content_records": dedup_stats["total_unique_content_records"],
        "exact_duplicate_count": dedup_stats["exact_duplicate_count"],
        "potential_near_duplicate_count": dedup_stats["near_duplicate_pair_count"],
        "near_duplicate_financial_diff_pairs": dedup_stats["near_duplicate_financial_diff_pairs"],
        "total_extracted_words": total_words,
        "total_extracted_tables": total_tables,
        "total_pdf_pages_processed": total_pdf_pages,
        "language_distribution": dict(sorted(lang_counts.items())),
        "category_wise_extraction_coverage": dict(sorted(cat_cov.items())),
        "evaluation_criteria_coverage": dict(sorted(eval_cov.items())),
        "pass_count": quality_stats["pass_count"],
        "needs_review_count": quality_stats["needs_review_count"],
        "failed_count": quality_stats["failed_count"],
        "extraction_success_rate": success_rate,
        "website_access_restrictions": restrictions,
        "repeated_boilerplate_lines": dedup_stats["repeated_boilerplate_sample"],
        "known_limitations": known_limitations,
        "selected_urls_audit": url_audit,
        "urls_requiring_manual_review": quality_stats["manual_review_urls"],
        "output_files": {
            "page_content_jsonl": str(page_content_path),
            "metadata_jsonl": str(metadata_path),
            "duplicate_content_csv": str(duplicate_csv_path),
            "failed_extractions_csv": str(failed_csv_path),
            "content_quality_csv": str(quality_csv_path),
            "download_manifest_json": crawl_stats["manifest_path"],
            "summary_json": str(summary_path),
        },
    }

    summary_path.parent.mkdir(parents=True, exist_ok=True)
    with open(summary_path, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2, ensure_ascii=False)

    _print_summary(summary)
    return summary


def main() -> int:
    eval_root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(
        description="AUra Phase 2: Crawl, extract, clean, deduplicate, and validate AU Bank URLs."
    )
    parser.add_argument("--config", default="config/extraction.yaml", help="Path to extraction.yaml")
    parser.add_argument("--settings", default="config/settings.yaml", help="Path to Phase 1 settings.yaml")
    parser.add_argument("--sample", type=int, default=None, help="Run representative sample of N URLs (e.g. 10)")
    parser.add_argument("--sample-ids", default=None, help="Comma-separated url_id list for targeted testing")
    parser.add_argument("--force-download", action="store_true", help="Ignore raw download cache and re-fetch")
    args = parser.parse_args()

    explicit_ids = [s.strip() for s in args.sample_ids.split(",") if s.strip()] if args.sample_ids else None
    run_pipeline(
        eval_root=eval_root,
        extraction_cfg_path=eval_root / args.config,
        settings_cfg_path=eval_root / args.settings,
        sample_n=args.sample,
        sample_ids=explicit_ids,
        force_download=args.force_download,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
