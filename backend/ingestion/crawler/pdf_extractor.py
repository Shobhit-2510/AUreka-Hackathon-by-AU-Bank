import io
from urllib.parse import urlparse

from langchain_core.documents import Document
import requests

from crawler.metadata import compute_content_sha256
from settings.rules import MAX_PDF_BYTES, MIN_PAGE_CHARS

try:
    from pypdf import PdfReader
except ImportError:  # pragma: no cover - optional fallback when pypdf is absent
    PdfReader = None


def _read_bounded_bytes(response: requests.Response, max_bytes: int) -> bytes | None:
    """Read response bytes up to max_bytes, returning None if exceeded."""
    chunks = (
        response.iter_content(chunk_size=65536)
        if callable(getattr(response, "iter_content", None))
        else ()
    )
    buf = bytearray()
    for part in chunks if hasattr(chunks, "__iter__") else ():
        if isinstance(part, (bytes, bytearray)):
            buf.extend(part)
            if len(buf) > max_bytes:
                return None
    raw = bytes(buf) if buf else response.content
    return None if len(raw) > max_bytes else raw


def _extract_pdf_text(raw_bytes: bytes) -> str:
    """Extract clean text across all pages of a PDF byte payload."""
    if PdfReader is None:
        return ""
    reader = PdfReader(io.BytesIO(raw_bytes))
    return "\n".join(
        line.strip()
        for page in reader.pages
        for line in (page.extract_text() or "").splitlines()
        if line.strip()
    )


def extract_pdf_from_response(
    response: requests.Response, source_url: str, requested_url: str
) -> tuple[Document | None, str | None]:
    """Validate response size and parse a downloaded PDF payload into a Document."""
    if PdfReader is None:
        return None, "pypdf unavailable for PDF ingestion"
    content_len = response.headers.get("Content-Length", "")
    if content_len.isdigit() and int(content_len) > MAX_PDF_BYTES:
        return None, f"PDF exceeds max bytes ({content_len})"
    raw_bytes = _read_bounded_bytes(response, MAX_PDF_BYTES)
    if raw_bytes is None:
        return None, f"PDF exceeds max bytes ({MAX_PDF_BYTES})"

    try:
        text = _extract_pdf_text(raw_bytes)
    except Exception as exc:
        return None, f"PDF parse error ({exc})"
    if len(text) < MIN_PAGE_CHARS:
        return None, f"insufficient PDF text ({len(text)} chars)"

    metadata: dict[str, object] = {
        "source": source_url,
        "title": urlparse(source_url).path.rsplit("/", 1)[-1] or source_url,
        "content_type": "pdf",
        "content_sha256": compute_content_sha256(text),
    }
    if source_url != requested_url:
        metadata["requested_url"] = requested_url
    return Document(page_content=text, metadata=metadata), None
