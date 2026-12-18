import re

from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, status

from app.core.schemas import (
    ConflictListResponse,
    FailureListResponse,
    JobListResponse,
    PaginatedItemsResponse,
    RefreshRequest,
    RefreshTriggerResponse,
)
from app.core.security import require_admin_key
from app.services import refresh_job
from db.repositories import (
    query_chat_feedback,
    query_tracked_pdfs_paginated,
    query_tracked_urls_paginated,
)

_SAFE_ACTOR_RE = re.compile(r"[^A-Za-z0-9_.@-]+")

router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin_key)],
)


def _normalize_actor(raw_actor: str | None) -> str:
    if not raw_actor:
        return "admin-api"
    cleaned = _SAFE_ACTOR_RE.sub("", raw_actor.strip())[:64]
    return cleaned or "admin-api"


@router.get("/crawl-status")
def crawl_status(include_errors: bool = Query(default=False)) -> dict:
    """Return last successful crawl, staleness, failure summary, PDF stats, and recent runs."""
    return refresh_job.get_status_snapshot(include_errors=include_errors)


@router.post(
    "/refresh",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=RefreshTriggerResponse,
)
def trigger_refresh(
    background_tasks: BackgroundTasks,
    payload: RefreshRequest | None = None,
    x_admin_actor: str | None = Header(default=None),
) -> dict:
    """Trigger an asynchronous on-demand ingestion refresh if one is not already running."""
    actor = _normalize_actor(x_admin_actor)
    return refresh_job.enqueue_refresh(background_tasks, payload, actor=actor)


@router.get("/failures", response_model=FailureListResponse)
def crawl_failures(
    run_index: int = Query(default=0, ge=-1),
    reason: str | None = Query(default=None, max_length=128),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict:
    """Return grouped failure counts and paginated failed URLs from crawl history."""
    return refresh_job.get_failures_snapshot(
        run_index=run_index,
        reason=reason,
        limit=limit,
        offset=offset,
    )


@router.get("/jobs", response_model=JobListResponse)
def list_refresh_jobs(limit: int = Query(default=20, ge=1, le=50)) -> dict:
    """Return recent administrator-triggered refresh jobs and any active job."""
    return refresh_job.list_jobs(limit=limit)


@router.get("/jobs/{job_id}")
def get_refresh_job(job_id: str) -> dict:
    """Return execution details for a specific administrator refresh job."""
    job = refresh_job.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Refresh job not found")
    return job


@router.get("/conflicts", response_model=ConflictListResponse)
def list_conflicts() -> dict:
    """Return active cross-page rate/fee conflicts detected in the latest crawl."""
    return refresh_job.get_conflicts_snapshot()


@router.get("/feedback", response_model=PaginatedItemsResponse)
def list_feedback(
    rating: Literal["up", "down"] | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict:
    """Return paginated user feedback persisted in SQL."""
    cfg = refresh_job.load_ingest_config()
    total, items = query_chat_feedback(
        rating=rating,
        limit=limit,
        offset=offset,
        state_dir=cfg.record_file.parent,
    )
    return {"total": total, "returned": len(items), "limit": limit, "offset": offset, "items": items}


@router.get("/urls", response_model=PaginatedItemsResponse)
def list_tracked_urls(
    is_active: bool | None = Query(default=None),
    content_type: str | None = Query(default=None, max_length=32),
    q: str | None = Query(default=None, max_length=128),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict:
    """Return paginated tracked URLs from SQL with optional status and search filters."""
    cfg = refresh_job.load_ingest_config()
    total, items = query_tracked_urls_paginated(
        is_active=is_active,
        content_type=content_type,
        search=q,
        limit=limit,
        offset=offset,
        state_dir=cfg.record_file.parent,
    )
    return {"total": total, "returned": len(items), "limit": limit, "offset": offset, "items": items}


@router.get("/pdfs", response_model=PaginatedItemsResponse)
def list_tracked_pdfs(
    pdf_status: str | None = Query(default=None, alias="status", max_length=32),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict:
    """Return paginated tracked PDFs from SQL with optional status filter."""
    cfg = refresh_job.load_ingest_config()
    total, items = query_tracked_pdfs_paginated(
        status=pdf_status,
        limit=limit,
        offset=offset,
        state_dir=cfg.pdf_links_file.parent,
    )
    return {"total": total, "returned": len(items), "limit": limit, "offset": offset, "items": items}
