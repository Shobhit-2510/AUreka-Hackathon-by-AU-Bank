from datetime import datetime
from pathlib import Path

from db.repositories import upsert_tracked_urls
from ingestion.config import IngestConfig, STALE_HTTP_REASONS, USER_AGENT
from ingestion.crawler import batch_loader
from ingestion.pipeline import chunk_indexer, dedup, stale_cleanup
from ingestion.pipeline.models import BatchState
from ingestion.tracking import link_state, pdf_state


def process_batch(
    cfg: IngestConfig,
    url_batch: list[str],
    vectorized_links: dict[str, dict],
    robots_parser,
    splitter,
    state: BatchState,
    *,
    allow_pdf: bool = False,
    pdf_links: dict[str, dict] | None = None,
    cached_pdf_files: dict[str, Path] | None = None,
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
        cached_pdf_files=cached_pdf_files,
        max_pdf_pages=cfg.max_pdf_pages,
    )

    stale_urls: list[str] = []
    non_stale_existing_urls: list[str] = []
    for skipped_url, reason in skipped.items():
        print(f"Skipped {skipped_url}: {reason}", flush=True)
        state.urls_failed += 1
        state.errors.append({"url": skipped_url, "reason": reason})
        if reason in STALE_HTTP_REASONS and skipped_url in vectorized_links:
            stale_urls.append(skipped_url)
        elif not allow_pdf and skipped_url in vectorized_links:
            non_stale_existing_urls.append(skipped_url)

    if not allow_pdf and not cfg.embed_html:
        dedup.collect_linked_pdfs(documents, state)
        scanned_existing = [
            url
            for url in url_batch
            if url in vectorized_links and url not in stale_urls
        ]
        if scanned_existing:
            link_state.mark_pdf_scan_attempted(
                vectorized_links,
                scanned_existing,
                cfg.record_file,
                attempted_at=batch_ts,
                persist=True,
            )
        state.urls_skipped += len(documents)
        if pdf_links is not None and state.discovered_pdf_sources:
            pdf_state.record_discovered_pdfs(
                pdf_links,
                state.discovered_pdf_sources,
                batch_ts,
                persist_file=cfg.pdf_links_file,
            )
        return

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
        mark_pdf_links_scanned=cfg.ingest_linked_pdfs and not allow_pdf,
    )
    if not allow_pdf and cfg.ingest_linked_pdfs and non_stale_existing_urls:
        checked_dirty = (
            link_state.mark_pdf_scan_attempted(
                vectorized_links,
                non_stale_existing_urls,
                cfg.record_file,
                attempted_at=batch_ts,
                persist=False,
            )
            or checked_dirty
        )
    state.urls_skipped += len(unchanged_urls)

    indexed = bool(changed_docs) and chunk_indexer.index_changed_docs(
        cfg, changed_docs, vectorized_links, splitter, state, batch_ts
    )
    if not indexed and checked_dirty:
        dirty_urls = set(unchanged_urls)
        if not allow_pdf and cfg.ingest_linked_pdfs:
            dirty_urls.update(non_stale_existing_urls)
        dirty_entries = {u: vectorized_links[u] for u in dirty_urls if u in vectorized_links}
        if dirty_entries:
            upsert_tracked_urls(dirty_entries, state_dir=cfg.record_file.parent)

    if pdf_links is not None:
        if not allow_pdf and state.discovered_pdf_sources:
            pdf_state.record_discovered_pdfs(
                pdf_links,
                state.discovered_pdf_sources,
                batch_ts,
                persist_file=cfg.pdf_links_file,
            )
        elif allow_pdf:
            pdf_state.sync_pdf_batch_results(
                pdf_links,
                vectorized_links,
                batch_urls=url_batch,
                skipped=skipped,
                unchanged_urls=unchanged_urls,
                duplicate_urls=duplicate_urls,
                changed_docs=changed_docs,
                checked_at=batch_ts,
                persist_file=cfg.pdf_links_file,
            )


def run_batches(
    cfg: IngestConfig,
    urls: list[str],
    vectorized_links: dict[str, dict],
    robots_parser,
    splitter,
    state: BatchState,
    *,
    allow_pdf: bool = False,
    pdf_links: dict[str, dict] | None = None,
    cached_pdf_files: dict[str, Path] | None = None,
) -> None:
    """Execute process_batch sequentially over URL or PDF slices."""
    batch_size = cfg.pdf_batch_size if allow_pdf else cfg.url_batch_size
    batch_count = (len(urls) + batch_size - 1) // batch_size
    kind_label = "PDFs" if allow_pdf else "URLs"
    action_label = "Processing PDF" if allow_pdf else "Fetching"
    for batch_number, start in enumerate(range(0, len(urls), batch_size), start=1):
        url_batch = urls[start : start + batch_size]
        batch_end = start + len(url_batch)
        print(
            f"{action_label} batch {batch_number}/{batch_count}: {kind_label} {start + 1}-{batch_end}/{len(urls)}",
            flush=True,
        )
        process_batch(
            cfg,
            url_batch,
            vectorized_links,
            robots_parser,
            splitter,
            state,
            allow_pdf=allow_pdf,
            pdf_links=pdf_links,
            cached_pdf_files=cached_pdf_files,
        )
        print(f"Processed {batch_end}/{len(urls)} {kind_label}", flush=True)
