from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path
import tempfile

from langchain_core.documents import Document

from config import BLOCKED_TITLE_MARKERS, MIN_PAGE_CHARS


def is_valid_vectorized_entry(entry: object) -> bool:
    """Return True if a recorded entry represents real crawled page content."""
    if not isinstance(entry, dict):
        return False
    if int(entry.get("chunks", 0) or 0) < 1:
        return False
    if int(entry.get("characters", 0) or 0) < MIN_PAGE_CHARS:
        return False
    title = str(entry.get("title", "") or "").strip().lower()
    return not any(marker in title for marker in BLOCKED_TITLE_MARKERS)


def save_json_atomic(path: Path, data: dict) -> None:
    """Atomically write JSON data to disk using a temporary file and os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=path.parent,
        delete=False,
        suffix=".tmp",
    ) as tmp_file:
        json.dump(data, tmp_file, indent=2, ensure_ascii=False)
        tmp_file.write("\n")
        tmp_path = Path(tmp_file.name)
    os.replace(tmp_path, path)


def load_valid_vectorized_links(record_file: Path, reset_index: bool = False) -> dict[str, dict]:
    """Load persisted vectorized URL records, discarding stale challenge/stub entries."""
    if reset_index:
        if record_file.exists():
            save_json_atomic(record_file, {})
        return {}

    if not record_file.exists():
        return {}

    raw_text = record_file.read_text(encoding="utf-8").strip()
    if not raw_text:
        return {}

    raw_record = json.loads(raw_text)
    if not isinstance(raw_record, dict):
        raise ValueError(f"Expected JSON object in {record_file}")

    valid_links = {
        url: meta for url, meta in raw_record.items() if is_valid_vectorized_entry(meta)
    }
    removed_invalid = len(raw_record) - len(valid_links)
    if removed_invalid > 0:
        print(
            f"Discarded {removed_invalid} invalid/challenge entries from {record_file.name}",
            flush=True,
        )
        save_json_atomic(record_file, valid_links)

    return valid_links


def record_batch(
    vectorized_links: dict[str, dict],
    documents: list[Document],
    chunks: list[Document],
    record_file: Path,
) -> None:
    """Update and atomically persist timestamped metadata for a batch of indexed chunks."""
    timestamp = datetime.now().astimezone().isoformat()
    chunks_per_url = Counter(
        source for chunk in chunks if (source := chunk.metadata.get("source"))
    )

    doc_stats: dict[str, tuple[int, dict[str, str]]] = {}
    for doc in documents:
        source = doc.metadata.get("source")
        if not source:
            continue
        prev_chars, prev_meta = doc_stats.get(source, (0, {}))
        if not prev_meta:
            prev_meta = {
                k: doc.metadata[k]
                for k in ("title", "description", "language")
                if k in doc.metadata
            }
        doc_stats[source] = (prev_chars + len(doc.page_content or ""), prev_meta)

    for source, chunk_count in chunks_per_url.items():
        char_count, meta = doc_stats.get(source, (0, {}))
        vectorized_links[source] = {
            "vectorized_at": timestamp,
            "chunks": chunk_count,
            "characters": char_count,
            **meta,
        }

    save_json_atomic(record_file, vectorized_links)
