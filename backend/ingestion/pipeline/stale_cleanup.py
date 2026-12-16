from ingestion.config import IngestConfig
from ingestion.indexing import cleanup
from ingestion.tracking import link_state


def deactivate_urls(
    cfg: IngestConfig,
    vectorized_links: dict[str, dict],
    urls: list[str],
    checked_at: str,
) -> int:
    """Mark stale/disappeared URLs inactive in OpenSearch and vectorized_links.json."""
    if not urls:
        return 0
    cleanup.mark_or_delete_url_chunks(cfg, urls, delete=False, deactivated_at=checked_at)
    link_state.mark_links_checked(
        vectorized_links, urls, cfg.record_file, is_active=False, checked_at=checked_at
    )
    return len(urls)


def find_disappeared_urls(
    allowed_urls: list[str],
    vectorized_links: dict[str, dict],
    cfg: IngestConfig,
) -> list[str]:
    """Return active non-PDF tracked URLs that disappeared from a full sitemap scan."""
    if (cfg.max_urls is not None and cfg.max_urls < len(allowed_urls)) or cfg.reset_index:
        return []
    allowed_set = set(allowed_urls)
    return [
        url
        for url, meta in vectorized_links.items()
        if meta.get("is_active", True) and meta.get("content_type") != "pdf" and url not in allowed_set
    ]
