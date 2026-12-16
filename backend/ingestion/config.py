from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv

USER_AGENT = os.environ.setdefault("USER_AGENT", "AUrekaHackathon/1.0")
INDEX_NAME = "website-documents"
EMBEDDING_MODEL = "FrontiersMind/EmbeddingNandi-450M"
ROBOTS_URL = "https://www.au.bank.in/robots.txt"

CHUNK_SIZE = 800
CHUNK_OVERLAP = 150
MIN_PAGE_CHARS = 100

BLOCKED_TITLE_MARKERS = (
    "just a moment...",
    "attention required! | cloudflare",
    "access denied",
    "403 forbidden",
    "404 not found",
    "page not found",
)
BLOCKED_TEXT_MARKERS = (
    "enable javascript and cookies to continue",
    "checking your browser before accessing",
    "verify you are human",
    "sorry, you have been blocked",
    "why have i been blocked",
)

ENV_FILE = Path(__file__).parents[1] / ".env"
DEFAULT_RECORD_FILE = Path(__file__).parent / "vectorized_links.json"


def _strip_inline_comment(raw: str) -> str:
    """Strip an unquoted inline # comment without disturbing empty values."""
    cleaned = raw.strip()
    if cleaned.startswith("#"):
        return ""
    for sep in (" #", "\t#"):
        if sep in cleaned:
            cleaned = cleaned.split(sep, 1)[0].strip()
    return cleaned


def env_positive_int(name: str, default: int | None = None) -> int | None:
    """Read an optional positive integer environment variable."""
    raw = _strip_inline_comment(os.getenv(name, ""))
    if not raw:
        return default
    value = int(raw)
    if value < 1:
        raise ValueError(f"{name} must be greater than 0")
    return value


def env_bool(name: str) -> bool:
    """Read a boolean environment variable (true/false)."""
    return _strip_inline_comment(os.getenv(name, "false")).lower() == "true"


@dataclass(frozen=True, slots=True)
class IngestConfig:
    """Validated runtime configuration for the URL ingestion pipeline."""

    url_batch_size: int
    fetch_concurrency: int
    max_urls: int | None
    force_reindex: bool
    reset_index: bool
    opensearch_url: str
    http_auth: tuple[str, str]
    opensearch_timeout: int = 60
    record_file: Path = DEFAULT_RECORD_FILE


def load_ingest_config() -> IngestConfig:
    """Load environment variables from .env and return a validated IngestConfig."""
    load_dotenv(ENV_FILE)

    url_batch_size = env_positive_int("INGEST_URL_BATCH_SIZE", 50)
    fetch_concurrency = env_positive_int("INGEST_FETCH_CONCURRENCY", 5)
    opensearch_timeout = env_positive_int("OPENSEARCH_TIMEOUT", 60)
    assert url_batch_size is not None and fetch_concurrency is not None and opensearch_timeout is not None

    record_file_raw = _strip_inline_comment(os.getenv("VECTORIZED_LINKS_FILE", ""))

    return IngestConfig(
        url_batch_size=url_batch_size,
        fetch_concurrency=fetch_concurrency,
        max_urls=env_positive_int("INGEST_MAX_URLS"),
        force_reindex=env_bool("INGEST_FORCE_REINDEX"),
        reset_index=env_bool("INGEST_RESET_INDEX"),
        opensearch_url=os.environ["OPENSEARCH_URL"],
        http_auth=(os.environ["OPENSEARCH_USERNAME"], os.environ["OPENSEARCH_PASSWORD"]),
        opensearch_timeout=opensearch_timeout,
        record_file=Path(record_file_raw) if record_file_raw else DEFAULT_RECORD_FILE,
    )
