from datetime import datetime, timedelta
import json

from langchain_core.documents import Document

from conftest import make_test_config
from db import repositories as db_repo
from ingestion.crawler import batch_loader, policy
from ingestion.indexing import opensearch_store
from ingestion.pipeline import runner
from ingestion.crawler import sitemap
from ingestion.tracking import json_store


def test_delta_refresh_skips_unchanged_without_loading_embeddings(monkeypatch, tmp_path):
    record_file = tmp_path / "vectorized_links.json"
    old_ts = (datetime.now().astimezone() - timedelta(hours=30)).isoformat()
    url = "https://www.au.bank.in/savings"
    db_repo.upsert_tracked_urls(
        {
            url: {
                "vectorized_at": old_ts,
                "last_checked_at": old_ts,
                "is_active": True,
                "chunks": 2,
                "characters": 300,
                "title": "Savings",
                "canonical_url": url,
                "content_sha256": "same-hash",
            }
        },
        state_dir=record_file.parent,
    )

    monkeypatch.setattr(sitemap, "load_sitemap_entries", lambda: {url: None})
    monkeypatch.setattr(policy, "load_robots_parser", lambda *_a, **_kw: None)
    monkeypatch.setattr(
        batch_loader,
        "load_public_documents",
        lambda *_a, **_kw: (
            [
                Document(
                    page_content="Savings details " * 20,
                    metadata={
                        "source": url,
                        "title": "Savings",
                        "canonical_url": url,
                        "content_sha256": "same-hash",
                    },
                )
            ],
            {},
        ),
    )

    def _fail_embeddings():
        raise AssertionError("EmbeddingNandi-450M should not load when content_sha256 is unchanged")

    monkeypatch.setattr(opensearch_store, "create_embeddings", _fail_embeddings)

    summary = runner.run_ingestion(make_test_config(record_file))
    assert summary.urls_scanned == 1
    assert summary.urls_skipped == 1
    assert summary.urls_updated == 0
    assert summary.urls_failed == 0
    assert summary.chunks_stored == 0

    saved = db_repo.load_all_tracked_urls(state_dir=record_file.parent)
    assert saved[url]["is_active"] is True
    assert saved[url]["last_checked_at"] != old_ts
