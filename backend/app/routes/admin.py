from fastapi import APIRouter, BackgroundTasks, Depends, status

from app.core.schemas import RefreshRequest
from app.core.security import require_admin_key
from app.services import refresh_job

router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin_key)],
)


@router.get("/crawl-status")
def crawl_status() -> dict:
    """Return last successful crawl timestamp, staleness flag, tracked URL counts, and recent runs."""
    return refresh_job.get_status_snapshot()


@router.post("/refresh", status_code=status.HTTP_202_ACCEPTED)
def trigger_refresh(
    background_tasks: BackgroundTasks,
    payload: RefreshRequest | None = None,
) -> dict[str, str]:
    """Trigger an asynchronous on-demand ingestion refresh if one is not already running."""
    return {"status": refresh_job.enqueue_refresh(background_tasks, payload)}
