from collections import Counter
import hashlib

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from ingestion.config import CHUNK_OVERLAP, CHUNK_SIZE, MAX_TABLE_CHUNK_CHARS
from ingestion.indexing.table_chunker import extract_prose_and_table_blocks, split_oversized_table


def assign_chunk_ids(chunks: list[Document]) -> list[Document]:
    """Attach deterministic IDs and chunk indices so re-indexing updates in place."""
    per_url_index: Counter[str] = Counter()
    for chunk in chunks:
        source_url = chunk.metadata.get("source", "")
        idx = per_url_index[source_url]
        per_url_index[source_url] += 1
        chunk.metadata["chunk_index"] = idx
        chunk.id = hashlib.sha256(f"{source_url}#{idx}".encode("utf-8")).hexdigest()
    return chunks


def create_text_splitter() -> RecursiveCharacterTextSplitter:
    """Create the configured recursive character text splitter."""
    return RecursiveCharacterTextSplitter(chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)


def split_documents_table_aware(
    documents: list[Document],
    splitter: RecursiveCharacterTextSplitter | None = None,
    max_table_chars: int = MAX_TABLE_CHUNK_CHARS,
) -> list[Document]:
    """Split documents while keeping Markdown tables atomic (repeating headers if oversized)."""
    text_splitter = splitter or create_text_splitter()
    chunks: list[Document] = []

    for doc in documents:
        title = str(doc.metadata.get("title", "") or "").strip()
        prefix = f"{title}\n" if title else ""
        for kind, block_lines in extract_prose_and_table_blocks(doc.page_content or ""):
            if kind == "table":
                joined = "\n".join(block_lines)
                pieces = (
                    [joined]
                    if len(joined) <= max_table_chars
                    else split_oversized_table(block_lines, max_table_chars)
                )
            else:
                pieces = text_splitter.split_text("\n".join(block_lines))

            for piece in pieces:
                content = piece if not prefix or piece.startswith(title) else f"{prefix}{piece}"
                chunks.append(Document(page_content=content, metadata=dict(doc.metadata)))

    return chunks
