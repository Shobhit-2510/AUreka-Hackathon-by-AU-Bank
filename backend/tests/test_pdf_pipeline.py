from datetime import datetime
import json
from unittest.mock import Mock

from langchain_core.documents import Document
import pymupdf

from conftest import make_test_config
from db import repositories as db_repo
from ingestion.crawler import batch_loader, fetcher, policy, sitemap
from ingestion.indexing import opensearch_store, uploader
from ingestion.pipeline import runner
from ingestion.tracking import json_store


def _make_pdf_bytes(num_pages: int, label: str, *, with_table: bool = False) -> bytes:
    with pymupdf.open() as pdf_doc:
        for idx in range(num_pages):
            page = pdf_doc.new_page()
            page.insert_textbox(
                (50, 40, 500, 120),
                f"{label} page {idx + 1} AU Small Finance Bank terms and schedule of charges\n" * 3,
            )
            if with_table and idx == 0:
                page.draw_rect(pymupdf.Rect(50, 140, 320, 200))
                page.draw_line((50, 170), (320, 170))
                page.draw_line((185, 140), (185, 200))
                page.insert_text((60, 160), "Plan")
                page.insert_text((195, 160), "Fee")
                page.insert_text((60, 190), label)
                page.insert_text((195, 190), f"INR {num_pages * 100}")
        return pdf_doc.tobytes()


def test_task1_scans_existing_html_without_reembedding_and_task2_sorts_and_skips_long_pdfs(
    monkeypatch, tmp_path
):
    record_file = tmp_path / "vectorized_links.json"
    html_url = "https://www.au.bank.in/accounts"
    html_text = "AU Bank Accounts Overview " * 15
    html_doc = Document(
        page_content=html_text,
        metadata={
            "source": html_url,
            "title": "Accounts",
            "canonical_url": html_url,
            "content_type": "html",
            "content_sha256": "html-hash",
            "linked_pdf_urls": [
                "https://www.au.bank.in/docs/long.pdf",
                "https://www.au.bank.in/docs/medium.pdf",
                "https://www.au.bank.in/docs/short.pdf",
            ],
        },
    )

    now_iso = datetime.now().astimezone().isoformat()
    db_repo.upsert_tracked_urls(
        {
            html_url: {
                "vectorized_at": now_iso,
                "last_checked_at": now_iso,
                "is_active": True,
                "chunks": 2,
                "characters": len(html_text),
                "title": "Accounts",
                "canonical_url": html_url,
                "content_sha256": "html-hash",
                "content_type": "html",
            }
        },
        state_dir=record_file.parent,
    )

    pdf_payloads = {
        "https://www.au.bank.in/docs/short.pdf": _make_pdf_bytes(2, "ShortPDF", with_table=True),
        "https://www.au.bank.in/docs/medium.pdf": _make_pdf_bytes(12, "MediumPDF"),
        "https://www.au.bank.in/docs/long.pdf": _make_pdf_bytes(205, "LongPDF"),
    }
    http_gets: list[str] = []

    def _fake_get(url, **_kw):
        http_gets.append(url)
        raw = pdf_payloads[url]
        resp = Mock(
            status_code=200,
            url=url,
            headers={"Content-Type": "application/pdf", "Content-Length": str(len(raw))},
            content=raw,
        )
        resp.iter_content.return_value = iter([raw])
        return resp

    fake_session = Mock()
    fake_session.get.side_effect = _fake_get
    monkeypatch.setattr(policy, "get_http_session", lambda *_a, **_kw: fake_session)
    monkeypatch.setattr(sitemap, "load_sitemap_entries", lambda: {html_url: None})
    monkeypatch.setattr(policy, "load_robots_parser", lambda *_a, **_kw: None)

    orig_load = batch_loader.load_public_documents

    def _load_wrapper(urls, *args, allow_pdf=False, **kwargs):
        if allow_pdf:
            return orig_load(urls, *args, allow_pdf=True, **kwargs)
        return [html_doc], {}

    monkeypatch.setattr(batch_loader, "load_public_documents", _load_wrapper)
    monkeypatch.setattr(opensearch_store, "create_embeddings", lambda: object())
    monkeypatch.setattr(opensearch_store, "prepare_vectorstore", lambda *_a, **_kw: object())

    indexed_order: list[str] = []

    def _fake_index(vs, chunks, _emb, _cfg, **_kw):
        for c in chunks:
            src = c.metadata["source"]
            if not indexed_order or indexed_order[-1] != src:
                indexed_order.append(src)
        return vs

    monkeypatch.setattr(uploader, "index_chunks", _fake_index)

    cfg = make_test_config(
        record_file,
        delta_refresh=False,
        ingest_linked_pdfs=True,
        pdf_batch_size=2,
        fetch_concurrency=2,
        max_pdf_pages=200,
    )
    summary = runner.run_ingestion(cfg)

    # Unchanged HTML must NOT be re-indexed; only short (2p) then medium (12p) PDFs are indexed.
    assert indexed_order == [
        "https://www.au.bank.in/docs/short.pdf",
        "https://www.au.bank.in/docs/medium.pdf",
    ]
    assert summary.urls_updated == 2
    assert summary.urls_skipped == 1

    # Each PDF was fetched only once over HTTP (cached bytes reused for extraction).
    assert sorted(http_gets) == sorted(pdf_payloads.keys())

    saved_pdfs = db_repo.load_all_tracked_pdfs(state_dir=cfg.pdf_links_file.parent)
    assert set(saved_pdfs.keys()) == {
        "https://www.au.bank.in/docs/short.pdf",
        "https://www.au.bank.in/docs/medium.pdf",
        "https://www.au.bank.in/docs/long.pdf",
    }
    assert saved_pdfs["https://www.au.bank.in/docs/short.pdf"]["page_count"] == 2
    assert saved_pdfs["https://www.au.bank.in/docs/short.pdf"]["vectorized"] is True
    assert saved_pdfs["https://www.au.bank.in/docs/short.pdf"]["status"] == "vectorized"
    assert saved_pdfs["https://www.au.bank.in/docs/medium.pdf"]["page_count"] == 12
    assert saved_pdfs["https://www.au.bank.in/docs/medium.pdf"]["vectorized"] is True
    assert saved_pdfs["https://www.au.bank.in/docs/long.pdf"]["page_count"] == 205
    assert saved_pdfs["https://www.au.bank.in/docs/long.pdf"]["vectorized"] is False
    assert saved_pdfs["https://www.au.bank.in/docs/long.pdf"]["status"] == "skipped_too_long"

    # Second run skips already-scanned HTML and already-probed >200-page PDF without HTTP calls.
    http_gets.clear()
    summary2 = runner.run_ingestion(cfg)
    assert summary2.urls_updated == 0
    assert http_gets == []


def test_pdf_only_mode_skips_html_crawling_and_embedding(monkeypatch, tmp_path):
    record_file = tmp_path / "vectorized_links.json"
    cfg = make_test_config(
        record_file,
        ingest_html=False,
        ingest_linked_pdfs=True,
        pdf_batch_size=1,
        fetch_concurrency=2,
    )

    p1 = "https://www.au.bank.in/docs/b-10pages.pdf"
    p2 = "https://www.au.bank.in/docs/a-3pages.pdf"
    p3 = "https://www.au.bank.in/docs/c-250pages.pdf"
    db_repo.upsert_tracked_pdfs(
        {
            p1: {"page_count": None, "vectorized": False, "status": "pending", "source_urls": []},
            p2: {"page_count": None, "vectorized": False, "status": "pending", "source_urls": []},
            p3: {"page_count": 250, "vectorized": False, "status": "skipped_too_long", "source_urls": []},
        },
        state_dir=cfg.pdf_links_file.parent,
    )

    def _boom_sitemap():
        raise AssertionError("Sitemaps must not be loaded when INGEST_HTML=false")

    monkeypatch.setattr(sitemap, "load_sitemap_entries", _boom_sitemap)
    monkeypatch.setattr(policy, "load_robots_parser", lambda *_a, **_kw: None)

    pdf_payloads = {
        p1: _make_pdf_bytes(10, "TenPages"),
        p2: _make_pdf_bytes(3, "ThreePages"),
    }
    monkeypatch.setattr(
        fetcher,
        "probe_public_pdf",
        lambda url, *_a, cache_path=None, max_pages=200, **_kw: (
            (cache_path.write_bytes(pdf_payloads[url]) if cache_path is not None else None),
            (10 if url == p1 else 3, None),
        )[1],
    )
    monkeypatch.setattr(opensearch_store, "create_embeddings", lambda: object())
    monkeypatch.setattr(opensearch_store, "prepare_vectorstore", lambda *_a, **_kw: object())

    indexed_order: list[str] = []

    def _collect_indexed(vs, chunks, _emb, _cfg, **_kw):
        for c in chunks:
            src = c.metadata["source"]
            if src not in indexed_order:
                indexed_order.append(src)
        return vs

    monkeypatch.setattr(uploader, "index_chunks", _collect_indexed)

    summary = runner.run_ingestion(cfg)
    assert summary.urls_updated == 2
    assert indexed_order == [p2, p1]


def test_embed_html_false_discovers_pdfs_without_embedding_any_html(monkeypatch, tmp_path):
    record_file = tmp_path / "vectorized_links.json"
    cfg = make_test_config(
        record_file,
        ingest_html=True,
        embed_html=False,
        ingest_linked_pdfs=True,
        pdf_batch_size=2,
        fetch_concurrency=2,
    )

    new_html = "https://www.au.bank.in/brand-new-page"
    pdf_url = "https://www.au.bank.in/docs/discovered.pdf"
    html_doc = Document(
        page_content="Brand new HTML page " * 15,
        metadata={
            "source": new_html,
            "title": "Brand New",
            "content_type": "html",
            "content_sha256": "new-html-hash",
            "linked_pdf_urls": [pdf_url],
        },
    )

    monkeypatch.setattr(sitemap, "load_sitemap_entries", lambda: {new_html: None})
    monkeypatch.setattr(policy, "load_robots_parser", lambda *_a, **_kw: None)

    pdf_bytes = _make_pdf_bytes(4, "DiscoveredPDF")
    orig_load = batch_loader.load_public_documents
    monkeypatch.setattr(
        batch_loader,
        "load_public_documents",
        lambda urls, *a, allow_pdf=False, **kw: (
            orig_load(urls, *a, allow_pdf=True, **kw) if allow_pdf else ([html_doc], {})
        ),
    )
    monkeypatch.setattr(
        fetcher,
        "probe_public_pdf",
        lambda url, *_a, cache_path=None, **_kw: (
            (cache_path.write_bytes(pdf_bytes) if cache_path is not None else None),
            (4, None),
        )[1],
    )
    monkeypatch.setattr(opensearch_store, "create_embeddings", lambda: object())
    monkeypatch.setattr(opensearch_store, "prepare_vectorstore", lambda *_a, **_kw: object())

    indexed_sources: list[str] = []
    monkeypatch.setattr(
        uploader,
        "index_chunks",
        lambda vs, chunks, _emb, _cfg, **_kw: indexed_sources.extend(
            c.metadata["source"] for c in chunks
        )
        or vs,
    )

    summary = runner.run_ingestion(cfg)
    assert set(indexed_sources) == {pdf_url}
    assert new_html not in indexed_sources
    assert summary.urls_updated == 1

    saved_vec = db_repo.load_all_tracked_urls(state_dir=cfg.record_file.parent)
    assert new_html not in saved_vec
    assert pdf_url in saved_vec

    saved_pdfs = db_repo.load_all_tracked_pdfs(state_dir=cfg.pdf_links_file.parent)
    assert saved_pdfs[pdf_url]["vectorized"] is True
    assert saved_pdfs[pdf_url]["page_count"] == 4
    assert saved_pdfs[pdf_url]["source_urls"] == [new_html]


def test_pdf_state_preserves_vectorized_status_on_transient_errors(tmp_path):
    from ingestion.tracking import pdf_state

    pdf_file = tmp_path / "pdf_links.json"
    url_transient = "https://www.au.bank.in/docs/a.pdf"
    url_gone = "https://www.au.bank.in/docs/b.pdf"
    pdf_links = {
        url_transient: {
            "page_count": 3,
            "vectorized": True,
            "status": "vectorized",
            "source_urls": [],
            "content_sha256": "abc",
        },
        url_gone: {
            "page_count": 2,
            "vectorized": True,
            "status": "vectorized",
            "source_urls": [],
            "content_sha256": "def",
        },
    }

    pdf_state.record_pdf_probe(
        pdf_links,
        url_transient,
        page_count=None,
        max_pdf_pages=200,
        checked_at="2026-12-18T12:00:00+00:00",
        reason="HTTP 403",
    )
    assert pdf_links[url_transient]["vectorized"] is True
    assert pdf_links[url_transient]["status"] == "vectorized"
    assert pdf_links[url_transient]["reason"] == "HTTP 403"

    pdf_state.sync_pdf_batch_results(
        pdf_links,
        {},
        batch_urls=[url_transient, url_gone],
        skipped={url_transient: "HTTP 403", url_gone: "HTTP 404"},
        unchanged_urls=[],
        duplicate_urls=[],
        changed_docs=[],
        checked_at="2026-12-18T12:05:00+00:00",
        persist_file=pdf_file,
    )
    assert pdf_links[url_transient]["vectorized"] is True
    assert pdf_links[url_transient]["status"] == "vectorized"
    assert pdf_links[url_gone]["vectorized"] is False
    assert pdf_links[url_gone]["status"] == "failed"


def test_max_urls_does_not_starve_pdf_budget_when_no_html_queued(monkeypatch, tmp_path):
    record_file = tmp_path / "vectorized_links.json"
    now_iso = datetime.now().astimezone().isoformat()
    html_urls = [f"https://www.au.bank.in/page-{i}" for i in range(5)]
    db_repo.upsert_tracked_urls(
        {
            u: {
                "vectorized_at": now_iso,
                "last_checked_at": now_iso,
                "is_active": True,
                "chunks": 1,
                "characters": 200,
                "title": "Page",
                "content_sha256": f"hash-{i}",
                "pdf_links_scanned_at": now_iso,
            }
            for i, u in enumerate(html_urls)
        },
        state_dir=record_file.parent,
    )

    pdf_url = "https://www.au.bank.in/docs/fresh.pdf"
    cfg = make_test_config(
        record_file,
        ingest_html=True,
        ingest_linked_pdfs=True,
        max_urls=2,
        pdf_batch_size=2,
    )
    db_repo.upsert_tracked_pdfs(
        {pdf_url: {"page_count": None, "vectorized": False, "status": "pending", "source_urls": []}},
        state_dir=cfg.pdf_links_file.parent,
    )

    monkeypatch.setattr(sitemap, "load_sitemap_entries", lambda: {u: None for u in html_urls})
    monkeypatch.setattr(policy, "load_robots_parser", lambda *_a, **_kw: None)

    pdf_bytes = _make_pdf_bytes(2, "BudgetPDF")
    monkeypatch.setattr(
        fetcher,
        "probe_public_pdf",
        lambda url, *_a, cache_path=None, **_kw: (
            (cache_path.write_bytes(pdf_bytes) if cache_path is not None else None),
            (2, None),
        )[1],
    )
    monkeypatch.setattr(opensearch_store, "create_embeddings", lambda: object())
    monkeypatch.setattr(opensearch_store, "prepare_vectorstore", lambda *_a, **_kw: object())

    indexed: list[str] = []
    monkeypatch.setattr(
        uploader,
        "index_chunks",
        lambda vs, chunks, _emb, _cfg, **_kw: indexed.extend(c.metadata["source"] for c in chunks) or vs,
    )

    summary = runner.run_ingestion(cfg)
    assert summary.urls_updated == 1
    assert set(indexed) == {pdf_url}

