"""Shared SQLAlchemy database layer for AUra ingestion, admin, and retrieval."""

from .models import (
    AdminJob,
    Base,
    ChatFeedback,
    CrawlConflict,
    CrawlError,
    CrawlRun,
    TrackedPdf,
    TrackedUrl,
)
from .session import (
    get_engine,
    get_session_factory,
    init_db,
    reset_engine_cache,
    resolve_database_url,
    session_scope,
)

__all__ = [
    "AdminJob",
    "Base",
    "ChatFeedback",
    "CrawlConflict",
    "CrawlError",
    "CrawlRun",
    "TrackedPdf",
    "TrackedUrl",
    "get_engine",
    "get_session_factory",
    "init_db",
    "reset_engine_cache",
    "resolve_database_url",
    "session_scope",
]
