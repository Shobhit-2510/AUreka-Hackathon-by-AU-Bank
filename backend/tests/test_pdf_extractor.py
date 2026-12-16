from unittest.mock import Mock

from crawler import fetcher, pdf_extractor, policy


def test_pdf_fetch_with_allow_pdf(monkeypatch):
    fake_reader = Mock()
    fake_reader.return_value.pages = [Mock(extract_text=lambda: "AU Bank Schedule of Charges " * 10)]
    monkeypatch.setattr(pdf_extractor, "PdfReader", fake_reader)
    pdf_resp = Mock(
        status_code=200,
        url="https://www.au.bank.in/charges.pdf",
        headers={"Content-Type": "application/pdf", "Content-Length": "100"},
        content=b"%PDF-1.4 fake",
    )
    pdf_resp.iter_content.return_value = iter([])
    fake_session = Mock()
    fake_session.get.return_value = pdf_resp
    monkeypatch.setattr(policy, "get_http_session", lambda *_a, **_kw: fake_session)

    doc, reason = fetcher.fetch_public_webpage(
        "https://www.au.bank.in/charges.pdf", allow_pdf=True
    )
    assert reason is None
    assert doc is not None
    assert doc.metadata["content_type"] == "pdf"
    pdf_resp.close.assert_called_once()
