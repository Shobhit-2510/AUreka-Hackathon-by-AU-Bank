from db import repositories as db_repo
from db.migrate_json import migrate_all
from ingestion.tracking import json_store


def test_migrate_json_imports_all_tracking_files_idempotently(monkeypatch, tmp_path):
    data_dir = tmp_path / "data"
    json_store.save_json_atomic(
        data_dir / "vectorized_links.json",
        {
            "https://www.au.bank.in/a": {
                "chunks": 3,
                "characters": 450,
                "title": "Page A",
                "is_active": True,
                "content_sha256": "abc",
            }
        },
    )
    json_store.save_json_atomic(
        data_dir / "pdf_links.json",
        {
            "https://www.au.bank.in/a.pdf": {
                "status": "vectorized",
                "vectorized": True,
                "page_count": 2,
                "source_urls": ["https://www.au.bank.in/a"],
            }
        },
    )
    json_store.save_json_atomic(
        data_dir / "crawl_history.json",
        {
            "last_successful_at": "2026-12-18T10:00:00+05:30",
            "runs": [
                {
                    "urls_scanned": 1,
                    "urls_updated": 1,
                    "urls_skipped": 0,
                    "urls_failed": 0,
                    "chunks_stored": 3,
                    "errors": [],
                    "conflicts": [],
                    "started_at": "2026-12-18T09:59:00+05:30",
                    "finished_at": "2026-12-18T10:00:00+05:30",
                }
            ],
        },
    )
    json_store.save_json_atomic(
        data_dir / "admin_jobs.json",
        {
            "jobs": [
                {
                    "job_id": "refresh_1",
                    "status": "succeeded",
                    "actor": "ops",
                    "parameters": {"delta_refresh": True},
                }
            ]
        },
    )

    db_url = f"sqlite:///{(tmp_path / 'migrated.db').as_posix()}"
    first = migrate_all(data_dir=data_dir, database_url=db_url)
    assert first == {"urls": 1, "pdfs": 1, "runs": 1, "jobs": 1}

    # Re-running is idempotent (no duplicate runs)
    second = migrate_all(data_dir=data_dir, database_url=db_url)
    assert second == {"urls": 1, "pdfs": 1, "runs": 0, "jobs": 1}

    monkeypatch.setenv("DATABASE_URL", db_url)
    total_urls, url_items = db_repo.query_tracked_urls_paginated()
    assert total_urls == 1
    assert url_items[0]["url"] == "https://www.au.bank.in/a"
    total_pdfs, _ = db_repo.query_tracked_pdfs_paginated()
    assert total_pdfs == 1
