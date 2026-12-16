from dataclasses import dataclass, fields
import os
from pathlib import Path

from dotenv import load_dotenv

from settings.constants import (
    DEFAULT_CRAWL_HISTORY_FILE,
    DEFAULT_RECORD_FILE,
    DEFAULT_REFRESH_INTERVAL_HOURS,
    DEFAULT_RESET_INDEX,
    DEFAULT_RESPECT_SITEMAP_LASTMOD,
    DEFAULT_URL_BATCH_SIZE,
    ENV_FILE,
)
from settings.env import env_bool, env_positive_int, env_required, resolve_repo_path


@dataclass(frozen=True, slots=True)
class IngestConfig:
    """Validated runtime configuration for the ingestion and refresh pipeline."""

    opensearch_url: str
    http_auth: tuple[str, str]
    url_batch_size: int = DEFAULT_URL_BATCH_SIZE
    fetch_concurrency: int = 5
    max_urls: int | None = None
    force_reindex: bool = False
    reset_index: bool = DEFAULT_RESET_INDEX
    opensearch_timeout: int = 60
    record_file: Path = DEFAULT_RECORD_FILE
    crawl_history_file: Path = DEFAULT_CRAWL_HISTORY_FILE
    refresh_interval_hours: int = DEFAULT_REFRESH_INTERVAL_HOURS
    refresh_sitemaps: bool = False
    delta_refresh: bool = False
    ingest_linked_pdfs: bool = True
    respect_sitemap_lastmod: bool = DEFAULT_RESPECT_SITEMAP_LASTMOD


_ENV_SPECS = (
    ("url_batch_size", "INGEST_URL_BATCH_SIZE", env_positive_int),
    ("fetch_concurrency", "INGEST_FETCH_CONCURRENCY", env_positive_int),
    ("max_urls", "INGEST_MAX_URLS", env_positive_int),
    ("force_reindex", "INGEST_FORCE_REINDEX", env_bool),
    ("reset_index", "INGEST_RESET_INDEX", env_bool),
    ("opensearch_timeout", "OPENSEARCH_TIMEOUT", env_positive_int),
    ("refresh_interval_hours", "REFRESH_INTERVAL_HOURS", env_positive_int),
    ("refresh_sitemaps", "INGEST_REFRESH_SITEMAPS", env_bool),
    ("delta_refresh", "INGEST_DELTA_REFRESH", env_bool),
    ("ingest_linked_pdfs", "INGEST_LINKED_PDFS", env_bool),
    ("respect_sitemap_lastmod", "INGEST_RESPECT_SITEMAP_LASTMOD", env_bool),
)


def load_ingest_config(env_file: Path | None = None) -> IngestConfig:
    """Load environment variables from .env and return a validated IngestConfig."""
    load_dotenv(env_file or ENV_FILE)
    field_defaults = {f.name: f.default for f in fields(IngestConfig)}
    parsed_fields = {
        field_name: parser(env_name, field_defaults[field_name])
        for field_name, env_name, parser in _ENV_SPECS
    }
    return IngestConfig(
        opensearch_url=env_required("OPENSEARCH_URL"),
        http_auth=(env_required("OPENSEARCH_USERNAME"), env_required("OPENSEARCH_PASSWORD")),
        record_file=resolve_repo_path(os.getenv("VECTORIZED_LINKS_FILE", ""), DEFAULT_RECORD_FILE),
        crawl_history_file=resolve_repo_path(
            os.getenv("CRAWL_HISTORY_FILE", ""), DEFAULT_CRAWL_HISTORY_FILE
        ),
        **parsed_fields,
    )
