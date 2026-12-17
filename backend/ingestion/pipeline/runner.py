from dataclasses import asdict
from datetime import datetime
import json

from ingestion.config import IngestConfig, ROBOTS_URL, USER_AGENT, load_ingest_config
from ingestion.crawler import policy, sitemap
from ingestion.indexing import chunker
from ingestion.pipeline import batch_runner, stale_cleanup, url_planner
from ingestion.pipeline.models import IngestRunSummary, build_batch_state
from ingestion.tracking import alerter, crawl_history, freshness


def run_ingestion(
    cfg: IngestConfig | None = None,
    *,
    refresh_sitemaps: bool | None = None,
    delta_refresh: bool | None = None,
) -> IngestRunSummary:
    """Execute public au.bank.in crawl, dedup, PDF extraction, stale cleanup, and indexing."""
    run_now = datetime.now().astimezone()
    started_at = run_now.isoformat()
    cfg = cfg or load_ingest_config()
    use_sitemap_refresh = cfg.refresh_sitemaps if refresh_sitemaps is None else refresh_sitemaps
    use_delta_refresh = cfg.delta_refresh if delta_refresh is None else delta_refresh

    if use_sitemap_refresh:
        sitemap.download_sitemaps()

    sitemap_entries = sitemap.load_sitemap_entries()
    robots_parser = policy.load_robots_parser(ROBOTS_URL, USER_AGENT)
    allowed_urls = policy.filter_allowed_urls(
        list(sitemap_entries), robots_parser=robots_parser, user_agent=USER_AGENT
    )
    print(f"Found {len(sitemap_entries)} sitemap URLs; {len(allowed_urls)} allowed public URLs")

    vectorized_links = freshness.load_valid_vectorized_links(cfg.record_file, cfg.reset_index)
    state = build_batch_state(allowed_urls, vectorized_links, sitemap_entries)

    if disappeared := stale_cleanup.find_disappeared_urls(allowed_urls, vectorized_links, cfg):
        for url in disappeared:
            state.lsh_index.remove(url)
        state.urls_deactivated += stale_cleanup.deactivate_urls(
            cfg, vectorized_links, disappeared, started_at
        )
        state.known_active_urls.difference_update(disappeared)

    urls_to_process, urls_scanned, state.urls_skipped = url_planner.select_urls_to_process(
        allowed_urls, sitemap_entries, vectorized_links, cfg, use_delta_refresh, run_now
    )
    print(
        f"URLs queued for crawling: {len(urls_to_process)} "
        f"(already vectorized: {len(vectorized_links)})"
    )

    splitter = chunker.create_text_splitter() if urls_to_process else None
    if urls_to_process:
        batch_runner.run_batches(cfg, urls_to_process, vectorized_links, robots_parser, splitter, state)

    queued_pdfs = url_planner.select_queued_pdfs(
        state, vectorized_links, robots_parser, cfg, run_now, urls_scanned
    )
    if queued_pdfs:
        urls_scanned += len(queued_pdfs)
        batch_runner.run_batches(
            cfg,
            queued_pdfs,
            vectorized_links,
            robots_parser,
            splitter or chunker.create_text_splitter(),
            state,
            allow_pdf=True,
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
