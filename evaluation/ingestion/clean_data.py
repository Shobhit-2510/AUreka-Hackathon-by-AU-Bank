"""Phase 2 - Step 8: Conservative banking content normalization and cleaning."""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable


LIGATURE_MAP = {
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
    "\ufb05": "ft",
    "\ufb06": "st",
}

SPACE_EQUIV_RE = re.compile(r"[\u00a0\u2007\u202f\u2009\u200a\u2008\u3000]")
STRIP_INVISIBLE_RE = re.compile(r"[\ufeff\u00ad\u200b\x00-\x08\x0b\x0c\x0e-\x1f\x7f\x80-\x9f]")
HORIZONTAL_WS_RE = re.compile(r"[ \t\f\v]+")
RUPEE_FORADIAN_RE = re.compile(r"(?<!`)(?:(?<=^)|(?<=[\s(/]))`(\s?\d[\d,]*(?:\.\d+)?)(?!`)")
DECORATIVE_LINE_RE = re.compile(r"^[\s\-_=*~•·|/\\]{2,}$")

# Lines containing factual/financial markers must NEVER be dropped as boilerplate
FACTUAL_FINANCIAL_GUARD_RE = re.compile(
    r"(₹|%|rs\.?|inr|\d+(?:\.\d+)?\s*(?:%|lakh|lac|crore|cr|day|month|year|yr)s?\b|"
    r"interest|rate|fee|charge|minimum balance|mab|amb|eligib|document|kyc|"
    r"rbi|dicgc|sebi|effective|w\.e\.f|terms|condition|footnote|disclaimer|grievance|ombudsman)",
    re.IGNORECASE,
)

FINANCIAL_TOKEN_RE = re.compile(
    r"(?:₹\s*-?\d[\d,]*(?:\.\d+)?|"
    r"(?:Rs\.?|INR)\s*-?\d[\d,]*(?:\.\d+)?|"
    r"-?\d+(?:\.\d+)?\s*%|"
    r"\b\d+(?:\.\d+)?\s*(?:lakhs?|lacs?|crores?|cr)\b)",
    re.IGNORECASE,
)

EFFECTIVE_DATE_CONTEXT_RE = re.compile(
    r"(?:\b(?:w\.?\s*e\.?\s*f\.?|effective(?:\s+from|\s+date)?|applicable\s+from|revised\s+(?:on|from)|"
    r"valid\s+(?:till|upto|up\s+to|from)|updated\s+(?:on|as\s+on)|as\s+on|dated?)\b"
    r"[\s:,-]{0,10}"
    r"(?:\d{1,2}(?:st|nd|rd|th)?[\s./-](?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|"
    r"jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|\d{1,2})"
    r"(?:[\s./,-]+\d{2,4})?|"
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|"
    r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}|"
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|"
    r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+\d{4}|"
    r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4}|\d{1,2}\.\d{1,2}\.\d{2,4}))",
    re.IGNORECASE,
)

DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
URDU_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")
LATIN_LETTER_RE = re.compile(r"[A-Za-z]")


def normalize_unicode_text(text: str) -> str:
    """
    Apply NFC Unicode normalization and typography cleanup while strictly preserving
    currency symbols (₹), percentages, signs (-/+), decimals, footnote superscripts,
    and Indic/Urdu ZWNJ/ZWJ joiners.
    """
    if not text:
        return ""

    out = text.replace("\r\n", "\n").replace("\r", "\n")
    for src, dst in LIGATURE_MAP.items():
        if src in out:
            out = out.replace(src, dst)

    out = STRIP_INVISIBLE_RE.sub("", out)
    out = SPACE_EQUIV_RE.sub(" ", out)
    out = (
        out.replace("\u2212", "-")
        .replace("\u2013", "-")
        .replace("\u2014", "-")
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
    )
    return unicodedata.normalize("NFC", out)


def normalize_rupee_foradian(text: str) -> str:
    """
    Convert legacy Rupee Foradian / IndianRupee font backtick glyphs ('` 25,000')
    into Unicode '₹' ONLY when explicitly triggered by PDF Rupee font metadata.
    """
    if not text or "`" not in text:
        return text
    return RUPEE_FORADIAN_RE.sub(r"₹\1", text)


def clean_inline_text(text: str) -> str:
    """Normalize Unicode and collapse internal horizontal whitespace on one inline span."""
    norm = normalize_unicode_text(text)
    norm = re.sub(r"\s+", " ", norm).strip()
    return norm


def clean_table_cell(text: str) -> str:
    """Normalize a single table cell without mutating financial figures or footnotes."""
    norm = normalize_unicode_text(text)
    lines = [HORIZONTAL_WS_RE.sub(" ", ln).strip() for ln in norm.splitlines()]
    non_empty = [ln for ln in lines if ln]
    return " ".join(non_empty)


def clean_text_block(
    text: str,
    boilerplate_exact_lines: Iterable[str] | None = None,
    corpus_boilerplate_lines: set[str] | None = None,
) -> tuple[str, dict[str, int]]:
    """
    Clean multi-line extracted text conservatively without deleting factual content.
    Returns (cleaned_text, stats_dict).
    """
    norm = normalize_unicode_text(text)
    exact_set = {clean_inline_text(x).lower() for x in (boilerplate_exact_lines or []) if x and x.strip()}
    corpus_set = {x.lower() for x in (corpus_boilerplate_lines or set()) if x}

    raw_lines = norm.splitlines()
    raw_non_empty = 0
    removed_boilerplate = 0
    cleaned_lines: list[str] = []
    prev_non_empty_lower: str | None = None

    for raw_line in raw_lines:
        line = HORIZONTAL_WS_RE.sub(" ", raw_line).strip()
        if not line:
            if cleaned_lines and cleaned_lines[-1] != "":
                cleaned_lines.append("")
            continue

        raw_non_empty += 1
        if DECORATIVE_LINE_RE.match(line):
            continue

        low = line.lower()
        has_financial = bool(FACTUAL_FINANCIAL_GUARD_RE.search(line))

        if (low in exact_set or (low in corpus_set and len(line) < 90)) and not has_financial:
            removed_boilerplate += 1
            continue

        # Collapse immediately adjacent identical nav/heading repetitions (not empty gaps or distinct items)
        if prev_non_empty_lower is not None and low == prev_non_empty_lower and len(line) < 80:
            continue

        cleaned_lines.append(line)
        prev_non_empty_lower = low

    while cleaned_lines and cleaned_lines[-1] == "":
        cleaned_lines.pop()

    cleaned_text = "\n".join(cleaned_lines)
    cleaned_text = re.sub(r"\n{3,}", "\n\n", cleaned_text).strip()

    cleaned_non_empty = sum(1 for ln in cleaned_lines if ln)
    stats = {
        "raw_non_empty_lines": raw_non_empty,
        "removed_boilerplate_lines": removed_boilerplate,
        "cleaned_non_empty_lines": cleaned_non_empty,
    }
    return cleaned_text, stats


def extract_financial_tokens(text: str) -> list[str]:
    """Extract normalized currency/percentage/quantitative tokens for retention verification."""
    norm = normalize_unicode_text(text)
    tokens: list[str] = []
    for match in FINANCIAL_TOKEN_RE.findall(norm):
        tok = re.sub(r"\s+", "", match.lower())
        tok = tok.replace("rs.", "rs").replace("inr", "rs")
        tokens.append(tok)
    return tokens


def extract_effective_dates(text: str) -> list[str]:
    """Extract explicit verbatim effective/revision date expressions from text."""
    norm = normalize_unicode_text(text)
    found: list[str] = []
    seen: set[str] = set()
    for m in EFFECTIVE_DATE_CONTEXT_RE.finditer(norm):
        snippet = re.sub(r"\s+", " ", m.group(0)).strip(" ,;.")
        key = snippet.lower()
        if snippet and key not in seen:
            seen.add(key)
            found.append(snippet)
        if len(found) >= 25:
            break
    return found


def detect_language(
    text: str,
    html_lang: str = "",
    url: str = "",
    title: str = "",
) -> str:
    """Detect primary language ('en', 'hi', 'ur', 'hi-en') from script counts and explicit tags."""
    sample = (text or "")[:20000]
    dev_count = len(DEVANAGARI_RE.findall(sample))
    urdu_count = len(URDU_ARABIC_RE.findall(sample))
    lat_count = len(LATIN_LETTER_RE.findall(sample))
    total_alpha = dev_count + urdu_count + lat_count

    if total_alpha > 0:
        dev_ratio = dev_count / total_alpha
        urdu_ratio = urdu_count / total_alpha
        if dev_ratio >= 0.45:
            return "hi"
        if dev_ratio >= 0.15 and lat_count > dev_count:
            return "hi-en"
        if urdu_ratio >= 0.35:
            return "ur"
        if lat_count > 0:
            # Check if Hindi/Urdu PDF used legacy font (few genuine script chars + URL hint)
            hint_str = f"{url} {title}".lower()
            if "(cid:" in sample.lower():
                if "hindi" in hint_str:
                    return "hi"
                if "urdu" in hint_str:
                    return "ur"
            return "en"

    hint = f"{html_lang} {url} {title}".lower()
    if html_lang.lower().startswith("hi") or "hindi" in hint:
        return "hi"
    if html_lang.lower().startswith("ur") or "urdu" in hint:
        return "ur"
    return "en"
