from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Base declarative class for all AUra SQL models."""


class TrackedUrl(Base):
    """State of a crawled HTML page or PDF URL indexed in OpenSearch."""

    __tablename__ = "tracked_urls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    url: Mapped[str] = mapped_column(Text, unique=True, nullable=False, index=True)
    canonical_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_type: Mapped[str] = mapped_column(String(32), default="html", nullable=False, index=True)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    content_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    minhash_sig: Mapped[list[int] | None] = mapped_column(JSON, nullable=True)
    chunks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    characters: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    sitemap_lastmod: Mapped[str | None] = mapped_column(String(64), nullable=True)
    vectorized_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_checked_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pdf_links_scanned_at: Mapped[str | None] = mapped_column(String(64), nullable=True)


class TrackedPdf(Base):
    """Discovery, probe, and vectorization state for linked PDFs."""

    __tablename__ = "tracked_pdfs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    url: Mapped[str] = mapped_column(Text, unique=True, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False, index=True)
    vectorized: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chunks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    characters: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    content_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_urls: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    discovered_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_checked_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    vectorized_at: Mapped[str | None] = mapped_column(String(64), nullable=True)


class CrawlRun(Base):
    """Summary metrics for each ingestion crawl run."""

    __tablename__ = "crawl_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    urls_scanned: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    urls_updated: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    urls_skipped: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    urls_failed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    urls_deactivated: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    chunks_stored: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    started_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    finished_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_successful: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now, nullable=False)

    errors: Mapped[list[CrawlError]] = relationship(
        back_populates="run", cascade="all, delete-orphan", lazy="selectin"
    )
    conflicts: Mapped[list[CrawlConflict]] = relationship(
        back_populates="run", cascade="all, delete-orphan", lazy="selectin"
    )


class CrawlError(Base):
    """Per-URL or pipeline error recorded during a crawl run."""

    __tablename__ = "crawl_errors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("crawl_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(String(256), nullable=False, index=True)

    run: Mapped[CrawlRun] = relationship(back_populates="errors")


class CrawlConflict(Base):
    """Cross-page numeric rate/fee conflicts detected in a crawl run."""

    __tablename__ = "crawl_conflicts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("crawl_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)

    run: Mapped[CrawlRun] = relationship(back_populates="conflicts")


class AdminJob(Base):
    """Administrator-triggered ingestion refresh job."""

    __tablename__ = "admin_jobs"

    job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    actor: Mapped[str] = mapped_column(String(64), default="admin-api", nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    parameters: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    finished_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now, nullable=False)


class ChatFeedback(Base):
    """Persisted user thumbs-up/down feedback from /api/feedback."""

    __tablename__ = "chat_feedback"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    session_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    rating: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now, nullable=False)
