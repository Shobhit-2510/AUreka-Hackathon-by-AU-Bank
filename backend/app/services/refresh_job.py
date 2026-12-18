from dataclasses import asdict
from datetime import datetime
from pathlib import Path
import re
import threading
from uuid import uuid4

from fastapi import BackgroundTasks

from app.core.schemas import RefreshRequest
from db.repositories import (
    get_admin_job as db_get_admin_job,
    list_admin_jobs as db_list_admin_jobs,
    reconcile_orphaned_jobs as db_reconcile_orphaned_jobs,
    upsert_admin_job as db_upsert_admin_job,
)
from ingestion.config import DEFAULT_CRAWL_HISTORY_FILE, load_ingest_config
from ingestion.pipeline import run_ingestion
from ingestion.tracking import (
    alerter,
    get_crawl_failures,
    get_crawl_status,
    record_crawl_run,
)
from ingestion.tracking.json_store import parse_iso_datetime

MAX_ADMIN_JOBS = 50
_CREDENTIAL_IN_URL_RE = re.compile(r"(https?://)([^/@\s]+):([^/@\s]+)@")

refresh_lock = threading.Lock()
_jobs_lock = threading.Lock()
_active_job: dict | None = None


def _sanitize_error_reason(exc: object) -> str:
    return _CREDENTIAL_IN_URL_RE.sub(r"\1***:***@", str(exc))


def _compute_duration(started_at: str | None, finished_at: str | None) -> float | None:
    if not started_at or not finished_at:
        return None
    start_dt = parse_iso_datetime(started_at)
    end_dt = parse_iso_datetime(finished_at, fallback_tz=start_dt.tzinfo if start_dt else None)
    if start_dt is None or end_dt is None:
        return None
    return round(max(0.0, (end_dt - start_dt).total_seconds()), 2)


def _upsert_job(state_dir: Path, record: dict) -> None:
    with _jobs_lock:
        db_upsert_admin_job(record, state_dir=state_dir)


def _get_active_job_snapshot() -> dict | None:
    with _jobs_lock:
        return dict(_active_job) if _active_job is not None else None


def _build_job_parameters(req: RefreshRequest) -> dict:
    params: dict = {
        "refresh_sitemaps": req.refresh_sitemaps,
        "delta_refresh": req.delta_refresh,
    }
    for key in ("max_urls", "force_reindex", "ingest_html", "ingest_linked_pdfs"):
        val = getattr(req, key)
        if val is not None:
            params[key] = val
    return params


def _compact_summary_dict(summary: object) -> dict | None:
    if summary is None:
        return None
    raw = asdict(summary) if hasattr(summary, "__dataclass_fields__") else dict(summary)
    return {
        "urls_scanned": raw.get("urls_scanned", 0),
        "urls_updated": raw.get("urls_updated", 0),
        "urls_skipped": raw.get("urls_skipped", 0),
        "urls_failed": raw.get("urls_failed", 0),
        "chunks_stored": raw.get("chunks_stored", 0),
        "urls_deactivated": raw.get("urls_deactivated", 0),
        "conflict_count": len(raw.get("conflicts") or []),
    }


def run_refresh_job(req: RefreshRequest, job_id: str | None = None) -> None:
    """Execute ingestion in the background and persist job status and failures."""
    global _active_job
    started_at = (_get_active_job_snapshot() or {}).get("started_at") or datetime.now().astimezone().isoformat()
    history_file = DEFAULT_CRAWL_HISTORY_FILE
    webhook_url = ""
    state_dir = history_file.parent
    base_record = _get_active_job_snapshot() or {
        "job_id": job_id or f"refresh_{uuid4().hex[:12]}",
        "status": "running",
        "triggered_by": "admin-api",
        "reason": req.reason,
        "parameters": _build_job_parameters(req),
        "started_at": started_at,
        "finished_at": None,
        "duration_seconds": None,
        "summary": None,
        "error": None,
    }

    try:
        cfg = load_ingest_config()
        history_file = cfg.crawl_history_file
        state_dir = history_file.parent
        webhook_url = cfg.alert_webhook_url
        overrides = {
            k: v
            for k, v in (
                ("max_urls", req.max_urls),
                ("force_reindex", req.force_reindex),
                ("ingest_html", req.ingest_html),
                ("ingest_linked_pdfs", req.ingest_linked_pdfs),
            )
            if v is not None
        }
        if overrides:
            cfg = cfg.model_copy(update=overrides)
        summary = run_ingestion(
            cfg,
            refresh_sitemaps=req.refresh_sitemaps,
            delta_refresh=req.delta_refresh,
        )
        finished_at = datetime.now().astimezone().isoformat()
        compact = _compact_summary_dict(summary)
        has_url_failures = bool(compact and int(compact.get("urls_failed", 0) or 0) > 0)
        base_record.update(
            {
                "status": "completed_with_errors" if has_url_failures else "succeeded",
                "finished_at": finished_at,
                "duration_seconds": _compute_duration(started_at, finished_at),
                "summary": compact,
                "error": None,
            }
        )
        _upsert_job(state_dir, base_record)
    except Exception as exc:
        finished_at = datetime.now().astimezone().isoformat()
        safe_reason = _sanitize_error_reason(exc)
        base_record.update(
            {
                "status": "failed",
                "finished_at": finished_at,
                "duration_seconds": _compute_duration(started_at, finished_at),
                "summary": None,
                "error": safe_reason,
            }
        )
        _upsert_job(state_dir, base_record)
        record_crawl_run(
            history_file,
            {
                "urls_scanned": 0,
                "urls_updated": 0,
                "urls_skipped": 0,
                "urls_failed": 1,
                "chunks_stored": 0,
                "errors": [{"url": "__pipeline__", "reason": safe_reason}],
                "urls_deactivated": 0,
                "conflicts": [],
                "started_at": started_at,
                "finished_at": finished_at,
            },
        )
        if webhook_url:
            alerter.dispatch_alerts(
                webhook_url,
                [
                    {
                        "type": "crawl_failure",
                        "severity": "error",
                        "message": f"Ingestion pipeline failed: {safe_reason}",
                    }
                ],
            )
    finally:
        with _jobs_lock:
            _active_job = None
        refresh_lock.release()


def get_status_snapshot(*, include_errors: bool = False) -> dict:
    """Return tracked crawl counts, staleness, failure breakdown, PDF stats, and active job."""
    cfg = load_ingest_config()
    snapshot = get_crawl_status(
        cfg,
        is_running=refresh_lock.locked(),
        include_errors=include_errors,
    )
    snapshot["active_job"] = _get_active_job_snapshot()
    return snapshot


def get_failures_snapshot(
    *,
    run_index: int = 0,
    reason: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict:
    """Return grouped failure counts and paginated failed URLs."""
    return get_crawl_failures(
        load_ingest_config(),
        run_index=run_index,
        reason=reason,
        limit=limit,
        offset=offset,
    )


def get_conflicts_snapshot() -> dict:
    """Return active cross-page rate/fee conflicts from the latest crawl run."""
    status_snapshot = get_crawl_status(load_ingest_config(), is_running=refresh_lock.locked(), include_errors=False)
    return {
        "last_successful_at": status_snapshot.get("last_successful_at"),
        "conflict_count": status_snapshot.get("conflict_count", 0),
        "conflicts": status_snapshot.get("active_conflicts", []),
    }


def list_jobs(limit: int = 20) -> dict:
    """List persisted administrator-triggered refresh jobs alongside active job state."""
    cfg = load_ingest_config()
    state_dir = cfg.crawl_history_file.parent
    with _jobs_lock:
        if not refresh_lock.locked():
            jobs = db_reconcile_orphaned_jobs(_compute_duration, state_dir=state_dir)
        else:
            jobs = db_list_admin_jobs(limit=MAX_ADMIN_JOBS, state_dir=state_dir)
        active = dict(_active_job) if _active_job is not None else None
    return {"active_job": active, "jobs": jobs[:limit]}


def get_job(job_id: str) -> dict | None:
    """Retrieve a single administrator refresh job by ID."""
    cfg = load_ingest_config()
    state_dir = cfg.crawl_history_file.parent
    with _jobs_lock:
        if _active_job is not None and _active_job.get("job_id") == job_id:
            return dict(_active_job)
        if not refresh_lock.locked():
            db_reconcile_orphaned_jobs(_compute_duration, state_dir=state_dir)
        return db_get_admin_job(job_id, state_dir=state_dir)


def enqueue_refresh(
    background_tasks: BackgroundTasks,
    payload: RefreshRequest | None,
    *,
    actor: str = "admin-api",
) -> dict:
    """Acquire the refresh lock, persist job metadata, and enqueue a background ingestion run."""
    global _active_job
    if not refresh_lock.acquire(blocking=False):
        active = _get_active_job_snapshot()
        return {
            "status": "already_running",
            "job_id": active.get("job_id") if active else None,
            "started_at": active.get("started_at") if active else None,
            "parameters": active.get("parameters") if active else None,
            "active_job": active,
        }

    req = payload or RefreshRequest()
    job_id = f"refresh_{uuid4().hex[:12]}"
    started_at = datetime.now().astimezone().isoformat()
    params = _build_job_parameters(req)
    record = {
        "job_id": job_id,
        "status": "running",
        "triggered_by": actor,
        "reason": req.reason,
        "parameters": params,
        "started_at": started_at,
        "finished_at": None,
        "duration_seconds": None,
        "summary": None,
        "error": None,
    }
    try:
        cfg = load_ingest_config()
        state_dir = cfg.crawl_history_file.parent
        with _jobs_lock:
            _active_job = dict(record)
            db_upsert_admin_job(record, state_dir=state_dir)
        background_tasks.add_task(run_refresh_job, req, job_id)
    except Exception:
        with _jobs_lock:
            _active_job = None
        refresh_lock.release()
        raise
    return {
        "status": "started",
        "job_id": job_id,
        "started_at": started_at,
        "parameters": params,
        "active_job": None,
    }
