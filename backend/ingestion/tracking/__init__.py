"""JSON state tracking, freshness checks, and crawl run history."""

from .crawl_history import (
    get_crawl_failures,
    get_crawl_status,
    record_crawl_run,
    summarize_errors,
)
from .freshness import (
    is_valid_vectorized_entry,
    load_valid_vectorized_links,
    needs_refresh,
)
from .json_store import save_json_atomic
from .link_state import mark_links_checked, mark_pdf_scan_attempted, record_batch
from .pdf_state import (
    load_pdf_links,
    record_discovered_pdfs,
    record_pdf_probe,
    save_pdf_links,
    sync_pdf_batch_results,
)

__all__ = [
    "get_crawl_failures",
    "get_crawl_status",
    "is_valid_vectorized_entry",
    "load_pdf_links",
    "load_valid_vectorized_links",
    "mark_links_checked",
    "mark_pdf_scan_attempted",
    "needs_refresh",
    "record_batch",
    "record_crawl_run",
    "record_discovered_pdfs",
    "record_pdf_probe",
    "save_json_atomic",
    "save_pdf_links",
    "summarize_errors",
    "sync_pdf_batch_results",
]
