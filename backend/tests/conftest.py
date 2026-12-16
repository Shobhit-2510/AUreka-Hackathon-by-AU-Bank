from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
INGESTION_DIR = BACKEND_DIR / "ingestion"
for path in (str(BACKEND_DIR), str(INGESTION_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

import config  # noqa: E402


def make_test_config(record_file: Path, **overrides) -> config.IngestConfig:
    """Create an isolated IngestConfig for unit tests without touching repo state files."""
    defaults = dict(
        url_batch_size=10,
        fetch_concurrency=2,
        opensearch_url="https://example.es.amazonaws.com",
        http_auth=("user", "pass"),
        record_file=record_file,
        crawl_history_file=record_file.parent / "crawl_history.json",
        delta_refresh=True,
        ingest_linked_pdfs=False,
    )
    defaults.update(overrides)
    return config.IngestConfig(**defaults)
