from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
import time


def save_json_atomic(path: Path, data: dict) -> None:
    """Atomically write JSON data to disk using a temporary file and os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False, suffix=".tmp"
    ) as tmp_file:
        tmp_path = Path(tmp_file.name)
        try:
            json.dump(data, tmp_file, indent=2, ensure_ascii=False)
            tmp_file.write("\n")
        except BaseException:
            tmp_file.close()
            tmp_path.unlink(missing_ok=True)
            raise
    for attempt in range(5):
        try:
            os.replace(tmp_path, path)
            return
        except PermissionError:
            if attempt == 4:
                tmp_path.unlink(missing_ok=True)
                raise
            time.sleep(0.05 * (attempt + 1))


def read_json_dict(path: Path) -> dict:
    """Read a JSON object from disk, returning an empty dict if missing or blank."""
    if not path.exists():
        return {}
    raw_text = path.read_text(encoding="utf-8").strip()
    if not raw_text:
        return {}
    parsed = json.loads(raw_text)
    if not isinstance(parsed, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return parsed


def parse_iso_datetime(raw: object, fallback_tz=None) -> datetime | None:
    """Parse an ISO-8601 timestamp string and attach fallback_tz if timezone-naive."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.replace(tzinfo=fallback_tz) if dt.tzinfo is None and fallback_tz is not None else dt
