from datetime import datetime, timedelta
import json

from fastapi.testclient import TestClient

from app import admin
from app.services import refresh_job
from conftest import make_test_config
from db import repositories as db_repo


def test_admin_endpoints_auth_refresh_and_error_handling(monkeypatch, tmp_path):
    record_file = tmp_path / "links.json"
    cfg = make_test_config(record_file)
    db_repo.upsert_tracked_urls(
        {"https://www.au.bank.in/a": {"chunks": 1, "characters": 200, "title": "A", "is_active": True}},
        state_dir=record_file.parent,
    )
    db_repo.insert_crawl_run(
        {
            "urls_updated": 1,
            "finished_at": (datetime.now().astimezone() - timedelta(hours=1)).isoformat(),
        },
        is_successful=True,
        state_dir=cfg.crawl_history_file.parent,
    )
    monkeypatch.setattr(refresh_job, "load_ingest_config", lambda: cfg)
    monkeypatch.setenv("ADMIN_API_KEY", "secret-key")

    called: list[tuple[bool, bool]] = []
    monkeypatch.setattr(
        refresh_job,
        "run_ingestion",
        lambda _cfg, *, refresh_sitemaps, delta_refresh: called.append((refresh_sitemaps, delta_refresh)),
    )

    client = TestClient(admin.app)
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/api/admin/crawl-status").status_code == 401

    status_resp = client.get("/api/admin/crawl-status", headers={"X-Admin-Key": "secret-key"})
    assert status_resp.status_code == 200
    assert status_resp.json()["active_urls"] == 1
    assert status_resp.json()["is_stale"] is False

    refresh_resp = client.post(
        "/api/admin/refresh",
        headers={"X-Admin-Key": "secret-key", "X-Admin-Actor": "ops-lead"},
        json={"reason": "manual check"},
    )
    assert refresh_resp.status_code == 202
    refresh_body = refresh_resp.json()
    assert refresh_body["status"] == "started"
    assert refresh_body["job_id"].startswith("refresh_")
    assert called == [(True, True)]

    bad_resp = client.post(
        "/api/admin/refresh", json={"max_urls": 0}, headers={"X-Admin-Key": "secret-key"}
    )
    assert bad_resp.status_code == 422

    def _boom(_cfg, **_kw):
        raise RuntimeError("OpenSearch down")

    monkeypatch.setattr(refresh_job, "run_ingestion", _boom)
    fail_resp = client.post(
        "/api/admin/refresh", json={"force_reindex": True}, headers={"X-Admin-Key": "secret-key"}
    )
    assert fail_resp.status_code == 202
    assert not refresh_job.refresh_lock.locked()
    _, runs = db_repo.load_crawl_runs(state_dir=cfg.crawl_history_file.parent)
    assert runs[0]["errors"] == [{"url": "__pipeline__", "reason": "OpenSearch down"}]


def test_admin_auth_fails_closed_when_key_unset(monkeypatch):
    monkeypatch.setenv("ADMIN_API_KEY", "")
    monkeypatch.delenv("ALLOW_UNAUTHENTICATED_ADMIN", raising=False)
    client = TestClient(admin.app)
    assert client.get("/api/admin/crawl-status").status_code == 503

    monkeypatch.setenv("ALLOW_UNAUTHENTICATED_ADMIN", "true")
    monkeypatch.setattr(
        refresh_job,
        "get_status_snapshot",
        lambda **_kw: {"is_running": False, "active_urls": 0},
    )
    assert client.get("/api/admin/crawl-status").status_code == 200


def test_admin_monitoring_failures_jobs_conflicts_and_lock_conflict(monkeypatch, tmp_path):
    record_file = tmp_path / "links.json"
    cfg = make_test_config(record_file)
    now = datetime.now().astimezone()
    ok_time = (now - timedelta(hours=3)).isoformat()
    fail_time = (now - timedelta(minutes=20)).isoformat()

    db_repo.upsert_tracked_urls(
        {
            "https://www.au.bank.in/a": {"chunks": 2, "characters": 500, "title": "A", "is_active": True},
            "https://www.au.bank.in/b": {"chunks": 1, "characters": 300, "title": "B", "is_active": False},
        },
        state_dir=record_file.parent,
    )
    db_repo.upsert_tracked_pdfs(
        {
            "https://www.au.bank.in/a.pdf": {"status": "vectorized", "vectorized": True},
            "https://www.au.bank.in/big.pdf": {"status": "skipped_too_long", "vectorized": False},
            "https://www.au.bank.in/bad.pdf": {"status": "failed", "vectorized": False},
        },
        state_dir=cfg.pdf_links_file.parent,
    )
    db_repo.insert_crawl_run(
        {
            "urls_scanned": 10,
            "urls_updated": 2,
            "urls_skipped": 8,
            "urls_failed": 0,
            "chunks_stored": 5,
            "errors": [],
            "urls_deactivated": 0,
            "conflicts": [],
            "started_at": (now - timedelta(hours=3, minutes=2)).isoformat(),
            "finished_at": ok_time,
        },
        is_successful=True,
        state_dir=cfg.crawl_history_file.parent,
    )
    db_repo.insert_crawl_run(
        {
            "urls_scanned": 3,
            "urls_updated": 0,
            "urls_skipped": 0,
            "urls_failed": 3,
            "chunks_stored": 0,
            "errors": [
                {"url": "https://www.au.bank.in/x", "reason": "HTTP 403"},
                {"url": "https://www.au.bank.in/y", "reason": "HTTP 403"},
                {"url": "https://www.au.bank.in/z", "reason": "Timeout"},
            ],
            "urls_deactivated": 0,
            "conflicts": [
                {"url": "https://www.au.bank.in/a", "conflicting_url": "https://www.au.bank.in/b", "reason": "conflicting_rates_or_fees"}
            ],
            "started_at": (now - timedelta(minutes=22)).isoformat(),
            "finished_at": fail_time,
        },
        is_successful=False,
        state_dir=cfg.crawl_history_file.parent,
    )

    monkeypatch.setattr(refresh_job, "load_ingest_config", lambda: cfg)
    monkeypatch.setenv("ADMIN_API_KEY", "secret-key")
    headers = {"X-Admin-Key": "secret-key", "X-Admin-Actor": "admin-tester"}
    client = TestClient(admin.app)

    # Compact crawl status omits raw latest_run.errors by default and exposes summaries
    status_resp = client.get("/api/admin/crawl-status", headers=headers)
    assert status_resp.status_code == 200
    assert status_resp.headers["cache-control"] == "no-store"
    assert status_resp.headers["x-content-type-options"] == "nosniff"
    body = status_resp.json()
    assert body["last_successful_at"] == ok_time
    assert body["last_successful_run"]["urls_updated"] == 2
    assert body["last_failed_at"] == fail_time
    assert body["consecutive_failures"] == 1
    assert body["latest_failure_summary"]["by_reason"] == {"HTTP 403": 2, "Timeout": 1}
    assert body["pdf_stats"] == {"total": 3, "vectorized": 1, "pending": 0, "skipped_too_long": 1, "failed": 1}
    assert "errors" not in body["latest_run"]

    full_status = client.get("/api/admin/crawl-status?include_errors=true", headers=headers).json()
    assert len(full_status["latest_run"]["errors"]) == 3

    # Failures endpoint: breakdown, filter, pagination
    fail_page = client.get("/api/admin/failures?reason=403&limit=1&offset=1", headers=headers)
    assert fail_page.status_code == 200
    fail_json = fail_page.json()
    assert fail_json["total_failures"] == 2
    assert fail_json["returned"] == 1
    assert fail_json["failures"][0]["url"] == "https://www.au.bank.in/y"
    assert fail_json["failure_breakdown"] == {"HTTP 403": 2}

    # Conflicts endpoint
    conflicts_resp = client.get("/api/admin/conflicts", headers=headers)
    assert conflicts_resp.status_code == 200
    assert conflicts_resp.json()["conflict_count"] == 1

    # Single-flight lock returns already_running with active_job metadata
    assert refresh_job.refresh_lock.acquire(blocking=False)
    try:
        with refresh_job._jobs_lock:
            refresh_job._active_job = {
                "job_id": "refresh_active_1",
                "status": "running",
                "triggered_by": "cron",
                "started_at": now.isoformat(),
                "parameters": {"refresh_sitemaps": True, "delta_refresh": True},
            }
        busy_resp = client.post("/api/admin/refresh", headers=headers)
        assert busy_resp.status_code == 202
        busy_json = busy_resp.json()
        assert busy_json["status"] == "already_running"
        assert busy_json["job_id"] == "refresh_active_1"
        assert busy_json["active_job"]["triggered_by"] == "cron"
    finally:
        with refresh_job._jobs_lock:
            refresh_job._active_job = None
        refresh_job.refresh_lock.release()

    # Completed refresh persists job record & summary; credential URL in exception is scrubbed
    from ingestion.pipeline.models import IngestRunSummary

    monkeypatch.setattr(
        refresh_job,
        "run_ingestion",
        lambda *_args, **_kw: IngestRunSummary(
            urls_scanned=4,
            urls_updated=1,
            urls_skipped=2,
            urls_failed=1,
            chunks_stored=3,
            errors=[{"url": "https://www.au.bank.in/e", "reason": "HTTP 500"}],
        ),
    )
    ok_refresh = client.post(
        "/api/admin/refresh",
        headers=headers,
        json={"max_urls": 4, "reason": "Verify partial failure status"},
    )
    job_id = ok_refresh.json()["job_id"]
    job_detail = client.get(f"/api/admin/jobs/{job_id}", headers=headers)
    assert job_detail.status_code == 200
    jd = job_detail.json()
    assert jd["status"] == "completed_with_errors"
    assert jd["triggered_by"] == "admin-tester"
    assert jd["reason"] == "Verify partial failure status"
    assert jd["summary"]["urls_updated"] == 1

    # Orphaned running job is reconciled as interrupted when lock is not held
    db_repo.upsert_admin_job(
        {"job_id": "refresh_crashed", "status": "running", "started_at": ok_time},
        state_dir=cfg.crawl_history_file.parent,
    )

    jobs_list = client.get("/api/admin/jobs", headers=headers)
    assert jobs_list.status_code == 200
    crashed = next(j for j in jobs_list.json()["jobs"] if j["job_id"] == "refresh_crashed")
    assert crashed["status"] == "interrupted"
    assert client.get("/api/admin/jobs/nonexistent", headers=headers).status_code == 404

    # Pipeline exception scrubs embedded URL credentials before persisting
    def _boom_with_creds(*_args, **_kw):
        raise RuntimeError("Failed connecting to https://admin:supersecret@os.example.com:9200")

    monkeypatch.setattr(refresh_job, "run_ingestion", _boom_with_creds)
    err_refresh = client.post("/api/admin/refresh", headers=headers)
    err_job = client.get(f"/api/admin/jobs/{err_refresh.json()['job_id']}", headers=headers).json()
    assert err_job["status"] == "failed"
    assert "supersecret" not in err_job["error"]
    assert "https://***:***@" in err_job["error"]

    # New SQL-backed admin inspection endpoints: /urls, /pdfs, /feedback
    urls_resp = client.get("/api/admin/urls?is_active=true", headers=headers)
    assert urls_resp.status_code == 200
    assert urls_resp.json()["total"] == 1

    pdfs_resp = client.get("/api/admin/pdfs?status=failed", headers=headers)
    assert pdfs_resp.status_code == 200
    assert pdfs_resp.json()["total"] == 1

    db_repo.record_chat_feedback(
        message_id="msg_1",
        session_id="aura_1",
        rating="down",
        state_dir=record_file.parent,
    )
    fb_resp = client.get("/api/admin/feedback?rating=down", headers=headers)
    assert fb_resp.status_code == 200
    assert fb_resp.json()["total"] == 1
    assert fb_resp.json()["items"][0]["message_id"] == "msg_1"
