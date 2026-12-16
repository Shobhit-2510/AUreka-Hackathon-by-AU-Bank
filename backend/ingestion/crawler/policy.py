import threading
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from settings.constants import (
    ALLOWED_DOMAIN,
    ALLOWED_URL_SCHEMES,
    HTTP_RETRY_BACKOFF,
    HTTP_RETRY_STATUSES,
    HTTP_RETRY_TOTAL,
    ROBOTS_TIMEOUT,
    ROBOTS_URL,
    USER_AGENT,
)

_thread_local = threading.local()


def is_allowed_au_url(url: str) -> bool:
    """Return True only for http(s) URLs hosted on the configured domain or its subdomains."""
    parsed = urlparse(url)
    if parsed.scheme not in ALLOWED_URL_SCHEMES:
        return False
    host = (parsed.hostname or "").lower()
    return host == ALLOWED_DOMAIN or host.endswith(f".{ALLOWED_DOMAIN}")


def get_http_session(user_agent: str = USER_AGENT) -> requests.Session:
    """Return a thread-local requests.Session configured with retries and User-Agent."""
    session = getattr(_thread_local, "session", None)
    if session is None:
        session = requests.Session()
        retry = Retry(
            total=HTTP_RETRY_TOTAL,
            backoff_factor=HTTP_RETRY_BACKOFF,
            status_forcelist=HTTP_RETRY_STATUSES,
            allowed_methods=("GET",),
            respect_retry_after_header=True,
        )
        adapter = HTTPAdapter(max_retries=retry)
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        _thread_local.session = session

    session.headers["User-Agent"] = user_agent
    return session


def load_robots_parser(
    robots_url: str = ROBOTS_URL,
    user_agent: str = USER_AGENT,
    timeout: int = ROBOTS_TIMEOUT,
) -> RobotFileParser | None:
    """Fetch and parse robots.txt; return None if unavailable."""
    try:
        response = get_http_session(user_agent).get(robots_url, timeout=timeout)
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
    return [
        url
        for url in dict.fromkeys(urls)
        if is_allowed_au_url(url)
        and (robots_parser is None or robots_parser.can_fetch(user_agent, url))
    ]
