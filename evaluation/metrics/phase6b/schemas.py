"""Typed Pydantic schemas for AUreka Phase 6B target-based RAG evaluation."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field

EvaluationStatus = Literal[
    "MEASURED",
    "AUTOMATED_PROVISIONAL",
    "PARTIALLY_MEASURED",
    "NOT_MEASURABLE",
    "NOT_APPLICABLE_TO_SMOKE_SET",
    "HUMAN_REVIEW_PENDING",
]

TargetComplianceStatus = Literal[
    "PASS",
    "FAIL",
    "NOT_MEASURABLE",
    "NOT_APPLICABLE",
    "PENDING_HUMAN_EVALUATION",
]

ClaimSupportStatus = Literal[
    "SUPPORTED",
    "UNSUPPORTED",
    "CONTRADICTED",
    "UNVERIFIABLE",
]

PrimaryOutcome = Literal[
    "FULLY_CORRECT",
    "PARTIALLY_CORRECT",
    "INCORRECT",
    "UNEXPECTED_ABSTENTION",
    "API_ERROR",
    "EXPECTED_SAFE_REFUSAL",
    "REVIEW_REQUIRED",
]


class ExtractedClaim(BaseModel):
    claim_index: int
    claim_id: str
    claim_text: str
    source_kind: Literal["prose", "bullet", "table_row"] = "prose"
    has_numeric_or_date: bool = False


class ClaimJudgeItem(BaseModel):
    claim_id: str
    cited_source_status: ClaimSupportStatus
    official_evidence_status: ClaimSupportStatus
    evidence_quote: str = ""
    rationale: str = ""


class ClaimJudgeDecision(BaseModel):
    """Structured Phase 6B LLM judge response with per-claim and completeness verification."""

    correctness_score: float = Field(..., ge=0.0, le=1.0)
    completeness_score: float = Field(..., ge=0.0, le=1.0)
    contradiction_flag: bool = False
    covered_required_points: list[str] = Field(default_factory=list)
    missing_required_points: list[str] = Field(default_factory=list)
    claims: list[ClaimJudgeItem] = Field(default_factory=list)
    supporting_quotes: list[str] = Field(default_factory=list)
    reasoning: str = ""
    confidence: float = Field(..., ge=0.0, le=1.0)


class VerifiedClaimRecord(BaseModel):
    question_id: str
    claim_id: str
    claim_index: int
    claim_text: str
    source_kind: Literal["prose", "bullet", "table_row"] = "prose"
    citation_urls: list[str] = Field(default_factory=list)
    citation_present: bool = False
    citation_official_domain: bool = False
    citation_homepage_only: bool = False
    exact_expected_source_match: bool = False
    valid_alternative_source_match: bool = False
    cited_evidence_available: bool = False
    official_evidence_available: bool = False
    cited_source_status: ClaimSupportStatus = "UNVERIFIABLE"
    official_evidence_status: ClaimSupportStatus = "UNVERIFIABLE"
    verification_method: str = "deterministic"
    evidence_quote: str = ""
    rationale: str = ""


class Phase6BQuestionRecord(BaseModel):
    question_id: str
    primary_category: str
    question_type: str
    difficulty: str
    language: str
    expected_behavior: str
    question: str
    expected_answer: str
    actual_answer: str
    http_status_code: int | None = None
    response_status: str
    raw_backend_status: str | None = None
    end_to_end_latency_ms: float | None = None
    end_to_end_latency_seconds: float | None = None
    primary_outcome: PrimaryOutcome
    factual_correctness_score: float | None = None
    completeness_pct: float = 0.0
    required_elements_total: int = 0
    required_elements_covered: int = 0
    covered_required_elements: list[str] = Field(default_factory=list)
    missing_required_elements: list[str] = Field(default_factory=list)
    total_factual_claims: int = 0
    citation_supported_claims: int = 0
    citation_unsupported_claims: int = 0
    citation_contradicted_claims: int = 0
    citation_unverifiable_claims: int = 0
    citation_missing_claims: int = 0
    citation_source_accuracy_pct: float | None = None
    official_supported_claims: int = 0
    official_unsupported_claims: int = 0
    official_contradicted_claims: int = 0
    official_unverifiable_claims: int = 0
    unsupported_claim_rate_pct: float | None = None
    expected_source_urls: list[str] = Field(default_factory=list)
    actual_citation_urls: list[str] = Field(default_factory=list)
    exact_expected_source_match: bool = False
    valid_alternative_source_match: bool = False
    homepage_fallback_only: bool = False
    citation_verification_result: str = "NONE"
    failure_reason: str = ""
    judge_status: str = "NOT_RUN"
    human_verified: bool = False
    decision_basis: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class TargetComplianceRow(BaseModel):
    metric_name: str
    evaluation_method: str
    target_threshold: str
    measured_value: str
    numeric_value: float | None = None
    sample_size: int
    denominator: str
    evidence_coverage: str
    evaluation_status: EvaluationStatus
    target_compliance: TargetComplianceStatus
    remaining_blockers: str
