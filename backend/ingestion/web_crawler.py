from concurrent.futures import ThreadPoolExecutor
from functools import partial
import threading
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup
from langchain_core.documents import Document
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from config import (
    BLOCKED_TEXT_MARKERS,
    BLOCKED_TITLE_MARKERS,
    MIN_PAGE_CHARS,
    ROBOTS_URL,
    USER_AGENT,
)

HTML_CONTENT_TYPES = {"text/html", "application/xhtml+xml"}
BOILERPLATE_TAGS = ("script", "style", "noscript", "svg", "header", "footer", "nav")

_thread_local = threading.local()


def is_allowed_au_url(url: str) -> bool:
    """Return True only for http(s) URLs hosted on au.bank.in or its subdomains."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").lower()
    return host == "au.bank.in" or host.endswith(".au.bank.in")


def get_http_session(user_agent: str = USER_AGENT) -> requests.Session:
    """Return a thread-local requests.Session configured with retries and User-Agent."""
    session = getattr(_thread_local, "session", None)
    if session is not None:
        return session

    session = requests.Session()
    retry = Retry(
        total=3,
        backoff_factor=1.0,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
        respect_retry_after_header=True,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update({"User-Agent": user_agent})
    _thread_local.session = session
    return session


def load_robots_parser(
    robots_url: str = ROBOTS_URL, user_agent: str = USER_AGENT
) -> RobotFileParser | None:
    """Fetch and parse robots.txt for au.bank.in; return None if unavailable."""
    try:
        response = get_http_session(user_agent).get(robots_url, timeout=15)
    except requests.RequestException as exc:
        print(f"Warning: could not fetch {robots_url} ({exc}); skipping robots filter")
        return None

    if response.status_code != 200:
        print(f"Warning: {robots_url} returned HTTP {response.status_code}; skipping robots filter")
        return None

    parser = RobotFileParser()
    parser.set_url(robots_url)
    parser.parse(response.text.splitlines())
    return parser


def filter_allowed_urls(
    urls: list[str],
    robots_parser: RobotFileParser | None = None,
    user_agent: str = USER_AGENT,
) -> list[str]:
    """Deduplicate URLs and keep only those allowed by domain policy and robots.txt."""
    return list(
        dict.fromkeys(
            url
            for url in urls
            if is_allowed_au_url(url)
            and (robots_parser is None or robots_parser.can_fetch(user_agent, url))
        )
    )


def extract_metadata(soup: BeautifulSoup, source_url: str) -> dict[str, str]:
    """Extract normalized page metadata from parsed HTML."""
    metadata: dict[str, str] = {"source": source_url}
    if title_tag := soup.find("title"):
        title = " ".join(title_tag.get_text().split())
        if title:
            metadata["title"] = title
    if desc_tag := soup.find("meta", attrs={"name": "description"}):
        desc = desc_tag.get("content")
        if isinstance(desc, str) and desc.strip():
            metadata["description"] = " ".join(desc.split())
    if html_tag := soup.find("html"):
        lang = html_tag.get("lang")
        if isinstance(lang, str) and lang.strip():
            metadata["language"] = lang.strip()
    return metadata


def is_blocked_or_error_page(title: str, text: str) -> str | None:
    """Return a skip reason if the response looks like a challenge, error, or stub page."""
    lower_title = title.lower()
    if any(marker in lower_title for marker in BLOCKED_TITLE_MARKERS):
        return f"blocked/error title ({title})"

    if len(text) < 2000:
        lower_text = text.lower()
        for marker in BLOCKED_TEXT_MARKERS:
            if marker in lower_text:
                return f"blocked/challenge text ({marker})"

    if len(text) < MIN_PAGE_CHARS:
        return f"insufficient text ({len(text)} chars)"
    return None


def fetch_public_webpage(
    url: str,
    user_agent: str = USER_AGENT,
    robots_parser: RobotFileParser | None = None,
    timeout: int = 30,
) -> tuple[Document | None, str | None]:
    """Fetch a single URL over HTTP and return a cleaned Document if publicly accessible."""
    if not is_allowed_au_url(url):
        return None, "disallowed domain"
    if robots_parser is not None and not robots_parser.can_fetch(user_agent, url):
        return None, "disallowed by robots.txt"

    try:
        response = get_http_session(user_agent).get(url, timeout=timeout)
    except requests.RequestException as exc:
        return None, f"request error ({exc})"

    if response.status_code != 200:
        return None, f"HTTP {response.status_code}"
    if cf_mitigated := response.headers.get("cf-mitigated"):
        return None, f"cf-mitigated ({cf_mitigated})"

    final_url = response.url or url
    if not is_allowed_au_url(final_url):
        return None, f"redirected off-domain ({final_url})"
    if robots_parser is not None and not robots_parser.can_fetch(user_agent, final_url):
        return None, f"redirected URL disallowed by robots.txt ({final_url})"

    content_type = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
    if content_type not in HTML_CONTENT_TYPES:
        return None, f"non-HTML content-type ({content_type or 'unknown'})"

    # requests defaults text/* without a charset header to ISO-8859-1.
    if not response.encoding or response.encoding.lower() == "iso-8859-1":
        response.encoding = response.apparent_encoding or "utf-8"

    soup = BeautifulSoup(response.text, "html.parser")
    # Preserve exact sitemap key when the only redirect difference is a trailing slash.
    source_url = url if final_url.rstrip("/") == url.rstrip("/") else final_url
    metadata = extract_metadata(soup, source_url)
    if source_url != url:
        metadata["requested_url"] = url

    for tag in soup(BOILERPLATE_TAGS):
        tag.decompose()
    text = soup.get_text(separator="\n", strip=True)

    if reason := is_blocked_or_error_page(metadata.get("title", ""), text):
        return None, reason

    return Document(page_content=text, metadata=metadata), None


def load_public_documents(
    urls: list[str],
    fetch_concurrency: int,
    user_agent: str = USER_AGENT,
    robots_parser: RobotFileParser | None = None,
) -> tuple[list[Document], dict[str, str]]:
    """Concurrently fetch a batch of URLs and keep only publicly accessible HTML documents."""
    documents: list[Document] = []
    skipped: dict[str, str] = {}
    worker = partial(fetch_public_webpage, user_agent=user_agent, robots_parser=robots_parser)

    with ThreadPoolExecutor(max_workers=fetch_concurrency) as executor:
        for url, (doc, reason) in zip(urls, executor.map(worker, urls)):
            if doc is not None:
                documents.append(doc)
            else:
                skipped[url] = reason or "unknown"

    return documents, skipped
