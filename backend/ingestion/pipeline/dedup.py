from datetime import datetime

from ingestion.pipeline import conflict_detector, minhash_lsh
from ingestion.pipeline.models import BatchState


def collect_linked_pdfs(documents: list, state: BatchState) -> None:
    """Extract linked_pdf_urls from fetched HTML Documents into BatchState."""
    for doc in documents:
        source_url = doc.metadata.get("source", "")
        for pdf_url in doc.metadata.pop("linked_pdf_urls", []) or []:
            sources = state.discovered_pdf_sources.setdefault(pdf_url, [])
            if source_url and source_url not in sources:
                sources.append(source_url)
            if pdf_url not in state.seen_pdfs:
                state.seen_pdfs.add(pdf_url)
                state.discovered_pdfs.append(pdf_url)


def classify_documents(
    documents: list,
    vectorized_links: dict[str, dict],
    state: BatchState,
    force_reindex: bool,
    *,
    checked_at: str | None = None,
) -> tuple[list[str], list[str], list]:
    """Separate fetched docs into unchanged, duplicate/near-duplicate, and changed docs."""
    unchanged_urls: list[str] = []
    duplicate_urls: list[str] = []
    changed_docs = []
    ts = checked_at or datetime.now().astimezone().isoformat()

    collect_linked_pdfs(documents, state)
    for doc in documents:
        source_url = doc.metadata.get("source", "")

        if lastmod := state.sitemap_lastmods.get(source_url):
            doc.metadata["sitemap_lastmod"] = lastmod

        canonical_url = doc.metadata.get("canonical_url")
        canonical_norm = canonical_url.rstrip("/") if canonical_url else None
        is_canonical_dup = (
            bool(canonical_norm)
            and canonical_norm != source_url.rstrip("/")
            and canonical_norm in state.known_norm_urls
        )

        content_hash = doc.metadata.get("content_sha256")
        existing = vectorized_links.get(source_url)
        if (
            not is_canonical_dup
            and not force_reindex
            and existing is not None
            and existing.get("is_active", True)
            and bool(content_hash)
            and existing.get("content_sha256") == content_hash
        ):
            unchanged_urls.append(source_url)
            continue

        owner = state.active_hash_owner.get(content_hash) if content_hash else None
        is_hash_dup = (
            not force_reindex
            and bool(owner)
            and owner != source_url
            and (owner in state.known_active_urls or owner in state.seen_pdfs)
        )

        sig = minhash_lsh.compute_minhash(doc.page_content or "")
        near_owner = (
            None
            if force_reindex or is_canonical_dup or is_hash_dup or not sig
            else state.lsh_index.query_near_duplicate(source_url, sig, state.known_active_urls)
        )
        is_near_dup = bool(near_owner)

        if is_canonical_dup or is_hash_dup or is_near_dup:
            state.urls_skipped += 1
            state.lsh_index.remove(source_url)
            if source_url in vectorized_links:
                duplicate_urls.append(source_url)
            continue

        if sig:
            doc.metadata["minhash_sig"] = sig
            state.lsh_index.add(source_url, sig)
        if content_hash:
            state.active_hash_owner[content_hash] = source_url
        state.known_active_urls.add(source_url)

        conflicts = conflict_detector.detect_document_conflicts(
            doc, vectorized_links, state.known_active_urls, ts
        )
        for conflict in conflicts:
            print(
                f"Content conflict detected: {conflict['url']} vs {conflict['conflicting_url']} "
                f"({conflict['title']})",
                flush=True,
            )
            state.conflicts.append(conflict)

        changed_docs.append(doc)

    return unchanged_urls, duplicate_urls, changed_docs
