from datetime import datetime

from crawler import policy
from pipeline.models import BatchState
from settings.constants import USER_AGENT
from settings.loader import IngestConfig
from settings.rules import MAX_LINKED_PDFS_PER_RUN
from tracking import freshness


def select_urls_to_process(
    allowed_urls: list[str],
    sitemap_lastmods: dict[str, str | None],
    vectorized_links: dict[str, dict],
    cfg: IngestConfig,
    delta_refresh: bool,
    now: datetime,
) -> tuple[list[str], int, int]:
    """Select queued URLs and return (urls_to_process, urls_scanned, prefetched_skipped)."""
    if cfg.force_reindex:
        selected = list(allowed_urls)
    elif delta_refresh:
        selected = [
            url
            for url in allowed_urls
            if freshness.needs_refresh(
                vectorized_links.get(url),
                cfg.refresh_interval_hours,
                now=now,
                sitemap_lastmod=sitemap_lastmods.get(url),
                respect_lastmod=cfg.respect_sitemap_lastmod,
            )
        ]
    else:
        selected = [url for url in allowed_urls if url not in vectorized_links]

    if cfg.max_urls is not None and len(selected) > cfg.max_urls:
        sliced = selected[: cfg.max_urls]
        return sliced, len(sliced), 0
    return selected, len(allowed_urls), len(allowed_urls) - len(selected)


def select_queued_pdfs(
    state: BatchState,
    vectorized_links: dict[str, dict],
    robots_parser,
    cfg: IngestConfig,
    run_now: datetime,
    urls_scanned: int,
) -> list[str]:
    """Return stale or newly discovered PDF URLs bounded by the per-run PDF budget."""
    budget = (
        MAX_LINKED_PDFS_PER_RUN
        if cfg.max_urls is None
        else max(0, min(MAX_LINKED_PDFS_PER_RUN, cfg.max_urls - urls_scanned))
    )
    if not cfg.ingest_linked_pdfs or budget <= 0:
        return []

    tracked_pdfs = [
        u for u, m in vectorized_links.items() if m.get("content_type") == "pdf" and m.get("is_active", True)
    ]
    allowed_pdfs = policy.filter_allowed_urls(
        [*state.discovered_pdfs, *tracked_pdfs], robots_parser=robots_parser, user_agent=USER_AGENT
    )
    return [
        u
        for u in allowed_pdfs
        if cfg.force_reindex
        or freshness.needs_refresh(
            vectorized_links.get(u), cfg.refresh_interval_hours, now=run_now, respect_lastmod=False
        )
    ][:budget]
