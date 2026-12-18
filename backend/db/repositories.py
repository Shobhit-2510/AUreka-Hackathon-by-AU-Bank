from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import desc, func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .models import (
    AdminJob,
    ChatFeedback,
    CrawlConflict,
    CrawlError,
    CrawlRun,
    TrackedPdf,
    TrackedUrl,
)
from .session import session_scope


def _upsert_dicts(session, model, rows: list[dict[str, Any]], conflict_col: str) -> None:
    if not rows:
        return
    dialect = session.bind.dialect.name
    insert_fn = pg_insert if dialect == "postgresql" else sqlite_insert
    batch_size = 500
    for idx in range(0, len(rows), batch_size):
        batch = rows[idx : idx + batch_size]
        stmt = insert_fn(model).values(batch)
        update_cols = {
            col.name: getattr(stmt.excluded, col.name)
            for col in model.__table__.columns
            if col.name not in {"id", conflict_col}
        }
        session.execute(
            stmt.on_conflict_do_update(index_elements=[conflict_col], set_=update_cols)
        )


def tracked_url_to_dict(row: TrackedUrl) -> dict[str, Any]:
    data: dict[str, Any] = {
        "vectorized_at": row.vectorized_at,
        "last_checked_at": row.last_checked_at,
        "is_active": row.is_active,
        "chunks": row.chunks,
        "characters": row.characters,
        "content_type": row.content_type,
    }
    optional = {
        "title": row.title,
        "description": row.description,
        "language": row.language,
        "canonical_url": row.canonical_url,
        "content_sha256": row.content_sha256,
        "sitemap_lastmod": row.sitemap_lastmod,
        "minhash_sig": row.minhash_sig,
        "pdf_links_scanned_at": row.pdf_links_scanned_at,
    }
    for key, val in optional.items():
        if val is not None:
            data[key] = val
    return data


def _dict_to_tracked_url_row(url: str, meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "url": url,
        "canonical_url": meta.get("canonical_url"),
        "content_type": str(meta.get("content_type") or "html"),
        "title": meta.get("title"),
        "description": meta.get("description"),
        "language": meta.get("language"),
        "content_sha256": meta.get("content_sha256"),
        "minhash_sig": meta.get("minhash_sig"),
        "chunks": int(meta.get("chunks", 0) or 0),
        "characters": int(meta.get("characters", 0) or 0),
        "is_active": bool(meta.get("is_active", True)),
        "sitemap_lastmod": meta.get("sitemap_lastmod"),
        "vectorized_at": meta.get("vectorized_at"),
        "last_checked_at": meta.get("last_checked_at"),
        "pdf_links_scanned_at": meta.get("pdf_links_scanned_at"),
    }


def load_all_tracked_urls(*, state_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    with session_scope(state_dir=state_dir) as session:
        rows = session.query(TrackedUrl).all()
        return {row.url: tracked_url_to_dict(row) for row in rows}


def clear_tracked_urls(*, state_dir: Path | None = None) -> None:
    with session_scope(state_dir=state_dir) as session:
        session.query(TrackedUrl).delete()


def delete_tracked_urls(urls: Iterable[str], *, state_dir: Path | None = None) -> None:
    url_list = list(urls)
    if not url_list:
        return
    with session_scope(state_dir=state_dir) as session:
        session.query(TrackedUrl).filter(TrackedUrl.url.in_(url_list)).delete(
            synchronize_session=False
        )


def upsert_tracked_urls(
    entries: dict[str, dict[str, Any]], *, state_dir: Path | None = None
) -> None:
    rows = [_dict_to_tracked_url_row(url, meta) for url, meta in entries.items()]
    with session_scope(state_dir=state_dir) as session:
        _upsert_dicts(session, TrackedUrl, rows, "url")


def tracked_pdf_to_dict(row: TrackedPdf) -> dict[str, Any]:
    return {
        "page_count": row.page_count,
        "vectorized": row.vectorized,
        "status": row.status,
        "source_urls": list(row.source_urls or []),
        "discovered_at": row.discovered_at,
        "last_checked_at": row.last_checked_at,
        "vectorized_at": row.vectorized_at,
        "chunks": row.chunks,
        "characters": row.characters,
        "content_sha256": row.content_sha256,
        "reason": row.reason,
    }


def _dict_to_tracked_pdf_row(url: str, meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "url": url,
        "status": str(meta.get("status") or "pending"),
        "vectorized": bool(meta.get("vectorized", False)),
        "page_count": meta.get("page_count"),
        "chunks": int(meta.get("chunks", 0) or 0),
        "characters": int(meta.get("characters", 0) or 0),
        "content_sha256": meta.get("content_sha256"),
        "source_urls": list(meta.get("source_urls") or []),
        "reason": meta.get("reason"),
        "discovered_at": meta.get("discovered_at"),
        "last_checked_at": meta.get("last_checked_at"),
        "vectorized_at": meta.get("vectorized_at"),
    }


def load_all_tracked_pdfs(*, state_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    with session_scope(state_dir=state_dir) as session:
        rows = session.query(TrackedPdf).all()
        return {row.url: tracked_pdf_to_dict(row) for row in rows}


def clear_tracked_pdfs(*, state_dir: Path | None = None) -> None:
    with session_scope(state_dir=state_dir) as session:
        session.query(TrackedPdf).delete()


def upsert_tracked_pdfs(
    entries: dict[str, dict[str, Any]], *, state_dir: Path | None = None
) -> None:
    rows = [_dict_to_tracked_pdf_row(url, meta) for url, meta in entries.items()]
    with session_scope(state_dir=state_dir) as session:
        _upsert_dicts(session, TrackedPdf, rows, "url")


def summarize_pdf_counts(*, state_dir: Path | None = None) -> dict[str, int]:
    counts = {"total": 0, "vectorized": 0, "pending": 0, "skipped_too_long": 0, "failed": 0}
    with session_scope(state_dir=state_dir) as session:
        grouped = (
            session.query(TrackedPdf.status, func.count(TrackedPdf.id))
            .group_by(TrackedPdf.status)
            .all()
        )
        for status, total in grouped:
            counts["total"] += int(total)
            key = status if status in counts else "pending"
            counts[key] += int(total)
    return counts


def insert_crawl_run(
    summary_dict: dict[str, Any],
    *,
    is_successful: bool,
    max_entries: int = 30,
    state_dir: Path | None = None,
) -> None:
    with session_scope(state_dir=state_dir) as session:
        run_row = CrawlRun(
            urls_scanned=int(summary_dict.get("urls_scanned", 0) or 0),
            urls_updated=int(summary_dict.get("urls_updated", 0) or 0),
            urls_skipped=int(summary_dict.get("urls_skipped", 0) or 0),
            urls_failed=int(summary_dict.get("urls_failed", 0) or 0),
            urls_deactivated=int(summary_dict.get("urls_deactivated", 0) or 0),
            chunks_stored=int(summary_dict.get("chunks_stored", 0) or 0),
            started_at=summary_dict.get("started_at"),
            finished_at=summary_dict.get("finished_at"),
            is_successful=is_successful,
        )
        for err in summary_dict.get("errors") or []:
            if isinstance(err, dict):
                run_row.errors.append(
                    CrawlError(
                        url=str(err.get("url") or ""),
                        reason=str(err.get("reason") or "unknown")[:256],
                    )
                )
        for conflict in summary_dict.get("conflicts") or []:
            if isinstance(conflict, dict):
                run_row.conflicts.append(CrawlConflict(payload=conflict))
        session.add(run_row)
        session.flush()

        stale_ids = [
            row[0]
            for row in session.query(CrawlRun.id)
            .order_by(desc(CrawlRun.id))
            .offset(max_entries)
            .all()
        ]
        if stale_ids:
            session.query(CrawlRun).filter(CrawlRun.id.in_(stale_ids)).delete(
                synchronize_session=False
            )


def load_crawl_runs(
    *, limit: int = 30, state_dir: Path | None = None
) -> tuple[str | None, list[dict[str, Any]]]:
    with session_scope(state_dir=state_dir) as session:
        last_ok_row = (
            session.query(CrawlRun.finished_at)
            .filter(CrawlRun.is_successful.is_(True))
            .order_by(desc(CrawlRun.id))
            .first()
        )
        last_successful_at = last_ok_row[0] if last_ok_row else None
        rows = session.query(CrawlRun).order_by(desc(CrawlRun.id)).limit(limit).all()
        runs = [
            {
                "urls_scanned": r.urls_scanned,
                "urls_updated": r.urls_updated,
                "urls_skipped": r.urls_skipped,
                "urls_failed": r.urls_failed,
                "urls_deactivated": r.urls_deactivated,
                "chunks_stored": r.chunks_stored,
                "started_at": r.started_at,
                "finished_at": r.finished_at,
                "errors": [{"url": e.url, "reason": e.reason} for e in r.errors],
                "conflicts": [c.payload for c in r.conflicts],
            }
            for r in rows
        ]
        return last_successful_at, runs


def upsert_admin_job(record: dict[str, Any], *, state_dir: Path | None = None) -> None:
    row = {
        "job_id": str(record["job_id"]),
        "status": str(record.get("status") or "unknown"),
        "actor": str(record.get("triggered_by") or record.get("actor") or "admin-api"),
        "reason": record.get("reason"),
        "parameters": dict(record.get("parameters") or {}),
        "summary": record.get("summary"),
        "error": record.get("error"),
        "started_at": record.get("started_at"),
        "finished_at": record.get("finished_at"),
        "duration_seconds": record.get("duration_seconds"),
    }
    with session_scope(state_dir=state_dir) as session:
        _upsert_dicts(session, AdminJob, [row], "job_id")


def _job_to_dict(row: AdminJob) -> dict[str, Any]:
    return {
        "job_id": row.job_id,
        "status": row.status,
        "triggered_by": row.actor,
        "reason": row.reason,
        "parameters": dict(row.parameters or {}),
        "summary": row.summary,
        "error": row.error,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
        "duration_seconds": row.duration_seconds,
    }


def list_admin_jobs(
    *, limit: int = 50, state_dir: Path | None = None
) -> list[dict[str, Any]]:
    with session_scope(state_dir=state_dir) as session:
        rows = session.query(AdminJob).order_by(desc(AdminJob.created_at)).limit(limit).all()
        return [_job_to_dict(r) for r in rows]


def get_admin_job(job_id: str, *, state_dir: Path | None = None) -> dict[str, Any] | None:
    with session_scope(state_dir=state_dir) as session:
        row = session.query(AdminJob).filter(AdminJob.job_id == job_id).first()
        return _job_to_dict(row) if row is not None else None


def reconcile_orphaned_jobs(
    compute_duration_fn, *, state_dir: Path | None = None
) -> list[dict[str, Any]]:
    now_iso = datetime.now(timezone.utc).astimezone().isoformat()
    with session_scope(state_dir=state_dir) as session:
        running = session.query(AdminJob).filter(AdminJob.status == "running").all()
        for job in running:
            job.status = "interrupted"
            job.finished_at = job.finished_at or now_iso
            job.duration_seconds = compute_duration_fn(job.started_at, job.finished_at)
            job.error = job.error or "Refresh job interrupted before completion"
        rows = session.query(AdminJob).order_by(desc(AdminJob.created_at)).limit(50).all()
        return [_job_to_dict(r) for r in rows]


def record_chat_feedback(
    *,
    message_id: str,
    session_id: str | None,
    rating: str,
    state_dir: Path | None = None,
) -> None:
    with session_scope(state_dir=state_dir) as session:
        session.add(
            ChatFeedback(
                message_id=message_id,
                session_id=session_id,
                rating=rating,
            )
        )


def query_chat_feedback(
    *,
    rating: str | None = None,
    limit: int = 50,
    offset: int = 0,
    state_dir: Path | None = None,
) -> tuple[int, list[dict[str, Any]]]:
    with session_scope(state_dir=state_dir) as session:
        q = session.query(ChatFeedback)
        if rating:
            q = q.filter(ChatFeedback.rating == rating)
        total = q.count()
        rows = q.order_by(desc(ChatFeedback.id)).offset(offset).limit(limit).all()
        items = [
            {
                "id": r.id,
                "message_id": r.message_id,
                "session_id": r.session_id,
                "rating": r.rating,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
        return total, items


def query_tracked_urls_paginated(
    *,
    is_active: bool | None = None,
    content_type: str | None = None,
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
    state_dir: Path | None = None,
) -> tuple[int, list[dict[str, Any]]]:
    with session_scope(state_dir=state_dir) as session:
        q = session.query(TrackedUrl)
        if is_active is not None:
            q = q.filter(TrackedUrl.is_active.is_(is_active))
        if content_type:
            q = q.filter(TrackedUrl.content_type == content_type)
        if search:
            like = f"%{search}%"
            q = q.filter(TrackedUrl.url.ilike(like) | TrackedUrl.title.ilike(like))
        total = q.count()
        rows = q.order_by(desc(TrackedUrl.id)).offset(offset).limit(limit).all()
        items = [{"url": r.url, **tracked_url_to_dict(r)} for r in rows]
        return total, items


def query_tracked_pdfs_paginated(
    *,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
    state_dir: Path | None = None,
) -> tuple[int, list[dict[str, Any]]]:
    with session_scope(state_dir=state_dir) as session:
        q = session.query(TrackedPdf)
        if status:
            q = q.filter(TrackedPdf.status == status)
        total = q.count()
        rows = q.order_by(desc(TrackedPdf.id)).offset(offset).limit(limit).all()
        items = [{"url": r.url, **tracked_pdf_to_dict(r)} for r in rows]
        return total, items
