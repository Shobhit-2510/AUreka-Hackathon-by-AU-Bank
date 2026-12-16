from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup
from langchain_core.documents import Document
import requests

from crawler import html_parser, metadata, pdf_extractor, policy
from settings.constants import FETCH_TIMEOUT, USER_AGENT
from settings.rules import HTML_CONTENT_TYPES, PDF_CONTENT_TYPES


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


def fetch_public_webpage(
    url: str,
    user_agent: str = USER_AGENT,
    robots_parser: RobotFileParser | None = None,
    timeout: int = FETCH_TIMEOUT,
    *,
    allow_pdf: bool = False,
    collect_pdf_links: bool = False,
) -> tuple[Document | None, str | None]:
    """Fetch a single URL over HTTP and return a cleaned Document if publicly accessible."""
    if not policy.is_allowed_au_url(url):
        return None, "disallowed domain"
    if robots_parser is not None and not robots_parser.can_fetch(user_agent, url):
        return None, "disallowed by robots.txt"

    try:
        response = policy.get_http_session(user_agent).get(url, timeout=timeout, stream=True)
    except requests.RequestException as exc:
        return None, f"request error ({exc})"

    try:
        if response.status_code != 200:
            return None, f"HTTP {response.status_code}"
        if cf_mitigated := response.headers.get("cf-mitigated"):
            return None, f"cf-mitigated ({cf_mitigated})"

        final_url = response.url or url
        if not policy.is_allowed_au_url(final_url):
            return None, f"redirected off-domain ({final_url})"
        if robots_parser is not None and not robots_parser.can_fetch(user_agent, final_url):
            return None, f"redirected URL disallowed by robots.txt ({final_url})"

        content_type = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
        source_url = url if final_url.rstrip("/") == url.rstrip("/") else final_url

        if allow_pdf and content_type in PDF_CONTENT_TYPES:
            return pdf_extractor.extract_pdf_from_response(response, source_url, url)
        if content_type not in HTML_CONTENT_TYPES:
            return None, f"non-HTML content-type ({content_type or 'unknown'})"

        # requests defaults text/* without a charset header to ISO-8859-1.
        if not response.encoding or response.encoding.lower() == "iso-8859-1":
            response.encoding = response.apparent_encoding or "utf-8"

        html = response.text
    finally:
        response.close()

    return _build_html_document(html, source_url, url, collect_pdf_links=collect_pdf_links)
