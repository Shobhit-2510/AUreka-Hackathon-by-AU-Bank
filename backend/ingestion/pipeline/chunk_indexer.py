from ingestion.config import IngestConfig
from ingestion.indexing import chunker, cleanup, opensearch_store, uploader
from ingestion.pipeline.models import BatchState
from ingestion.tracking import link_state


def index_changed_docs(
    cfg: IngestConfig,
    changed_docs: list,
    vectorized_links: dict[str, dict],
    splitter,
    state: BatchState,
    batch_ts: str,
) -> bool:
    """Split, embed, replace old chunks, upload, and persist tracking for changed docs."""
    if state.embeddings is None:
        state.embeddings = opensearch_store.create_embeddings()
        state.vectorstore = opensearch_store.prepare_vectorstore(
            cfg, state.embeddings, has_valid_records=bool(vectorized_links)
        )

    reindexed_urls = [
        u for doc in changed_docs if (u := doc.metadata.get("source")) and u in vectorized_links
    ]
    if state.vectorstore is not None and reindexed_urls:
        cleanup.mark_or_delete_url_chunks(cfg, reindexed_urls, delete=True)

    chunks = chunker.assign_chunk_ids(chunker.split_documents_table_aware(changed_docs, splitter))
    for chunk in chunks:
        chunk.metadata.pop("minhash_sig", None)
        chunk.metadata.pop("numeric_claims", None)
        chunk.metadata["is_active"] = True
        chunk.metadata["last_checked_at"] = batch_ts

    if not chunks:
        return False

    print(f"Embedding and indexing {len(chunks)} chunks", flush=True)
    state.vectorstore = uploader.index_chunks(
        state.vectorstore, chunks, state.embeddings, cfg, checked_at=batch_ts
    )
    state.chunks_stored += len(chunks)
    link_state.record_batch(
        vectorized_links,
        changed_docs,
        chunks,
        cfg.record_file,
        checked_at=batch_ts,
        mark_pdf_links_scanned=cfg.ingest_linked_pdfs,
    )
    state.urls_updated += len({u for chunk in chunks if (u := chunk.metadata.get("source"))})
    return True
