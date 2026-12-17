from datetime import datetime, timedelta
import json

from fastapi.testclient import TestClient

from app import admin
from app.services import refresh_job
from conftest import make_test_config
from ingestion.tracking import json_store


def test_admin_endpoints_auth_refresh_and_error_handling(monkeypatch, tmp_path):
    record_file = tmp_path / "links.json"
    cfg = make_test_config(record_file)
    json_store.save_json_atomic(
        record_file,
        {"https://www.au.bank.in/a": {"chunks": 1, "characters": 200, "title": "A", "is_active": True}},
    )
    json_store.save_json_atomic(
        cfg.crawl_history_file,
        {
            "last_successful_at": (datetime.now().astimezone() - timedelta(hours=1)).isoformat(),
            "runs": [{"urls_updated": 1}],
        },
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

    refresh_resp = client.post("/api/admin/refresh", headers={"X-Admin-Key": "secret-key"})
    assert refresh_resp.status_code == 202
    assert refresh_resp.json() == {"status": "started"}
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
    recorded = json.loads(cfg.crawl_history_file.read_text(encoding="utf-8"))
    assert recorded["runs"][0]["errors"] == [{"url": "__pipeline__", "reason": "OpenSearch down"}]
