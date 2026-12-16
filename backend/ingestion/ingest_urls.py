from config import ROBOTS_URL, USER_AGENT, load_ingest_config
from link_tracker import load_valid_vectorized_links, record_batch
from read_sitemap import load_sitemap_urls
from vector_indexer import (
    assign_chunk_ids,
    create_embeddings,
    create_text_splitter,
    index_chunks,
    prepare_vectorstore,
)
from web_crawler import filter_allowed_urls, load_public_documents, load_robots_parser


def main() -> None:
    """Run the end-to-end public au.bank.in crawl, chunk, embed, and OpenSearch pipeline."""
    config = load_ingest_config()

    raw_urls = load_sitemap_urls()
    robots_parser = load_robots_parser(ROBOTS_URL, USER_AGENT)
    allowed_urls = filter_allowed_urls(raw_urls, robots_parser=robots_parser, user_agent=USER_AGENT)
    print(f"Found {len(raw_urls)} sitemap URLs; {len(allowed_urls)} allowed public au.bank.in URLs")

    vectorized_links = load_valid_vectorized_links(config.record_file, config.reset_index)
    urls_to_process = (
        allowed_urls
        if config.force_reindex
        else [url for url in allowed_urls if url not in vectorized_links]
    )
    if config.max_urls is not None:
        urls_to_process = urls_to_process[: config.max_urls]

    print(
        f"URLs queued for crawling: {len(urls_to_process)} "
        f"(already vectorized: {len(vectorized_links)})"
    )
    if not urls_to_process:
        print("Nothing to ingest.")
        return

    splitter = create_text_splitter()
    embeddings = create_embeddings()
    vectorstore = prepare_vectorstore(config, embeddings, has_valid_records=bool(vectorized_links))

    stored_chunks = 0
    total_skipped = 0
    batch_size = config.url_batch_size
    batch_count = (len(urls_to_process) + batch_size - 1) // batch_size

    for batch_number, start in enumerate(range(0, len(urls_to_process), batch_size), start=1):
        url_batch = urls_to_process[start : start + batch_size]
        batch_end = start + len(url_batch)
        print(
            f"Fetching batch {batch_number}/{batch_count}: "
            f"URLs {start + 1}-{batch_end}/{len(urls_to_process)}",
            flush=True,
        )

        documents, skipped = load_public_documents(
            url_batch,
            fetch_concurrency=config.fetch_concurrency,
            user_agent=USER_AGENT,
            robots_parser=robots_parser,
        )
        total_skipped += len(skipped)
        for skipped_url, reason in skipped.items():
            print(f"Skipped {skipped_url}: {reason}", flush=True)

        print(f"Fetched {len(documents)} accessible documents; splitting into chunks", flush=True)
        chunks = assign_chunk_ids(splitter.split_documents(documents))
        if chunks:
            print(f"Embedding and indexing {len(chunks)} chunks", flush=True)
            vectorstore = index_chunks(vectorstore, chunks, embeddings, config)
            stored_chunks += len(chunks)
            record_batch(vectorized_links, documents, chunks, config.record_file)

        print(f"Processed {batch_end}/{len(urls_to_process)} URLs", flush=True)

    print(
        f"Stored {stored_chunks} chunks across {len(vectorized_links)} vectorized links "
        f"(skipped {total_skipped} non-accessible URLs)"
    )


if __name__ == "__main__":
    main()
