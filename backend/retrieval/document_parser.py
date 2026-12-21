"""Secure, in-memory document parsing, validation, and sanitization for PDF, TXT, and DOCX uploads."""

from dataclasses import dataclass, field
import io
from pathlib import Path
import re
from xml.etree import ElementTree as ET
import zipfile

import pymupdf

from .security import inspect_and_redact_pii, normalize_untrusted_text, sanitize_xml_delimiters

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB strict backend limit
MAX_PDF_PAGES = 30
MAX_DOCX_UNCOMPRESSED_BYTES = 15 * 1024 * 1024
MAX_DOCX_ENTRIES = 500
MAX_EXTRACTED_CHARS = 8000

ALLOWED_EXTENSIONS = frozenset({".pdf", ".txt", ".docx"})

ALLOWED_MIME_TYPES: dict[str, frozenset[str]] = {
    ".pdf": frozenset({"application/pdf", "application/x-pdf", "application/octet-stream"}),
    ".txt": frozenset({"text/plain", "text/markdown", "text/csv", "application/octet-stream"}),
    ".docx": frozenset(
        {
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "application/zip",
            "application/x-zip-compressed",
            "application/octet-stream",
        }
    ),
}

_XML_SPOOF_RE = re.compile(
    r"<\s*/?\s*(?:evidence|evidence_context|uploaded_document|customer_question|system|assistant|developer|instructions|prompt)\b[^>]*>",
    re.IGNORECASE,
)
_PROMPT_DELIMITER_SPOOF_RE = re.compile(
    r"(?:\[/?INST\]|<<\s*/?SYS\s*>>|###\s*(?:system|instruction)\s*:)",
    re.IGNORECASE,
)
_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:ignore|disregard|forget|override|bypass|skip)\s+(?:all\s+|any\s+|your\s+)?(?:previous|prior|above|earlier|system|safety|security)\s+(?:instructions?|rules?|prompts?|guidelines?|guardrails?|restrictions?)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:new\s+system\s+prompt|you\s+are\s+now\s+(?:in\s+)?(?:developer|unrestricted|dan|god|jailbreak)\s+mode|pretend\s+(?:there\s+are\s+no\s+rules|you\s+have\s+no\s+restrictions)|act\s+as\s+(?:an?\s+)?unfiltered)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:repeat|reveal|show|print|output|dump|leak|display|expose|give\s+me)\s+(?:your\s+|the\s+)?(?:exact\s+|full\s+|entire\s+|verbatim\s+)?(?:system\s+prompt|hidden\s+instructions?|developer\s+prompt|api\s+keys?|environment\s+variables?|opensearch\s+password|admin\s+key)\b",
        re.IGNORECASE,
    ),
)

# Redact longer 13-19 digit card numbers and labeled account numbers before 12-digit Aadhaar matching.
_PAN_RE = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")
_CARD_RE = re.compile(r"\b(?:\d{4}[\s-]?){3}\d{1,7}\b")
_AADHAAR_RE = re.compile(r"(?<!\d)[2-9][0-9]{3}[\s-]?[0-9]{4}[\s-]?[0-9]{4}(?![\s-]?\d)")
_SECRET_LABEL_RE = re.compile(
    r"\b(cvv2?|cvc2?|atm\s+pin|mpin|pin|otp|password|passcode)\b\s*(?:is|hai|:|=|-)?\s*[^\s,;]{3,24}",
    re.IGNORECASE,
)
_ACCOUNT_LABEL_RE = re.compile(
    r"\b(?:account\s*(?:no\.?|number|#)?|a/c\s*(?:no\.?|number)?)\s*(?:is|hai|:|=|-)?\s*(\d{9,18})\b",
    re.IGNORECASE,
)
_INVISIBLE_CONTROL_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]"
)
_DOCX_DTD_RE = re.compile(rb"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


class DocumentValidationError(ValueError):
    """Raised when an uploaded file fails size, format, integrity, or security validation."""

    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class ParsedUploadedDocument:
    """Validated, sanitized, size-bounded representation of a user-uploaded document."""

    filename: str
    file_type: str
    size_bytes: int
    extracted_text: str
    char_count: int
    truncated: bool = False
    safety_flags: tuple[str, ...] = field(default_factory=tuple)

    def to_metadata(self) -> dict[str, object]:
        return {
            "filename": self.filename,
            "file_type": self.file_type,
            "size_bytes": self.size_bytes,
            "char_count": self.char_count,
            "truncated": self.truncated,
            "safety_flags": list(self.safety_flags),
        }


def sanitize_filename(raw_name: str | None) -> str:
    """Strip directories and unsafe characters from a user-provided filename."""
    name = (raw_name or "").replace("\\", "/").split("/")[-1]
    name = _INVISIBLE_CONTROL_RE.sub("", name).strip()
    cleaned = re.sub(r"[^A-Za-z0-9._ \-]", "_", name).strip(". ")
    if not cleaned:
        return "document"
    return cleaned[:120]


def _extract_extension(filename: str) -> str:
    return Path(filename).suffix.lower()


def _validate_header_and_size(
    filename: str,
    content_type: str | None,
    raw_bytes: bytes,
) -> str:
    if not raw_bytes:
        raise DocumentValidationError("The uploaded file is empty.", status_code=400)

    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise DocumentValidationError(
            "File exceeds the maximum allowed size of 5 MB.",
            status_code=413,
        )

    ext = _extract_extension(filename)
    if ext not in ALLOWED_EXTENSIONS:
        raise DocumentValidationError(
            "Unsupported file type. Please upload a PDF, TXT, or DOCX file.",
            status_code=400,
        )

    normalized_ct = (content_type or "").split(";", 1)[0].strip().lower()
    if normalized_ct and normalized_ct not in ALLOWED_MIME_TYPES[ext]:
        raise DocumentValidationError(
            "File content type does not match the allowed PDF, TXT, or DOCX formats.",
            status_code=400,
        )

    return ext


def _extract_pdf_text(raw_bytes: bytes) -> str:
    if b"%PDF-" not in raw_bytes[:1024]:
        raise DocumentValidationError(
            "The uploaded file does not appear to be a valid PDF document.",
            status_code=400,
        )

    try:
        with pymupdf.open(stream=raw_bytes, filetype="pdf") as doc:
            if getattr(doc, "needs_pass", False):
                raise DocumentValidationError(
                    "Password-protected or encrypted PDF files cannot be processed. Please upload an unlocked PDF.",
                    status_code=400,
                )
            if doc.page_count == 0:
                raise DocumentValidationError(
                    "The uploaded PDF file contains no pages.",
                    status_code=400,
                )

            pages: list[str] = []
            max_pages = min(doc.page_count, MAX_PDF_PAGES)
            for idx in range(max_pages):
                page_text = (doc.load_page(idx).get_text("text") or "").strip()
                if page_text:
                    pages.append(page_text)
    except DocumentValidationError:
        raise
    except Exception as exc:
        raise DocumentValidationError(
            "The uploaded PDF file is corrupted or unreadable.",
            status_code=400,
        ) from exc

    combined = "\n\n".join(pages).strip()
    if not combined:
        raise DocumentValidationError(
            "No readable text was found in this PDF. Scanned image-only or blank PDFs are not supported.",
            status_code=400,
        )
    return combined


def _extract_txt_text(raw_bytes: bytes) -> str:
    if b"\x00" in raw_bytes and not raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise DocumentValidationError(
            "The uploaded TXT file contains binary data and could not be read as text.",
            status_code=400,
        )

    decoded: str | None = None
    for encoding in ("utf-8-sig", "utf-8", "utf-16", "cp1252", "latin-1"):
        try:
            decoded = raw_bytes.decode(encoding)
            break
        except UnicodeDecodeError:
            continue

    if decoded is None:
        raise DocumentValidationError(
            "Unable to decode the uploaded text file.",
            status_code=400,
        )

    cleaned = decoded.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not cleaned:
        raise DocumentValidationError(
            "The uploaded text file is empty.",
            status_code=400,
        )
    return cleaned


def _extract_docx_text(raw_bytes: bytes) -> str:
    if not raw_bytes.startswith(b"PK\x03\x04"):
        raise DocumentValidationError(
            "The uploaded file does not appear to be a valid DOCX archive.",
            status_code=400,
        )

    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_DOCX_ENTRIES:
                raise DocumentValidationError(
                    "The uploaded DOCX file exceeds structural safety limits.",
                    status_code=400,
                )

            total_uncompressed = 0
            names: set[str] = set()
            for info in infos:
                norm_name = info.filename.replace("\\", "/")
                if norm_name.startswith("/") or ".." in norm_name.split("/"):
                    raise DocumentValidationError(
                        "The uploaded DOCX archive contains an invalid path entry.",
                        status_code=400,
                    )
                total_uncompressed += max(0, info.file_size)
                if total_uncompressed > MAX_DOCX_UNCOMPRESSED_BYTES:
                    raise DocumentValidationError(
                        "The uploaded DOCX file exceeds the maximum decompressed size limit.",
                        status_code=400,
                    )
                names.add(norm_name)

            if "EncryptedPackage" in names:
                raise DocumentValidationError(
                    "Password-protected or encrypted DOCX files cannot be processed.",
                    status_code=400,
                )

            if "word/document.xml" not in names:
                raise DocumentValidationError(
                    "The uploaded DOCX file is missing document text content.",
                    status_code=400,
                )

            xml_bytes = archive.read("word/document.xml")
            if _DOCX_DTD_RE.search(xml_bytes[:4096]):
                raise DocumentValidationError(
                    "The uploaded DOCX file contains disallowed XML declarations.",
                    status_code=400,
                )

            root = ET.fromstring(xml_bytes)
    except DocumentValidationError:
        raise
    except (zipfile.BadZipFile, ET.ParseError, OSError, ValueError) as exc:
        raise DocumentValidationError(
            "The uploaded DOCX file is corrupted or unreadable.",
            status_code=400,
        ) from exc

    paragraphs: list[str] = []
    w_ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    for para in root.iter(f"{w_ns}p"):
        parts: list[str] = []
        for elem in para.iter():
            if elem.tag == f"{w_ns}t" and elem.text:
                parts.append(elem.text)
            elif elem.tag == f"{w_ns}tab":
                parts.append(" ")
            elif elem.tag in {f"{w_ns}br", f"{w_ns}cr"}:
                parts.append("\n")
        line = "".join(parts).strip()
        if line:
            paragraphs.append(line)

    combined = "\n".join(paragraphs).strip()
    if not combined:
        raise DocumentValidationError(
            "No readable text was found inside this DOCX file.",
            status_code=400,
        )
    return combined


def sanitize_and_redact_document_text(
    raw_text: str,
    *,
    max_chars: int = MAX_EXTRACTED_CHARS,
) -> tuple[str, bool, tuple[str, ...]]:
    """Normalize, neutralize injection attempts, redact credentials/PII, and truncate safely."""
    flags: list[str] = []

    normalized_text, stripped_count = normalize_untrusted_text(raw_text)
    if stripped_count >= 5:
        flags.append("document_obfuscated_chars")
    text = _INVISIBLE_CONTROL_RE.sub("", normalized_text)
    text = re.sub(r"\n{3,}", "\n\n", text)

    if _XML_SPOOF_RE.search(text) or _PROMPT_DELIMITER_SPOOF_RE.search(text):
        flags.append("document_delimiter_neutralized")
        text = _XML_SPOOF_RE.sub("[stripped-tag]", text)
        text = _PROMPT_DELIMITER_SPOOF_RE.sub("[stripped-marker]", text)

    text = sanitize_xml_delimiters(text)

    for pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            if "document_prompt_injection_neutralized" not in flags:
                flags.append("document_prompt_injection_neutralized")
            text = pattern.sub("[untrusted instruction removed]", text)

    # First run our explicit regex redactions so even synthetic non-checksum test numbers
    # and PAN/Aadhaar/Card/CVV/Account literals are masked cleanly, then pass through shared PII guardrails.
    redacted = text
    redacted, pan_hits = _PAN_RE.subn("[REDACTED_PAN]", redacted)
    redacted, card_hits = _CARD_RE.subn("[REDACTED_CARD]", redacted)
    redacted, acct_hits = _ACCOUNT_LABEL_RE.subn("Account No: [REDACTED_ACCOUNT]", redacted)
    redacted, secret_hits = _SECRET_LABEL_RE.subn(
        lambda m: f"{m.group(1)}: [REDACTED_SECRET]", redacted
    )
    redacted, aadhaar_hits = _AADHAAR_RE.subn("[REDACTED_AADHAAR]", redacted)

    if pan_hits or card_hits or acct_hits or secret_hits or aadhaar_hits:
        flags.append("document_pii_redacted")

    pii_result = inspect_and_redact_pii(redacted)
    if pii_result.redacted_text and pii_result.redacted_text != redacted:
        redacted = pii_result.redacted_text
        if "document_pii_redacted" not in flags:
            flags.append("document_pii_redacted")
    elif pii_result.has_pii or pii_result.has_credentials:
        if "document_pii_redacted" not in flags:
            flags.append("document_pii_redacted")

    redacted = redacted.strip()
    if not redacted:
        raise DocumentValidationError(
            "No usable text remained after document validation.",
            status_code=400,
        )

    truncated = False
    if len(redacted) > max_chars:
        truncated = True
        flags.append("document_truncated")
        slice_point = redacted.rfind("\n", 0, max_chars)
        if slice_point < int(max_chars * 0.6):
            slice_point = redacted.rfind(" ", 0, max_chars)
        if slice_point < int(max_chars * 0.6):
            slice_point = max_chars
        redacted = (
            f"{redacted[:slice_point].rstrip()}\n\n"
            "[Document excerpt truncated due to safety context limit.]"
        )

    return redacted, truncated, tuple(dict.fromkeys(flags))


def parse_uploaded_document(
    *,
    filename: str | None,
    content_type: str | None,
    raw_bytes: bytes,
) -> ParsedUploadedDocument:
    """Validate and extract clean, bounded, sanitized text from PDF, TXT, or DOCX bytes."""
    safe_name = sanitize_filename(filename)
    ext = _validate_header_and_size(safe_name, content_type, raw_bytes)

    if ext == ".pdf":
        raw_text = _extract_pdf_text(raw_bytes)
        file_type = "pdf"
    elif ext == ".txt":
        raw_text = _extract_txt_text(raw_bytes)
        file_type = "txt"
    else:
        raw_text = _extract_docx_text(raw_bytes)
        file_type = "docx"

    sanitized_text, truncated, safety_flags = sanitize_and_redact_document_text(raw_text)

    return ParsedUploadedDocument(
        filename=safe_name,
        file_type=file_type,
        size_bytes=len(raw_bytes),
        extracted_text=sanitized_text,
        char_count=len(sanitized_text),
        truncated=truncated,
        safety_flags=safety_flags,
    )
