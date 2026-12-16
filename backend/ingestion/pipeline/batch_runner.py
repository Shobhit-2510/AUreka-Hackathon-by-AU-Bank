from datetime import datetime

from ingestion.config import IngestConfig, STALE_HTTP_REASONS, USER_AGENT
from ingestion.crawler import batch_loader
from ingestion.pipeline import chunk_indexer, dedup, stale_cleanup
from ingestion.pipeline.models import BatchState
from ingestion.tracking import json_store, link_state


def process_batch(
    cfg: IngestConfig,
    url_batch: list[str],
    vectorized_links: dict[str, dict],
    robots_parser,
    splitter,
    state: BatchState,
    *,
    allow_pdf: bool = False,
) -> None:
    """Fetch, deduplicate, clean up stale entries, and embed/index changed documents for one batch."""
    batch_ts = datetime.now().astimezone().isoformat()
    documents, skipped = batch_loader.load_public_documents(
        url_batch,
        fetch_concurrency=cfg.fetch_concurrency,
        user_agent=USER_AGENT,
        robots_parser=robots_parser,
        allow_pdf=allow_pdf,
        collect_pdf_links=cfg.ingest_linked_pdfs and not allow_pdf,
    )

    stale_urls: list[str] = []
    for skipped_url, reason in skipped.items():
        print(f"Skipped {skipped_url}: {reason}", flush=True)
        state.urls_failed += 1
        state.errors.append({"url": skipped_url, "reason": reason})
        if reason in STALE_HTTP_REASONS and skipped_url in vectorized_links:
            stale_urls.append(skipped_url)

    unchanged_urls, duplicate_urls, changed_docs = dedup.classify_documents(
        documents, vectorized_links, state, cfg.force_reindex, checked_at=batch_ts
    )
    stale_urls.extend(duplicate_urls)
    for stale_url in stale_urls:
        state.lsh_index.remove(stale_url)
    state.urls_deactivated += stale_cleanup.deactivate_urls(cfg, vectorized_links, stale_urls, batch_ts)

    checked_dirty = link_state.mark_links_checked(
        vectorized_links,
        unchanged_urls,
        cfg.record_file,
        checked_at=batch_ts,
        persist=False,
        sitemap_lastmods=state.sitemap_lastmods,
    )
    state.urls_skipped += len(unchanged_urls)

    indexed = bool(changed_docs) and chunk_indexer.index_changed_docs(
        cfg, changed_docs, vectorized_links, splitter, state, batch_ts
    )
    if not indexed and checked_dirty:
        json_store.save_json_atomic(cfg.record_file, vectorized_links)


def run_batches(
    cfg: IngestConfig,
    urls: list[str],
    vectorized_links: dict[str, dict],
    robots_parser,
    splitter,
    state: BatchState,
    *,
    allow_pdf: bool = False,
) -> None:
    """Execute process_batch sequentially over URL slices of size cfg.url_batch_size."""
    batch_size = cfg.url_batch_size
    batch_count = (len(urls) + batch_size - 1) // batch_size
    for batch_number, start in enumerate(range(0, len(urls), batch_size), start=1):
        url_batch = urls[start : start + batch_size]
        batch_end = start + len(url_batch)
        print(
            f"Fetching batch {batch_number}/{batch_count}: URLs {start + 1}-{batch_end}/{len(urls)}",
            flush=True,
        )
        process_batch(
            cfg, url_batch, vectorized_links, robots_parser, splitter, state, allow_pdf=allow_pdf
        )
        print(f"Processed {batch_end}/{len(urls)} URLs", flush=True)
