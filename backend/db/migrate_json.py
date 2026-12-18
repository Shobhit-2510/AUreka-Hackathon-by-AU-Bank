"""One-time CLI to import existing JSON tracking files into the SQL database.

Usage (from backend/):
    python -m db.migrate_json
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from db.models import AdminJob, CrawlConflict, CrawlError, CrawlRun, TrackedPdf, TrackedUrl
from db.session import BACKEND_DIR, init_db, resolve_database_url, session_scope

DATA_DIR = BACKEND_DIR / "ingestion" / "data"


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    return data if isinstance(data, dict) else {}


def _upsert_rows(session, model, rows: list[dict], conflict_col: str) -> None:
    if not rows:
        return
    dialect = session.bind.dialect.name
    insert_fn = pg_insert if dialect == "postgresql" else sqlite_insert
    batch_size = 500
    for i in range(0, len(rows), batch_size):
        batch = rows[i : i + batch_size]
        stmt = insert_fn(model).values(batch)
        update_cols = {
            c.name: getattr(stmt.excluded, c.name)
            for c in model.__table__.columns
            if c.name not in {"id", conflict_col}
        }
        stmt = stmt.on_conflict_do_update(index_elements=[conflict_col], set_=update_cols)
        session.execute(stmt)


def migrate_all(data_dir: Path = DATA_DIR, database_url: str | None = None) -> dict[str, int]:
    """Import vectorized_links.json, pdf_links.json, crawl_history.json, and admin_jobs.json."""
    url = database_url or resolve_database_url(data_dir)
    init_db(url)
    counts = {"urls": 0, "pdfs": 0, "runs": 0, "jobs": 0}

    with session_scope(url) as session:
        raw_urls = _read_json(data_dir / "vectorized_links.json")
        url_rows = []
        for link, meta in raw_urls.items():
            if not isinstance(meta, dict):
                continue
            url_rows.append(
                {
                    "url": link,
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
            )
        _upsert_rows(session, TrackedUrl, url_rows, "url")
        counts["urls"] = len(url_rows)

        raw_pdfs = _read_json(data_dir / "pdf_links.json")
        pdf_rows = []
        for link, meta in raw_pdfs.items():
            if not isinstance(meta, dict):
                continue
            pdf_rows.append(
                {
                    "url": link,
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
            )
        _upsert_rows(session, TrackedPdf, pdf_rows, "url")
        counts["pdfs"] = len(pdf_rows)

        raw_history = _read_json(data_dir / "crawl_history.json")
        if session.query(CrawlRun.id).first() is None:
            for run in reversed(raw_history.get("runs") or []):
                if not isinstance(run, dict):
                    continue
                errors = run.get("errors") or []
                pipeline_failed = any(
                    isinstance(e, dict) and e.get("url") == "__pipeline__" for e in errors
                )
                is_ok = not pipeline_failed and (
                    int(run.get("urls_updated", 0) or 0) > 0
                    or int(run.get("urls_skipped", 0) or 0) > 0
                    or (int(run.get("urls_scanned", 0) or 0) == 0 and not errors)
                )
                run_row = CrawlRun(
                    urls_scanned=int(run.get("urls_scanned", 0) or 0),
                    urls_updated=int(run.get("urls_updated", 0) or 0),
                    urls_skipped=int(run.get("urls_skipped", 0) or 0),
                    urls_failed=int(run.get("urls_failed", 0) or 0),
                    urls_deactivated=int(run.get("urls_deactivated", 0) or 0),
                    chunks_stored=int(run.get("chunks_stored", 0) or 0),
                    started_at=run.get("started_at"),
                    finished_at=run.get("finished_at"),
                    is_successful=is_ok,
                )
                for err in errors:
                    if isinstance(err, dict):
                        run_row.errors.append(
                            CrawlError(
                                url=str(err.get("url") or ""),
                                reason=str(err.get("reason") or "unknown")[:256],
                            )
                        )
                for conflict in run.get("conflicts") or []:
                    if isinstance(conflict, dict):
                        run_row.conflicts.append(CrawlConflict(payload=conflict))
                session.add(run_row)
                counts["runs"] += 1

        raw_jobs = _read_json(data_dir / "admin_jobs.json")
        job_rows = []
        for job in raw_jobs.get("jobs") or []:
            if not isinstance(job, dict) or not job.get("job_id"):
                continue
            job_rows.append(
                {
                    "job_id": str(job["job_id"]),
                    "status": str(job.get("status") or "unknown"),
                    "actor": str(job.get("actor") or "admin-api"),
                    "reason": job.get("reason"),
                    "parameters": dict(job.get("parameters") or {}),
                    "summary": job.get("summary"),
                    "error": job.get("error"),
                    "started_at": job.get("started_at"),
                    "finished_at": job.get("finished_at"),
                    "duration_seconds": job.get("duration_seconds"),
                }
            )
        _upsert_rows(session, AdminJob, job_rows, "job_id")
        counts["jobs"] = len(job_rows)

    return counts


if __name__ == "__main__":
    load_dotenv(BACKEND_DIR / ".env", override=False)
    target_url = resolve_database_url(DATA_DIR)
    parsed = urlparse(target_url)
    target_desc = f"{parsed.scheme}://{parsed.hostname or 'local'}"
    migrated = migrate_all(database_url=target_url)
    print(f"Migrated to SQL ({target_desc}): {migrated}")
