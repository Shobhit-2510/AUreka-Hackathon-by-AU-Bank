from urllib.parse import urlparse

from langchain_core.documents import Document
import requests

from ingestion.config import MAX_PDF_BYTES, MAX_PDF_PAGES, MIN_PAGE_CHARS
from ingestion.crawler.metadata import compute_content_sha256

try:
    import pymupdf
except ImportError:  # pragma: no cover - optional when pymupdf is absent
    pymupdf = None

try:
    import pymupdf4llm
except ImportError:  # pragma: no cover - optional fallback when pymupdf4llm is absent
    pymupdf4llm = None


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


def read_pdf_response_bytes(
    response: requests.Response,
    max_bytes: int = MAX_PDF_BYTES,
) -> tuple[bytes | None, str | None]:
    """Validate Content-Length and read bounded PDF payload bytes from an HTTP response."""
    content_len = response.headers.get("Content-Length", "")
    if content_len.isdigit() and int(content_len) > max_bytes:
        return None, f"PDF exceeds max bytes ({content_len})"
    raw_bytes = _read_bounded_bytes(response, max_bytes)
    if raw_bytes is None:
        return None, f"PDF exceeds max bytes ({max_bytes})"
    return raw_bytes, None


def inspect_pdf_bytes(raw_bytes: bytes) -> tuple[int | None, str | None]:
    """Return the PDF page count using PyMuPDF without running full Markdown extraction."""
    if pymupdf is None:
        return None, "pymupdf unavailable for PDF ingestion"
    try:
        with pymupdf.open(stream=raw_bytes, filetype="pdf") as doc:
            return int(doc.page_count), None
    except Exception as exc:
        return None, f"PDF parse error ({exc})"


def _extract_pdf_text(doc: "pymupdf.Document") -> str:
    """Extract Markdown via pymupdf4llm, falling back to plain PyMuPDF text on error or empty output."""
    if pymupdf4llm is not None:
        try:
            text = pymupdf4llm.to_markdown(doc).strip()
            if text:
                return text
        except Exception:
            pass
    return "\n\n".join(page.get_text("text") for page in doc).strip()


def extract_pdf_from_bytes(
    raw_bytes: bytes,
    source_url: str,
    requested_url: str,
    *,
    max_pages: int = MAX_PDF_PAGES,
) -> tuple[Document | None, str | None]:
    """Extract layout-aware Markdown text and tables from raw PDF bytes within max_pages."""
    if pymupdf is None:
        return None, "pymupdf unavailable for PDF ingestion"

    try:
        with pymupdf.open(stream=raw_bytes, filetype="pdf") as doc:
            page_count = int(doc.page_count)
            if page_count > max_pages:
                return None, f"PDF exceeds max pages ({page_count} > {max_pages})"
            text = _extract_pdf_text(doc)
    except Exception as exc:
        return None, f"PDF parse error ({exc})"

    if len(text) < MIN_PAGE_CHARS:
        return None, f"insufficient PDF text ({len(text)} chars)"

    metadata: dict[str, object] = {
        "source": source_url,
        "title": urlparse(source_url).path.rsplit("/", 1)[-1] or source_url,
        "content_type": "pdf",
        "page_count": page_count,
        "content_sha256": compute_content_sha256(text),
    }
    if source_url != requested_url:
        metadata["requested_url"] = requested_url
    return Document(page_content=text, metadata=metadata), None


def extract_pdf_from_response(
    response: requests.Response,
    source_url: str,
    requested_url: str,
    *,
    max_pages: int = MAX_PDF_PAGES,
) -> tuple[Document | None, str | None]:
    """Validate response size and parse a downloaded PDF payload into a Markdown Document."""
    if pymupdf is None:
        return None, "pymupdf unavailable for PDF ingestion"
    raw_bytes, err = read_pdf_response_bytes(response)
    if raw_bytes is None:
        return None, err
    return extract_pdf_from_bytes(raw_bytes, source_url, requested_url, max_pages=max_pages)
