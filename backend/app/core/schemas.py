from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class RefreshRequest(BaseModel):
    """Optional parameters for an administrator-triggered ingestion refresh."""

    refresh_sitemaps: bool = True
    delta_refresh: bool = True
    max_urls: int | None = Field(default=None, ge=1)
    force_reindex: bool | None = None
    ingest_html: bool | None = None
    ingest_linked_pdfs: bool | None = None
    reason: str | None = Field(default=None, max_length=256)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.split())
        return cleaned or None


class RefreshTriggerResponse(BaseModel):
    """Response returned when an administrator triggers an on-demand refresh."""

    status: Literal["started", "already_running"]
    job_id: str | None = None
    started_at: str | None = None
    parameters: dict[str, Any] | None = None
    active_job: dict[str, Any] | None = None


class JobListResponse(BaseModel):
    """Recent administrator-triggered refresh jobs and active job metadata."""

    active_job: dict[str, Any] | None = None
    jobs: list[dict[str, Any]] = Field(default_factory=list)


class FailureListResponse(BaseModel):
    """Grouped failure breakdown and paginated failed URLs."""

    run_index: int
    run_started_at: str | None = None
    run_finished_at: str | None = None
    last_failed_at: str | None = None
    consecutive_failures: int = 0
    failure_breakdown: dict[str, int] = Field(default_factory=dict)
    total_failures: int = 0
    returned: int = 0
    limit: int
    offset: int
    failures: list[dict[str, Any]] = Field(default_factory=list)


class ConflictListResponse(BaseModel):
    """Active cross-page numeric rate/fee conflicts from the latest crawl run."""

    last_successful_at: str | None = None
    conflict_count: int = 0
    conflicts: list[dict[str, Any]] = Field(default_factory=list)


class PaginatedItemsResponse(BaseModel):
    """Generic paginated list response for admin data inspection endpoints."""

    total: int = 0
    returned: int = 0
    limit: int
    offset: int
    items: list[dict[str, Any]] = Field(default_factory=list)
