from pydantic import BaseModel, Field


class RefreshRequest(BaseModel):
    """Optional parameters for an administrator-triggered ingestion refresh."""

    refresh_sitemaps: bool = True
    delta_refresh: bool = True
    max_urls: int | None = Field(default=None, ge=1)
    force_reindex: bool | None = None
