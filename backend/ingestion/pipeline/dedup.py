from pipeline.models import BatchState


def classify_documents(
    documents: list,
    vectorized_links: dict[str, dict],
    state: BatchState,
    force_reindex: bool,
) -> tuple[list[str], list[str], list]:
    """Separate fetched docs into unchanged URLs, duplicate URLs to deactivate, and changed docs."""
    unchanged_urls: list[str] = []
    duplicate_urls: list[str] = []
    changed_docs = []

    for doc in documents:
        source_url = doc.metadata.get("source", "")
        for pdf_url in doc.metadata.pop("linked_pdf_urls", []) or []:
            if pdf_url not in state.seen_pdfs:
                state.seen_pdfs.add(pdf_url)
                state.discovered_pdfs.append(pdf_url)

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
        if is_canonical_dup or is_hash_dup:
            state.urls_skipped += 1
            if source_url in vectorized_links:
                duplicate_urls.append(source_url)
            continue

        if content_hash:
            state.active_hash_owner[content_hash] = source_url
        state.known_active_urls.add(source_url)
        changed_docs.append(doc)

    return unchanged_urls, duplicate_urls, changed_docs
