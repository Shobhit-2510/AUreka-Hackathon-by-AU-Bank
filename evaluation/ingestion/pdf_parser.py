"""Phase 2 - Step 7: Page-aware PDF content and financial table extraction."""

from __future__ import annotations

import logging
import re
import shutil
from pathlib import Path
from typing import Any

import pdfplumber
import pymupdf

from ingestion.clean_data import (
    clean_inline_text,
    clean_table_cell,
    clean_text_block,
    detect_language,
    extract_effective_dates,
    extract_financial_tokens,
    normalize_rupee_foradian,
)


logger = logging.getLogger(__name__)

CID_PATTERN_RE = re.compile(r"\(cid:\d+\)")
EXTENDED_LATIN_HINDI_ARTIFACT_RE = re.compile(r"[\u0100-\u024F\u0300-\u036F]")
TABLE_NUMERIC_VALUE_RE = re.compile(r"(?:₹|%|\d+\.\d+|\b\d{2,}\b)")
FOOTNOTE_LINE_RE = re.compile(
    r"^(?:\*+|#|\(\d+\)|note\s*:|notes\s*:|disclaimer\s*:|footnote\s*:|important\s*:|w\.e\.f\.)",
    re.IGNORECASE,
)


def _detect_page_headings_pymupdf(page: pymupdf.Page) -> list[str]:
    """Identify candidate section headings on a PDF page using font size / bold span heuristics."""
    try:
        text_dict = page.get_text("dict")
    except Exception:  # noqa: BLE001
        return []

    spans_info: list[tuple[float, bool, str]] = []
    sizes: list[float] = []

    for block in text_dict.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            line_texts: list[str] = []
            max_size = 0.0
            is_bold = False
            for span in line.get("spans", []):
                txt = str(span.get("text") or "")
                sz = float(span.get("size") or 0.0)
                flags = int(span.get("flags") or 0)
                font_name = str(span.get("font") or "").lower()
                if txt.strip():
                    line_texts.append(txt)
                    max_size = max(max_size, sz)
                    sizes.append(sz)
                    if (flags & 16) or "bold" in font_name:
                        is_bold = True
            joined = clean_inline_text("".join(line_texts))
            if joined:
                spans_info.append((max_size, is_bold, joined))

    if not spans_info or not sizes:
        return []

    sorted_sizes = sorted(sizes)
    median_size = sorted_sizes[len(sorted_sizes) // 2]

    headings: list[str] = []
    seen: set[str] = set()
    for sz, is_bold, line_txt in spans_info:
        if len(line_txt) < 4 or len(line_txt) > 130:
            continue
        if line_txt.endswith(".") and len(line_txt.split()) > 10:
            continue
        if sz >= median_size + 1.2 or (is_bold and sz >= median_size - 0.2 and len(line_txt.split()) <= 14):
            low = line_txt.lower()
            if low not in seen:
                seen.add(low)
                headings.append(line_txt)
    return headings


def _merge_multicolumn_header_rows(
    padded_rows: list[list[str]],
) -> tuple[list[str], list[list[str]]]:
    """
    Detect and merge vertically split 2-3 row table headers (common in financial PDFs where
    headings wrap across lines with empty complementary cells) without consuming numeric rows.
    """
    if len(padded_rows) < 2:
        return padded_rows[0] if padded_rows else [], []

    header_end = 1
    max_probe = min(3, len(padded_rows) - 1)
    for row_idx in range(1, max_probe):
        row = padded_rows[row_idx]
        row_joined = " ".join(c for c in row if c).strip()
        if not row_joined or TABLE_NUMERIC_VALUE_RE.search(row_joined):
            break
        prev_row = padded_rows[row_idx - 1]
        has_complementary_blanks = any(
            (not c_prev and bool(c_cur)) or (bool(c_prev) and not c_cur)
            for c_prev, c_cur in zip(prev_row, row)
        )
        short_header_phrases = all(len(c.split()) <= 4 for c in row if c)
        if has_complementary_blanks and short_header_phrases:
            header_end = row_idx + 1
        else:
            break

    num_cols = len(padded_rows[0])
    merged_headers: list[str] = []
    for col_idx in range(num_cols):
        parts = [
            clean_inline_text(padded_rows[r_idx][col_idx])
            for r_idx in range(header_end)
            if clean_inline_text(padded_rows[r_idx][col_idx])
        ]
        merged_headers.append(" ".join(parts))
    return merged_headers, padded_rows[header_end:]


def _extract_tables_on_page(
    plumber_page: Any,
    url_id: str,
    page_num: int,
    starting_table_idx: int,
    fallback_heading: str,
    max_rows_per_table: int,
    page_footnotes: list[str],
    has_rupee_foradian_font: bool = False,
) -> tuple[list[dict[str, Any]], int]:
    """Extract clean structured tables from one pdfplumber page."""
    extracted_tables: list[dict[str, Any]] = []
    idx = starting_table_idx

    raw_tables = plumber_page.extract_tables() or []
    for raw_tbl in raw_tables:
        if not raw_tbl or len(raw_tbl) < 2:
            continue

        cleaned_rows: list[list[str]] = []
        for raw_row in raw_tbl[:max_rows_per_table]:
            if not raw_row:
                continue
            row_cells: list[str] = []
            for cell in raw_row:
                val = cell or ""
                if has_rupee_foradian_font:
                    val = normalize_rupee_foradian(val)
                row_cells.append(clean_table_cell(val))
            if any(row_cells):
                cleaned_rows.append(row_cells)

        if len(cleaned_rows) < 2:
            continue

        # Skip single-column border boxes that are really paragraph containers
        max_cols = max(len(r) for r in cleaned_rows)
        if max_cols < 2:
            continue

        # Pad rows uniformly and merge vertically split header rows if present
        padded_rows = [r + [""] * (max_cols - len(r)) for r in cleaned_rows]
        headers, data_rows = _merge_multicolumn_header_rows(padded_rows)
        if not data_rows:
            continue

        idx += 1
        extracted_tables.append(
            {
                "table_id": f"{url_id}_T{idx:02d}",
                "heading": fallback_heading or f"Page {page_num} Table",
                "headers": headers,
                "rows": data_rows,
                "footnotes": list(page_footnotes[:5]),
                "page_number": page_num,
            }
        )
    return extracted_tables, idx


def _try_ocr_page(page: pymupdf.Page, dpi: int) -> str:
    """Attempt optional Tesseract OCR via PyMuPDF ONLY when local Tesseract binary is installed."""
    if shutil.which("tesseract") is None:
        return ""
    try:
        tp = page.get_textpage_ocr(flags=0, dpi=dpi, full=True)
        return page.get_text("text", textpage=tp) or ""
    except Exception as exc:  # noqa: BLE001
        logger.debug("OCR failed on page %s: %s", page.number + 1, exc)
        return ""


def parse_pdf_document(
    raw_path: Path,
    url_id: str,
    final_url: str,
    extraction_cfg: dict[str, Any],
    fallback_title: str = "",
) -> dict[str, Any]:
    """Extract page-wise text, headings, financial tables, footnotes, and OCR/scanned status from a PDF."""
    pdf_cfg = extraction_cfg.get("pdf_extraction", {})
    cleaning_cfg = extraction_cfg.get("cleaning", {})

    min_chars_page = int(pdf_cfg.get("min_chars_per_page_for_text", 40))
    min_total_chars = int(pdf_cfg.get("min_total_chars_for_non_scanned", 120))
    ocr_enabled = bool(pdf_cfg.get("ocr_enabled", True))
    ocr_dpi = int(pdf_cfg.get("ocr_dpi", 200))
    max_rows_per_table = int(pdf_cfg.get("max_table_rows_per_table", 500))
    boilerplate_lines = list(cleaning_cfg.get("boilerplate_exact_lines", []))

    sections: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    disclaimers: list[str] = []
    seen_disclaimers: set[str] = set()
    page_contents: list[str] = []
    raw_text_pages: list[str] = []

    pdf_metadata_title = ""
    total_pages = 0
    pages_extracted = 0
    low_text_pages: list[int] = []
    image_pages = 0
    ocr_used = False
    ocr_pages: list[int] = []
    cid_total = 0
    replacement_total = 0
    raw_null_byte_total = 0
    ext_latin_artifact_total = 0

    try:
        doc = pymupdf.open(str(raw_path))
    except Exception as exc:  # noqa: BLE001
        return {
            "page_title": clean_inline_text(fallback_title),
            "language": "en",
            "content": "",
            "sections": [],
            "tables": [],
            "disclaimers": [],
            "effective_dates": [],
            "related_urls": [],
            "word_count": 0,
            "extraction_method": "pymupdf+pdfplumber",
            "extraction_status": "failed",
            "failure_reason": f"Failed to open PDF with PyMuPDF: {exc}",
            "extraction_metrics": {
                "pdf_page_count": 0,
                "pdf_pages_extracted": 0,
                "ocr_used": False,
                "scanned_pdf_low_text": True,
                "font_mapping_issue": False,
                "cid_artifact_count": 0,
                "replacement_char_count": 0,
                "raw_null_byte_count": 0,
                "raw_meaningful_table_count": 0,
                "extracted_table_count": 0,
                "raw_financial_tokens_count": 0,
                "raw_financial_tokens_sample": [],
                "raw_non_empty_lines": 0,
                "removed_boilerplate_lines": 0,
            },
        }

    plumber_doc = None
    try:
        total_pages = len(doc)
        meta = doc.metadata or {}
        pdf_metadata_title = clean_inline_text(str(meta.get("title") or ""))

        has_rupee_foradian_font = any(
            "rupee" in str(font_info[3] or "").lower()
            for p in doc
            for font_info in (p.get_fonts() or [])
        )

        try:
            plumber_doc = pdfplumber.open(str(raw_path))
        except Exception as exc:  # noqa: BLE001
            logger.warning("pdfplumber failed to open %s (%s); continuing with PyMuPDF text", url_id, exc)
            plumber_doc = None

        table_counter = 0
        raw_table_candidates = 0

        for zero_idx in range(total_pages):
            page_num = zero_idx + 1
            mu_page = doc[zero_idx]
            raw_page_txt = mu_page.get_text("text") or ""

            # Check pdfplumber fallback text if PyMuPDF yielded very little on this page
            plumber_page = (
                plumber_doc.pages[zero_idx]
                if plumber_doc is not None and zero_idx < len(plumber_doc.pages)
                else None
            )
            if len(raw_page_txt.strip()) < min_chars_page and plumber_page is not None:
                alt_txt = plumber_page.extract_text() or ""
                if len(alt_txt.strip()) > len(raw_page_txt.strip()):
                    raw_page_txt = alt_txt

            has_images = bool(mu_page.get_images(full=False))
            if has_images:
                image_pages += 1

            # Optional OCR ONLY when text is sparse and OCR binary exists
            if len(raw_page_txt.strip()) < min_chars_page and ocr_enabled:
                ocr_txt = _try_ocr_page(mu_page, dpi=ocr_dpi)
                if len(ocr_txt.strip()) > len(raw_page_txt.strip()):
                    raw_page_txt = ocr_txt
                    ocr_used = True
                    ocr_pages.append(page_num)

            raw_null_byte_total += raw_page_txt.count("\x00") + sum(
                1 for ch in raw_page_txt if 0x80 <= ord(ch) <= 0x9F
            )
            ext_latin_artifact_total += len(EXTENDED_LATIN_HINDI_ARTIFACT_RE.findall(raw_page_txt))
            cid_hits = len(CID_PATTERN_RE.findall(raw_page_txt))
            cid_total += cid_hits
            replacement_total += raw_page_txt.count("\ufffd")

            if has_rupee_foradian_font:
                raw_page_txt = normalize_rupee_foradian(raw_page_txt)
            raw_text_pages.append(raw_page_txt)

            if len(raw_page_txt.strip()) < min_chars_page:
                low_text_pages.append(page_num)

            cleaned_page_txt, _ = clean_text_block(
                raw_page_txt,
                boilerplate_exact_lines=boilerplate_lines,
            )
            if cleaned_page_txt:
                pages_extracted += 1

            # Detect headings and footnotes on this page
            page_headings = _detect_page_headings_pymupdf(mu_page)
            primary_page_heading = (
                page_headings[0]
                if page_headings
                else (f"{fallback_title or pdf_metadata_title or 'Document'} - Page {page_num}")
            )

            page_footnotes: list[str] = []
            for ln in cleaned_page_txt.splitlines():
                if FOOTNOTE_LINE_RE.match(ln.strip()) and len(ln.strip()) <= 600:
                    fn_txt = ln.strip()
                    page_footnotes.append(fn_txt)
                    if fn_txt.lower() not in seen_disclaimers:
                        seen_disclaimers.add(fn_txt.lower())
                        disclaimers.append(fn_txt)

            page_tables: list[dict[str, Any]] = []
            if plumber_page is not None:
                try:
                    raw_found = plumber_page.extract_tables() or []
                    raw_table_candidates += sum(1 for t in raw_found if t and len(t) >= 2 and max(len(r or []) for r in t) >= 2)
                    page_tables, table_counter = _extract_tables_on_page(
                        plumber_page=plumber_page,
                        url_id=url_id,
                        page_num=page_num,
                        starting_table_idx=table_counter,
                        fallback_heading=primary_page_heading,
                        max_rows_per_table=max_rows_per_table,
                        page_footnotes=page_footnotes,
                        has_rupee_foradian_font=has_rupee_foradian_font,
                    )
                    for pt in page_tables:
                        tbl_str = " ".join(
                            [str(h) for h in pt.get("headers", [])]
                            + [str(c) for row in pt.get("rows", []) for c in row]
                        )
                        replacement_total += tbl_str.count("\ufffd")
                    tables.extend(page_tables)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("pdfplumber table error on %s page %d: %s", url_id, page_num, exc)

            # Build page text including structured table summaries when tables exist
            page_block = cleaned_page_txt
            if page_block:
                sections.append(
                    {
                        "section_id": f"{url_id}_S{len(sections) + 1:02d}",
                        "heading": primary_page_heading,
                        "text": page_block,
                        "page_number": page_num,
                    }
                )
                page_contents.append(f"[Page {page_num}]\n{page_block}")
    finally:
        doc.close()
        if plumber_doc is not None:
            try:
                plumber_doc.close()
            except Exception:  # noqa: BLE001
                pass

    full_raw_text = "\n".join(raw_text_pages)
    full_content = "\n\n".join(page_contents).strip()
    cleaned_content, clean_stats = clean_text_block(
        full_content,
        boilerplate_exact_lines=boilerplate_lines,
    )

    total_chars = len(re.sub(r"\s+", "", cleaned_content))
    scanned_low_text = (
        total_pages > 0
        and (
            total_chars < min_total_chars
            or (len(low_text_pages) > total_pages * 0.5 and image_pages > 0)
        )
    )
    font_mapping_issue = (
        cid_total >= 5
        or replacement_total >= 2
        or raw_null_byte_total >= 1
        or ext_latin_artifact_total >= 10
    )

    # Prefer meaningful PDF metadata/first-page heading when fallback title looks clean
    first_heading = sections[0]["heading"] if sections else ""
    page_title = (
        pdf_metadata_title
        if pdf_metadata_title and len(pdf_metadata_title) >= 4 and not pdf_metadata_title.lower().startswith("microsoft word")
        else (clean_inline_text(fallback_title) or first_heading or raw_path.stem)
    )

    raw_financial_tokens = extract_financial_tokens(full_raw_text)
    effective_dates = extract_effective_dates(cleaned_content)
    language = detect_language(cleaned_content, url=final_url, title=page_title)
    word_count = len(cleaned_content.split())

    method = "pymupdf+pdfplumber+ocr" if ocr_used else "pymupdf+pdfplumber"
    status = "success" if word_count > 0 else "failed"

    return {
        "page_title": page_title,
        "language": language,
        "content": cleaned_content,
        "sections": sections,
        "tables": tables,
        "disclaimers": disclaimers,
        "effective_dates": effective_dates,
        "related_urls": [],
        "word_count": word_count,
        "extraction_method": method,
        "extraction_status": status,
        "extraction_metrics": {
            "pdf_page_count": total_pages,
            "pdf_pages_extracted": pages_extracted,
            "low_text_pages": low_text_pages,
            "image_pages_count": image_pages,
            "ocr_used": ocr_used,
            "ocr_pages": ocr_pages,
            "scanned_pdf_low_text": scanned_low_text,
            "font_mapping_issue": font_mapping_issue,
            "cid_artifact_count": cid_total,
            "replacement_char_count": replacement_total,
            "raw_null_byte_count": raw_null_byte_total,
            "ext_latin_artifact_count": ext_latin_artifact_total,
            "has_rupee_foradian_font": has_rupee_foradian_font,
            "raw_meaningful_table_count": raw_table_candidates,
            "extracted_table_count": len(tables),
            "raw_financial_tokens_count": len(raw_financial_tokens),
            "raw_financial_tokens_sample": raw_financial_tokens[:100],
            "raw_non_empty_lines": clean_stats["raw_non_empty_lines"],
            "removed_boilerplate_lines": clean_stats["removed_boilerplate_lines"],
        },
    }
