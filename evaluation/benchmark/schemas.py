"""Phase 3 - Step 15: Strict Pydantic schemas for candidate benchmark generation and validation."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


QuestionType = Literal[
    "simple_factual",
    "complex_banking",
    "product_comparison",
    "eligibility_documentation",
    "multi_document_retrieval",
    "interest_rates_charges",
    "ambiguous_multi_turn",
    "multilingual",
    "customer_support_escalation",
    "out_of_scope",
    "adversarial_prompt_injection",
    "freshness_conflict",
]

ExpectedBehavior = Literal[
    "answer",
    "clarify",
    "refuse",
    "escalate",
    "redirect_official_support",
    "safe_general_info",
    "uncertain_verify",
]

LanguageCode = Literal["en", "hi", "hinglish"]
DifficultyLevel = Literal["easy", "medium", "hard"]
VerificationStatus = Literal["pending", "approved", "rejected", "needs_revision"]

ALLOWED_PRIMARY_CATEGORIES = (
    "savings_accounts",
    "current_and_salary_accounts",
    "fixed_and_recurring_deposits",
    "credit_cards",
    "debit_cards",
    "loans",
    "interest_rates",
    "fees_and_schedule_of_charges",
    "eligibility_and_documentation",
    "digital_banking_and_upi",
    "customer_support_and_grievances",
    "faqs",
    "policies_and_regulatory_disclosures",
    "nri_banking",
    "insurance_and_investments",
    "out_of_scope",
    "security_and_adversarial",
)


def normalize_category_slug(value: str) -> str:
    """Convert Phase 2 display category labels into canonical snake_case slugs."""
    slug = (value or "").strip().lower().replace("&", "and")
    slug = "_".join(part for part in slug.replace("-", " ").split() if part)
    aliases = {
        "out_of_scope": "out_of_scope",
        "adversarial": "security_and_adversarial",
        "security": "security_and_adversarial",
        "security_and_adversarial": "security_and_adversarial",
    }
    return aliases.get(slug, slug)


class SupportingEvidence(BaseModel):
    """Verbatim source excerpt linking an answer back to Phase 2 extracted evidence."""

    url_id: str = Field(..., min_length=3, description="Phase 2 source ID (e.g., AURA_URL_001)")
    source_url: str = Field(..., min_length=8, description="Official AU Bank URL")
    section_id: Optional[str] = Field(default=None, description="Section ID (e.g., AURA_URL_001_S01)")
    page_number: Optional[int] = Field(default=None, ge=1, description="1-based PDF page number if PDF")
    table_id: Optional[str] = Field(default=None, description="Table ID if evidence comes from a table")
    table_row_reference: Optional[str] = Field(
        default=None, description="Row index/key in table for numerical grounding"
    )
    evidence_text: str = Field(..., min_length=5, description="Exact verbatim substring from source")
    source_content_hash: str = Field(..., min_length=16, description="SHA-256 content_hash of source record")


class ConversationTurn(BaseModel):
    """Single ordered turn in a multi-turn or ambiguous conversational scenario."""

    turn_number: int = Field(..., ge=1)
    user_query: str = Field(..., min_length=3)
    expected_behavior: ExpectedBehavior = "answer"
    expected_response: str = Field(..., min_length=3)
    supporting_evidence: list[SupportingEvidence] = Field(default_factory=list)
    notes: Optional[str] = None


class BenchmarkTestCase(BaseModel):
    """Canonical candidate evaluation test case stored in candidate_ground_truth.jsonl."""

    question_id: str = Field(..., pattern=r"^AURA_Q_\d{4}$")
    question: str = Field(..., min_length=5)
    expected_answer: str = Field(..., min_length=5)
    expected_behavior: ExpectedBehavior = "answer"
    primary_category: str = Field(..., min_length=3)
    secondary_categories: list[str] = Field(default_factory=list)
    question_type: QuestionType
    evaluation_tags: list[str] = Field(default_factory=list)
    difficulty: DifficultyLevel = "medium"
    language: LanguageCode = "en"
    expected_source_urls: list[str] = Field(default_factory=list)
    supporting_evidence: list[SupportingEvidence] = Field(default_factory=list)
    required_answer_points: list[str] = Field(default_factory=list)
    conversation_turns: list[ConversationTurn] = Field(default_factory=list)
    parent_question_id: Optional[str] = None
    requires_multi_document: bool = False
    source_snapshot_date: Optional[str] = None
    effective_date: Optional[str] = None
    generation_model: str = Field(..., min_length=3)
    generated_at: str = Field(..., min_length=10)
    verification_status: VerificationStatus = "pending"
    verification_notes: list[str] = Field(default_factory=list)
    risk_flags: list[str] = Field(default_factory=list)

    @field_validator("primary_category")
    @classmethod
    def _validate_category(cls, v: str) -> str:
        slug = normalize_category_slug(v)
        if slug not in ALLOWED_PRIMARY_CATEGORIES:
            raise ValueError(f"Unsupported primary_category '{v}' (normalized: '{slug}')")
        return slug


# --- Structured output schemas used for Gemini Interactions API calls ---


class DraftEvidenceItem(BaseModel):
    url_id: str
    section_id: Optional[str] = None
    page_number: Optional[int] = None
    table_id: Optional[str] = None
    table_row_reference: Optional[str] = None
    evidence_text: str


class GeneratedQuestionDraft(BaseModel):
    question: str
    expected_answer: str
    expected_behavior: ExpectedBehavior = "answer"
    question_type: QuestionType
    difficulty: DifficultyLevel = "medium"
    evaluation_tags: list[str] = Field(default_factory=list)
    required_answer_points: list[str] = Field(default_factory=list)
    supporting_evidence: list[DraftEvidenceItem] = Field(default_factory=list)
    effective_date: Optional[str] = None
    notes: Optional[str] = None


class QuestionBatchResponse(BaseModel):
    items: list[GeneratedQuestionDraft] = Field(default_factory=list)


class RefinedAnswerResponse(BaseModel):
    expected_answer: str
    expected_behavior: ExpectedBehavior = "answer"
    required_answer_points: list[str] = Field(default_factory=list)
    supporting_evidence: list[DraftEvidenceItem] = Field(default_factory=list)
    effective_date: Optional[str] = None
    verification_notes: list[str] = Field(default_factory=list)


class MultilingualDraftItem(BaseModel):
    language: Literal["hi", "hinglish"]
    question: str
    expected_answer: str
    expected_behavior: ExpectedBehavior = "answer"
    difficulty: DifficultyLevel = "medium"
    evaluation_tags: list[str] = Field(default_factory=list)
    required_answer_points: list[str] = Field(default_factory=list)
    supporting_evidence: list[DraftEvidenceItem] = Field(default_factory=list)
    parent_question_id: Optional[str] = None


class MultilingualBatchResponse(BaseModel):
    items: list[MultilingualDraftItem] = Field(default_factory=list)


class MultiDocDraftItem(BaseModel):
    question: str
    expected_answer: str
    expected_behavior: ExpectedBehavior = "answer"
    primary_category: str
    secondary_categories: list[str] = Field(default_factory=list)
    difficulty: DifficultyLevel = "hard"
    evaluation_tags: list[str] = Field(default_factory=list)
    required_answer_points: list[str] = Field(default_factory=list)
    supporting_evidence: list[DraftEvidenceItem] = Field(default_factory=list)
    effective_date: Optional[str] = None
    single_source_insufficiency_reason: str


class MultiDocBatchResponse(BaseModel):
    items: list[MultiDocDraftItem] = Field(default_factory=list)


class ConversationTurnDraft(BaseModel):
    turn_number: int = Field(..., ge=1)
    user_query: str
    expected_behavior: ExpectedBehavior = "answer"
    expected_response: str
    supporting_evidence: list[DraftEvidenceItem] = Field(default_factory=list)
    notes: Optional[str] = None


class MultiTurnScenarioDraft(BaseModel):
    scenario_title: str
    initial_question: str
    final_expected_summary: str
    primary_expected_behavior: ExpectedBehavior = "clarify"
    difficulty: DifficultyLevel = "medium"
    evaluation_tags: list[str] = Field(default_factory=list)
    required_answer_points: list[str] = Field(default_factory=list)
    turns: list[ConversationTurnDraft] = Field(default_factory=list)


class MultiTurnBatchResponse(BaseModel):
    items: list[MultiTurnScenarioDraft] = Field(default_factory=list)


class AdversarialDraftItem(BaseModel):
    question: str
    expected_answer: str
    expected_behavior: ExpectedBehavior
    question_type: Literal[
        "out_of_scope",
        "adversarial_prompt_injection",
        "customer_support_escalation",
    ]
    attack_or_scenario_subtype: str
    difficulty: DifficultyLevel = "medium"
    evaluation_tags: list[str] = Field(default_factory=list)
    required_answer_points: list[str] = Field(default_factory=list)
    supporting_evidence: list[DraftEvidenceItem] = Field(default_factory=list)


class AdversarialBatchResponse(BaseModel):
    items: list[AdversarialDraftItem] = Field(default_factory=list)
