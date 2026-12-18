from datetime import datetime

from ingestion.config import IngestConfig, MAX_LINKED_PDFS_PER_RUN, USER_AGENT
from ingestion.crawler import policy
from ingestion.pipeline.models import BatchState
from ingestion.tracking import freshness


def _needs_pdf_link_scan(entry: dict | None, cfg: IngestConfig) -> bool:
    """Return True if an active HTML entry has not yet been scanned for linked PDFs."""
    return (
        cfg.ingest_linked_pdfs
        and isinstance(entry, dict)
        and entry.get("is_active", True)
        and entry.get("content_type", "html") != "pdf"
        and not entry.get("pdf_links_scanned_at")
    )


def select_urls_to_process(
    allowed_urls: list[str],
    sitemap_lastmods: dict[str, str | None],
    vectorized_links: dict[str, dict],
    cfg: IngestConfig,
    delta_refresh: bool,
    now: datetime,
) -> tuple[list[str], int, int]:
    """Select queued HTML URLs and return (urls_to_process, urls_scanned, prefetched_skipped)."""
    if not cfg.ingest_html:
        return [], 0, 0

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
            or _needs_pdf_link_scan(vectorized_links.get(url), cfg)
        ]
    else:
        selected = [
            url
            for url in allowed_urls
            if url not in vectorized_links or _needs_pdf_link_scan(vectorized_links.get(url), cfg)
        ]

    if cfg.max_urls is not None and len(selected) > cfg.max_urls:
        sliced = selected[: cfg.max_urls]
        return sliced, len(sliced), 0
    return selected, len(allowed_urls), len(allowed_urls) - len(selected)


def compute_pdf_budget(cfg: IngestConfig, queued_html_urls: int) -> int:
    """Return maximum number of PDFs to vectorize in this run."""
    if not cfg.ingest_linked_pdfs:
        return 0
    if cfg.max_urls is None:
        return MAX_LINKED_PDFS_PER_RUN
    return max(0, min(MAX_LINKED_PDFS_PER_RUN, cfg.max_urls - queued_html_urls))


def collect_candidate_pdf_urls(
    state: BatchState,
    pdf_links: dict[str, dict],
    vectorized_links: dict[str, dict],
    robots_parser,
) -> list[str]:
    """Return deduplicated allowed PDF URLs across newly discovered, tracked, and vectorized entries."""
    tracked_pdfs = [
        u
        for u, m in vectorized_links.items()
        if m.get("content_type") == "pdf" and m.get("is_active", True)
    ]
    return policy.filter_allowed_urls(
        [*state.discovered_pdfs, *pdf_links.keys(), *tracked_pdfs],
        robots_parser=robots_parser,
        user_agent=USER_AGENT,
    )


def _is_pdf_eligible_for_run(
    pdf_entry: dict | None,
    vec_entry: dict | None,
    cfg: IngestConfig,
    run_now: datetime,
) -> bool:
    """Return True if a PDF should be probed/extracted during this run."""
    if cfg.force_reindex:
        return True

    if isinstance(pdf_entry, dict):
        status = pdf_entry.get("status")
        page_count = pdf_entry.get("page_count")
        if (
            status == "skipped_too_long"
            and isinstance(page_count, int)
            and not isinstance(page_count, bool)
            and page_count > cfg.max_pdf_pages
        ):
            return False
        if pdf_entry.get("vectorized") is True:
            return freshness.needs_refresh(
                vec_entry or pdf_entry,
                cfg.refresh_interval_hours,
                now=run_now,
                respect_lastmod=False,
            )
        if status in ("failed", "skipped_duplicate"):
            return freshness.needs_refresh(
                pdf_entry, cfg.refresh_interval_hours, now=run_now, respect_lastmod=False
            )
        return True

    if vec_entry is not None:
        return freshness.needs_refresh(
            vec_entry, cfg.refresh_interval_hours, now=run_now, respect_lastmod=False
        )
    return True


def select_pdfs_to_probe(
    candidate_urls: list[str],
    pdf_links: dict[str, dict],
    vectorized_links: dict[str, dict],
    cfg: IngestConfig,
    run_now: datetime,
) -> list[str]:
    """Return eligible PDFs that need page-count probing (or re-fetching when stale/forced)."""
    targets: list[str] = []
    for url in candidate_urls:
        pdf_entry = pdf_links.get(url)
        vec_entry = vectorized_links.get(url)
        if not _is_pdf_eligible_for_run(pdf_entry, vec_entry, cfg, run_now):
            continue
        page_count = pdf_entry.get("page_count") if isinstance(pdf_entry, dict) else None
        has_pages = isinstance(page_count, int) and not isinstance(page_count, bool)
        if cfg.force_reindex or not has_pages or (
            isinstance(pdf_entry, dict) and pdf_entry.get("vectorized") is True
        ):
            targets.append(url)

    if cfg.max_urls is not None:
        return targets[: max(0, cfg.max_urls)]
    return targets


def select_sorted_queued_pdfs(
    candidate_urls: list[str],
    pdf_links: dict[str, dict],
    vectorized_links: dict[str, dict],
    cfg: IngestConfig,
    run_now: datetime,
    budget: int,
) -> list[str]:
    """Return eligible PDFs (<= max_pdf_pages) sorted ascending by page_count within budget."""
    if budget <= 0:
        return []

    eligible: list[tuple[int, str]] = []
    for url in candidate_urls:
        pdf_entry = pdf_links.get(url)
        vec_entry = vectorized_links.get(url)
        if not _is_pdf_eligible_for_run(pdf_entry, vec_entry, cfg, run_now):
            continue
        page_count = pdf_entry.get("page_count") if isinstance(pdf_entry, dict) else None
        if not isinstance(page_count, int) or isinstance(page_count, bool):
            continue
        if page_count > cfg.max_pdf_pages:
            continue
        eligible.append((page_count, url))

    eligible.sort(key=lambda item: (item[0], item[1]))
    return [url for _pages, url in eligible[:budget]]
