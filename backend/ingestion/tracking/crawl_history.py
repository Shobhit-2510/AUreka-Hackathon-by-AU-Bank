from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from db.repositories import (
    insert_crawl_run,
    load_all_tracked_urls,
    load_crawl_runs,
    summarize_pdf_counts,
)
from ingestion.config import IngestConfig, MAX_CRAWL_HISTORY
from ingestion.tracking.alerter import evaluate_alerts
from ingestion.tracking.freshness import is_valid_vectorized_entry
from ingestion.tracking.json_store import parse_iso_datetime


def _is_run_successful(summary_dict: dict) -> bool:
    errors = summary_dict.get("errors") or []
    pipeline_failed = any(err.get("url") == "__pipeline__" for err in errors)
    return not pipeline_failed and (
        summary_dict.get("urls_updated", 0) > 0
        or summary_dict.get("urls_skipped", 0) > 0
        or (summary_dict.get("urls_scanned", 0) == 0 and not errors)
    )


def _is_run_failed(run: dict) -> bool:
    errors = run.get("errors") or []
    if any(err.get("url") == "__pipeline__" for err in errors):
        return True
    return int(run.get("urls_failed", 0) or 0) > 0


def _compute_duration_seconds(started_at: object, finished_at: object) -> float | None:
    if not isinstance(started_at, str) or not isinstance(finished_at, str):
        return None
    start_dt = parse_iso_datetime(started_at)
    end_dt = parse_iso_datetime(finished_at, fallback_tz=start_dt.tzinfo if start_dt else None)
    if start_dt is None or end_dt is None:
        return None
    return round(max(0.0, (end_dt - start_dt).total_seconds()), 2)


def summarize_errors(errors: list[dict], *, sample_size: int = 10) -> dict:
    """Group crawl errors by reason and return a bounded diagnostic preview."""
    counts: Counter[str] = Counter()
    pipeline_error: str | None = None
    for err in errors:
        if not isinstance(err, dict):
            continue
        reason = str(err.get("reason") or "unknown")
        counts[reason] += 1
        if err.get("url") == "__pipeline__" and pipeline_error is None:
            pipeline_error = reason
    by_reason = dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))
    return {
        "total": len(errors),
        "by_reason": by_reason,
        "pipeline_error": pipeline_error,
        "sample": list(errors[:sample_size]),
    }


def _summarize_run(run: dict, *, include_errors: bool = True) -> dict:
    summary = dict(run)
    errors = summary.get("errors") or []
    summary["duration_seconds"] = _compute_duration_seconds(
        summary.get("started_at"), summary.get("finished_at")
    )
    summary["error_summary"] = summarize_errors(errors)
    if not include_errors:
        summary.pop("errors", None)
    return summary


def _summarize_pdf_stats(pdf_links_file: Path) -> dict[str, int]:
    return summarize_pdf_counts(state_dir=pdf_links_file.parent)


def record_crawl_run(
    history_file: Path,
    summary_dict: dict,
    max_entries: int = MAX_CRAWL_HISTORY,
) -> dict:
    """Persist structured crawl run history to SQL."""
    state_dir = history_file.parent
    insert_crawl_run(
        summary_dict,
        is_successful=_is_run_successful(summary_dict),
        max_entries=max_entries,
        state_dir=state_dir,
    )
    last_ok, runs = load_crawl_runs(limit=max_entries, state_dir=state_dir)
    return {"last_successful_at": last_ok, "runs": runs}


def get_crawl_status(
    cfg: IngestConfig,
    *,
    is_running: bool = False,
    include_errors: bool = True,
) -> dict:
    """Summarize tracked index counts, last successful crawl, staleness, and recent failures."""
    state_dir = cfg.record_file.parent
    links = {
        u: m
        for u, m in load_all_tracked_urls(state_dir=state_dir).items()
        if is_valid_vectorized_entry(m)
    }
    active_urls = sum(1 for meta in links.values() if meta.get("is_active", True))
    last_ok, runs = load_crawl_runs(state_dir=cfg.crawl_history_file.parent)

    now = datetime.now().astimezone()
    last_dt = parse_iso_datetime(last_ok, fallback_tz=now.tzinfo)
    is_stale = last_dt is None or (now - last_dt) >= timedelta(hours=cfg.refresh_interval_hours)

    raw_latest = runs[0] if runs else None
    latest_run = _summarize_run(raw_latest, include_errors=include_errors) if raw_latest else None
    active_conflicts = (raw_latest or {}).get("conflicts") or []

    last_successful_run = next(
        (_summarize_run(r, include_errors=False) for r in runs if _is_run_successful(r)),
        None,
    )
    last_failed_at = next(
        (r.get("finished_at") or r.get("started_at") for r in runs if _is_run_failed(r)),
        None,
    )
    consecutive_failures = 0
    for run in runs:
        if _is_run_failed(run) and not _is_run_successful(run):
            consecutive_failures += 1
        else:
            break

    snapshot = {
        "is_running": is_running,
        "last_successful_at": last_ok,
        "last_successful_run": last_successful_run,
        "last_attempted_at": (raw_latest or {}).get("finished_at") or (raw_latest or {}).get("started_at"),
        "last_failed_at": last_failed_at,
        "consecutive_failures": consecutive_failures,
        "is_stale": is_stale,
        "refresh_interval_hours": cfg.refresh_interval_hours,
        "total_tracked_urls": len(links),
        "active_urls": active_urls,
        "inactive_urls": len(links) - active_urls,
        "pdf_stats": _summarize_pdf_stats(cfg.pdf_links_file),
        "active_conflicts": active_conflicts,
        "conflict_count": len(active_conflicts),
        "latest_failure_summary": summarize_errors((raw_latest or {}).get("errors") or []),
        "latest_run": latest_run,
        "recent_runs": [_summarize_run(r, include_errors=False) for r in runs[:5]],
    }
    snapshot["alerts"] = evaluate_alerts(snapshot)
    return snapshot


def get_crawl_failures(
    cfg: IngestConfig,
    *,
    run_index: int = 0,
    reason: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict:
    """Return grouped failure counts and paginated failed URLs from recent crawl runs."""
    _, runs = load_crawl_runs(state_dir=cfg.crawl_history_file.parent)

    last_failed_at = next(
        (r.get("finished_at") or r.get("started_at") for r in runs if _is_run_failed(r)),
        None,
    )
    consecutive_failures = 0
    for run in runs:
        if _is_run_failed(run) and not _is_run_successful(run):
            consecutive_failures += 1
        else:
            break

    if not runs or (run_index >= 0 and run_index >= len(runs)):
        return {
            "run_index": run_index,
            "run_started_at": None,
            "run_finished_at": None,
            "last_failed_at": last_failed_at,
            "consecutive_failures": consecutive_failures,
            "failure_breakdown": {},
            "total_failures": 0,
            "returned": 0,
            "limit": limit,
            "offset": offset,
            "failures": [],
        }

    target_runs = runs if run_index < 0 else [runs[run_index]]
    all_failures: list[dict] = []
    for run in target_runs:
        finished_at = run.get("finished_at") or run.get("started_at")
        for err in run.get("errors") or []:
            if not isinstance(err, dict):
                continue
            err_reason = str(err.get("reason") or "unknown")
            if reason and reason.lower() not in err_reason.lower():
                continue
            all_failures.append(
                {
                    "url": str(err.get("url") or ""),
                    "reason": err_reason,
                    "run_finished_at": finished_at,
                }
            )

    summary = summarize_errors(all_failures, sample_size=0)
    page = all_failures[offset : offset + limit]
    primary_run = target_runs[0]
    return {
        "run_index": run_index,
        "run_started_at": primary_run.get("started_at"),
        "run_finished_at": primary_run.get("finished_at"),
        "last_failed_at": last_failed_at,
        "consecutive_failures": consecutive_failures,
        "failure_breakdown": summary["by_reason"],
        "total_failures": len(all_failures),
        "returned": len(page),
        "limit": limit,
        "offset": offset,
        "failures": page,
    }
