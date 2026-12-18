from unittest.mock import Mock

import pymupdf

from ingestion.crawler import fetcher, pdf_extractor, policy
from ingestion.indexing import chunker


def test_pdf_fetch_with_allow_pdf(monkeypatch):
    with pymupdf.open() as pdf_doc:
        page = pdf_doc.new_page()
        page.insert_textbox((72, 72, 500, 700), "AU Bank Schedule of Charges\n" * 8)
        pdf_bytes = pdf_doc.tobytes()

    pdf_resp = Mock(
        status_code=200,
        url="https://www.au.bank.in/charges.pdf",
        headers={"Content-Type": "application/pdf", "Content-Length": str(len(pdf_bytes))},
        content=pdf_bytes,
    )
    pdf_resp.iter_content.return_value = iter([pdf_bytes])
    fake_session = Mock()
    fake_session.get.return_value = pdf_resp
    monkeypatch.setattr(policy, "get_http_session", lambda *_a, **_kw: fake_session)

    doc, reason = fetcher.fetch_public_webpage(
        "https://www.au.bank.in/charges.pdf", allow_pdf=True
    )
    assert reason is None
    assert doc is not None
    assert doc.metadata["content_type"] == "pdf"
    assert doc.metadata["page_count"] == 1
    assert "AU Bank Schedule of Charges" in doc.page_content
    pdf_resp.close.assert_called_once()


def test_pdf_extracts_tables_compatible_with_table_chunker_and_skips_over_max_pages():
    with pymupdf.open() as pdf_doc:
        p1 = pdf_doc.new_page()
        p1.insert_text((50, 40), "AU Bank Savings Account Interest Rates " * 3)
        p1.draw_rect(pymupdf.Rect(50, 70, 320, 130))
        p1.draw_line((50, 100), (320, 100))
        p1.draw_line((185, 70), (185, 130))
        p1.insert_text((60, 90), "Account")
        p1.insert_text((195, 90), "Rate")
        p1.insert_text((60, 120), "Savings")
        p1.insert_text((195, 120), "7.25%")
        for i in range(2):
            extra = pdf_doc.new_page()
            extra.insert_text((50, 50), f"Additional page {i + 2}")
        pdf_bytes = pdf_doc.tobytes()

    page_count, err = pdf_extractor.inspect_pdf_bytes(pdf_bytes)
    assert err is None
    assert page_count == 3

    doc, err = pdf_extractor.extract_pdf_from_bytes(
        pdf_bytes, "https://www.au.bank.in/rates.pdf", "https://www.au.bank.in/rates.pdf", max_pages=5
    )
    assert err is None
    assert doc is not None
    assert doc.metadata["page_count"] == 3
    assert "|Account|Rate|" in doc.page_content or "| Account | Rate |" in doc.page_content
    assert "|---|" in doc.page_content
    chunks = chunker.split_documents_table_aware([doc])
    assert any("Savings" in c.page_content and "7.25%" in c.page_content for c in chunks)

    too_long_doc, too_long_err = pdf_extractor.extract_pdf_from_bytes(
        pdf_bytes, "https://www.au.bank.in/rates.pdf", "https://www.au.bank.in/rates.pdf", max_pages=2
    )
    assert too_long_doc is None
    assert too_long_err == "PDF exceeds max pages (3 > 2)"


def test_pdf_extractor_falls_back_when_pymupdf4llm_fails_or_is_empty(monkeypatch):
    with pymupdf.open() as pdf_doc:
        page = pdf_doc.new_page()
        page.insert_textbox((72, 72, 500, 700), "AU Bank MITC Fee Schedule\n" * 8)
        pdf_bytes = pdf_doc.tobytes()

    monkeypatch.setattr(
        pdf_extractor.pymupdf4llm,
        "to_markdown",
        lambda *_a, **_kw: (_ for _ in ()).throw(OSError("libGL.so.1 missing")),
    )
    doc, err = pdf_extractor.extract_pdf_from_bytes(
        pdf_bytes, "https://www.au.bank.in/mitc.pdf", "https://www.au.bank.in/mitc.pdf"
    )
    assert err is None
    assert doc is not None
    assert "AU Bank MITC Fee Schedule" in doc.page_content

    monkeypatch.setattr(pdf_extractor.pymupdf4llm, "to_markdown", lambda *_a, **_kw: "   ")
    doc_empty, err_empty = pdf_extractor.extract_pdf_from_bytes(
        pdf_bytes, "https://www.au.bank.in/mitc.pdf", "https://www.au.bank.in/mitc.pdf"
    )
    assert err_empty is None
    assert doc_empty is not None
    assert "AU Bank MITC Fee Schedule" in doc_empty.page_content


def test_pdf_extractor_reports_unavailable_when_pymupdf_missing(monkeypatch):
    monkeypatch.setattr(pdf_extractor, "pymupdf", None)
    doc, err = pdf_extractor.extract_pdf_from_bytes(
        b"%PDF-1.4", "https://www.au.bank.in/mitc.pdf", "https://www.au.bank.in/mitc.pdf"
    )
    assert doc is None
    assert err == "pymupdf unavailable for PDF ingestion"


def test_probe_public_pdf_caches_only_within_max_pages(monkeypatch, tmp_path):
    with pymupdf.open() as pdf_doc:
        for i in range(3):
            pdf_doc.new_page().insert_text((50, 50), f"Page {i + 1}")
        pdf_bytes = pdf_doc.tobytes()

    def _mock_resp():
        resp = Mock(
            status_code=200,
            url="https://www.au.bank.in/doc.pdf",
            headers={"Content-Type": "application/pdf", "Content-Length": str(len(pdf_bytes))},
            content=pdf_bytes,
        )
        resp.iter_content.return_value = iter([pdf_bytes])
        return resp

    fake_session = Mock()
    fake_session.get.side_effect = lambda *_a, **_kw: _mock_resp()
    monkeypatch.setattr(policy, "get_http_session", lambda *_a, **_kw: fake_session)

    ok_cache = tmp_path / "ok.pdf"
    pages, reason = fetcher.probe_public_pdf(
        "https://www.au.bank.in/doc.pdf", cache_path=ok_cache, max_pages=5
    )
    assert pages == 3
    assert reason is None
    assert ok_cache.exists()

    long_cache = tmp_path / "long.pdf"
    pages, reason = fetcher.probe_public_pdf(
        "https://www.au.bank.in/doc.pdf", cache_path=long_cache, max_pages=2
    )
    assert pages == 3
    assert reason == "PDF exceeds max pages (3 > 2)"
    assert not long_cache.exists()
