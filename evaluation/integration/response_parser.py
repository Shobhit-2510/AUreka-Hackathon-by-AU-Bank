"""Phase 5 - Response Normalization, Citation Extraction, Streaming Parsing, and Observability Tracking."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from integration.schemas import CitationItem


def is_homepage_fallback_url(raw_url: str | None) -> bool:
    """Return True when a citation points only to the AU Bank root homepage rather than a specific resource."""
    val = (raw_url or "").strip()
    if not val:
        return False
    try:
        parsed = urlparse(val)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    if not (host == "au.bank.in" or host.endswith(".au.bank.in") or host == "aubank.in" or host.endswith(".aubank.in")):
        return False
    return (parsed.path or "/").strip("/") == "" and not parsed.query


def classify_homepage_fallback_citations(citations: list[CitationItem]) -> bool:
    """True when citations are present but every citation is only a bank homepage fallback link."""
    if not citations:
        return False
    return all(is_homepage_fallback_url(c.url) for c in citations)


OBSERVABILITY_FIELDS = (
    "retrieved_document_ids",
    "retrieved_source_urls",
    "retrieved_chunks",
    "retrieval_scores",
    "reranking_scores",
    "retrieval_latency_ms",
    "generation_latency_ms",
    "ttft_ms",
    "cache_status",
    "backend_version",
)


@dataclass
class NormalizedBackendResponse:
    """Intermediate normalized structure returned by response_parser before binding run metadata."""

    actual_answer: str
    actual_citations: list[CitationItem] = field(default_factory=list)
    suggested_questions: list[str] = field(default_factory=list)
    raw_backend_status: str | None = None
    backend_session_id: str | None = None
    retrieved_document_ids: list[str] | None = None
    retrieved_source_urls: list[str] | None = None
    retrieved_chunks: list[Any] | None = None
    retrieval_scores: list[float] | None = None
    reranking_scores: list[float] | None = None
    retrieval_latency_ms: float | None = None
    generation_latency_ms: float | None = None
    ttft_ms: float | None = None
    cache_status: str | None = None
    backend_version: str | None = None
    unavailable_metrics: list[str] = field(default_factory=list)


def _coerce_optional_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _coerce_optional_int(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _coerce_optional_str_list(val: Any) -> list[str] | None:
    if val is None or not isinstance(val, list):
        return None
    cleaned = [str(item) for item in val if item is not None and str(item).strip()]
    return cleaned


def _coerce_optional_float_list(val: Any) -> list[float] | None:
    if val is None or not isinstance(val, list):
        return None
    out: list[float] = []
    for item in val:
        f = _coerce_optional_float(item)
        if f is not None:
            out.append(f)
    return out


def extract_citations(raw_data: dict[str, Any]) -> list[CitationItem]:
    """Normalize `sources` / `citations` / `references` matching frontend/src/services/chatService.js."""
    raw_sources = raw_data.get("sources")
    if raw_sources is None:
        raw_sources = raw_data.get("citations")
    if raw_sources is None:
        raw_sources = raw_data.get("references")
    if not isinstance(raw_sources, list):
        return []

    citations: list[CitationItem] = []
    for src in raw_sources:
        if isinstance(src, str):
            text = src.strip()
            if text:
                if text.startswith(("http://", "https://")):
                    citations.append(CitationItem(title="AU Bank Reference", url=text))
                else:
                    citations.append(CitationItem(title=text, url=""))
            continue
        if not isinstance(src, dict):
            continue
        title = src.get("title") or src.get("name") or src.get("label") or "AU Bank Reference"
        url = src.get("url") or src.get("link") or src.get("href") or src.get("source_url") or ""
        citations.append(
            CitationItem(
                title=str(title).strip() or "AU Bank Reference",
                url=str(url).strip(),
                document_id=str(src["document_id"]) if src.get("document_id") is not None else (
                    str(src["doc_id"]) if src.get("doc_id") is not None else None
                ),
                chunk_id=str(src["chunk_id"]) if src.get("chunk_id") is not None else None,
                page_number=_coerce_optional_int(src.get("page_number")),
                score=_coerce_optional_float(src.get("score")),
            )
        )
    return citations


def parse_json_response(
    raw_payload: Any,
    *,
    headers: dict[str, str] | None = None,
    ttft_ms: float | None = None,
) -> NormalizedBackendResponse:
    """
    Normalize a parsed JSON/text backend response without fabricating missing retrieval internals.
    Mirrors normalizeChatResponse() aliases in frontend/src/services/chatService.js.
    """
    header_map = {k.lower(): v for k, v in (headers or {}).items()}

    if not isinstance(raw_payload, dict):
        answer = raw_payload if isinstance(raw_payload, str) else ""
        unavailable = list(OBSERVABILITY_FIELDS)
        return NormalizedBackendResponse(
            actual_answer=answer,
            raw_backend_status="success" if answer.strip() else None,
            ttft_ms=ttft_ms,
            backend_version=header_map.get("x-backend-version") or header_map.get("x-app-version"),
            cache_status=header_map.get("x-cache"),
            unavailable_metrics=[f for f in unavailable if not (f == "ttft_ms" and ttft_ms is not None)],
        )

    answer_raw = None
    for key in ("answer", "response", "reply", "message", "content"):
        if raw_payload.get(key) is not None:
            answer_raw = raw_payload[key]
            break
    answer = str(answer_raw) if answer_raw is not None else ""

    citations = extract_citations(raw_payload)

    raw_followups = None
    for key in ("suggested_questions", "follow_up_questions", "followUps", "suggestions"):
        if raw_payload.get(key) is not None:
            raw_followups = raw_payload[key]
            break
    suggested_questions = (
        [str(item).strip() for item in raw_followups if isinstance(item, str) and item.strip()]
        if isinstance(raw_followups, list)
        else []
    )

    retrieved_document_ids = _coerce_optional_str_list(
        raw_payload.get("retrieved_document_ids")
        if raw_payload.get("retrieved_document_ids") is not None
        else raw_payload.get("retrieved_doc_ids")
    )
    retrieved_source_urls = _coerce_optional_str_list(
        raw_payload.get("retrieved_source_urls")
        if raw_payload.get("retrieved_source_urls") is not None
        else raw_payload.get("retrieved_urls")
    )

    raw_chunks = (
        raw_payload.get("retrieved_chunks")
        if raw_payload.get("retrieved_chunks") is not None
        else raw_payload.get("contexts")
    )
    retrieved_chunks = raw_chunks if isinstance(raw_chunks, list) else None

    retrieval_scores = _coerce_optional_float_list(raw_payload.get("retrieval_scores"))
    reranking_scores = _coerce_optional_float_list(
        raw_payload.get("reranking_scores")
        if raw_payload.get("reranking_scores") is not None
        else raw_payload.get("rerank_scores")
    )

    retrieval_latency_ms = _coerce_optional_float(
        raw_payload.get("retrieval_latency_ms")
        if raw_payload.get("retrieval_latency_ms") is not None
        else header_map.get("x-retrieval-latency-ms")
    )
    generation_latency_ms = _coerce_optional_float(
        raw_payload.get("generation_latency_ms")
        if raw_payload.get("generation_latency_ms") is not None
        else header_map.get("x-generation-latency-ms")
    )

    raw_cache = (
        raw_payload.get("cache_status")
        if raw_payload.get("cache_status") is not None
        else raw_payload.get("cache_hit")
    )
    if raw_cache is None and header_map.get("x-cache") is not None:
        raw_cache = header_map.get("x-cache")
    cache_status = (
        ("hit" if raw_cache else "miss")
        if isinstance(raw_cache, bool)
        else (str(raw_cache) if raw_cache is not None else None)
    )

    backend_version_raw = (
        raw_payload.get("backend_version")
        or raw_payload.get("version")
        or raw_payload.get("git_commit")
        or header_map.get("x-backend-version")
        or header_map.get("x-app-version")
    )
    backend_version = str(backend_version_raw).strip() if backend_version_raw else None

    backend_session = raw_payload.get("session_id") or raw_payload.get("sessionId")
    raw_status = raw_payload.get("status")

    field_values: dict[str, Any] = {
        "retrieved_document_ids": retrieved_document_ids,
        "retrieved_source_urls": retrieved_source_urls,
        "retrieved_chunks": retrieved_chunks,
        "retrieval_scores": retrieval_scores,
        "reranking_scores": reranking_scores,
        "retrieval_latency_ms": retrieval_latency_ms,
        "generation_latency_ms": generation_latency_ms,
        "ttft_ms": ttft_ms,
        "cache_status": cache_status,
        "backend_version": backend_version,
    }
    unavailable_metrics = [name for name in OBSERVABILITY_FIELDS if field_values.get(name) is None]

    return NormalizedBackendResponse(
        actual_answer=answer,
        actual_citations=citations,
        suggested_questions=suggested_questions,
        raw_backend_status=str(raw_status) if raw_status is not None else None,
        backend_session_id=str(backend_session).strip() if backend_session else None,
        retrieved_document_ids=retrieved_document_ids,
        retrieved_source_urls=retrieved_source_urls,
        retrieved_chunks=retrieved_chunks,
        retrieval_scores=retrieval_scores,
        reranking_scores=reranking_scores,
        retrieval_latency_ms=retrieval_latency_ms,
        generation_latency_ms=generation_latency_ms,
        ttft_ms=ttft_ms,
        cache_status=cache_status,
        backend_version=backend_version,
        unavailable_metrics=unavailable_metrics,
    )


def parse_sse_or_ndjson_lines(
    lines: list[str],
    *,
    headers: dict[str, str] | None = None,
    ttft_ms: float | None = None,
) -> NormalizedBackendResponse:
    """
    Reassemble SSE (`data: ...`) or NDJSON token/metadata events into a NormalizedBackendResponse.
    If the payload already provides an assembled `answer`, keep it authoritative; otherwise join streamed deltas.
    """
    text_parts: list[str] = []
    merged_meta: dict[str, Any] = {}

    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith(":") or line.startswith("event:") or line.startswith("id:"):
            continue
        if line.startswith("data:"):
            line = line[5:].strip()
        if not line or line == "[DONE]":
            continue

        try:
            event_obj = json.loads(line)
        except json.JSONDecodeError:
            text_parts.append(line)
            continue

        if isinstance(event_obj, dict):
            delta = event_obj.get("delta") or event_obj.get("token")
            if isinstance(delta, str):
                text_parts.append(delta)
            for meta_key in (
                "answer",
                "response",
                "reply",
                "sources",
                "citations",
                "references",
                "suggested_questions",
                "follow_up_questions",
                "status",
                "session_id",
                "retrieved_document_ids",
                "retrieved_source_urls",
                "retrieved_chunks",
                "retrieval_scores",
                "reranking_scores",
                "retrieval_latency_ms",
                "generation_latency_ms",
                "cache_status",
                "cache_hit",
                "backend_version",
            ):
                if event_obj.get(meta_key) is not None:
                    merged_meta[meta_key] = event_obj[meta_key]

    if "answer" not in merged_meta and "response" not in merged_meta and text_parts:
        merged_meta["answer"] = "".join(text_parts)

    return parse_json_response(merged_meta, headers=headers, ttft_ms=ttft_ms)
