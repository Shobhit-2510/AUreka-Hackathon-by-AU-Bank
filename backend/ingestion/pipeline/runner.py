from dataclasses import asdict
from datetime import datetime
import json
from pathlib import Path
import tempfile

from ingestion.config import IngestConfig, ROBOTS_URL, USER_AGENT, load_ingest_config
from ingestion.crawler import batch_loader, policy, sitemap
from ingestion.indexing import chunker
from ingestion.pipeline import batch_runner, stale_cleanup, url_planner
from ingestion.pipeline.models import IngestRunSummary, build_batch_state
from ingestion.tracking import alerter, crawl_history, freshness, pdf_state


def _run_pdf_task(
    cfg: IngestConfig,
    vectorized_links: dict[str, dict],
    pdf_links: dict[str, dict],
    robots_parser,
    splitter,
    state,
    run_now: datetime,
    queued_html_urls: int,
) -> int:
    """Task 2: probe PDF page counts, skip >max_pdf_pages, sort ascending, and index PDFs."""
    budget = url_planner.compute_pdf_budget(cfg, queued_html_urls)
    if budget <= 0:
        return 0

    candidate_pdfs = url_planner.collect_candidate_pdf_urls(
        state, pdf_links, vectorized_links, robots_parser
    )
    if not candidate_pdfs:
        return 0

    probe_targets = url_planner.select_pdfs_to_probe(
        candidate_pdfs, pdf_links, vectorized_links, cfg, run_now
    )

    with tempfile.TemporaryDirectory(prefix="aureka_pdfs_") as tmp_dir:
        cached_pdf_files: dict[str, Path] = {}
        if probe_targets:
            print(
                f"Task 2a: Probing {len(probe_targets)} PDF(s) for page counts "
                f"(skipping > {cfg.max_pdf_pages} pages)...",
                flush=True,
            )

            def _save_probe_batch(batch_results: dict[str, tuple[int | None, Path | None, str | None]]) -> None:
                checked_at = datetime.now().astimezone().isoformat()
                for pdf_url, (page_count, cached_path, reason) in batch_results.items():
                    pdf_state.record_pdf_probe(
                        pdf_links,
                        pdf_url,
                        page_count=page_count,
                        max_pdf_pages=cfg.max_pdf_pages,
                        checked_at=checked_at,
                        reason=reason,
                    )
                    if cached_path is not None:
                        cached_pdf_files[pdf_url] = cached_path
                pdf_state.save_pdf_links(cfg.pdf_links_file, pdf_links)

            batch_loader.probe_public_pdfs(
                probe_targets,
                fetch_concurrency=cfg.fetch_concurrency,
                cache_dir=Path(tmp_dir),
                user_agent=USER_AGENT,
                robots_parser=robots_parser,
                max_pdf_pages=cfg.max_pdf_pages,
                batch_size=cfg.pdf_batch_size,
                on_batch_probed=_save_probe_batch,
            )

        queued_pdfs = url_planner.select_sorted_queued_pdfs(
            candidate_pdfs, pdf_links, vectorized_links, cfg, run_now, budget
        )
        if not queued_pdfs:
            return 0

        print(
            f"Task 2b: Extracting and indexing {len(queued_pdfs)} PDF(s) sorted by page count...",
            flush=True,
        )
        batch_runner.run_batches(
            cfg,
            queued_pdfs,
            vectorized_links,
            robots_parser,
            splitter or chunker.create_text_splitter(),
            state,
            allow_pdf=True,
            pdf_links=pdf_links,
            cached_pdf_files=cached_pdf_files,
        )
        return len(queued_pdfs)


def run_ingestion(
    cfg: IngestConfig | None = None,
    *,
    refresh_sitemaps: bool | None = None,
    delta_refresh: bool | None = None,
) -> IngestRunSummary:
    """Execute Task 1 (website crawl & PDF discovery) and Task 2 (page-sorted PDF ingestion)."""
    run_now = datetime.now().astimezone()
    started_at = run_now.isoformat()
    cfg = cfg or load_ingest_config()
    use_sitemap_refresh = cfg.refresh_sitemaps if refresh_sitemaps is None else refresh_sitemaps
    use_delta_refresh = cfg.delta_refresh if delta_refresh is None else delta_refresh

    robots_parser = policy.load_robots_parser(ROBOTS_URL, USER_AGENT)
    sitemap_entries: dict[str, str | None] = {}
    allowed_urls: list[str] = []
    if cfg.ingest_html:
        if use_sitemap_refresh:
            sitemap.download_sitemaps()
        sitemap_entries = sitemap.load_sitemap_entries()
        allowed_urls = policy.filter_allowed_urls(
            list(sitemap_entries), robots_parser=robots_parser, user_agent=USER_AGENT
        )
        print(f"Found {len(sitemap_entries)} sitemap URLs; {len(allowed_urls)} allowed public URLs")
    else:
        print("INGEST_HTML=false: skipping Task 1 HTML crawl and running PDF-only ingestion", flush=True)

    vectorized_links = freshness.load_valid_vectorized_links(cfg.record_file, cfg.reset_index)
    pdf_links = pdf_state.load_pdf_links(cfg.pdf_links_file, cfg.reset_index)
    state = build_batch_state(allowed_urls, vectorized_links, sitemap_entries)

    if cfg.ingest_html and cfg.embed_html and (
        disappeared := stale_cleanup.find_disappeared_urls(allowed_urls, vectorized_links, cfg)
    ):
        for url in disappeared:
            state.lsh_index.remove(url)
        state.urls_deactivated += stale_cleanup.deactivate_urls(
            cfg, vectorized_links, disappeared, started_at
        )
        state.known_active_urls.difference_update(disappeared)

    urls_to_process, urls_scanned, state.urls_skipped = url_planner.select_urls_to_process(
        allowed_urls, sitemap_entries, vectorized_links, cfg, use_delta_refresh, run_now
    )
    if cfg.ingest_html:
        print(
            f"Task 1: URLs queued for HTML crawling/PDF discovery: {len(urls_to_process)} "
            f"(already vectorized: {len(vectorized_links)})"
        )

    splitter = chunker.create_text_splitter() if urls_to_process else None
    if urls_to_process:
        batch_runner.run_batches(
            cfg,
            urls_to_process,
            vectorized_links,
            robots_parser,
            splitter,
            state,
            pdf_links=pdf_links,
        )

    urls_scanned += _run_pdf_task(
        cfg, vectorized_links, pdf_links, robots_parser, splitter, state, run_now, len(urls_to_process)
    )

    summary = IngestRunSummary(
        urls_scanned=urls_scanned,
        urls_updated=state.urls_updated,
        urls_skipped=state.urls_skipped,
        urls_failed=state.urls_failed,
        chunks_stored=state.chunks_stored,
        errors=state.errors,
        urls_deactivated=state.urls_deactivated,
        conflicts=state.conflicts,
        started_at=started_at,
        finished_at=datetime.now().astimezone().isoformat(),
    )
    crawl_history.record_crawl_run(cfg.crawl_history_file, asdict(summary))
    if cfg.alert_webhook_url:
        alerts = alerter.evaluate_alerts(crawl_history.get_crawl_status(cfg))
        alerter.dispatch_alerts(cfg.alert_webhook_url, alerts)
    print(f"Ingestion summary: {json.dumps(asdict(summary), ensure_ascii=False)}", flush=True)
    return summary
