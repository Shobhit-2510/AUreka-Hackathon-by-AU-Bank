import os
from pathlib import Path
from typing import Annotated

from dotenv import load_dotenv
from pydantic import BeforeValidator, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

INDEX_NAME = "website-documents"
EMBEDDING_MODEL = "FrontiersMind/EmbeddingNandi-450M"
ALLOWED_DOMAIN = "au.bank.in"
OFFICIAL_BANK_URL = "https://www.au.bank.in/"
ENV_FILE = Path(__file__).parents[1] / ".env"


def _clean_env_value(value: object) -> object:
    """Strip surrounding whitespace and unquoted inline # comments from .env strings."""
    if not isinstance(value, str):
        return value
    cleaned = value.strip()
    if cleaned.startswith("#"):
        return ""
    for sep in (" #", "\t#"):
        if sep in cleaned:
            cleaned = cleaned.split(sep, 1)[0].strip()
    return cleaned


CleanStr = Annotated[str, BeforeValidator(_clean_env_value)]
CleanInt = Annotated[int, BeforeValidator(_clean_env_value)]
CleanFloat = Annotated[float, BeforeValidator(_clean_env_value)]
CleanBool = Annotated[bool, BeforeValidator(_clean_env_value)]


class RetrievalConfig(BaseSettings):
    """Validated runtime configuration for hybrid retrieval, LLM generation, and FastAPI."""

    model_config = SettingsConfigDict(extra="ignore", populate_by_name=True)

    opensearch_url: CleanStr = Field(alias="OPENSEARCH_URL")
    opensearch_username: CleanStr = Field(alias="OPENSEARCH_USERNAME")
    opensearch_password: str = Field(alias="OPENSEARCH_PASSWORD")
    opensearch_timeout: CleanInt = Field(default=60, ge=1, alias="OPENSEARCH_TIMEOUT")
    index_name: CleanStr = Field(default=INDEX_NAME, alias="OPENSEARCH_INDEX_NAME")
    embedding_model: CleanStr = Field(default=EMBEDDING_MODEL, alias="EMBEDDING_MODEL")

    llm_model: CleanStr = Field(default="gemini/gemini-2.5-flash", alias="LLM_MODEL")
    llm_temperature: CleanFloat = Field(default=0.1, ge=0.0, le=1.0, alias="LLM_TEMPERATURE")
    llm_max_tokens: CleanInt = Field(default=2048, ge=64, alias="LLM_MAX_TOKENS")
    llm_timeout: CleanInt = Field(default=15, ge=1, alias="LLM_TIMEOUT")

    retrieval_k: CleanInt = Field(default=15, ge=1, alias="RETRIEVAL_K")
    final_top_k: CleanInt = Field(default=5, ge=1, alias="FINAL_TOP_K")
    reranker_model: CleanStr = Field(default="", alias="RERANKER_MODEL")
    history_window: CleanInt = Field(default=6, ge=0, alias="CHAT_HISTORY_WINDOW")
    cors_origins: CleanStr = Field(
        default="http://localhost:5173,http://127.0.0.1:5173",
        alias="CORS_ORIGINS",
    )
    rate_limit_enabled: CleanBool = Field(default=True, alias="RATE_LIMIT_ENABLED")
    rate_limit_chat_per_min: CleanInt = Field(default=20, ge=0, alias="RATE_LIMIT_CHAT_PER_MIN")
    rate_limit_session_per_min: CleanInt = Field(default=30, ge=0, alias="RATE_LIMIT_SESSION_PER_MIN")
    rate_limit_feedback_per_min: CleanInt = Field(default=60, ge=0, alias="RATE_LIMIT_FEEDBACK_PER_MIN")
    trust_proxy_headers: CleanBool = Field(default=False, alias="TRUST_PROXY_HEADERS")
    max_attachment_bytes: CleanInt = Field(default=4096, ge=256, alias="MAX_ATTACHMENT_BYTES")

    @property
    def http_auth(self) -> tuple[str, str]:
        return (self.opensearch_username, self.opensearch_password)

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


def load_retrieval_config(env_file: Path | None = None) -> RetrievalConfig:
    """Load backend/.env and return a validated RetrievalConfig."""
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    load_dotenv(env_file or ENV_FILE)
    return RetrievalConfig()
