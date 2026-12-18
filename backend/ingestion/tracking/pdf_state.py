from pathlib import Path

from ingestion.config import DEFAULT_PDF_LINKS_FILE, DEFAULT_RESET_INDEX, STALE_HTTP_REASONS
from ingestion.tracking.json_store import read_json_dict, save_json_atomic


def _pdf_sort_key(item: tuple[str, dict]) -> tuple[bool, int, str]:
    url, meta = item
    page_count = meta.get("page_count") if isinstance(meta, dict) else None
    has_pages = isinstance(page_count, int) and not isinstance(page_count, bool)
    return (not has_pages, page_count if has_pages else 0, url)


def _new_pdf_entry(discovered_at: str, source_urls: list[str] | None = None) -> dict:
    return {
        "page_count": None,
        "vectorized": False,
        "status": "pending",
        "source_urls": sorted(set(source_urls or ())),
        "discovered_at": discovered_at,
        "last_checked_at": None,
        "vectorized_at": None,
        "chunks": 0,
        "characters": 0,
        "content_sha256": None,
        "reason": None,
    }


def load_pdf_links(
    pdf_links_file: Path = DEFAULT_PDF_LINKS_FILE,
    reset_index: bool = DEFAULT_RESET_INDEX,
) -> dict[str, dict]:
    """Load persisted PDF tracking records from pdf_links.json."""
    if reset_index:
        if pdf_links_file.exists():
            save_json_atomic(pdf_links_file, {})
        return {}
    raw = read_json_dict(pdf_links_file)
    return {u: m for u, m in raw.items() if isinstance(m, dict)}


def save_pdf_links(pdf_links_file: Path, pdf_links: dict[str, dict]) -> None:
    """Persist pdf_links sorted ascending by page_count (unprobed entries last)."""
    ordered = dict(sorted(pdf_links.items(), key=_pdf_sort_key))
    save_json_atomic(pdf_links_file, ordered)


def record_discovered_pdfs(
    pdf_links: dict[str, dict],
    discovered_sources: dict[str, list[str]],
    discovered_at: str,
    *,
    persist_file: Path | None = None,
) -> bool:
    """Insert newly discovered PDF URLs and merge source HTML page references."""
    changed = False
    for pdf_url, sources in discovered_sources.items():
        entry = pdf_links.get(pdf_url)
        if not isinstance(entry, dict):
            pdf_links[pdf_url] = _new_pdf_entry(discovered_at, sources)
            changed = True
            continue
        existing_sources = entry.get("source_urls") or []
        merged = sorted(set(existing_sources) | set(sources))
        if merged != existing_sources:
            entry["source_urls"] = merged
            changed = True

    if changed and persist_file is not None:
        save_pdf_links(persist_file, pdf_links)
    return changed


def record_pdf_probe(
    pdf_links: dict[str, dict],
    url: str,
    *,
    page_count: int | None,
    max_pdf_pages: int,
    checked_at: str,
    reason: str | None = None,
) -> None:
    """Update a PDF entry with probed page_count and skip/failure status."""
    entry = pdf_links.setdefault(url, _new_pdf_entry(checked_at))
    entry["last_checked_at"] = checked_at
    if page_count is not None:
        entry["page_count"] = page_count

    if page_count is not None and page_count > max_pdf_pages:
        entry["status"] = "skipped_too_long"
        entry["vectorized"] = False
        entry["reason"] = reason or f"PDF exceeds max pages ({page_count} > {max_pdf_pages})"
        return

    if reason:
        entry["reason"] = reason
        if entry.get("vectorized") and reason not in STALE_HTTP_REASONS:
            entry["status"] = "vectorized"
        else:
            entry["status"] = "failed"
            entry["vectorized"] = False
        return

    entry["reason"] = None
    if not entry.get("vectorized"):
        entry["status"] = "pending"


def sync_pdf_batch_results(
    pdf_links: dict[str, dict],
    vectorized_links: dict[str, dict],
    *,
    batch_urls: list[str],
    skipped: dict[str, str],
    unchanged_urls: list[str],
    duplicate_urls: list[str],
    changed_docs: list,
    checked_at: str,
    persist_file: Path | None = None,
) -> bool:
    """Synchronize pdf_links status, page_count, and indexing stats after a PDF batch."""
    if not batch_urls:
        return False

    unchanged_set = set(unchanged_urls)
    duplicate_set = set(duplicate_urls)
    docs_by_url = {
        source: doc for doc in changed_docs if (source := doc.metadata.get("source"))
    }

    for url in batch_urls:
        entry = pdf_links.setdefault(url, _new_pdf_entry(checked_at))
        entry["last_checked_at"] = checked_at

        if url in skipped:
            reason = skipped[url]
            entry["reason"] = reason
            if "exceeds max pages" in reason:
                entry["status"] = "skipped_too_long"
                entry["vectorized"] = False
            elif entry.get("vectorized") and reason not in STALE_HTTP_REASONS:
                entry["status"] = "vectorized"
            else:
                entry["status"] = "failed"
                entry["vectorized"] = False
            continue

        if url in unchanged_set:
            vec_meta = vectorized_links.get(url) or {}
            entry["vectorized"] = bool(vec_meta.get("is_active", True))
            entry["status"] = "vectorized" if entry["vectorized"] else "pending"
            entry["reason"] = None
            continue

        doc = docs_by_url.get(url)
        if doc is None or url in duplicate_set:
            entry["status"] = "skipped_duplicate"
            entry["vectorized"] = False
            entry["reason"] = "duplicate or near-duplicate content"
            continue

        if isinstance(page_count := doc.metadata.get("page_count"), int):
            entry["page_count"] = page_count

        vec_meta = vectorized_links.get(url)
        if isinstance(vec_meta, dict) and vec_meta.get("is_active", True):
            entry["vectorized"] = True
            entry["status"] = "vectorized"
            entry["vectorized_at"] = vec_meta.get("vectorized_at") or checked_at
            entry["chunks"] = int(vec_meta.get("chunks", 0) or 0)
            entry["characters"] = int(vec_meta.get("characters", 0) or 0)
            entry["content_sha256"] = vec_meta.get("content_sha256")
            entry["reason"] = None
        else:
            entry["vectorized"] = False
            entry["status"] = "failed"
            entry["reason"] = "no indexable chunks produced"

    if persist_file is not None:
        save_pdf_links(persist_file, pdf_links)
    return True
