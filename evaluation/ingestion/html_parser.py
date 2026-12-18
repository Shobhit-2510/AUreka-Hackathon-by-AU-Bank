"""Phase 2 - Step 6: Hybrid BeautifulSoup4 + Trafilatura HTML content extraction."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import trafilatura
from bs4 import BeautifulSoup, Comment, Doctype, NavigableString, ProcessingInstruction, Tag

from ingestion.clean_data import (
    clean_inline_text,
    clean_table_cell,
    clean_text_block,
    detect_language,
    extract_effective_dates,
    extract_financial_tokens,
    normalize_unicode_text,
)
from ingestion.discover_urls import is_approved_domain, normalize_url


logger = logging.getLogger(__name__)

FOOTNOTE_START_RE = re.compile(
    r"^(?:\*+|#|\(\d+\)|note\s*:|notes\s*:|disclaimer\s*:|footnote\s*:|t&c\b|terms\s*&?\s*conditions)",
    re.IGNORECASE,
)

FOOTER_MEANINGFUL_RE = re.compile(
    r"(disclaimer|rbi|dicgc|cin\s*[:no]|ombudsman|grievance|toll[\s-]*free|"
    r"interest rate|schedule of charges|terms\s*(?:and|&)\s*conditions|"
    r"registered office|deposits are insured|fraud)",
    re.IGNORECASE,
)

HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6", "summary"}
ACCORDION_HEADING_CLASSES = (
    "cmp-accordion__header",
    "cmp-accordion__button",
    "accordion-header",
    "accordion-button",
    "faq-question",
    "card-header",
)


def _decode_html_bytes(raw_bytes: bytes) -> str:
    """Decode raw HTML bytes honoring HTML meta charset or UTF-8 cleanly."""
    head_probe = raw_bytes[:4096].decode("ascii", errors="ignore")
    charset_match = re.search(r'charset=["\']?([A-Za-z0-9_-]+)', head_probe, re.IGNORECASE)
    if charset_match:
        enc = charset_match.group(1).strip()
        try:
            return raw_bytes.decode(enc, errors="replace")
        except LookupError:
            pass
    try:
        return raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return raw_bytes.decode("latin-1", errors="replace")


def _extract_raw_html_financial_tokens(soup: BeautifulSoup) -> list[str]:
    clone_text = normalize_unicode_text(soup.get_text(" ", strip=True))
    return extract_financial_tokens(clone_text)


def _count_meaningful_raw_tables(root: Tag) -> int:
    count = 0
    for tbl in root.find_all("table"):
        if tbl.find_parent("table") is not None:
            continue
        rows = tbl.find_all("tr")
        non_empty_rows = 0
        for tr in rows:
            cells = [clean_table_cell(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
            if any(cells):
                non_empty_rows += 1
        if non_empty_rows >= 2:
            count += 1
    return count


def _strip_comments_and_pis(soup: BeautifulSoup) -> None:
    """Remove HTML comments, doctype, and processing instructions so get_text() never leaks markup."""
    for node in soup.find_all(string=lambda s: isinstance(s, (Comment, ProcessingInstruction, Doctype))):
        node.extract()


def _strip_global_chrome(soup: BeautifulSoup) -> list[str]:
    """
    Remove global header, navigation, scripts, styles, comments, cookie banners, and chat/form
    chrome while rescuing genuine regulatory/disclaimer paragraphs from footer sections.
    """
    _strip_comments_and_pis(soup)

    for tag_name in ("script", "style", "noscript", "svg", "template", "iframe", "canvas", "sly", "input", "select", "textarea", "option"):
        for el in soup.find_all(tag_name):
            el.decompose()

    # Preserve meaningful disclaimers from footers before decomposing footer nav links
    rescued_footer_disclaimers: list[str] = []
    seen_rescued: set[str] = set()
    for footer in soup.find_all("footer"):
        for p_el in footer.find_all(["p", "div", "li"]):
            # Only inspect leaf-ish blocks to avoid duplicating entire footer text
            if p_el.find(["p", "ul", "ol", "table", "footer"]):
                continue
            txt = clean_inline_text(p_el.get_text(" ", strip=True))
            if (
                len(txt) >= 35
                and len(txt) <= 1200
                and FOOTER_MEANINGFUL_RE.search(txt)
                and txt.lower() not in seen_rescued
            ):
                seen_rescued.add(txt.lower())
                rescued_footer_disclaimers.append(txt)
        footer.decompose()

    for nav_el in soup.find_all(["header", "nav"]):
        # Do not drop an element if it accidentally contains an accordion FAQ or <main>
        if nav_el.find("main") or nav_el.find("table"):
            continue
        nav_el.decompose()

    # Remove role=navigation, breadcrumbs, cookie banners, voice overlays, error labels & toggle chrome
    noise_selectors = [
        "[role='navigation']",
        "[aria-label*='breadcrumb' i]",
        ".breadcrumb",
        ".cmp-breadcrumb",
        "[id*='cookie' i]",
        "[class*='cookie' i]",
        "[class*='onetrust' i]",
        "[id*='onetrust' i]",
        "[class*='chatbot-launcher' i]",
        "[class*='speech-recognition' i]",
        "#speechOverlay",
        ".faq-popup",
        ".error-application",
        "button.toggle",
        "button.faq-popup__close-btn",
        "a.app-cta-redirectionbutton",
        ".skip-to-main",
        "a[href='#main-content']",
    ]
    for sel in noise_selectors:
        for el in soup.select(sel):
            if el.find("main") or el.find("table"):
                continue
            el.decompose()

    return rescued_footer_disclaimers


def _is_accordion_heading(tag: Tag) -> bool:
    if tag.name in HEADING_TAGS:
        return True
    if tag.get("role") == "heading":
        return True
    raw_cls = tag.get("class")
    classes = " ".join(raw_cls) if isinstance(raw_cls, list) else str(raw_cls or "")
    return any(tok in classes for tok in ACCORDION_HEADING_CLASSES)


def _extract_table_structure(
    tbl: Tag,
    table_id: str,
    fallback_heading: str,
) -> tuple[dict[str, Any] | None, str]:
    """Extract structured table dict (headers, rows, footnotes) plus readable plain-text summary."""
    caption_el = tbl.find("caption", recursive=False)
    caption_txt = clean_inline_text(caption_el.get_text(" ", strip=True)) if caption_el else ""

    # Check if there is a heading inside immediately preceding sibling
    table_heading = caption_txt or fallback_heading

    raw_rows: list[tuple[bool, list[str]]] = []
    for tr in tbl.find_all("tr"):
        # Skip rows belonging to nested sub-tables
        if tr.find_parent("table") is not tbl:
            continue
        cells: list[str] = []
        th_count = 0
        cell_tags = tr.find_all(["th", "td"], recursive=False)
        if not cell_tags:
            cell_tags = tr.find_all(["th", "td"])
        for cell in cell_tags:
            cell_txt = clean_table_cell(cell.get_text(" ", strip=True))
            try:
                colspan = max(1, int(str(cell.get("colspan", 1))))
            except ValueError:
                colspan = 1
            colspan = min(colspan, 12)
            cells.append(cell_txt)
            if cell.name == "th":
                th_count += 1
            for _ in range(colspan - 1):
                cells.append(cell_txt)
        if any(cells):
            in_thead = tr.find_parent("thead") is not None
            in_tfoot = tr.find_parent("tfoot") is not None
            is_header = in_thead or (th_count > 0 and th_count >= len(cell_tags) / 2 and not in_tfoot)
            raw_rows.append((is_header, cells))

    if len(raw_rows) < 2 and not (len(raw_rows) == 1 and len(raw_rows[0][1]) >= 2):
        return None, ""

    headers: list[str] = []
    data_rows: list[list[str]] = []
    footnotes: list[str] = []

    # Separate tfoot notes first
    tfoot = tbl.find("tfoot")
    if tfoot:
        for tr in tfoot.find_all("tr"):
            ft = clean_inline_text(tr.get_text(" ", strip=True))
            if ft:
                footnotes.append(ft)

    header_consumed = False
    for idx, (is_hdr, cells) in enumerate(raw_rows):
        joined = clean_inline_text(" ".join(c for c in cells if c))
        if idx == 0 and (is_hdr or len(raw_rows) >= 2):
            headers = cells
            header_consumed = True
            continue
        if is_hdr and not header_consumed:
            headers = cells
            header_consumed = True
            continue
        if len(set(c for c in cells if c)) == 1 and FOOTNOTE_START_RE.match(joined):
            if joined not in footnotes:
                footnotes.append(joined)
            continue
        data_rows.append(cells)

    # Check immediate next sibling(s) of <table> for footnote/note paragraphs
    sib = tbl.find_next_sibling()
    checked_sibs = 0
    while sib is not None and checked_sibs < 2:
        if isinstance(sib, Tag):
            sib_txt = clean_inline_text(sib.get_text(" ", strip=True))
            if sib_txt and FOOTNOTE_START_RE.match(sib_txt) and len(sib_txt) <= 800:
                if sib_txt not in footnotes:
                    footnotes.append(sib_txt)
            else:
                break
        checked_sibs += 1
        sib = sib.find_next_sibling()

    if not headers and not data_rows:
        return None, ""

    text_lines: list[str] = []
    if table_heading:
        text_lines.append(f"[Table: {table_heading}]")
    if headers:
        text_lines.append(" | ".join(headers))
    for row in data_rows:
        text_lines.append(" | ".join(row))
    for fn in footnotes:
        text_lines.append(f"Footnote: {fn}")

    table_obj = {
        "table_id": table_id,
        "heading": table_heading or None,
        "headers": headers,
        "rows": data_rows,
        "footnotes": footnotes,
        "page_number": None,
    }
    return table_obj, "\n".join(text_lines)


def _walk_dom_sections(
    root: Tag,
    url_id: str,
    page_title: str,
    boilerplate_exact_lines: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """
    Walk content DOM in document order, building coherent heading-grouped sections,
    extracting tables with footnotes, and collecting disclaimers.
    """
    sections: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    disclaimers: list[str] = []
    seen_disclaimers: set[str] = set()

    current_heading = page_title or "Overview"
    current_lines: list[str] = []
    seen_element_ids: set[int] = set()
    captured_table_ids: set[int] = set()

    def _flush_section() -> None:
        nonlocal current_lines
        raw_sec = "\n".join(current_lines).strip()
        current_lines = []
        if not raw_sec:
            return
        cleaned_sec, _ = clean_text_block(raw_sec, boilerplate_exact_lines=boilerplate_exact_lines)
        if not cleaned_sec:
            return
        sec_idx = len(sections) + 1
        sections.append(
            {
                "section_id": f"{url_id}_S{sec_idx:02d}",
                "heading": current_heading,
                "text": cleaned_sec,
                "page_number": None,
            }
        )

    def _mark_descendants(node: Tag) -> None:
        seen_element_ids.add(id(node))
        for child in node.find_all(True):
            seen_element_ids.add(id(child))

    # Depth-first traversal preserving DOM order cleanly without double-visiting nested blocks
    def _visit(node: Tag) -> None:
        nonlocal current_heading
        if id(node) in seen_element_ids:
            return

        if node.name == "table":
            if id(node) in captured_table_ids:
                return
            captured_table_ids.add(id(node))
            _mark_descendants(node)
            tbl_id = f"{url_id}_T{len(tables) + 1:02d}"
            tbl_obj, tbl_text = _extract_table_structure(node, tbl_id, current_heading)
            if tbl_obj is not None:
                tables.append(tbl_obj)
                if tbl_text:
                    current_lines.append(tbl_text)
                for fn in tbl_obj.get("footnotes", []):
                    if fn.lower() not in seen_disclaimers:
                        seen_disclaimers.add(fn.lower())
                        disclaimers.append(fn)
            return

        if _is_accordion_heading(node):
            heading_txt = clean_inline_text(node.get_text(" ", strip=True))
            _mark_descendants(node)
            if heading_txt and len(heading_txt) <= 260:
                if current_lines:
                    _flush_section()
                current_heading = heading_txt
            return

        if node.name in {"ul", "ol"}:
            # Check if list items contain nested tables or headings; only treat flat/rich lists carefully
            if not node.find(["table", "h1", "h2", "h3", "h4"]):
                _mark_descendants(node)
                for li in node.find_all("li", recursive=False):
                    li_txt = clean_inline_text(li.get_text(" ", strip=True))
                    if li_txt:
                        current_lines.append(f"- {li_txt}")
                        if FOOTNOTE_START_RE.match(li_txt) and li_txt.lower() not in seen_disclaimers:
                            seen_disclaimers.add(li_txt.lower())
                            disclaimers.append(li_txt)
                return

        if node.name in {"p", "blockquote", "dt", "dd"}:
            if not node.find(["table", "h1", "h2", "h3", "h4", "ul", "ol"]):
                _mark_descendants(node)
                txt = clean_inline_text(node.get_text(" ", strip=True))
                if txt:
                    current_lines.append(txt)
                    if FOOTNOTE_START_RE.match(txt) and txt.lower() not in seen_disclaimers:
                        seen_disclaimers.add(txt.lower())
                        disclaimers.append(txt)
                return

        # Recurse children if node contains child tags
        child_tags = [c for c in node.children if isinstance(c, Tag)]
        if child_tags:
            # Also preserve meaningful direct text nodes mixed with inline tags (e.g. AEM <div> with text + <br>)
            if not node.find(["p", "div", "section", "article", "table", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "dl"]):
                txt = clean_inline_text(node.get_text(" ", strip=True))
                _mark_descendants(node)
                if txt:
                    current_lines.append(txt)
                    if FOOTNOTE_START_RE.match(txt) and txt.lower() not in seen_disclaimers:
                        seen_disclaimers.add(txt.lower())
                        disclaimers.append(txt)
                return

            for child in node.children:
                if isinstance(child, Tag):
                    _visit(child)
                elif isinstance(child, NavigableString) and not isinstance(child, (Comment, ProcessingInstruction, Doctype)):
                    direct_txt = clean_inline_text(str(child))
                    if direct_txt and len(direct_txt) >= 3:
                        current_lines.append(direct_txt)
            return

        # Leaf tag without child Tags (e.g. span, div text)
        txt = clean_inline_text(node.get_text(" ", strip=True))
        _mark_descendants(node)
        if txt:
            current_lines.append(txt)
            if FOOTNOTE_START_RE.match(txt) and txt.lower() not in seen_disclaimers:
                seen_disclaimers.add(txt.lower())
                disclaimers.append(txt)

    _visit(root)
    _flush_section()
    return sections, tables, disclaimers


def _extract_related_urls(
    root: Tag,
    final_url: str,
    approved_domains: list[str],
) -> list[str]:
    related: list[str] = []
    seen: set[str] = set()
    self_norm, _ = normalize_url(final_url)

    for anchor in root.find_all("a", href=True):
        href = str(anchor.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        resolved = urljoin(final_url, href)
        if not is_approved_domain(resolved, approved_domains):
            continue
        norm, _ = normalize_url(resolved)
        if norm == self_norm or norm in seen:
            continue
        path_lower = urlparse(norm).path.lower()
        if any(ext in path_lower for ext in (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js")):
            continue
        seen.add(norm)
        related.append(norm)
        if len(related) >= 40:
            break
    return related


def parse_html_document(
    raw_path: Path,
    url_id: str,
    source_url: str,
    final_url: str,
    extraction_cfg: dict[str, Any],
    approved_domains: list[str],
    fallback_title: str = "",
) -> dict[str, Any]:
    """Extract clean structured sections, tables, footnotes, dates, and metadata from raw HTML."""
    html_cfg = extraction_cfg.get("html_extraction", {})
    cleaning_cfg = extraction_cfg.get("cleaning", {})
    boilerplate_lines = list(cleaning_cfg.get("boilerplate_exact_lines", []))

    raw_bytes = raw_path.read_bytes()
    raw_html = _decode_html_bytes(raw_bytes)
    soup = BeautifulSoup(raw_html, "lxml")

    html_tag = soup.find("html")
    html_lang = str(html_tag.get("lang") or "") if isinstance(html_tag, Tag) else ""

    title_el = soup.find("title")
    raw_title = clean_inline_text(title_el.get_text(" ", strip=True)) if title_el else ""
    h1_el = soup.find("h1")
    h1_text = clean_inline_text(h1_el.get_text(" ", strip=True)) if h1_el else ""
    page_title = raw_title or h1_text or clean_inline_text(fallback_title)

    # Extract baseline raw financial tokens inside main content scope (excluding head/chrome/comments)
    probe_soup = BeautifulSoup(raw_html, "lxml")
    _strip_comments_and_pis(probe_soup)
    for s in probe_soup(["script", "style", "noscript", "svg", "header", "nav", "footer"]):
        s.decompose()
    probe_root = (
        probe_soup.find("main")
        or probe_soup.find(attrs={"role": "main"})
        or probe_soup.find(id="main-content")
        or probe_soup.body
        or probe_soup
    )
    raw_financial_tokens = extract_financial_tokens(
        normalize_unicode_text(probe_root.get_text(" ", strip=True))
    )

    rescued_footer_disclaimers = _strip_global_chrome(soup)

    content_root = (
        soup.find("main")
        or soup.find(attrs={"role": "main"})
        or soup.find(id="main-content")
        or soup.body
        or soup
    )
    assert isinstance(content_root, Tag)

    raw_meaningful_table_count = _count_meaningful_raw_tables(content_root)
    related_urls = _extract_related_urls(content_root, final_url, approved_domains)
    sections, tables, disclaimers = _walk_dom_sections(
        root=content_root,
        url_id=url_id,
        page_title=page_title,
        boilerplate_exact_lines=boilerplate_lines,
    )

    if rescued_footer_disclaimers:
        existing_disc = {d.lower() for d in disclaimers}
        added_disc = [d for d in rescued_footer_disclaimers if d.lower() not in existing_disc]
        if added_disc:
            disclaimers.extend(added_disc)
            sec_idx = len(sections) + 1
            sections.append(
                {
                    "section_id": f"{url_id}_S{sec_idx:02d}",
                    "heading": "Disclaimers and Regulatory Information",
                    "text": "\n".join(added_disc),
                    "page_number": None,
                }
            )

    # Assemble BS4 combined content
    section_chunks: list[str] = []
    for sec in sections:
        hdg = sec["heading"]
        txt = sec["text"]
        if hdg and hdg != page_title:
            section_chunks.append(f"## {hdg}\n{txt}")
        else:
            section_chunks.append(txt)
    bs_content_raw = "\n\n".join(section_chunks).strip()
    bs_content, clean_stats = clean_text_block(
        bs_content_raw,
        boilerplate_exact_lines=boilerplate_lines,
    )

    # Cross-check with Trafilatura and rescue missing prose if needed
    extraction_method = "beautifulsoup"
    if html_cfg.get("use_trafilatura", True):
        try:
            traf_text = trafilatura.extract(
                raw_html,
                include_tables=True,
                include_comments=False,
                favor_recall=True,
                deduplicate=False,
                url=final_url,
            ) or ""
        except Exception as exc:  # noqa: BLE001
            logger.debug("Trafilatura extraction error for %s: %s", url_id, exc)
            traf_text = ""

        traf_cleaned, _ = clean_text_block(traf_text, boilerplate_exact_lines=boilerplate_lines)
        if traf_cleaned:
            extraction_method = "beautifulsoup+trafilatura"
            # If BS4 captured very little while Trafilatura captured substantially more, merge missing blocks
            if len(bs_content.split()) < 25 and len(traf_cleaned.split()) > len(bs_content.split()) + 15:
                existing_low = {ln.lower() for ln in bs_content.splitlines() if ln.strip()}
                extra_lines = [
                    ln for ln in traf_cleaned.splitlines()
                    if ln.strip() and ln.strip().lower() not in existing_low
                ]
                if extra_lines:
                    sec_idx = len(sections) + 1
                    extra_block = "\n".join(extra_lines)
                    sections.append(
                        {
                            "section_id": f"{url_id}_S{sec_idx:02d}",
                            "heading": f"{page_title or 'Main'} Content (Trafilatura Fallback)",
                            "text": extra_block,
                            "page_number": None,
                        }
                    )
                    bs_content = (f"{bs_content}\n\n{extra_block}").strip() if bs_content else extra_block
                    extraction_method = "trafilatura+beautifulsoup"

    effective_dates = extract_effective_dates(bs_content)
    language = detect_language(bs_content, html_lang=html_lang, url=final_url, title=page_title)
    word_count = len(bs_content.split())

    return {
        "page_title": page_title,
        "language": language,
        "content": bs_content,
        "sections": sections,
        "tables": tables,
        "disclaimers": disclaimers,
        "effective_dates": effective_dates,
        "related_urls": related_urls,
        "word_count": word_count,
        "extraction_method": extraction_method,
        "extraction_status": "success" if word_count > 0 else "failed",
        "extraction_metrics": {
            "raw_html_bytes": len(raw_bytes),
            "raw_meaningful_table_count": raw_meaningful_table_count,
            "extracted_table_count": len(tables),
            "raw_financial_tokens_count": len(raw_financial_tokens),
            "raw_financial_tokens_sample": raw_financial_tokens[:100],
            "raw_non_empty_lines": clean_stats["raw_non_empty_lines"],
            "removed_boilerplate_lines": clean_stats["removed_boilerplate_lines"],
            "pdf_page_count": 0,
            "pdf_pages_extracted": 0,
            "ocr_used": False,
            "scanned_pdf_low_text": False,
            "font_mapping_issue": False,
            "cid_artifact_count": 0,
            "replacement_char_count": bs_content.count("\ufffd"),
        },
    }
