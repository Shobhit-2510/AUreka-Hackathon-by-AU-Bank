from collections import Counter
from datetime import datetime
from pathlib import Path

from langchain_core.documents import Document

from db.repositories import upsert_tracked_urls
from ingestion.config import DEFAULT_RECORD_FILE, TRACKED_META_KEYS


def mark_links_checked(
    vectorized_links: dict[str, dict],
    urls: list[str],
    record_file: Path = DEFAULT_RECORD_FILE,
    *,
    is_active: bool = True,
    checked_at: str | None = None,
    persist: bool = True,
    sitemap_lastmods: dict[str, str | None] | None = None,
    mark_pdf_links_scanned: bool = False,
) -> bool:
    """Update last_checked_at, is_active, and optional sitemap_lastmod for tracked URLs."""
    timestamp = checked_at or datetime.now().astimezone().isoformat()
    changed_entries: dict[str, dict] = {}
    for url in urls:
        entry = vectorized_links.get(url)
        if not isinstance(entry, dict):
            continue
        entry["last_checked_at"] = timestamp
        entry["is_active"] = is_active
        if mark_pdf_links_scanned:
            entry["pdf_links_scanned_at"] = timestamp
        if sitemap_lastmods and (lm := sitemap_lastmods.get(url)):
            entry["sitemap_lastmod"] = lm
        changed_entries[url] = entry
    if changed_entries and persist:
        upsert_tracked_urls(changed_entries, state_dir=record_file.parent)
    return bool(changed_entries)


def mark_pdf_scan_attempted(
    vectorized_links: dict[str, dict],
    urls: list[str],
    record_file: Path = DEFAULT_RECORD_FILE,
    *,
    attempted_at: str | None = None,
    persist: bool = True,
) -> bool:
    """Record pdf_links_scanned_at for existing HTML entries whose fetch failed transiently."""
    timestamp = attempted_at or datetime.now().astimezone().isoformat()
    changed_entries: dict[str, dict] = {}
    for url in urls:
        entry = vectorized_links.get(url)
        if not isinstance(entry, dict) or not entry.get("is_active", True):
            continue
        entry["pdf_links_scanned_at"] = timestamp
        changed_entries[url] = entry
    if changed_entries and persist:
        upsert_tracked_urls(changed_entries, state_dir=record_file.parent)
    return bool(changed_entries)


def record_batch(
    vectorized_links: dict[str, dict],
    documents: list[Document],
    chunks: list[Document],
    record_file: Path = DEFAULT_RECORD_FILE,
    checked_at: str | None = None,
    *,
    mark_pdf_links_scanned: bool = False,
) -> None:
    """Update and atomically persist timestamped metadata for a batch of indexed chunks."""
    timestamp = checked_at or datetime.now().astimezone().isoformat()
    chunks_per_url = Counter(c.metadata.get("source") for c in chunks if c.metadata.get("source"))

    doc_stats: dict[str, tuple[int, dict[str, object]]] = {}
    for doc in documents:
        if not (source := doc.metadata.get("source")):
            continue
        prev_chars, prev_meta = doc_stats.get(source, (0, {}))
        meta = prev_meta or {k: doc.metadata[k] for k in TRACKED_META_KEYS if k in doc.metadata}
        doc_stats[source] = (prev_chars + len(doc.page_content or ""), meta)

    changed_entries: dict[str, dict] = {}
    for source, chunk_count in chunks_per_url.items():
        char_count, meta = doc_stats.get(source, (0, {}))
        entry = {
            "vectorized_at": timestamp,
            "last_checked_at": timestamp,
            "is_active": True,
            "chunks": chunk_count,
            "characters": char_count,
            **meta,
        }
        if mark_pdf_links_scanned and meta.get("content_type") != "pdf":
            entry["pdf_links_scanned_at"] = timestamp
        vectorized_links[source] = entry
        changed_entries[source] = entry

    if changed_entries:
        upsert_tracked_urls(changed_entries, state_dir=record_file.parent)
