import hashlib
import json
from unittest.mock import Mock

from bs4 import BeautifulSoup
from langchain_core.documents import Document

from db import repositories as db_repo
from ingestion.crawler import fetcher, metadata, policy
from test_html_parser import SAMPLE_HTML
from ingestion.tracking import link_state


def test_extract_metadata_and_fetch_attach_canonical_and_sha256(monkeypatch):
    soup = BeautifulSoup(SAMPLE_HTML, "html.parser")
    meta = metadata.extract_metadata(soup, "https://www.au.bank.in/value?ref=menu", text="hello")
    assert meta["canonical_url"] == "https://www.au.bank.in/savings-account/au-value"
    assert meta["content_sha256"] == hashlib.sha256(b"hello").hexdigest()

    fake_response = Mock(
        status_code=200,
        url="https://www.au.bank.in/savings-account/au-value",
        headers={"Content-Type": "text/html; charset=utf-8"},
        encoding="utf-8",
        text=SAMPLE_HTML,
    )
    fake_session = Mock()
    fake_session.get.return_value = fake_response
    monkeypatch.setattr(policy, "get_http_session", lambda *_args, **_kwargs: fake_session)

    doc, reason = fetcher.fetch_public_webpage("https://www.au.bank.in/savings-account/au-value")
    assert reason is None
    assert doc is not None
    assert "| Branch Type | AMB / FD | Fee / Note |" in doc.page_content
    assert doc.metadata["canonical_url"] == "https://www.au.bank.in/savings-account/au-value"
    assert doc.metadata["content_sha256"] == hashlib.sha256(doc.page_content.encode("utf-8")).hexdigest()
    fake_response.close.assert_called_once()

    pdf_response = Mock(
        status_code=200,
        url="https://www.au.bank.in/charges.pdf",
        headers={"Content-Type": "application/pdf"},
    )
    fake_session.get.return_value = pdf_response
    doc, reason = fetcher.fetch_public_webpage("https://www.au.bank.in/charges.pdf")
    assert doc is None
    assert reason == "non-HTML content-type (application/pdf)"
    pdf_response.close.assert_called_once()


def test_canonical_ignores_invalid_href_and_persists_metadata(tmp_path):
    bad_html = '<html><head><link rel="canonical" href="javascript:alert(1)"></head><body></body></html>'
    assert "canonical_url" not in metadata.extract_metadata(
        BeautifulSoup(bad_html, "html.parser"), "https://www.au.bank.in/test"
    )

    doc = Document(
        page_content="A" * 120,
        metadata={
            "source": "https://www.au.bank.in/test",
            "title": "Test Page",
            "canonical_url": "https://www.au.bank.in/test",
            "content_sha256": "abc123",
        },
    )
    chunk = Document(page_content=doc.page_content, metadata=dict(doc.metadata))
    record_file = tmp_path / "vectorized_links.json"
    tracked: dict[str, dict] = {}

    link_state.record_batch(tracked, [doc], [chunk], record_file)
    saved = db_repo.load_all_tracked_urls(state_dir=record_file.parent)
    entry = saved["https://www.au.bank.in/test"]
    assert entry["canonical_url"] == "https://www.au.bank.in/test"
    assert entry["content_sha256"] == "abc123"
