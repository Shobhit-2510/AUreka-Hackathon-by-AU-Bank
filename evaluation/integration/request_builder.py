"""Phase 5 - Outbound Chat Payload Builder, Production Host Guard, and Secret Redaction."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse


DEFAULT_LANGUAGE_MAP: dict[str, str] = {
    "en": "English",
    "hi": "Hindi",
    "hinglish": "Hinglish",
}

SENSITIVE_HEADER_KEYS = {
    "authorization",
    "x-api-key",
    "api-key",
    "proxy-authorization",
    "x-auth-token",
}

FORBIDDEN_GROUND_TRUTH_KEYS = {
    "expected_answer",
    "supporting_evidence",
    "required_answer_points",
    "expected_behavior",
    "expected_source_urls",
    "fact_check_issues",
    "verification_notes",
    "risk_reasons",
}


def map_language_for_api(raw_language: str | None, language_map: dict[str, str] | None = None) -> str:
    """Map benchmark ISO/short language labels ('en', 'hi', 'hinglish') to frontend API strings."""
    mapping = {k.lower(): v for k, v in (language_map or DEFAULT_LANGUAGE_MAP).items()}
    val = str(raw_language or "en").strip()
    if val in {"English", "Hindi", "Hinglish"}:
        return val
    return mapping.get(val.lower(), "English")


def validate_target_base_url(
    base_url: str,
    *,
    allow_production_api: bool = False,
    production_host_patterns: list[str] | None = None,
) -> str:
    """Enforce http/https scheme and block unauthorized requests against live AU Bank production domains."""
    cleaned = (base_url or "").strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"Invalid AURA API base URL: {cleaned!r}")

    host = (parsed.hostname or "").lower()
    patterns = [p.lower() for p in (production_host_patterns or ["aubank.in", "au.bank.in"])]
    is_prod_host = any(host == pat or host.endswith(f".{pat}") or pat in host for pat in patterns)

    if is_prod_host and not allow_production_api:
        raise PermissionError(
            f"Blocked attempt to query live production host '{host}' without explicit user approval "
            f"(allow_production_api=False). Configure a local or authorized staging backend instead."
        )
    return cleaned


def build_auth_headers(
    api_key: str | None = None,
    auth_header: str = "Authorization",
    auth_scheme: str = "Bearer",
) -> dict[str, str]:
    """Build outbound JSON request headers with optional environment-driven authentication."""
    headers: dict[str, str] = {
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    secret = (api_key or "").strip()
    if secret:
        header_name = auth_header.strip() or "Authorization"
        scheme = auth_scheme.strip()
        headers[header_name] = f"{scheme} {secret}".strip() if scheme and header_name.lower() == "authorization" else secret
    return headers


def redact_headers(headers: dict[str, str] | None) -> dict[str, str]:
    """Mask all credential/authorization header values prior to logging or error persistence."""
    if not headers:
        return {}
    sanitized: dict[str, str] = {}
    for k, v in headers.items():
        if k.lower() in SENSITIVE_HEADER_KEYS or "key" in k.lower() or "token" in k.lower() or "secret" in k.lower():
            sanitized[k] = "***REDACTED***"
        else:
            sanitized[k] = v
    return sanitized


def redact_secret_text(text: str, secrets: list[str] | None = None) -> str:
    """Scrub any accidental secret strings or Bearer tokens from exception/log text."""
    result = text
    for sec in secrets or []:
        if sec and len(sec) >= 4:
            result = result.replace(sec, "***REDACTED***")
    return result


def build_chat_payload(
    case: dict[str, Any],
    *,
    session_id: str,
    query_override: str | None = None,
    language_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    """
    Build the exact outbound request payload matching frontend/src/services/chatService.js.
    Guarantees expected answers, evidence excerpts, and evaluation metadata are never sent to the API.
    """
    raw_query = query_override if query_override is not None else case.get("question", "")
    message = str(raw_query).strip()
    if not message:
        raise ValueError(f"Empty question text for {case.get('question_id', 'unknown')}.")

    payload: dict[str, Any] = {
        "message": message,
        "session_id": session_id,
        "language": map_language_for_api(case.get("language"), language_map),
    }

    assert_no_ground_truth_leakage(payload)
    return payload


def build_session_init_payload(
    raw_language: str | None,
    language_map: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build payload for optional POST /api/session endpoint matching frontend/src/services/sessionService.js."""
    return {"language": map_language_for_api(raw_language, language_map)}


def assert_no_ground_truth_leakage(payload: dict[str, Any]) -> None:
    """Fail immediately if any ground-truth or evaluation-only field appears in outbound payload."""
    leaked = FORBIDDEN_GROUND_TRUTH_KEYS.intersection(payload.keys())
    if leaked:
        raise ValueError(f"Refusing request: ground-truth fields leaked into API payload: {sorted(leaked)}")
