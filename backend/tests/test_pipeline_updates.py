from datetime import datetime, timedelta
import json

from langchain_core.documents import Document

from conftest import make_test_config
from db import repositories as db_repo
from ingestion.crawler import batch_loader, policy
from ingestion.crawler import sitemap
from ingestion.indexing import cleanup, opensearch_store, uploader
from ingestion.pipeline import runner
from ingestion.crawler import sitemap
from ingestion.tracking import json_store


def _tracked_entry(ts: str, title: str, content_hash: str) -> dict:
    return {
        "vectorized_at": ts,
        "last_checked_at": ts,
        "is_active": True,
        "chunks": 1,
        "characters": 150,
        "title": title,
        "content_sha256": content_hash,
    }


def test_run_ingestion_updates_changed_and_deactivates_404_and_disappeared(monkeypatch, tmp_path):
    record_file = tmp_path / "vectorized_links.json"
    old_ts = (datetime.now().astimezone() - timedelta(hours=30)).isoformat()
    changed_url = "https://www.au.bank.in/changed"
    gone_404_url = "https://www.au.bank.in/gone-404"
    removed_url = "https://www.au.bank.in/removed-from-sitemap"
    db_repo.upsert_tracked_urls(
        {
            changed_url: _tracked_entry(old_ts, "Changed", "old-hash"),
            gone_404_url: _tracked_entry(old_ts, "Gone", "gone-hash"),
            removed_url: _tracked_entry(old_ts, "Removed", "rem-hash"),
        },
        state_dir=record_file.parent,
    )

    cleanup_calls: list[tuple[list[str], bool]] = []
    indexed_chunks: list[Document] = []
    changed_doc = Document(
        page_content="Updated content " * 20,
        metadata={"source": changed_url, "title": "Changed", "canonical_url": changed_url, "content_sha256": "new-hash"},
    )

    monkeypatch.setattr(sitemap, "download_sitemaps", lambda: None)
    monkeypatch.setattr(sitemap, "load_sitemap_entries", lambda: {changed_url: None, gone_404_url: None})
    monkeypatch.setattr(policy, "load_robots_parser", lambda *_a, **_kw: None)
    monkeypatch.setattr(batch_loader, "load_public_documents", lambda *_a, **_kw: ([changed_doc], {gone_404_url: "HTTP 404"}))
    monkeypatch.setattr(opensearch_store, "create_embeddings", lambda: object())
    monkeypatch.setattr(opensearch_store, "prepare_vectorstore", lambda *_a, **_kw: object())
    monkeypatch.setattr(
        cleanup, "mark_or_delete_url_chunks",
        lambda _cfg, urls, *, delete=False, **_kw: cleanup_calls.append((list(urls), delete)) or len(urls),
    )
    monkeypatch.setattr(uploader, "index_chunks", lambda vs, chunks, _emb, _cfg, **_kw: indexed_chunks.extend(chunks) or vs)

    summary = runner.run_ingestion(make_test_config(record_file), refresh_sitemaps=True)
    assert summary.urls_scanned == 2
    assert summary.urls_updated == 1
    assert summary.urls_skipped == 0
    assert summary.urls_failed == 1
    assert summary.urls_deactivated == 2
    assert summary.chunks_stored == len(indexed_chunks) > 0
    assert summary.errors == [{"url": gone_404_url, "reason": "HTTP 404"}]

    assert ([removed_url], False) in cleanup_calls
    assert ([gone_404_url], False) in cleanup_calls
    assert ([changed_url], True) in cleanup_calls
    assert all(c.metadata["is_active"] is True for c in indexed_chunks)
    assert all(c.metadata["content_sha256"] == "new-hash" for c in indexed_chunks)
    assert all(c.metadata["canonical_url"] == changed_url for c in indexed_chunks)
    assert all("last_checked_at" in c.metadata for c in indexed_chunks)

    saved = db_repo.load_all_tracked_urls(state_dir=record_file.parent)
    assert saved[changed_url]["is_active"] is True
    assert saved[changed_url]["content_sha256"] == "new-hash"
    assert saved[gone_404_url]["is_active"] is False
    assert saved[removed_url]["is_active"] is False
