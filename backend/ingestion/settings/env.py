import os
from pathlib import Path

from settings.constants import REPO_ROOT


def _strip_inline_comment(raw: str) -> str:
    """Strip an unquoted inline # comment without disturbing empty values."""
    cleaned = raw.strip()
    if cleaned.startswith("#"):
        return ""
    for sep in (" #", "\t#"):
        if sep in cleaned:
            cleaned = cleaned.split(sep, 1)[0].strip()
    return cleaned


def env_str(name: str, default: str = "") -> str:
    """Read a stripped string environment variable with inline comment removal."""
    return _strip_inline_comment(os.getenv(name, "")) or default


def env_required(name: str) -> str:
    """Read a required non-empty environment variable."""
    value = os.getenv(name, "").strip()
    if not value:
        raise KeyError(name)
    return value


def env_positive_int(name: str, default: int | None = None) -> int | None:
    """Read an optional positive integer environment variable."""
    raw = env_str(name)
    if not raw:
        return default
    value = int(raw)
    if value < 1:
        raise ValueError(f"{name} must be greater than 0")
    return value


def env_bool(name: str, default: bool = False) -> bool:
    """Read a boolean environment variable (true/false)."""
    raw = env_str(name).lower()
    return default if not raw else raw == "true"


def resolve_repo_path(raw_path: str, default: Path, repo_root: Path = REPO_ROOT) -> Path:
    """Resolve empty, relative, or repo-rooted '/backend/...' paths cleanly on Windows and Linux."""
    cleaned = _strip_inline_comment(raw_path)
    if not cleaned:
        return default

    posix_path = cleaned.replace("\\", "/")
    if posix_path == "/backend" or posix_path.startswith("/backend/"):
        return (repo_root / posix_path.lstrip("/")).resolve()

    candidate = Path(cleaned)
    return candidate if candidate.is_absolute() else (repo_root / posix_path.lstrip("/")).resolve()
