from datetime import datetime, timedelta
from pathlib import Path

from db.repositories import clear_tracked_urls, delete_tracked_urls, load_all_tracked_urls
from ingestion.config import (
    BLOCKED_TITLE_MARKERS,
    DEFAULT_RECORD_FILE,
    DEFAULT_REFRESH_INTERVAL_HOURS,
    DEFAULT_RESET_INDEX,
    DEFAULT_RESPECT_SITEMAP_LASTMOD,
    MIN_PAGE_CHARS,
)
from ingestion.tracking.json_store import parse_iso_datetime


def is_valid_vectorized_entry(entry: object) -> bool:
    """Return True if a recorded entry represents real crawled page content."""
    if not isinstance(entry, dict):
        return False
    if int(entry.get("chunks", 0) or 0) < 1 or int(entry.get("characters", 0) or 0) < MIN_PAGE_CHARS:
        return False
    title = str(entry.get("title", "") or "").strip().lower()
    return not any(marker in title for marker in BLOCKED_TITLE_MARKERS)


def load_valid_vectorized_links(
    record_file: Path = DEFAULT_RECORD_FILE,
    reset_index: bool = DEFAULT_RESET_INDEX,
) -> dict[str, dict]:
    """Load persisted vectorized URL records from SQL, discarding stale challenge/stub entries."""
    state_dir = record_file.parent
    if reset_index:
        clear_tracked_urls(state_dir=state_dir)
        return {}

    raw_record = load_all_tracked_urls(state_dir=state_dir)
    if not raw_record:
        return {}

    valid_links: dict[str, dict] = {}
    invalid_urls: list[str] = []
    for url, meta in raw_record.items():
        if is_valid_vectorized_entry(meta):
            valid_links[url] = meta
        else:
            invalid_urls.append(url)
    if invalid_urls:
        print(f"Discarded {len(invalid_urls)} invalid/challenge entries from tracked_urls", flush=True)
        delete_tracked_urls(invalid_urls, state_dir=state_dir)
    return valid_links


def needs_refresh(
    entry: dict | None,
    refresh_interval_hours: int = DEFAULT_REFRESH_INTERVAL_HOURS,
    now: datetime | None = None,
    *,
    sitemap_lastmod: str | None = None,
    respect_lastmod: bool = DEFAULT_RESPECT_SITEMAP_LASTMOD,
) -> bool:
    """Return True if a tracked URL needs re-checking (new, inactive, missing hash, or stale)."""
    if not entry or not entry.get("is_active", True) or not entry.get("content_sha256"):
        return True

    current_dt = now or datetime.now().astimezone()
    checked_dt = parse_iso_datetime(
        entry.get("last_checked_at") or entry.get("vectorized_at"), fallback_tz=current_dt.tzinfo
    )
    if checked_dt is None:
        return True

    lastmod_dt = parse_iso_datetime(sitemap_lastmod, fallback_tz=checked_dt.tzinfo)
    if lastmod_dt is not None:
        if lastmod_dt > checked_dt:
            return True
        if respect_lastmod:
            return False

    return (current_dt - checked_dt) >= timedelta(hours=refresh_interval_hours)
