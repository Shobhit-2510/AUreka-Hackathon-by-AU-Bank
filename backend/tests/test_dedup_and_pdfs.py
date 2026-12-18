import json

from bs4 import BeautifulSoup
from langchain_core.documents import Document

from conftest import make_test_config
from db import repositories as db_repo
from ingestion.crawler import batch_loader, metadata, policy, sitemap
from ingestion.indexing import opensearch_store, uploader
from ingestion.pipeline import runner


def test_cross_url_dedup_and_linked_pdf_ingestion(monkeypatch, tmp_path):
    cfg = make_test_config(tmp_path / "vectorized_links.json", ingest_linked_pdfs=True)
    u1 = "https://www.au.bank.in/primary"
    u2 = "https://www.au.bank.in/alias"
    u3 = "https://www.au.bank.in/clone"
    pdf_url = "https://www.au.bank.in/docs/charges.pdf"

    html_links = '<a href="/docs/charges.pdf">Charges</a><a href="https://evil.com/x.pdf">Ext</a>'
    assert metadata.extract_linked_pdf_urls(BeautifulSoup(html_links, "html.parser"), u1) == [pdf_url]

    monkeypatch.setattr(sitemap, "load_sitemap_entries", lambda: {u1: None, u2: None, u3: None})
    monkeypatch.setattr(policy, "load_robots_parser", lambda *_a, **_kw: None)

    def _fake_probe(urls, *_a, on_batch_probed=None, **_kw):
        res = {u: (4, None, None) for u in urls}
        if on_batch_probed is not None:
            on_batch_probed(res)
        return res

    def _fake_load(urls, *_a, allow_pdf=False, **_kw):
        if allow_pdf:
            return [
                Document(
                    page_content="PDF fee schedule " * 15,
                    metadata={
                        "source": pdf_url,
                        "title": "charges.pdf",
                        "content_type": "pdf",
                        "page_count": 4,
                        "content_sha256": "pdf-hash",
                    },
                )
            ], {}
        return [
            Document(
                page_content="Primary page " * 20,
                metadata={
                    "source": u1,
                    "title": "Primary",
                    "canonical_url": u1,
                    "content_sha256": "same",
                    "linked_pdf_urls": [pdf_url],
                },
            ),
            Document(
                page_content="Alias page " * 20,
                metadata={
                    "source": u2,
                    "title": "Alias",
                    "canonical_url": u1,
                    "content_sha256": "other",
                },
            ),
            Document(
                page_content="Clone page " * 20,
                metadata={
                    "source": u3,
                    "title": "Clone",
                    "canonical_url": u3,
                    "content_sha256": "same",
                },
            ),
        ], {}

    indexed_sources: list[str] = []
    monkeypatch.setattr(batch_loader, "probe_public_pdfs", _fake_probe)
    monkeypatch.setattr(batch_loader, "load_public_documents", _fake_load)
    monkeypatch.setattr(opensearch_store, "create_embeddings", lambda: object())
    monkeypatch.setattr(opensearch_store, "prepare_vectorstore", lambda *_a, **_kw: None)

    def _fake_index(vs, chunks, _emb, _cfg, **_kw):
        indexed_sources.extend(c.metadata["source"] for c in chunks)
        return object()

    monkeypatch.setattr(uploader, "index_chunks", _fake_index)
    summary = runner.run_ingestion(cfg)

    assert set(indexed_sources) == {u1, pdf_url}
    assert summary.urls_updated == 2
    assert summary.urls_skipped == 2
    last_ok, runs = db_repo.load_crawl_runs(state_dir=cfg.crawl_history_file.parent)
    assert last_ok is not None
    assert len(runs) == 1

    saved_pdfs = db_repo.load_all_tracked_pdfs(state_dir=cfg.pdf_links_file.parent)
    assert saved_pdfs[pdf_url]["page_count"] == 4
    assert saved_pdfs[pdf_url]["vectorized"] is True
    assert saved_pdfs[pdf_url]["status"] == "vectorized"
    assert saved_pdfs[pdf_url]["source_urls"] == [u1]
