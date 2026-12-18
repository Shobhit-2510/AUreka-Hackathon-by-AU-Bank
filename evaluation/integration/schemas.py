"""Phase 5 - Strict Pydantic schemas for RAG backend discovery, normalized responses, failures, and summaries."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


ResponseStatus = Literal["success", "empty_response", "failed"]


class CitationItem(BaseModel):
    """Normalized source citation returned by AUra RAG backend."""

    title: str = "AU Bank Reference"
    url: str = ""
    document_id: Optional[str] = None
    chunk_id: Optional[str] = None
    page_number: Optional[int] = None
    score: Optional[float] = None


class TurnResponseRecord(BaseModel):
    """Captured response & observability record for one ordered conversation turn."""

    turn_number: int = Field(..., ge=1)
    user_query: str
    actual_answer: str = ""
    actual_citations: list[CitationItem] = Field(default_factory=list)
    suggested_questions: list[str] = Field(default_factory=list)
    retrieved_document_ids: Optional[list[str]] = None
    retrieved_source_urls: Optional[list[str]] = None
    retrieved_chunks: Optional[list[Any]] = None
    retrieval_scores: Optional[list[float]] = None
    reranking_scores: Optional[list[float]] = None
    http_status_code: Optional[int] = None
    end_to_end_latency_ms: Optional[float] = None
    queue_wait_ms: Optional[float] = None
    rate_limit_wait_ms: Optional[float] = None
    total_task_duration_ms: Optional[float] = None
    retrieval_latency_ms: Optional[float] = None
    generation_latency_ms: Optional[float] = None
    ttft_ms: Optional[float] = None
    request_timestamp: str
    response_timestamp: Optional[str] = None
    error_details: Optional[str] = None
    is_timeout: bool = False
    retry_count: int = 0
    cache_status: Optional[str] = None
    raw_backend_status: Optional[str] = None
    is_homepage_fallback_citation: bool = False
    substantive_answer_received: Optional[bool] = None


class CollectedResponseRecord(BaseModel):
    """Canonical Phase 5 captured chatbot response record for one benchmark test case."""

    question_id: str = Field(..., min_length=3)
    original_question: str = Field(..., min_length=1)
    question_type: str
    primary_category: Optional[str] = None
    language: str
    difficulty: str
    dataset_split: str
    actual_answer: str = ""
    actual_citations: list[CitationItem] = Field(default_factory=list)
    suggested_questions: list[str] = Field(default_factory=list)
    retrieved_document_ids: Optional[list[str]] = None
    retrieved_source_urls: Optional[list[str]] = None
    retrieved_chunks: Optional[list[Any]] = None
    retrieval_scores: Optional[list[float]] = None
    reranking_scores: Optional[list[float]] = None
    http_status_code: Optional[int] = None
    end_to_end_latency_ms: Optional[float] = None
    queue_wait_ms: Optional[float] = None
    rate_limit_wait_ms: Optional[float] = None
    total_task_duration_ms: Optional[float] = None
    retrieval_latency_ms: Optional[float] = None
    generation_latency_ms: Optional[float] = None
    ttft_ms: Optional[float] = None
    session_id: str = Field(..., min_length=3)
    request_timestamp: str
    response_timestamp: Optional[str] = None
    error_details: Optional[str] = None
    is_timeout: bool = False
    retry_count: int = 0
    cache_status: Optional[str] = None
    dataset_version: str
    backend_version: Optional[str] = None
    evaluation_run_id: str
    response_status: ResponseStatus = "success"
    raw_backend_status: Optional[str] = None
    is_abstained: bool = False
    is_homepage_fallback_citation: bool = False
    substantive_answer_received: Optional[bool] = None
    is_multi_turn: bool = False
    turn_responses: list[TurnResponseRecord] = Field(default_factory=list)
    reused_from_pilot: bool = False
    unavailable_metrics: list[str] = Field(default_factory=list)
    provisional_label: str = "PROVISIONAL_INTEGRATION_NOT_HUMAN_VERIFIED"


class FailedRequestRecord(BaseModel):
    """Failure log entry saved in data/responses/failed_requests.jsonl."""

    question_id: str
    original_question: str
    dataset_split: str
    session_id: str
    http_status_code: Optional[int] = None
    error_type: str
    error_details: str
    is_timeout: bool = False
    retry_count: int = 0
    request_timestamp: str
    response_timestamp: Optional[str] = None
    end_to_end_latency_ms: Optional[float] = None
    queue_wait_ms: Optional[float] = None
    rate_limit_wait_ms: Optional[float] = None
    total_task_duration_ms: Optional[float] = None
    evaluation_run_id: str
    dataset_version: str


class ConnectionCheckResult(BaseModel):
    """Connectivity check output for `--check-connection`."""

    checked_at: str
    base_url: str
    chat_endpoint: str
    target_url: str
    reachable: bool
    http_status_code: Optional[int] = None
    response_time_ms: Optional[float] = None
    health_probe_status: str
    chat_probe_status: str
    backend_version: Optional[str] = None
    error_details: Optional[str] = None
    blocker_reason: Optional[str] = None


class BackendDiscoveryReport(BaseModel):
    """Architecture and API contract report written to results/api_discovery_summary.json."""

    discovered_at: str
    repository_root: str
    backend_dir_status: str
    eval_dir_status: str
    implemented_backend_files: list[str] = Field(default_factory=list)
    implemented_eval_files: list[str] = Field(default_factory=list)
    frontend_service_files: list[str] = Field(default_factory=list)
    actual_architecture_summary: str
    api_base_url: str
    chat_endpoint: str
    session_endpoint: str
    feedback_endpoint: str
    voice_endpoints: dict[str, str] = Field(default_factory=dict)
    http_method: str = "POST"
    request_payload_schema: dict[str, Any] = Field(default_factory=dict)
    response_payload_schema: dict[str, Any] = Field(default_factory=dict)
    auth_requirements: str
    session_id_handling: str
    streaming_supported: bool
    streaming_notes: str
    citation_structure: dict[str, Any] = Field(default_factory=dict)
    retrieved_document_availability: str
    retrieval_scores_availability: str
    latency_and_tracing_availability: str
    local_backend_startup_command: Optional[str] = None
    external_service_dependencies: list[str] = Field(default_factory=list)
    git_commit: Optional[str] = None
    tcp_port_open: bool = False
    connectivity_probe_error: Optional[str] = None
    blockers: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
