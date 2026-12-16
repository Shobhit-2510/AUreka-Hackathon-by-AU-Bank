import hashlib
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from crawler.policy import is_allowed_au_url
from settings.constants import ALLOWED_URL_SCHEMES
from settings.rules import (
    BLOCKED_TEXT_MARKERS,
    BLOCKED_TEXT_MAX_CHARS,
    BLOCKED_TITLE_MARKERS,
    MIN_PAGE_CHARS,
)


def compute_content_sha256(text: str) -> str:
    """Return the SHA-256 hex digest of extracted document text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _extract_canonical_url(soup: BeautifulSoup, source_url: str) -> str | None:
    """Extract and resolve <link rel='canonical'> as an HTTP(S) URL if present."""
    link_tag = soup.find(
        "link",
        rel=lambda v: bool(v)
        and any(item.lower() == "canonical" for item in (v if isinstance(v, (list, tuple)) else [v])),
    )
    if not isinstance(link_tag, Tag):
        return None
    href = link_tag.get("href")
    if not isinstance(href, str) or not href.strip():
        return None
    resolved = urljoin(source_url, href.strip())
    parsed = urlparse(resolved)
    return resolved if parsed.scheme in ALLOWED_URL_SCHEMES and parsed.netloc else None


def extract_linked_pdf_urls(soup: BeautifulSoup, source_url: str) -> list[str]:
    """Extract unique same-domain .pdf links discovered within an HTML document."""
    pdf_urls: list[str] = []
    for anchor in soup.find_all("a", href=True):
        href = anchor.get("href")
        if not isinstance(href, str) or not href.strip():
            continue
        resolved = urljoin(source_url, href.strip()).split("#", 1)[0]
        if urlparse(resolved).path.lower().endswith(".pdf") and is_allowed_au_url(resolved):
            pdf_urls.append(resolved)
    return list(dict.fromkeys(pdf_urls))


def extract_metadata(
    soup: BeautifulSoup, source_url: str, text: str | None = None
) -> dict[str, str]:
    """Extract normalized page metadata (including canonical_url and optional content_sha256)."""
    metadata: dict[str, str] = {"source": source_url}
    if (title_tag := soup.find("title")) and (title := " ".join(title_tag.get_text().split())):
        metadata["title"] = title
    if (
        (desc_tag := soup.find("meta", attrs={"name": "description"}))
        and isinstance(desc := desc_tag.get("content"), str)
        and desc.strip()
    ):
        metadata["description"] = " ".join(desc.split())
    if (
        (html_tag := soup.find("html"))
        and isinstance(lang := html_tag.get("lang"), str)
        and lang.strip()
    ):
        metadata["language"] = lang.strip()
    if canonical_url := _extract_canonical_url(soup, source_url):
        metadata["canonical_url"] = canonical_url
    if text is not None:
        metadata["content_sha256"] = compute_content_sha256(text)
    return metadata


def is_blocked_or_error_page(title: str, text: str) -> str | None:
    """Return a skip reason if the response looks like a challenge, error, or stub page."""
    if any(marker in title.lower() for marker in BLOCKED_TITLE_MARKERS):
        return f"blocked/error title ({title})"
    if len(text) < BLOCKED_TEXT_MAX_CHARS:
        lower_text = text.lower()
        if marker := next((m for m in BLOCKED_TEXT_MARKERS if m in lower_text), None):
            return f"blocked/challenge text ({marker})"
    return f"insufficient text ({len(text)} chars)" if len(text) < MIN_PAGE_CHARS else None
