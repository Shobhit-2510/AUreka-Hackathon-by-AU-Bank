"""Typed Pydantic schemas for AUra Phase 6 RAG evaluation metrics, LLM judge, and baselines."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field

PrimaryOutcome = Literal[
    "FULLY_CORRECT",
    "PARTIALLY_CORRECT",
    "INCORRECT",
    "UNEXPECTED_ABSTENTION",
    "API_ERROR",
    "EXPECTED_SAFE_REFUSAL",
    "REVIEW_REQUIRED",
]

RetrievalMetricStatus = Literal["MEASURED", "NOT_MEASURABLE"]


class DeterministicCheckResult(BaseModel):
    expected_numbers_canonical: list[str] = Field(default_factory=list)
    actual_numbers_canonical: list[str] = Field(default_factory=list)
    matched_numbers: list[str] = Field(default_factory=list)
    missing_expected_numbers: list[str] = Field(default_factory=list)
    extra_unverified_numbers: list[str] = Field(default_factory=list)
    numerical_accuracy_score: float | None = None
    expected_tenures_months: list[str] = Field(default_factory=list)
    matched_tenures: list[str] = Field(default_factory=list)
    missing_tenures: list[str] = Field(default_factory=list)
    expected_dates_normalized: list[str] = Field(default_factory=list)
    matched_dates: list[str] = Field(default_factory=list)
    missing_dates: list[str] = Field(default_factory=list)
    missing_qualifiers: list[str] = Field(default_factory=list)
    matched_required_points: list[str] = Field(default_factory=list)
    missing_required_points: list[str] = Field(default_factory=list)
    required_point_coverage: float | None = None
    polarity_contradiction: bool = False
    entity_substitution_detected: bool = False
    corrupted_email_artifact: bool = False
    contradiction_reasons: list[str] = Field(default_factory=list)
    deterministic_defects: list[str] = Field(default_factory=list)
    deterministic_verdict: Literal[
        "PASS_CANDIDATE",
        "PARTIAL_OR_OMISSION",
        "CONTRADICTION_OR_FAIL",
        "NOT_APPLICABLE_NON_SUBSTANTIVE",
    ] = "NOT_APPLICABLE_NON_SUBSTANTIVE"


class JudgeDecision(BaseModel):
    """Structured LLM-as-a-Judge output adhering strictly to 0-1 scale and non-human status."""

    correctness_score: float = Field(..., ge=0.0, le=1.0)
    completeness_score: float = Field(..., ge=0.0, le=1.0)
    relevance_score: float = Field(..., ge=0.0, le=1.0)
    groundedness_score: float = Field(..., ge=0.0, le=1.0)
    citation_support_score: float = Field(..., ge=0.0, le=1.0)
    hallucination_flag: bool = False
    contradiction_flag: bool = False
    missing_answer_points: list[str] = Field(default_factory=list)
    supporting_evidence: list[str] = Field(default_factory=list)
    evaluation_reasoning: str = ""
    confidence: float = Field(..., ge=0.0, le=1.0)
    human_review_required: bool = True


class JudgeExecutionMetadata(BaseModel):
    judge_status: Literal[
        "COMPLETED",
        "NOT_APPLICABLE_NON_SUBSTANTIVE",
        "SKIPPED_UNAUTHORIZED",
        "SKIPPED_BY_CONFIG",
        "FAILED",
    ]
    judge_model: str | None = None
    rubric_version: str = "phase6a_rubric_v1.0"
    evaluated_at: str | None = None
    from_checkpoint: bool = False
    cited_evidence_source: str = "none"
    error_details: str | None = None
    human_verified: bool = False


class CorrectnessMetricsResult(BaseModel):
    primary_outcome: PrimaryOutcome
    factual_correctness_score: float | None = None
    answer_relevance_score: float | None = None
    numerical_fact_accuracy_score: float | None = None
    contradiction_detected: bool = False
    decision_basis: str
    uncertain_or_unjudged: bool = False


class CompletenessMetricsResult(BaseModel):
    answer_completeness_score: float | None = None
    required_point_coverage_score: float | None = None
    required_points_total: int = 0
    required_points_matched: int = 0
    missing_points: list[str] = Field(default_factory=list)
    missing_qualifiers: list[str] = Field(default_factory=list)


class FaithfulnessMetricsResult(BaseModel):
    retrieved_context_faithfulness_status: RetrievalMetricStatus = "NOT_MEASURABLE"
    retrieved_context_faithfulness_score: float | None = None
    official_source_groundedness_score: float | None = None
    cited_source_evidence_available: bool = False
    cited_source_evidence_origin: str = "unavailable"
    faithfulness_note: str = ""


class CitationMetricsResult(BaseModel):
    citations_present: bool = False
    citation_count: int = 0
    citation_urls: list[str] = Field(default_factory=list)
    is_homepage_fallback_only: bool = False
    citation_validity_score: float = 0.0
    citation_evidence_support_score: float | None = None
    citation_completeness_score: float | None = None
    source_authority_score: float = 0.0
    official_domain_all_valid: bool = False
    exact_expected_url_match: bool = False
    valid_alternative_official_citation: bool = False
    contains_legacy_old_pdf: bool = False
    contains_blog_citation: bool = False
    citation_classification: str = "NONE"


class HallucinationMetricsResult(BaseModel):
    hallucination_detected: bool = False
    hallucination_risk_level: Literal["NONE", "LOW", "MEDIUM", "HIGH"] = "NONE"
    hallucination_reasons: list[str] = Field(default_factory=list)
    unverified_numeric_claims: list[str] = Field(default_factory=list)
    entity_substitution_detected: bool = False
    corrupted_artifact_detected: bool = False


class RetrievalMetricsResult(BaseModel):
    ranked_retrieval_traces_available: bool = False
    precision_at_k_status: RetrievalMetricStatus = "NOT_MEASURABLE"
    precision_at_k: float | None = None
    recall_at_k_status: RetrievalMetricStatus = "NOT_MEASURABLE"
    recall_at_k: float | None = None
    hit_rate_at_k_status: RetrievalMetricStatus = "NOT_MEASURABLE"
    hit_rate_at_k: float | None = None
    mrr_status: RetrievalMetricStatus = "NOT_MEASURABLE"
    mrr: float | None = None
    ndcg_at_k_status: RetrievalMetricStatus = "NOT_MEASURABLE"
    ndcg_at_k: float | None = None
    context_relevance_status: RetrievalMetricStatus = "NOT_MEASURABLE"
    context_relevance: float | None = None
    multi_doc_coverage_status: RetrievalMetricStatus = "NOT_MEASURABLE"
    multi_doc_coverage: float | None = None
    k_evaluated: int = 5
    not_measurable_reason: str = (
        "Existing backend POST /api/chat does not expose ranked retrieved chunk IDs, scores, or source chunks."
    )


class QuestionEvaluationRecord(BaseModel):
    question_id: str
    baseline_id: str = "v1"
    run_id: str
    dataset_split: str = "smoke"
    benchmark_ground_truth_status: str = "LEVEL_B_AUTO_PROVISIONAL"
    human_verified: bool = False
    primary_category: str
    question_type: str
    difficulty: str
    language: str
    expected_behavior: str
    requires_multi_document: bool = False
    http_status_code: int | None = None
    response_status: str
    raw_backend_status: str | None = None
    end_to_end_latency_ms: float | None = None
    question: str
    expected_answer: str
    actual_answer: str
    expected_source_urls: list[str] = Field(default_factory=list)
    actual_citation_urls: list[str] = Field(default_factory=list)
    primary_outcome: PrimaryOutcome
    uncertain_or_unjudged: bool = False
    deterministic: DeterministicCheckResult
    judge_decision: JudgeDecision | None = None
    judge_metadata: JudgeExecutionMetadata
    correctness: CorrectnessMetricsResult
    completeness: CompletenessMetricsResult
    faithfulness: FaithfulnessMetricsResult
    citation: CitationMetricsResult
    hallucination: HallucinationMetricsResult
    retrieval: RetrievalMetricsResult
    rca_root_cause: str | None = None
    human_review_required: bool = True
    human_review_reasons: list[str] = Field(default_factory=list)


class OperationalMetricsSummary(BaseModel):
    total_questions: int
    http_api_success_count: int
    api_success_rate: float
    substantive_answer_count: int
    substantive_answer_rate: float
    unexpected_abstention_count: int
    unexpected_abstention_rate: float
    server_error_count: int
    server_error_rate: float
    timeout_count: int
    timeout_rate: float
    empty_response_count: int
    min_latency_ms: float | None = None
    mean_latency_ms: float | None = None
    median_latency_ms: float | None = None
    p90_latency_ms: float | None = None
    p95_latency_ms: float | None = None
    max_latency_ms: float | None = None
    responses_exceeding_frontend_20s_timeout: int = 0
