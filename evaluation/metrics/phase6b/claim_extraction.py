"""Phase 6B — Atomic Factual Claim Extraction (prose, bullets, and Markdown table rows)."""

from __future__ import annotations

import re
from typing import Literal

from metrics.phase6b.schemas import ExtractedClaim

_FILLER_LINE_RE = re.compile(
    r"^(?:"
    r"here (?:are|is) (?:the |a )?(?:details?|summary|overview|information|breakdown).*|"
    r"sure[,!]?.*|certainly[,!]?.*|of course[,!]?.*|"
    r"i hope this helps.*|please let me know.*|feel free to ask.*|"
    r"for more (?:details|information).*please (?:visit|refer|check).*|"
    r"note[:\s]*$"
    r")$",
    re.IGNORECASE,
)

_GREETING_RE = re.compile(
    r"^(?:hello|hi|hey|namaste|greetings|welcome|thank you|thanks)[!.,\s]*$",
    re.IGNORECASE,
)

# Protect decimal points, currency prefixes (Rs.), and common abbreviations before sentence splitting
_PROTECT_DOT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?<=\d)\.(?=\d)"), "__DOT_DEC__"),
    (re.compile(r"\bRs\.", re.IGNORECASE), "Rs__DOT__"),
    (re.compile(r"\bp\.a\.", re.IGNORECASE), "p__DOT__a__DOT__"),
    (re.compile(r"\be\.g\.", re.IGNORECASE), "e__DOT__g__DOT__"),
    (re.compile(r"\bi\.e\.", re.IGNORECASE), "i__DOT__e__DOT__"),
    (re.compile(r"\bLtd\.", re.IGNORECASE), "Ltd__DOT__"),
    (re.compile(r"\bNo\.", re.IGNORECASE), "No__DOT__"),
    (re.compile(r"\bw\.e\.f\.", re.IGNORECASE), "w__DOT__e__DOT__f__DOT__"),
)

_NUMERIC_OR_DATE_RE = re.compile(
    r"(?:\d+(?:\.\d+)?%?|₹|rs\.?|inr|lakh|crore|year|month|day)",
    re.IGNORECASE,
)

_URL_PROTECT_RE = re.compile(r"https?://[^\s)\]>]+")


def _strip_markdown(text: str) -> str:
    cleaned = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", text)
    cleaned = re.sub(r"[`*_~]+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _split_sentences(prose_line: str) -> list[str]:
    urls: list[str] = []

    def _mask_url(match: re.Match[str]) -> str:
        idx = len(urls)
        urls.append(match.group(0))
        return f"__URL_{idx}__"

    masked = _URL_PROTECT_RE.sub(_mask_url, prose_line)
    for pat, repl in _PROTECT_DOT_PATTERNS:
        masked = pat.sub(repl, masked)

    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9₹*\"'(])", masked)
    out: list[str] = []
    for p in parts:
        restored = p.replace("__DOT_DEC__", ".").replace("__DOT__", ".")
        for idx, url in enumerate(urls):
            restored = restored.replace(f"__URL_{idx}__", url)
        restored = _strip_markdown(restored)
        if restored:
            out.append(restored)
    return out


def _is_non_factual_filler(text: str) -> bool:
    stripped = text.strip().rstrip(":.")
    if not stripped or len(stripped) < 12:
        return True
    if _GREETING_RE.match(stripped):
        return True
    if _FILLER_LINE_RE.match(stripped):
        return True
    if stripped.endswith("?") and len(stripped.split()) <= 14:
        return True
    return False


def _flush_table(
    table_lines: list[str],
    claims_acc: list[tuple[str, Literal["prose", "bullet", "table_row"]]],
) -> None:
    if len(table_lines) < 2:
        return
    rows = []
    for ln in table_lines:
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        rows.append(cells)

    # Identify separator row (| --- | --- |)
    sep_idx = None
    for idx, cells in enumerate(rows):
        if cells and all(re.match(r"^:?-{2,}:?$", c.replace(" ", "")) for c in cells if c != ""):
            sep_idx = idx
            break

    headers = rows[0] if sep_idx is not None and sep_idx >= 1 else []
    data_start = (sep_idx + 1) if sep_idx is not None else 0
    for row in rows[data_start:]:
        if not any(c for c in row):
            continue
        if headers and len(headers) == len(row):
            pairs = [
                f"{_strip_markdown(h)}: {_strip_markdown(v)}"
                for h, v in zip(headers, row)
                if _strip_markdown(v)
            ]
            stmt = " | ".join(pairs)
        else:
            stmt = " | ".join(_strip_markdown(c) for c in row if _strip_markdown(c))
        if stmt and not _is_non_factual_filler(stmt):
            claims_acc.append((stmt, "table_row"))


def extract_atomic_factual_claims(answer_text: str) -> list[ExtractedClaim]:
    """
    Extract verifiable atomic factual claims from a substantive chatbot answer.
    Excludes greetings, conversational filler, and pure headings while preserving
    Markdown table rows and numeric bullet facts.
    """
    text = (answer_text or "").strip()
    if not text:
        return []

    raw_claims: list[tuple[str, Literal["prose", "bullet", "table_row"]]] = []
    lines = text.splitlines()
    table_buf: list[str] = []
    current_heading = ""

    for raw_line in lines:
        line = raw_line.strip()
        if line.startswith("|") and "|" in line[1:]:
            table_buf.append(line)
            continue
        if table_buf:
            _flush_table(table_buf, raw_claims)
            table_buf = []

        if not line:
            continue

        # Markdown headings (track context if next items are short bullets)
        if re.match(r"^#{1,6}\s+", line):
            current_heading = _strip_markdown(re.sub(r"^#{1,6}\s+", "", line)).rstrip(":")
            continue

        # Bullet or numbered list items
        bullet_m = re.match(r"^(?:[-*•]|\d+[.)])\s+(.*)$", line)
        if bullet_m:
            item_body = bullet_m.group(1).strip()
            cleaned_body = _strip_markdown(item_body)
            # Standalone bold label ending with ':' sets subheading context rather than an atomic claim
            if item_body.startswith("**") and cleaned_body.endswith(":") and len(cleaned_body.split()) <= 8:
                current_heading = cleaned_body.rstrip(":")
                continue
            for sent in _split_sentences(item_body):
                if _is_non_factual_filler(sent):
                    continue
                if current_heading and ":" not in sent and len(sent.split()) <= 10:
                    sent = f"{current_heading}: {sent}"
                raw_claims.append((sent, "bullet"))
            continue

        # Standalone bold section line ending in colon
        cleaned_line = _strip_markdown(line)
        if line.startswith("**") and line.endswith(("**", ":")) and len(cleaned_line.split()) <= 10:
            current_heading = cleaned_line.rstrip(":")
            continue

        for sent in _split_sentences(line):
            if not _is_non_factual_filler(sent):
                raw_claims.append((sent, "prose"))

    if table_buf:
        _flush_table(table_buf, raw_claims)

    seen_norm: set[str] = set()
    extracted: list[ExtractedClaim] = []
    for text_item, kind in raw_claims:
        norm_key = re.sub(r"\s+", " ", text_item.lower()).strip()
        if norm_key in seen_norm:
            continue
        seen_norm.add(norm_key)
        idx = len(extracted) + 1
        extracted.append(
            ExtractedClaim(
                claim_index=idx,
                claim_id=f"C{idx}",
                claim_text=text_item,
                source_kind=kind,
                has_numeric_or_date=bool(_NUMERIC_OR_DATE_RE.search(text_item)),
            )
        )
    return extracted
