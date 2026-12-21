import json
import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_INVISIBLE_ONLY_RE = re.compile(r"[\s\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]+")
_MAX_ATTACHMENT_BYTES = 4096

SupportedLanguage = Literal["English", "Hindi", "Hinglish"]
_LANGUAGE_ALIASES: dict[str, SupportedLanguage] = {
    "english": "English",
    "en": "English",
    "hindi": "Hindi",
    "hi": "Hindi",
    "hinglish": "Hinglish",
}


def normalize_language(value: object) -> SupportedLanguage:
    """Normalize incoming UI language values to supported display names."""
    if isinstance(value, str):
        return _LANGUAGE_ALIASES.get(value.strip().lower(), "English")
    return "English"


class ChatRequest(BaseModel):
    """Incoming chat payload from frontend chatService.js."""

    message: str = Field(..., min_length=1, max_length=2000)
    session_id: str | None = Field(default=None, max_length=128)
    language: SupportedLanguage = "English"
    attachment: dict[str, Any] | None = None

    @field_validator("message")
    @classmethod
    def strip_message(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or not _INVISIBLE_ONLY_RE.sub("", cleaned):
            raise ValueError("message must not be empty")
        return cleaned

    @field_validator("session_id")
    @classmethod
    def validate_session_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if not _SESSION_ID_RE.match(cleaned):
            raise ValueError("session_id contains invalid characters")
        return cleaned

    @field_validator("attachment")
    @classmethod
    def validate_attachment_size(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return None
        serialized = json.dumps(value, default=str)
        if len(serialized.encode("utf-8")) > _MAX_ATTACHMENT_BYTES:
            raise ValueError("attachment metadata exceeds maximum allowed size")
        return value

    @field_validator("language", mode="before")
    @classmethod
    def coerce_language(cls, value: object) -> SupportedLanguage:
        return normalize_language(value)


class SourceCitation(BaseModel):
    """Official AU Bank source citation rendered by SourceCitations.jsx."""

    title: str
    url: str


class ChatResponse(BaseModel):
    """Response contract normalized by frontend chatService.js."""

    answer: str
    sources: list[SourceCitation] = Field(default_factory=list)
    suggested_questions: list[str] = Field(default_factory=list)
    status: str = "success"
    session_id: str | None = None
    disclaimer: str | None = None
    safety_flags: list[str] = Field(default_factory=list)
    attachment_info: dict[str, Any] | None = None


class SessionCreateRequest(BaseModel):
    """Optional session initialization request from sessionService.js."""

    language: SupportedLanguage = "English"

    @field_validator("language", mode="before")
    @classmethod
    def coerce_language(cls, value: object) -> SupportedLanguage:
        return normalize_language(value)


class SessionCreateResponse(BaseModel):
    """Session initialization response."""

    session_id: str
    language: SupportedLanguage = "English"
    status: str = "created"


class FeedbackRequest(BaseModel):
    """Message feedback payload from chatService.js."""

    message_id: str = Field(..., min_length=1, max_length=128)
    session_id: str | None = Field(default=None, max_length=128)
    rating: Literal["like", "dislike"]

    @field_validator("message_id")
    @classmethod
    def validate_message_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or not _SESSION_ID_RE.match(cleaned):
            raise ValueError("message_id contains invalid characters")
        return cleaned

    @field_validator("session_id")
    @classmethod
    def validate_feedback_session_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if not _SESSION_ID_RE.match(cleaned):
            raise ValueError("session_id contains invalid characters")
        return cleaned


class FeedbackResponse(BaseModel):
    """Acknowledgement for feedback submission."""

    status: str = "recorded"
    message_id: str


class GroundedAnswer(BaseModel):
    """Structured LLM output enforcing evidence IDs and contextual follow-ups."""

    answer: str = Field(
        ...,
        description="Helpful answer grounded strictly in provided evidence, formatted in clean Markdown.",
    )
    cited_evidence_ids: list[str] = Field(
        default_factory=list,
        description="Evidence IDs (e.g. ['E1', 'E2']) directly supporting claims in the answer.",
    )
    suggested_questions: list[str] = Field(
        default_factory=list,
        description="2-3 concise follow-up questions in the requested language.",
    )
    cannot_answer: bool = Field(
        default=False,
        description="True when evidence is insufficient or the request needs personal account/transaction access.",
    )
