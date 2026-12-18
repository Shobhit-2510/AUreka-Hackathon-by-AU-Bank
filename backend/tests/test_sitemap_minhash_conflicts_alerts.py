from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

from langchain_core.documents import Document

from ingestion.crawler import sitemap
from ingestion.pipeline import dedup
from ingestion.pipeline.models import build_batch_state
from ingestion.crawler import sitemap
from ingestion.config import IngestConfig
from ingestion.tracking import alerter, crawl_history


def test_recursive_sitemapindex_download_and_parse(tmp_path, monkeypatch):
    index_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <sitemap><loc>https://www.au.bank.in/child-a.xml</loc></sitemap>
      <sitemap><loc>https://evil.example.com/ignored.xml</loc></sitemap>
    </sitemapindex>"""
    child_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://www.au.bank.in/savings</loc><lastmod>2026-12-01</lastmod></url>
    </urlset>"""

    responses = {
        "https://au.bank.in/sitemap.xml": index_xml,
        "https://www.au.bank.in/child-a.xml": child_xml,
    }

    class FakeSession:
        def __init__(self):
            self.headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, timeout=20):
            resp = MagicMock()
            resp.content = responses[url]
            resp.raise_for_status = lambda: None
            return resp

    monkeypatch.setattr(sitemap, "SITEMAPS", {"sitemap.xml": "https://au.bank.in/sitemap.xml"})
    monkeypatch.setattr(sitemap.requests, "Session", FakeSession)

    saved = sitemap.download_sitemaps(output_dir=tmp_path)
    assert len(saved) == 2
    assert (tmp_path / "sitemap.xml").exists()
    assert (tmp_path / sitemap.child_sitemap_filename("https://www.au.bank.in/child-a.xml")).exists()

    entries = sitemap.load_sitemap_entries(("sitemap.xml",), sitemaps_dir=tmp_path)
    assert entries == {"https://www.au.bank.in/savings": "2026-12-01"}


def test_minhash_lsh_near_duplicate_detection():
    base_text = " ".join(f"banking_term_{i}" for i in range(60))
    near_dup_text = base_text.replace("banking_term_59", "banking_term_extra")
    distinct_text = " ".join(f"credit_card_benefit_{i}" for i in range(60))

    url1 = "https://www.au.bank.in/page-1"
    url2 = "https://www.au.bank.in/page-2"
    url3 = "https://www.au.bank.in/page-3"

    state = build_batch_state([url1, url2, url3], {}, {})
    docs = [
        Document(
            page_content=base_text,
            metadata={"source": url1, "title": "Savings Account", "content_sha256": "h1"},
        ),
        Document(
            page_content=near_dup_text,
            metadata={"source": url2, "title": "Savings Account Copy", "content_sha256": "h2"},
        ),
        Document(
            page_content=distinct_text,
            metadata={"source": url3, "title": "Credit Card", "content_sha256": "h3"},
        ),
    ]
    vectorized_links = {url2: {"is_active": True, "content_sha256": "old_h2"}}

    unchanged, duplicates, changed = dedup.classify_documents(
        docs, vectorized_links, state, force_reindex=False, checked_at="2026-12-16T10:00:00+00:00"
    )
    assert unchanged == []
    assert duplicates == [url2]
    assert [d.metadata["source"] for d in changed] == [url1, url3]
    assert state.urls_skipped == 1
    assert "minhash_sig" in changed[0].metadata


def test_conflicting_content_detection():
    url_old = "https://www.au.bank.in/savings-rates-v1"
    url_new = "https://www.au.bank.in/savings-rates-v2"

    vectorized_links = {
        url_old: {
            "is_active": True,
            "title": "AU Digital Savings Account",
            "content_sha256": "hash_old",
            "numeric_claims": ["6.50%", "inr:5000"],
        }
    }
    state = build_batch_state([url_old, url_new], vectorized_links, {})
    new_doc = Document(
        page_content="AU Digital Savings Account offers 7.25% interest with minimum balance ₹10,000.",
        metadata={
            "source": url_new,
            "title": "AU Digital Savings Account",
            "content_sha256": "hash_new",
        },
    )

    _, _, changed = dedup.classify_documents(
        [new_doc], vectorized_links, state, force_reindex=False, checked_at="2026-12-16T10:00:00+00:00"
    )
    assert len(changed) == 1
    assert len(state.conflicts) == 1
    assert state.conflicts[0]["url"] == url_new
    assert state.conflicts[0]["conflicting_url"] == url_old
    assert state.conflicts[0]["reason"] == "conflicting_rates_or_fees"


def test_stale_failure_and_conflict_alerts(tmp_path, monkeypatch):
    record_file = tmp_path / "vectorized_links.json"
    history_file = tmp_path / "crawl_history.json"
    record_file.write_text("{}", encoding="utf-8")

    stale_time = (datetime.now().astimezone() - timedelta(hours=30)).isoformat()
    crawl_history.record_crawl_run(
        history_file,
        {
            "urls_scanned": 5,
            "urls_updated": 1,
            "urls_skipped": 3,
            "urls_failed": 1,
            "chunks_stored": 4,
            "errors": [{"url": "https://www.au.bank.in/broken", "reason": "HTTP 500"}],
            "urls_deactivated": 0,
            "conflicts": [{"url": "a", "conflicting_url": "b", "reason": "conflicting_rates_or_fees"}],
            "started_at": stale_time,
            "finished_at": stale_time,
        },
    )

    cfg = IngestConfig(
        opensearch_url="https://localhost:9200",
        http_auth=("u", "p"),
        record_file=record_file,
        crawl_history_file=history_file,
        refresh_interval_hours=24,
        alert_webhook_url="https://hooks.example.test/alert",
    )
    status = crawl_history.get_crawl_status(cfg)
    assert status["is_stale"] is True
    assert status["conflict_count"] == 1
    alert_types = {a["type"] for a in status["alerts"]}
    assert alert_types == {"stale_index", "crawl_failure", "content_conflict"}

    posted = []

    def fake_post(url, json=None, timeout=10):
        posted.append((url, json))
        return SimpleNamespace(raise_for_status=lambda: None)

    monkeypatch.setattr(alerter.requests, "post", fake_post)
    assert alerter.dispatch_alerts(cfg.alert_webhook_url, status["alerts"]) is True
    assert len(posted) == 1
    assert posted[0][0] == "https://hooks.example.test/alert"


def test_download_sitemaps_preserves_existing_file_on_invalid_xml(tmp_path, monkeypatch):
    valid_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://www.au.bank.in/savings</loc></url>
    </urlset>"""
    sitemap_path = tmp_path / "sitemap.xml"
    sitemap_path.write_bytes(valid_xml)

    class FakeSession:
        def __init__(self):
            self.headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, timeout=20):
            resp = MagicMock()
            resp.content = b"<html><body>Just a moment...</body></html>"
            resp.raise_for_status = lambda: None
            return resp

    monkeypatch.setattr(sitemap, "SITEMAPS", {"sitemap.xml": "https://au.bank.in/sitemap.xml"})
    monkeypatch.setattr(sitemap.requests, "Session", FakeSession)

    saved = sitemap.download_sitemaps(output_dir=tmp_path)
    assert saved == []
    assert sitemap_path.read_bytes() == valid_xml
    assert sitemap.load_sitemap_entries(("sitemap.xml",), sitemaps_dir=tmp_path) == {
        "https://www.au.bank.in/savings": None
    }
