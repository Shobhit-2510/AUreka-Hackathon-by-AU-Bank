from datetime import datetime
import threading

from fastapi import BackgroundTasks

from app.core.schemas import RefreshRequest
from ingestion.config import DEFAULT_CRAWL_HISTORY_FILE, load_ingest_config
from ingestion.pipeline import run_ingestion
from ingestion.tracking import alerter, get_crawl_status, record_crawl_run

refresh_lock = threading.Lock()


def run_refresh_job(req: RefreshRequest) -> None:
    """Execute ingestion in the background and record failures if an exception escapes."""
    started_at = datetime.now().astimezone().isoformat()
    history_file = DEFAULT_CRAWL_HISTORY_FILE
    webhook_url = ""
    try:
        cfg = load_ingest_config()
        history_file = cfg.crawl_history_file
        webhook_url = cfg.alert_webhook_url
        overrides = {
            k: v
            for k, v in (("max_urls", req.max_urls), ("force_reindex", req.force_reindex))
            if v is not None
        }
        if overrides:
            cfg = cfg.model_copy(update=overrides)
        run_ingestion(cfg, refresh_sitemaps=req.refresh_sitemaps, delta_refresh=req.delta_refresh)
    except Exception as exc:
        record_crawl_run(
            history_file,
            {
                "urls_scanned": 0,
                "urls_updated": 0,
                "urls_skipped": 0,
                "urls_failed": 1,
                "chunks_stored": 0,
                "errors": [{"url": "__pipeline__", "reason": str(exc)}],
                "urls_deactivated": 0,
                "conflicts": [],
                "started_at": started_at,
                "finished_at": datetime.now().astimezone().isoformat(),
            },
        )
        if webhook_url:
            alerter.dispatch_alerts(
                webhook_url,
                [
                    {
                        "type": "crawl_failure",
                        "severity": "error",
                        "message": f"Ingestion pipeline failed: {exc}",
                    }
                ],
            )
    finally:
        refresh_lock.release()


def get_status_snapshot() -> dict:
    """Return tracked crawl counts, staleness flag, and recent run history."""
    return get_crawl_status(load_ingest_config(), is_running=refresh_lock.locked())


def enqueue_refresh(background_tasks: BackgroundTasks, payload: RefreshRequest | None) -> str:
    """Acquire the refresh lock and enqueue a background ingestion run if idle."""
    if not refresh_lock.acquire(blocking=False):
        return "already_running"
    try:
        background_tasks.add_task(run_refresh_job, payload or RefreshRequest())
    except Exception:
        refresh_lock.release()
        raise
    return "started"
