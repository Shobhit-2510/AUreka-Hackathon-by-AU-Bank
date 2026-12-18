"""Phase 4 - Deterministic Evidence Traceability & Verbatim Source Repair."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

import pymupdf
from bs4 import BeautifulSoup, Comment

from ingestion.clean_data import clean_inline_text, normalize_unicode_text


logger = logging.getLogger(__name__)


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", normalize_unicode_text(text or "").strip().lower())


def _norm_alnum_tokens(text: str) -> list[str]:
    return re.findall(r"[\w₹%\.]+", _norm_ws(text))


def _plain_text_for_search(text: str) -> str:
    cleaned = _norm_ws(text).replace(" | ", " ")
    cleaned = re.sub(r"(?:^|\s)[-#*•]+\s+", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


class RawDocumentCache:
    """Lazy cache reading original downloaded HTML/PDF text to confirm repaired evidence."""

    def __init__(self, eval_root: Path) -> None:
        self.eval_root = eval_root
        self._text_cache: dict[str, str] = {}

    def contains_text(self, src: dict[str, Any], excerpt: str) -> bool:
        raw_rel = str(src.get("raw_file_path") or "")
        if not raw_rel:
            return False
        uid = str(src.get("url_id") or "")
        if uid not in self._text_cache:
            raw_abs = self.eval_root / raw_rel
            if not raw_abs.exists():
                self._text_cache[uid] = ""
            elif raw_rel.lower().endswith(".pdf"):
                try:
                    doc = pymupdf.open(str(raw_abs))
                    txt = "\n".join(p.get_text("text") or "" for p in doc)
                    doc.close()
                    self._text_cache[uid] = _norm_ws(txt)
                except Exception:  # noqa: BLE001
                    self._text_cache[uid] = ""
            else:
                try:
                    html = raw_abs.read_bytes().decode("utf-8", errors="replace")
                    soup = BeautifulSoup(html, "lxml")
                    for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
                        c.extract()
                    for t in soup(["script", "style", "noscript", "svg"]):
                        t.decompose()
                    self._text_cache[uid] = _norm_ws(soup.get_text(" ", strip=True))
                except Exception:  # noqa: BLE001
                    self._text_cache[uid] = ""

        raw_blob = self._text_cache.get(uid, "")
        if not raw_blob:
            return False

        needle = _norm_ws(excerpt)
        if needle in raw_blob:
            return True
        # For pipe-formatted table rows (`A | B | C`) or section bullet lines (`- item`),
        # check normalized token overlap / plain match against raw HTML/PDF text.
        plain_needle = _plain_text_for_search(needle)
        if plain_needle in raw_blob:
            return True
        tokens = [t for t in _norm_alnum_tokens(plain_needle) if len(t) >= 2]
        if not tokens:
            return False
        hits = sum(1 for tok in tokens if tok in raw_blob)
        return (hits / len(tokens)) >= 0.85


def _build_source_full_blob(src: dict[str, Any]) -> str:
    content_part = _norm_ws(str(src.get("content") or ""))
    table_parts: list[str] = []
    for tbl in src.get("tables") or []:
        if tbl.get("heading"):
            table_parts.append(_norm_ws(str(tbl["heading"])))
        if tbl.get("headers"):
            table_parts.append(_norm_ws(" | ".join(str(h).strip() for h in tbl["headers"] if str(h).strip())))
        for row in tbl.get("rows") or []:
            non_empty = [str(c).strip() for c in row if str(c).strip()]
            if non_empty:
                table_parts.append(_norm_ws(" | ".join(non_empty)))
                table_parts.append(_norm_ws(" ".join(non_empty)))
    return f"{content_part} {' '.join(table_parts)}".strip()


def is_strict_phase3_exact_match(ev_text: str, src: dict[str, Any]) -> bool:
    """Phase 3 baseline exact match: content + space-joined table text without synthetic ' | ' joiners."""
    needle = _norm_ws(ev_text)
    if len(needle) < 5:
        return False
    content_part = _norm_ws(str(src.get("content") or ""))
    tbl_all = " ".join(
        str(c)
        for tbl in (src.get("tables") or [])
        for row in ([tbl.get("headers") or []] + (tbl.get("rows") or []))
        for c in row
    )
    full_blob = f"{content_part} {_norm_ws(tbl_all)}".strip()
    return needle in full_blob


def is_exact_evidence_match(ev_text: str, src: dict[str, Any]) -> bool:
    """True when normalized evidence_text is an exact substring of untouched source content or structured table row."""
    needle = _norm_ws(ev_text)
    if len(needle) < 5:
        return False
    return needle in _build_source_full_blob(src)


def _resolve_table_evidence(
    ev_text: str,
    src: dict[str, Any],
    hint_table_id: str | None,
) -> tuple[str | None, str | None, str | None, int | None, str | None]:
    """
    Search src['tables'] for exact matching table_id, row reference, and verbatim row string.
    Returns (repaired_text, table_id, table_row_reference, page_number, method).
    """
    tables = src.get("tables") or []
    if not tables:
        return None, None, None, None, None

    ev_tokens = [t for t in _norm_alnum_tokens(ev_text) if len(t) >= 2]
    if not ev_tokens:
        return None, None, None, None, None

    best_score = 0.0
    best_match: tuple[dict[str, Any], int, str] | None = None

    # Sort candidate tables prioritizing matching table_id or heading
    def _tbl_prio(t: dict[str, Any]) -> int:
        tid = str(t.get("table_id") or "")
        hdg = _norm_ws(str(t.get("heading") or ""))
        if hint_table_id and tid == hint_table_id:
            return 0
        if hint_table_id and _norm_ws(hint_table_id) in hdg:
            return 1
        return 2

    for tbl in sorted(tables, key=_tbl_prio):
        for r_idx, row in enumerate(tbl.get("rows") or [], start=1):
            row_joined = " | ".join(str(c).strip() for c in row if str(c).strip())
            if not row_joined:
                continue
            row_norm = _norm_ws(row_joined)
            if _norm_ws(ev_text) in row_norm:
                return (
                    row_joined,
                    str(tbl.get("table_id")),
                    f"ROW {r_idx}",
                    tbl.get("page_number"),
                    "table_exact_row_match",
                )
            row_tok_set = set(_norm_alnum_tokens(row_joined))
            row_tok_set |= {t.replace("-", "") for t in row_tok_set if "-" in t}
            norm_ev_toks = []
            for tok in ev_tokens:
                # Recombine hyphenated compound words (e.g. 'cash' + 'back' -> 'cashback') for scoring only
                norm_ev_toks.append(tok.replace("-", ""))
            overlap = sum(1 for tok in norm_ev_toks if tok in row_tok_set) / len(norm_ev_toks)
            # Also handle consecutive split words like 'cash', 'back' against 'cashback'
            joined_ev_pairs = {norm_ev_toks[k] + norm_ev_toks[k + 1] for k in range(len(norm_ev_toks) - 1)}
            pair_bonus = sum(1 for p in joined_ev_pairs if p in row_tok_set)
            if pair_bonus:
                overlap = min(1.0, (sum(1 for tok in norm_ev_toks if tok in row_tok_set) + pair_bonus * 2) / len(norm_ev_toks))
            # Boost if quantitative values (e.g. 7.6% / ₹ / months) match identically
            ev_nums = set(re.findall(r"\d+(?:\.\d+)?%?", ev_text))
            if ev_nums:
                num_hits = sum(1 for n in ev_nums if n in row_norm)
                overlap = (overlap * 0.6) + (0.4 * (num_hits / len(ev_nums)))
            if overlap > best_score:
                best_score = overlap
                best_match = (tbl, r_idx, row_joined)

    if best_match and best_score >= 0.78:
        tbl, r_idx, row_joined = best_match
        return (
            row_joined,
            str(tbl.get("table_id")),
            f"ROW {r_idx}",
            tbl.get("page_number"),
            "table_row_repaired",
        )
    return None, None, None, None, None


def _extract_verbatim_slice_in_section(
    ev_text: str,
    sec_text: str,
    max_chars: int = 700,
) -> tuple[str | None, str | None]:
    """
    Recover the exact contiguous verbatim substring inside sec_text that corresponds to
    an ellipsis-joined, bullet-flattened, or slightly paraphrased evidence excerpt.
    Never modifies sec_text.
    """
    sec_norm = _norm_ws(sec_text)
    ev_clean = ev_text.strip()
    if not sec_text or not ev_clean:
        return None, None

    # Case 1: Ellipsis ('...' / '…') joining two real verbatim spans inside one section
    if "..." in ev_clean or "…" in ev_clean:
        parts = [p.strip(" ,;.") for p in re.split(r"\s*(?:\.{3,}|…)\s*", ev_clean) if len(p.strip()) >= 8]
        if parts:
            spans: list[tuple[int, int]] = []
            for p in parts:
                p_low = _norm_ws(p)
                pos = sec_text.lower().find(p_low)
                if pos == -1:
                    # Try matching normalized space via sentence search
                    pos = sec_norm.find(p_low)
                    if pos != -1:
                        # Fallback to line window alignment below
                        spans = []
                        break
                if pos != -1:
                    spans.append((pos, pos + len(p)))
            if len(spans) == len(parts):
                spans.sort()
                if spans[-1][1] - spans[0][0] <= max_chars:
                    return sec_text[spans[0][0] : spans[-1][1]].strip(), "ellipsis_contiguous_slice"
                # Otherwise return the longest informative matching clause verbatim
                best_s = max(spans, key=lambda sp: sp[1] - sp[0])
                return sec_text[best_s[0] : best_s[1]].strip(), "ellipsis_primary_clause_slice"

    # Case 2: Line-window alignment across actual lines of sec_text
    ev_tokens = [t for t in _norm_alnum_tokens(ev_clean) if len(t) >= 2]
    if not ev_tokens:
        return None, None

    lines = [ln for ln in sec_text.splitlines() if ln.strip()]
    if not lines:
        return None, None

    # Find minimal contiguous window of lines covering max tokens of ev_clean
    ev_tok_set = set(ev_tokens)
    best_coverage = 0.0
    best_precision = 0.0
    best_slice = ""

    n_lines = len(lines)
    for start in range(n_lines):
        acc_lines: list[str] = []
        acc_toks: set[str] = set()
        for end in range(start, min(n_lines, start + 14)):
            acc_lines.append(lines[end])
            acc_toks.update(_norm_alnum_tokens(lines[end]))
            cand_str = "\n".join(acc_lines).strip()
            if len(cand_str) > max_chars + 150:
                break
            cov = sum(1 for t in ev_tokens if t in acc_toks) / len(ev_tokens)
            cand_toks = _norm_alnum_tokens(cand_str)
            prec = sum(1 for t in cand_toks if t in ev_tok_set) / max(1, len(cand_toks))
            score = cov * 0.75 + prec * 0.25
            best_combined = best_coverage * 0.75 + best_precision * 0.25
            if cov >= 0.78 and score > best_combined:
                best_coverage = cov
                best_precision = prec
                best_slice = cand_str

    if best_slice and best_coverage >= 0.78:
        return best_slice, "section_line_window_slice"

    # Case 3: Sentence-level span fallback inside single dense paragraph
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", sec_text) if len(s.strip()) >= 8]
    if len(sentences) > 1:
        best_s_cov = 0.0
        best_s_span = ""
        for i in range(len(sentences)):
            for j in range(i + 1, min(len(sentences) + 1, i + 5)):
                cand_s = " ".join(sentences[i:j]).strip()
                if len(cand_s) > max_chars + 100:
                    break
                s_toks = set(_norm_alnum_tokens(cand_s))
                cov = sum(1 for t in ev_tokens if t in s_toks) / len(ev_tokens)
                if cov > best_s_cov and cov >= 0.80:
                    best_s_cov = cov
                    best_s_span = cand_s
        if best_s_span and _norm_ws(best_s_span) in _norm_ws(sec_text):
            return best_s_span, "section_sentence_span_slice"

    return None, None


def _resolve_section_evidence(
    ev_text: str,
    src: dict[str, Any],
    hint_section_id: str | None,
    max_chars: int = 700,
) -> tuple[str | None, str | None, int | None, str | None]:
    """
    Locate matching verbatim substring across src['sections'].
    Returns (repaired_text, section_id, page_number, method).
    """
    sections = src.get("sections") or []
    if not sections:
        return None, None, None, None

    ordered = sorted(
        sections,
        key=lambda s: (0 if hint_section_id and s.get("section_id") == hint_section_id else 1),
    )

    needle_ws = _norm_ws(ev_text)
    for sec in ordered:
        sec_text = str(sec.get("text") or "")
        if needle_ws in _norm_ws(f"{sec.get('heading', '')} {sec_text}"):
            # Find exact cased substring if inside sec_text
            idx_raw = sec_text.lower().find(ev_text.strip().lower())
            exact_txt = sec_text[idx_raw : idx_raw + len(ev_text.strip())] if idx_raw != -1 else clean_inline_text(ev_text)
            return exact_txt, sec.get("section_id"), sec.get("page_number"), "section_exact_resolved"

    # Try verbatim slice repair in hinted section first, then best-scoring candidate sections
    ev_tok_set = set(_norm_alnum_tokens(ev_text))
    scored_secs = sorted(
        ordered,
        key=lambda s: -sum(
            1
            for t in ev_tok_set
            if t in set(_norm_alnum_tokens(f"{s.get('heading') or ''} {s.get('text') or ''}"))
        ),
    )
    for sec in scored_secs[:6]:
        sec_body = str(sec.get("text") or "")
        repaired_slice, method = _extract_verbatim_slice_in_section(
            ev_text, sec_body, max_chars=max_chars
        )
        if repaired_slice:
            return repaired_slice, sec.get("section_id"), sec.get("page_number"), method
        # Fallback: some LLM ellipses/colons join the section heading directly with its body
        heading = str(sec.get("heading") or "").strip()
        if heading:
            sec_with_heading = f"{heading}\n{sec_body}" if sec_body else heading
            repaired_slice, method = _extract_verbatim_slice_in_section(
                ev_text, sec_with_heading, max_chars=max_chars
            )
            if repaired_slice:
                return repaired_slice, sec.get("section_id"), sec.get("page_number"), method

    return None, None, None, None


def repair_single_evidence_item(
    ev: dict[str, Any],
    source_index_by_id: dict[str, dict[str, Any]],
    raw_cache: RawDocumentCache,
    max_chars: int = 700,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """
    Verify and deterministically repair one SupportingEvidence dictionary against its original source.
    Returns (repaired_ev_dict, audit_info).
    """
    out = dict(ev)
    uid = str(out.get("url_id") or "").strip()
    src = source_index_by_id.get(uid)
    if not src:
        return out, {
            "url_id": uid,
            "status": "unresolvable_source",
            "was_strict_exact_before": False,
            "was_exact_before": False,
            "is_exact_after": False,
            "repaired": False,
            "repair_method": "unresolvable_source",
            "raw_file_verified": False,
            "changes": [],
        }

    changes: list[str] = []
    orig_ev_text = str(out.get("evidence_text") or "")
    expected_url = str(src.get("final_url") or src.get("source_url") or "")
    expected_hash = str(src.get("content_hash") or "")

    if out.get("source_url") != expected_url and expected_url:
        changes.append(f"source_url corrected to {expected_url}")
        out["source_url"] = expected_url
    if out.get("source_content_hash") != expected_hash and expected_hash:
        changes.append("source_content_hash synchronized with extracted source")
        out["source_content_hash"] = expected_hash

    valid_section_ids = {str(s.get("section_id")) for s in (src.get("sections") or []) if s.get("section_id")}
    valid_table_ids = {str(t.get("table_id")) for t in (src.get("tables") or []) if t.get("table_id")}

    # Resolve heading-like table_id mismatches cleanly
    hint_tid = out.get("table_id")
    if hint_tid and hint_tid not in valid_table_ids:
        matched_tid = None
        hint_low = _norm_ws(str(hint_tid))
        for tbl in src.get("tables") or []:
            if _norm_ws(str(tbl.get("heading") or "")) == hint_low or hint_low in _norm_ws(str(tbl.get("heading") or "")):
                matched_tid = str(tbl.get("table_id"))
                break
        changes.append(f"table_id '{hint_tid}' -> {matched_tid!r}")
        out["table_id"] = matched_tid

    was_strict_exact = is_strict_phase3_exact_match(orig_ev_text, src)
    was_exact = is_exact_evidence_match(orig_ev_text, src)
    repair_method = "exact_original"

    if was_exact:
        # Still verify section_id / table_id / page_number consistency
        if out.get("section_id") not in valid_section_ids and valid_section_ids:
            _, res_sid, res_page, _ = _resolve_section_evidence(orig_ev_text, src, out.get("section_id"), max_chars)
            if res_sid:
                changes.append(f"section_id resolved -> {res_sid}")
                out["section_id"] = res_sid
                if res_page is not None and out.get("page_number") is None:
                    out["page_number"] = res_page
    else:
        # Try table repair first if pipe delimiters or table hints present
        repaired_text = None
        if "|" in orig_ev_text or out.get("table_id") or hint_tid:
            r_txt, r_tid, r_row, r_page, m_name = _resolve_table_evidence(orig_ev_text, src, out.get("table_id") or hint_tid)
            if r_txt:
                repaired_text = r_txt
                repair_method = m_name or "table_row_repaired"
                changes.append(f"evidence_text repaired from table ({repair_method})")
                out["evidence_text"] = r_txt
                out["table_id"] = r_tid
                out["table_row_reference"] = r_row
                if r_page is not None:
                    out["page_number"] = r_page

        if not repaired_text:
            r_txt, r_sid, r_page, m_name = _resolve_section_evidence(
                orig_ev_text, src, out.get("section_id"), max_chars=max_chars
            )
            if r_txt:
                repaired_text = r_txt
                repair_method = m_name or "section_slice_repaired"
                changes.append(f"evidence_text repaired verbatim from section {r_sid} ({repair_method})")
                out["evidence_text"] = r_txt
                if r_sid:
                    out["section_id"] = r_sid
                if r_page is not None:
                    out["page_number"] = r_page

        if not repaired_text and (src.get("tables") or []):
            r_txt, r_tid, r_row, r_page, m_name = _resolve_table_evidence(orig_ev_text, src, out.get("table_id") or hint_tid)
            if r_txt:
                repaired_text = r_txt
                repair_method = m_name or "table_row_repaired"
                changes.append(f"evidence_text repaired from table ({repair_method})")
                out["evidence_text"] = r_txt
                out["table_id"] = r_tid
                out["table_row_reference"] = r_row
                if r_page is not None:
                    out["page_number"] = r_page

    # Final check on PDF page number consistency
    if src.get("content_type") == "pdf" and out.get("section_id"):
        for sec in src.get("sections") or []:
            if sec.get("section_id") == out["section_id"] and sec.get("page_number") is not None:
                if out.get("page_number") != sec.get("page_number"):
                    changes.append(f"page_number aligned {out.get('page_number')} -> {sec.get('page_number')}")
                    out["page_number"] = sec.get("page_number")
                break

    is_exact_after = is_exact_evidence_match(str(out.get("evidence_text") or ""), src)
    raw_ok = raw_cache.contains_text(src, str(out.get("evidence_text") or ""))

    audit = {
        "url_id": uid,
        "status": "exact" if is_exact_after else "partial_or_unmatched",
        "was_strict_exact_before": was_strict_exact,
        "was_exact_before": was_exact,
        "is_exact_after": is_exact_after,
        "repaired": (not was_exact) and is_exact_after,
        "repair_method": repair_method,
        "raw_file_verified": raw_ok,
        "changes": changes,
    }
    return out, audit
