import re

_PCT_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*%")
_INR_RE = re.compile(r"(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d+)?)", re.IGNORECASE)
_SPACE_RE = re.compile(r"\s+")
_TITLE_CLEAN_RE = re.compile(r"[^a-z0-9\s]")


def normalize_title(title: str) -> str:
    """Normalize a page title for cross-page topic/product matching."""
    cleaned = _TITLE_CLEAN_RE.sub(" ", (title or "").lower())
    return _SPACE_RE.sub(" ", cleaned).strip()


def extract_numeric_claims(text: str, max_claims: int = 20) -> list[str]:
    """Extract sorted unique percentage rates and INR currency figures from page text."""
    if not text:
        return []
    claims: set[str] = set()
    for match in _PCT_RE.findall(text):
        claims.add(f"{match}%")
    for match in _INR_RE.findall(text):
        normalized_num = match.replace(",", "").rstrip(".")
        if normalized_num:
            claims.add(f"inr:{normalized_num}")
    return sorted(claims)[:max_claims]


def detect_document_conflicts(
    doc,
    vectorized_links: dict[str, dict],
    known_active_urls: set[str],
    detected_at: str,
) -> list[dict]:
    """Detect active tracked pages with the same normalized title but differing numeric claims."""
    source_url = doc.metadata.get("source", "")
    title = str(doc.metadata.get("title", "") or "").strip()
    claims = extract_numeric_claims(doc.page_content or "")
    doc.metadata["numeric_claims"] = claims

    norm_title = normalize_title(title)
    if len(norm_title) < 8 or not claims:
        return []

    claim_set = set(claims)
    conflicts: list[dict] = []
    for other_url, meta in vectorized_links.items():
        if other_url == source_url:
            continue
        if not meta.get("is_active", True) or other_url not in known_active_urls:
            continue
        other_title = normalize_title(str(meta.get("title", "") or ""))
        if other_title != norm_title:
            continue
        other_claims = meta.get("numeric_claims") or []
        if other_claims and set(other_claims) != claim_set:
            conflicts.append(
                {
                    "url": source_url,
                    "conflicting_url": other_url,
                    "title": title,
                    "reason": "conflicting_rates_or_fees",
                    "url_claims": claims,
                    "other_claims": list(other_claims),
                    "detected_at": detected_at,
                }
            )
    return conflicts
