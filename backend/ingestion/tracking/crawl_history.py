from datetime import datetime, timedelta
from pathlib import Path

from ingestion.config import IngestConfig, MAX_CRAWL_HISTORY
from ingestion.tracking.alerter import evaluate_alerts
from ingestion.tracking.freshness import is_valid_vectorized_entry
from ingestion.tracking.json_store import parse_iso_datetime, read_json_dict, save_json_atomic


def record_crawl_run(
    history_file: Path,
    summary_dict: dict,
    max_entries: int = MAX_CRAWL_HISTORY,
) -> dict:
    """Persist structured crawl run history and last_successful_at atomically."""
    history = read_json_dict(history_file)
    runs = [summary_dict, *history.get("runs", [])][:max_entries]

    errors = summary_dict.get("errors") or []
    pipeline_failed = any(err.get("url") == "__pipeline__" for err in errors)
    succeeded = not pipeline_failed and (
        summary_dict.get("urls_updated", 0) > 0
        or summary_dict.get("urls_skipped", 0) > 0
        or (summary_dict.get("urls_scanned", 0) == 0 and not errors)
    )

    updated = {
        "last_successful_at": summary_dict.get("finished_at")
        if succeeded
        else history.get("last_successful_at"),
        "runs": runs,
    }
    save_json_atomic(history_file, updated)
    return updated


def get_crawl_status(cfg: IngestConfig, *, is_running: bool = False) -> dict:
    """Summarize tracked index counts, last successful crawl, staleness, and recent failures."""
    links = {u: m for u, m in read_json_dict(cfg.record_file).items() if is_valid_vectorized_entry(m)}
    active_urls = sum(1 for meta in links.values() if meta.get("is_active", True))
    history = read_json_dict(cfg.crawl_history_file)
    last_ok = history.get("last_successful_at")
    runs = history.get("runs", [])

    now = datetime.now().astimezone()
    last_dt = parse_iso_datetime(last_ok, fallback_tz=now.tzinfo)
    is_stale = last_dt is None or (now - last_dt) >= timedelta(hours=cfg.refresh_interval_hours)

    latest_run = runs[0] if runs else None
    active_conflicts = (latest_run or {}).get("conflicts") or []
    snapshot = {
        "is_running": is_running,
        "last_successful_at": last_ok,
        "is_stale": is_stale,
        "refresh_interval_hours": cfg.refresh_interval_hours,
        "total_tracked_urls": len(links),
        "active_urls": active_urls,
        "inactive_urls": len(links) - active_urls,
        "active_conflicts": active_conflicts,
        "conflict_count": len(active_conflicts),
        "latest_run": latest_run,
        "recent_runs": runs[:5],
    }
    snapshot["alerts"] = evaluate_alerts(snapshot)
    return snapshot
