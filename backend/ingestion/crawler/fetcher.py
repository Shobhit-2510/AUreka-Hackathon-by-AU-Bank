from pathlib import Path
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup
from langchain_core.documents import Document
import requests

from ingestion.config import (
    FETCH_TIMEOUT,
    HTML_CONTENT_TYPES,
    MAX_PDF_PAGES,
    PDF_CONTENT_TYPES,
    USER_AGENT,
)
from ingestion.crawler import html_parser, metadata, pdf_extractor, policy


def _build_html_document(
    html: str,
    source_url: str,
    requested_url: str,
    *,
    collect_pdf_links: bool,
) -> tuple[Document | None, str | None]:
    soup = BeautifulSoup(html, "html.parser")
    meta: dict[str, object] = dict(metadata.extract_metadata(soup, source_url))
    if source_url != requested_url:
        meta["requested_url"] = requested_url
    if collect_pdf_links and (pdf_links := metadata.extract_linked_pdf_urls(soup, source_url)):
        meta["linked_pdf_urls"] = pdf_links

    text = html_parser.extract_clean_text(soup)
    if reason := metadata.is_blocked_or_error_page(str(meta.get("title", "")), text):
        return None, reason

    meta["content_type"] = "html"
    meta["content_sha256"] = metadata.compute_content_sha256(text)
    return Document(page_content=text, metadata=meta), None


def _open_allowed_response(
    url: str,
    user_agent: str,
    robots_parser: RobotFileParser | None,
    timeout: int,
) -> tuple[requests.Response | None, str | None, str, str]:
    """Perform policy-checked HTTP GET and return (response, error_reason, source_url, content_type)."""
    if not policy.is_allowed_au_url(url):
        return None, "disallowed domain", url, ""
    if robots_parser is not None and not robots_parser.can_fetch(user_agent, url):
        return None, "disallowed by robots.txt", url, ""

    try:
        response = policy.get_http_session(user_agent).get(url, timeout=timeout, stream=True)
    except requests.RequestException as exc:
        return None, f"request error ({exc})", url, ""

    if response.status_code != 200:
        reason = f"HTTP {response.status_code}"
        response.close()
        return None, reason, url, ""
    if cf_mitigated := response.headers.get("cf-mitigated"):
        response.close()
        return None, f"cf-mitigated ({cf_mitigated})", url, ""

    final_url = response.url or url
    if not policy.is_allowed_au_url(final_url):
        response.close()
        return None, f"redirected off-domain ({final_url})", url, ""
    if robots_parser is not None and not robots_parser.can_fetch(user_agent, final_url):
        response.close()
        return None, f"redirected URL disallowed by robots.txt ({final_url})", url, ""

    content_type = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
    source_url = url if final_url.rstrip("/") == url.rstrip("/") else final_url
    return response, None, source_url, content_type


def fetch_public_webpage(
    url: str,
    user_agent: str = USER_AGENT,
    robots_parser: RobotFileParser | None = None,
    timeout: int = FETCH_TIMEOUT,
    *,
    allow_pdf: bool = False,
    collect_pdf_links: bool = False,
    max_pdf_pages: int = MAX_PDF_PAGES,
) -> tuple[Document | None, str | None]:
    """Fetch a single URL over HTTP and return a cleaned Document if publicly accessible."""
    response, error_reason, source_url, content_type = _open_allowed_response(
        url, user_agent, robots_parser, timeout
    )
    if response is None:
        return None, error_reason

    try:
        if allow_pdf and content_type in PDF_CONTENT_TYPES:
            return pdf_extractor.extract_pdf_from_response(
                response, source_url, url, max_pages=max_pdf_pages
            )
        if content_type not in HTML_CONTENT_TYPES:
            return None, f"non-HTML content-type ({content_type or 'unknown'})"

        # requests defaults text/* without a charset header to ISO-8859-1.
        if not response.encoding or response.encoding.lower() == "iso-8859-1":
            response.encoding = response.apparent_encoding or "utf-8"

        html = response.text
    finally:
        response.close()

    return _build_html_document(html, source_url, url, collect_pdf_links=collect_pdf_links)


def probe_public_pdf(
    url: str,
    user_agent: str = USER_AGENT,
    robots_parser: RobotFileParser | None = None,
    timeout: int = FETCH_TIMEOUT,
    *,
    cache_path: Path | None = None,
    max_pages: int = MAX_PDF_PAGES,
) -> tuple[int | None, str | None]:
    """Fetch a PDF once, inspect page_count, and cache bytes locally if within max_pages."""
    response, error_reason, _source_url, content_type = _open_allowed_response(
        url, user_agent, robots_parser, timeout
    )
    if response is None:
        return None, error_reason

    try:
        if content_type not in PDF_CONTENT_TYPES:
            return None, f"non-PDF content-type ({content_type or 'unknown'})"
        raw_bytes, read_err = pdf_extractor.read_pdf_response_bytes(response)
    finally:
        response.close()

    if raw_bytes is None:
        return None, read_err

    page_count, parse_err = pdf_extractor.inspect_pdf_bytes(raw_bytes)
    if parse_err is not None or page_count is None:
        return None, parse_err

    if page_count > max_pages:
        return page_count, f"PDF exceeds max pages ({page_count} > {max_pages})"

    if cache_path is not None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_bytes(raw_bytes)
    return page_count, None
