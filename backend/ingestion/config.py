import os
from pathlib import Path
from typing import Annotated

from dotenv import load_dotenv
from pydantic import BeforeValidator, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# --- Repository & File Paths ---
INGESTION_DIR = Path(__file__).resolve().parent
BACKEND_DIR = INGESTION_DIR.parent
REPO_ROOT = BACKEND_DIR.parent
ENV_FILE = BACKEND_DIR / ".env"
DATA_DIR = INGESTION_DIR / "data"
SITEMAPS_DIR = DATA_DIR / "sitemaps"
DEFAULT_RECORD_FILE = DATA_DIR / "vectorized_links.json"
DEFAULT_PDF_LINKS_FILE = DATA_DIR / "pdf_links.json"
DEFAULT_CRAWL_HISTORY_FILE = DATA_DIR / "crawl_history.json"

# --- Sitemap, Domain & HTTP Crawl Settings ---
ALLOWED_DOMAIN = "au.bank.in"
ALLOWED_URL_SCHEMES = ("http", "https")
USER_AGENT = os.environ.setdefault("USER_AGENT", "AUrekaHackathon/1.0")
SITEMAP_USER_AGENT = (
    f"{USER_AGENT} (+https://github.com/Shobhit-2510/AUreka-Hackathon-by-AU-Bank)"
)
SITEMAPS = {
    "sitemap.xml": "https://au.bank.in/sitemap.xml",
    "blog-sitemap.xml": "https://www.au.bank.in/blog-sitemap.xml",
}
DEFAULT_SITEMAP_FILES = tuple(SITEMAPS)
SITEMAP_NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
ROBOTS_URL = "https://www.au.bank.in/robots.txt"

SITEMAP_TIMEOUT = 20
ROBOTS_TIMEOUT = 15
FETCH_TIMEOUT = 30
HTTP_RETRY_TOTAL = 3
HTTP_RETRY_BACKOFF = 1.0
HTTP_RETRY_STATUSES = (429, 500, 502, 503, 504)

# --- HTML, PDF & Stale-Content Rules ---
HTML_CONTENT_TYPES = frozenset({"text/html", "application/xhtml+xml"})
PDF_CONTENT_TYPES = frozenset({"application/pdf"})
BOILERPLATE_TAGS = ("script", "style", "noscript", "svg", "header", "footer", "nav")
TABLE_MAX_COLSPAN = 20
MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 200
MAX_LINKED_PDFS_PER_RUN = 200
MIN_PAGE_CHARS = 100
BLOCKED_TEXT_MAX_CHARS = 2000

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
STALE_HTTP_REASONS = frozenset({"HTTP 404", "HTTP 410"})
TRACKED_META_KEYS = (
    "title",
    "description",
    "language",
    "canonical_url",
    "content_sha256",
    "sitemap_lastmod",
    "content_type",
    "minhash_sig",
    "numeric_claims",
)

# --- Chunking, Embeddings & OpenSearch ---
INDEX_NAME = "website-documents"
EMBEDDING_MODEL = "FrontiersMind/EmbeddingNandi-450M"
EMBED_BATCH_SIZE = 8
CHUNK_SIZE = 800
CHUNK_OVERLAP = 150
MAX_TABLE_CHUNK_CHARS = 2000
MAX_CRAWL_HISTORY = 30
OPENSEARCH_ENGINE = "lucene"
OPENSEARCH_MAX_RETRIES = 5
OPENSEARCH_UPLOAD_MAX_ATTEMPTS = 3
OPENSEARCH_QUERY_BATCH_SIZE = 500
DEACTIVATE_CHUNK_SCRIPT = (
    "if (ctx._source.metadata == null) { ctx._source.metadata = [:]; } "
    "ctx._source.metadata.is_active = false; "
    "ctx._source.metadata.deactivated_at = params.ts;"
)

# --- Shared Runtime Defaults ---
DEFAULT_URL_BATCH_SIZE = 50
DEFAULT_PDF_BATCH_SIZE = 10
DEFAULT_REFRESH_INTERVAL_HOURS = 24
DEFAULT_RESET_INDEX = False
DEFAULT_RESPECT_SITEMAP_LASTMOD = True


def _strip_whitespace(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


def _strip_comment(value: object) -> object:
    if not isinstance(value, str):
        return value
    cleaned = value.strip()
    if cleaned.startswith("#"):
        return ""
    for sep in (" #", "\t#"):
        if sep in cleaned:
            cleaned = cleaned.split(sep, 1)[0].strip()
    return cleaned


def _parse_optional_pos_int(value: object) -> object:
    cleaned = _strip_comment(value)
    return None if cleaned == "" else cleaned


def _parse_bool(value: object) -> object:
    cleaned = _strip_comment(value)
    if isinstance(cleaned, str):
        return cleaned.lower() == "true" if cleaned else None
    return cleaned


def resolve_repo_path(raw_path: str, default: Path, repo_root: Path = REPO_ROOT) -> Path:
    """Resolve empty, relative, or repo-rooted '/backend/...' paths cleanly on Windows and Linux."""
    cleaned = str(_strip_comment(raw_path) or "")
    if not cleaned:
        return default
    posix_path = cleaned.replace("\\", "/")
    if posix_path == "/backend" or posix_path.startswith("/backend/"):
        return (repo_root / posix_path.lstrip("/")).resolve()
    candidate = Path(cleaned)
    return candidate if candidate.is_absolute() else (repo_root / posix_path.lstrip("/")).resolve()


def _resolve_pdf_links_path(value: object) -> object:
    if isinstance(value, str):
        return resolve_repo_path(value, DEFAULT_PDF_LINKS_FILE)
    return value


StrippedStr = Annotated[str, BeforeValidator(_strip_whitespace)]
CleanStr = Annotated[str, BeforeValidator(_strip_comment)]
OptPosInt = Annotated[int | None, BeforeValidator(_parse_optional_pos_int)]


class IngestConfig(BaseSettings):
    """Validated runtime configuration for the ingestion and refresh pipeline."""

    model_config = SettingsConfigDict(extra="ignore", populate_by_name=True)

    opensearch_url: CleanStr = Field(alias="OPENSEARCH_URL")
    opensearch_username: StrippedStr = Field(default="", alias="OPENSEARCH_USERNAME")
    opensearch_password: StrippedStr = Field(default="", alias="OPENSEARCH_PASSWORD")
    http_auth: tuple[str, str] | None = None

    url_batch_size: Annotated[int, BeforeValidator(_strip_comment)] = Field(
        default=DEFAULT_URL_BATCH_SIZE, ge=1, alias="INGEST_URL_BATCH_SIZE"
    )
    pdf_batch_size: Annotated[int, BeforeValidator(_strip_comment)] = Field(
        default=DEFAULT_PDF_BATCH_SIZE, ge=1, alias="INGEST_PDF_BATCH_SIZE"
    )
    fetch_concurrency: Annotated[int, BeforeValidator(_strip_comment)] = Field(
        default=5, ge=1, alias="INGEST_FETCH_CONCURRENCY"
    )
    max_urls: OptPosInt = Field(default=None, ge=1, alias="INGEST_MAX_URLS")
    force_reindex: Annotated[bool, BeforeValidator(_parse_bool)] = Field(
        default=False, alias="INGEST_FORCE_REINDEX"
    )
    reset_index: Annotated[bool, BeforeValidator(_parse_bool)] = Field(
        default=DEFAULT_RESET_INDEX, alias="INGEST_RESET_INDEX"
    )
    opensearch_timeout: Annotated[int, BeforeValidator(_strip_comment)] = Field(
        default=60, ge=1, alias="OPENSEARCH_TIMEOUT"
    )
    refresh_interval_hours: Annotated[int, BeforeValidator(_strip_comment)] = Field(
        default=DEFAULT_REFRESH_INTERVAL_HOURS, ge=1, alias="REFRESH_INTERVAL_HOURS"
    )
    refresh_sitemaps: Annotated[bool, BeforeValidator(_parse_bool)] = Field(
        default=False, alias="INGEST_REFRESH_SITEMAPS"
    )
    delta_refresh: Annotated[bool, BeforeValidator(_parse_bool)] = Field(
        default=False, alias="INGEST_DELTA_REFRESH"
    )
    ingest_html: Annotated[bool, BeforeValidator(_parse_bool)] = Field(
        default=True, alias="INGEST_HTML"
    )
    embed_html: Annotated[bool, BeforeValidator(_parse_bool)] = Field(
        default=True, alias="INGEST_EMBED_HTML"
    )
    ingest_linked_pdfs: Annotated[bool, BeforeValidator(_parse_bool)] = Field(
        default=True, alias="INGEST_LINKED_PDFS"
    )
    max_pdf_pages: Annotated[int, BeforeValidator(_strip_comment)] = Field(
        default=MAX_PDF_PAGES, ge=1, alias="INGEST_MAX_PDF_PAGES"
    )
    respect_sitemap_lastmod: Annotated[bool, BeforeValidator(_parse_bool)] = Field(
        default=DEFAULT_RESPECT_SITEMAP_LASTMOD, alias="INGEST_RESPECT_SITEMAP_LASTMOD"
    )
    alert_webhook_url: CleanStr = Field(default="", alias="ALERT_WEBHOOK_URL")

    record_file: Path = DEFAULT_RECORD_FILE
    pdf_links_file: Annotated[Path, BeforeValidator(_resolve_pdf_links_path)] = (
        DEFAULT_PDF_LINKS_FILE
    )
    crawl_history_file: Path = DEFAULT_CRAWL_HISTORY_FILE

    @model_validator(mode="after")
    def _finalize_auth_and_paths(self) -> "IngestConfig":
        if not self.opensearch_url:
            raise ValueError("OPENSEARCH_URL is required")
        if self.http_auth is None:
            if not self.opensearch_username or not self.opensearch_password:
                raise ValueError("OPENSEARCH_USERNAME and OPENSEARCH_PASSWORD are required")
            self.http_auth = (self.opensearch_username, self.opensearch_password)
        if raw_rec := os.getenv("VECTORIZED_LINKS_FILE", ""):
            if self.record_file == DEFAULT_RECORD_FILE:
                self.record_file = resolve_repo_path(raw_rec, DEFAULT_RECORD_FILE)
        if raw_pdf := os.getenv("PDF_LINKS_FILE", ""):
            if self.pdf_links_file == DEFAULT_PDF_LINKS_FILE:
                self.pdf_links_file = resolve_repo_path(raw_pdf, DEFAULT_PDF_LINKS_FILE)
        if raw_hist := os.getenv("CRAWL_HISTORY_FILE", ""):
            if self.crawl_history_file == DEFAULT_CRAWL_HISTORY_FILE:
                self.crawl_history_file = resolve_repo_path(raw_hist, DEFAULT_CRAWL_HISTORY_FILE)
        return self


def load_ingest_config(env_file: Path | None = None) -> IngestConfig:
    """Load environment variables from .env and return a validated IngestConfig."""
    load_dotenv(env_file or ENV_FILE)
    return IngestConfig()
