from pathlib import Path
import sys

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from ingestion import config  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate_test_database(monkeypatch):
    """Ensure unit tests use isolated tmp_path SQLite rather than .env DATABASE_URL."""
    monkeypatch.setenv("DATABASE_URL", "")


def make_test_config(record_file: Path, **overrides) -> config.IngestConfig:
    """Create an isolated IngestConfig for unit tests without touching repo state files."""
    defaults = dict(
        url_batch_size=10,
        fetch_concurrency=2,
        opensearch_url="https://example.es.amazonaws.com",
        http_auth=("user", "pass"),
        record_file=record_file,
        pdf_links_file=record_file.parent / "pdf_links.json",
        crawl_history_file=record_file.parent / "crawl_history.json",
        delta_refresh=True,
        ingest_html=True,
        embed_html=True,
        ingest_linked_pdfs=False,
    )
    defaults.update(overrides)
    return config.IngestConfig(**defaults)
