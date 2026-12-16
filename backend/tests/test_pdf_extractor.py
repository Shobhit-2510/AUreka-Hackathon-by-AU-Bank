from unittest.mock import Mock

import pymupdf

from ingestion.crawler import fetcher, policy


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
    assert "AU Bank Schedule of Charges" in doc.page_content
    pdf_resp.close.assert_called_once()
