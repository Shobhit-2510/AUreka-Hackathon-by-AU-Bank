import hmac
import os

from dotenv import load_dotenv
from fastapi import Header, HTTPException, status

from ingestion.config import ENV_FILE, _strip_comment


def require_admin_key(x_admin_key: str | None = Header(default=None)) -> None:
    """Validate X-Admin-Key header using constant-time comparison (fail-closed by default)."""
    load_dotenv(ENV_FILE)
    expected = str(_strip_comment(os.getenv("ADMIN_API_KEY", "")) or "")
    allow_unauth = (
        str(_strip_comment(os.getenv("ALLOW_UNAUTHENTICATED_ADMIN", "")) or "").lower() == "true"
    )
    if not expected:
        if allow_unauth:
            return
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Admin API authentication is not configured",
        )
    if not hmac.compare_digest(x_admin_key or "", expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid admin key")
