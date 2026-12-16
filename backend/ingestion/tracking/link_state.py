from collections import Counter
from datetime import datetime
from pathlib import Path

from langchain_core.documents import Document

from settings.constants import DEFAULT_RECORD_FILE
from settings.rules import TRACKED_META_KEYS
from tracking.json_store import save_json_atomic


def mark_links_checked(
    vectorized_links: dict[str, dict],
    urls: list[str],
    record_file: Path = DEFAULT_RECORD_FILE,
    *,
    is_active: bool = True,
    checked_at: str | None = None,
    persist: bool = True,
    sitemap_lastmods: dict[str, str | None] | None = None,
) -> bool:
    """Update last_checked_at, is_active, and optional sitemap_lastmod for tracked URLs."""
    timestamp = checked_at or datetime.now().astimezone().isoformat()
    changed = False
    for url in urls:
        entry = vectorized_links.get(url)
        if not isinstance(entry, dict):
            continue
        entry["last_checked_at"] = timestamp
        entry["is_active"] = is_active
        if sitemap_lastmods and (lm := sitemap_lastmods.get(url)):
            entry["sitemap_lastmod"] = lm
        changed = True
    if changed and persist:
        save_json_atomic(record_file, vectorized_links)
    return changed


def record_batch(
    vectorized_links: dict[str, dict],
    documents: list[Document],
    chunks: list[Document],
    record_file: Path = DEFAULT_RECORD_FILE,
    checked_at: str | None = None,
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

    for source, chunk_count in chunks_per_url.items():
        char_count, meta = doc_stats.get(source, (0, {}))
        vectorized_links[source] = {
            "vectorized_at": timestamp,
            "last_checked_at": timestamp,
            "is_active": True,
            "chunks": chunk_count,
            "characters": char_count,
            **meta,
        }

    save_json_atomic(record_file, vectorized_links)
