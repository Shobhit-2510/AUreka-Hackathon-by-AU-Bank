"""Phase 2 - Step 11: Content quality validation across all extracted records."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from ingestion.clean_data import extract_financial_tokens
from ingestion.discover_urls import is_approved_domain


def _table_text(tables: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for t in tables:
        parts.extend(str(h) for h in t.get("headers", []))
        for row in t.get("rows", []):
            parts.extend(str(c) for c in row)
        parts.extend(str(f) for f in t.get("footnotes", []))
    return " ".join(parts)


def validate_extracted_records(
    records: list[dict[str, Any]],
    url_audit: dict[str, Any],
    extraction_cfg: dict[str, Any],
    approved_domains: list[str],
    quality_csv_path: Path,
    failed_csv_path: Path,
) -> dict[str, Any]:
    """
    Validate every URL record across content completeness, traceability, headings,
    tables, financial value retention, PDF coverage, encoding, duplicates, and risk flags.
    Assigns quality_status in {PASS, NEEDS_REVIEW, FAILED}.
    """
    q_cfg = extraction_cfg.get("quality_validation", {})
    min_words_html = int(q_cfg.get("min_word_count_html", 40))
    min_words_pdf = int(q_cfg.get("min_word_count_pdf", 25))
    calc_min_words = int(q_cfg.get("calculator_min_word_count", 15))
    max_boilerplate_ratio = float(q_cfg.get("max_boilerplate_ratio", 0.60))
    min_fin_retention = float(q_cfg.get("min_financial_token_retention_ratio", 0.70))

    audit_flags_by_id: dict[str, list[str]] = {
        str(item["url_id"]): list(item.get("flags", []))
        for item in url_audit.get("flagged_urls", [])
    }

    quality_rows: list[dict[str, Any]] = []
    failed_rows: list[dict[str, Any]] = []

    pass_count = 0
    needs_review_count = 0
    failed_count = 0
    manual_review_urls: list[dict[str, Any]] = []

    for rec in records:
        uid = str(rec.get("url_id", ""))
        src_url = str(rec.get("source_url", ""))
        fin_url = str(rec.get("final_url", ""))
        ctype = str(rec.get("content_type", "html"))
        category = str(rec.get("primary_category", ""))
        content = str(rec.get("content", ""))
        title = str(rec.get("page_title", ""))
        sections = rec.get("sections", []) or []
        tables = rec.get("tables", []) or []
        disclaimers = rec.get("disclaimers", []) or []
        metrics = rec.get("extraction_metrics", {}) or {}

        flags = list(dict.fromkeys(rec.get("quality_flags", []) + audit_flags_by_id.get(uid, [])))
        reasons: list[str] = []

        word_count = int(rec.get("word_count", 0))
        download_ok = rec.get("download_status", "success") == "success"
        extract_ok = rec.get("extraction_status") == "success"
        src_valid = bool(src_url and fin_url and is_approved_domain(fin_url, approved_domains))

        raw_tables = int(metrics.get("raw_meaningful_table_count", 0))
        extracted_tables = len(tables)
        pdf_pages = int(metrics.get("pdf_page_count", 0))
        pdf_pages_extracted = int(metrics.get("pdf_pages_extracted", 0))
        pdf_coverage = round(pdf_pages_extracted / pdf_pages, 4) if pdf_pages > 0 else 1.0

        ocr_used = bool(metrics.get("ocr_used", False))
        scanned_low_text = bool(metrics.get("scanned_pdf_low_text", False))
        font_issue = bool(metrics.get("font_mapping_issue", False))
        cid_count = int(metrics.get("cid_artifact_count", 0))
        repl_count = int(metrics.get("replacement_char_count", 0))
        raw_nul_count = int(metrics.get("raw_null_byte_count", 0))
        ext_latin_count = int(metrics.get("ext_latin_artifact_count", 0))

        raw_lines = int(metrics.get("raw_non_empty_lines", 0))
        removed_bp = int(metrics.get("removed_boilerplate_lines", 0))
        boilerplate_ratio = round(removed_bp / raw_lines, 4) if raw_lines > 0 else 0.0

        # Financial token retention verification against sampled raw financial tokens
        raw_fin_sample = list(metrics.get("raw_financial_tokens_sample", []))
        if raw_fin_sample:
            cleaned_fin_set = set(extract_financial_tokens(content + " " + _table_text(tables)))
            matched_fin = sum(1 for tok in raw_fin_sample if tok in cleaned_fin_set)
            fin_retention = round(matched_fin / len(raw_fin_sample), 4)
        else:
            fin_retention = 1.0

        footnotes_present = bool(disclaimers or any(t.get("footnotes") for t in tables))
        null_bytes = "\x00" in content
        is_calculator = "interactive_calculator_page" in flags

        hard_fail = False

        if not download_ok:
            hard_fail = True
            fail_msg = str(rec.get("failure_reason") or "Download failed")
            flags.append("download_failed")
            reasons.append(fail_msg)
        elif not extract_ok or word_count == 0:
            hard_fail = True
            fail_msg = str(rec.get("failure_reason") or "Empty extracted content")
            flags.append("empty_or_failed_extraction")
            reasons.append(fail_msg)

        if not src_valid:
            hard_fail = True
            flags.append("invalid_source_traceability")
            reasons.append("Missing source_url/final_url or unapproved domain.")

        if null_bytes:
            hard_fail = True
            flags.append("null_byte_encoding_corruption")
            reasons.append("Null bytes detected in extracted text.")

        if ctype == "pdf":
            if pdf_pages == 0 and extract_ok:
                hard_fail = True
                flags.append("zero_pdf_pages")
                reasons.append("PDF reports 0 pages.")
            if cid_count >= 25 and word_count < 60:
                hard_fail = True
                flags.append("unreadable_cid_font_encoding")
                reasons.append(f"PDF text contains {cid_count} unresolved (cid:...) glyphs.")
            elif font_issue:
                flags.append("font_mapping_issue")
                reasons.append(
                    f"Font encoding anomalies detected (cid={cid_count}, replacement_chars={repl_count}, "
                    f"raw_nul={raw_nul_count}, ext_latin_glyphs={ext_latin_count})."
                )
            if scanned_low_text:
                if ocr_used:
                    flags.append("ocr_uncertain_financial_values_review_required")
                    reasons.append("OCR was used on low-text PDF pages; manually verify numeric values.")
                else:
                    flags.append("scanned_pdf_low_text_needs_ocr")
                    reasons.append("PDF has sparse/no extractable text and may require OCR.")
            if pdf_pages > 0 and pdf_coverage < 0.85:
                flags.append("partial_pdf_page_coverage")
                reasons.append(f"Only {pdf_pages_extracted}/{pdf_pages} PDF pages yielded text.")
            if extract_ok and word_count < min_words_pdf:
                flags.append("low_word_count")
                reasons.append(f"PDF word count ({word_count}) below threshold ({min_words_pdf}).")
        else:
            min_req = calc_min_words if is_calculator else min_words_html
            if extract_ok and word_count < min_req:
                flags.append("low_word_count")
                reasons.append(f"HTML word count ({word_count}) below threshold ({min_req}).")
            raw_html_bytes = int(metrics.get("raw_html_bytes", 0))
            if extract_ok and raw_html_bytes > 150000 and word_count < 25 and not is_calculator:
                flags.append("possible_truncation_or_js_rendered")
                reasons.append("Large HTML payload (>150 KB) yielded very sparse static text.")

        if extract_ok and len(title.strip()) < 3:
            flags.append("missing_page_title")
            reasons.append("Extracted page_title is empty or too short.")

        if extract_ok and len(sections) == 0:
            flags.append("missing_sections")
            reasons.append("No structured sections preserved.")

        if extract_ok and raw_tables > 0 and extracted_tables == 0:
            flags.append("raw_tables_missed")
            reasons.append(f"{raw_tables} table(s) detected in raw document but 0 extracted.")
        elif extract_ok and raw_tables >= 3 and extracted_tables < (raw_tables * 0.5):
            flags.append("partial_table_extraction")
            reasons.append(f"Extracted {extracted_tables}/{raw_tables} candidate raw tables.")

        if extract_ok and raw_fin_sample and fin_retention < min_fin_retention:
            flags.append("low_financial_token_retention")
            reasons.append(f"Financial token retention {fin_retention:.0%} below {min_fin_retention:.0%}.")

        if extract_ok and boilerplate_ratio > max_boilerplate_ratio:
            flags.append("high_boilerplate_ratio")
            reasons.append(f"Removed boilerplate ratio {boilerplate_ratio:.0%} exceeds threshold.")

        if "exact_duplicate_content" in flags:
            reasons.append("Exact duplicate content_hash detected; verify canonical mapping.")
        if "near_duplicate_different_financials" in flags:
            reasons.append("Near-duplicate with differing rates/charges/dates; retained separately for review.")
        if "near_duplicate_same_financials" in flags:
            reasons.append("Near-duplicate page with high shingle overlap.")

        if "legacy_merged_brand_fincare" in flags:
            reasons.append("Legacy merged brand (Fincare) page; check currency against current AU Bank policy.")
        if "interactive_calculator_page" in flags and is_calculator:
            reasons.append("Interactive JS calculator page; static text may omit computed schedules.")
        if "blog_article_editorial" in flags:
            reasons.append("Editorial blog page; confirm cited facts align with product/SOC pages.")
        if "non_english_document" in flags:
            reasons.append("Non-English document; verify script rendering and multilingual benchmark alignment.")

        # Deduplicate flags cleanly
        deduped_flags = list(dict.fromkeys(flags))
        rec["quality_flags"] = deduped_flags

        if hard_fail:
            q_status = "FAILED"
            failed_count += 1
            rec["extraction_status"] = "failed"
            failed_rows.append(
                {
                    "url_id": uid,
                    "source_url": src_url,
                    "final_url": fin_url,
                    "content_type": ctype,
                    "http_status": rec.get("http_status"),
                    "stage": "download" if not download_ok else "extraction_or_validation",
                    "failure_reason": "; ".join(reasons) or "Failed quality validation",
                }
            )
        elif deduped_flags:
            q_status = "NEEDS_REVIEW"
            needs_review_count += 1
            manual_review_urls.append(
                {
                    "url_id": uid,
                    "final_url": fin_url,
                    "primary_category": category,
                    "content_type": ctype,
                    "flags": deduped_flags,
                    "reasons": "; ".join(dict.fromkeys(reasons)),
                }
            )
        else:
            q_status = "PASS"
            pass_count += 1

        rec["quality_status"] = q_status

        quality_rows.append(
            {
                "url_id": uid,
                "source_url": src_url,
                "final_url": fin_url,
                "primary_category": category,
                "content_type": ctype,
                "http_status": rec.get("http_status"),
                "extraction_status": rec.get("extraction_status"),
                "quality_status": q_status,
                "word_count": word_count,
                "section_count": len(sections),
                "table_count": extracted_tables,
                "raw_table_count": raw_tables,
                "pdf_page_count": pdf_pages,
                "pdf_pages_extracted": pdf_pages_extracted,
                "pdf_coverage_ratio": pdf_coverage,
                "financial_token_retention_ratio": fin_retention,
                "boilerplate_ratio": boilerplate_ratio,
                "footnotes_present": footnotes_present,
                "language": rec.get("language", ""),
                "quality_flags": "|".join(deduped_flags),
                "reasons": "; ".join(dict.fromkeys(reasons)),
            }
        )

    quality_csv_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(quality_rows).to_csv(quality_csv_path, index=False, encoding="utf-8")

    failed_csv_path.parent.mkdir(parents=True, exist_ok=True)
    failed_cols = [
        "url_id",
        "source_url",
        "final_url",
        "content_type",
        "http_status",
        "stage",
        "failure_reason",
    ]
    pd.DataFrame(failed_rows, columns=failed_cols).to_csv(failed_csv_path, index=False, encoding="utf-8")

    return {
        "pass_count": pass_count,
        "needs_review_count": needs_review_count,
        "failed_count": failed_count,
        "manual_review_urls": manual_review_urls,
    }
