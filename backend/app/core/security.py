import hmac
import os

from dotenv import load_dotenv
from fastapi import Header, HTTPException, status

from ingestion.config import ENV_FILE, _strip_comment


def require_admin_key(x_admin_key: str | None = Header(default=None)) -> None:
    """Validate optional X-Admin-Key header using constant-time comparison."""
    load_dotenv(ENV_FILE)
    expected = str(_strip_comment(os.getenv("ADMIN_API_KEY", "")) or "")
    if expected and not hmac.compare_digest(x_admin_key or "", expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid admin key")
