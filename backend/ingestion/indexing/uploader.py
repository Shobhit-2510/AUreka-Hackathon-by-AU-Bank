from datetime import datetime
import time

from langchain_community.vectorstores import OpenSearchVectorSearch
from langchain_core.documents import Document
from langchain_huggingface import HuggingFaceEmbeddings
from opensearchpy.exceptions import (
    ConnectionError as OpenSearchConnectionError,
    ConnectionTimeout,
    TransportError,
)

from ingestion.config import (
    INDEX_NAME,
    IngestConfig,
    OPENSEARCH_ENGINE,
    OPENSEARCH_UPLOAD_MAX_ATTEMPTS,
)
from ingestion.indexing.opensearch_store import build_vectorstore, opensearch_client_kwargs


def index_chunks(
    vectorstore: OpenSearchVectorSearch | None,
    chunks: list[Document],
    embeddings: HuggingFaceEmbeddings,
    cfg: IngestConfig,
    checked_at: str | None = None,
) -> OpenSearchVectorSearch:
    """Embed chunks once and upload to OpenSearch with reconnect retries on transient failures."""
    ts = checked_at or datetime.now().astimezone().isoformat()
    for doc in chunks:
        doc.metadata.setdefault("is_active", True)
        doc.metadata.setdefault("last_checked_at", ts)

    texts = [doc.page_content for doc in chunks]
    metadatas = [doc.metadata for doc in chunks]
    ids = [doc.id for doc in chunks] if any(doc.id for doc in chunks) else None
    vectors = embeddings.embed_documents(texts)

    for attempt in range(1, OPENSEARCH_UPLOAD_MAX_ATTEMPTS + 1):
        try:
            if vectorstore is None:
                return OpenSearchVectorSearch.from_embeddings(
                    embeddings=vectors,
                    texts=texts,
                    embedding=embeddings,
                    metadatas=metadatas,
                    ids=ids,
                    opensearch_url=cfg.opensearch_url,
                    index_name=INDEX_NAME,
                    engine=OPENSEARCH_ENGINE,
                    **opensearch_client_kwargs(cfg),
                )

            vectorstore.add_embeddings(
                text_embeddings=zip(texts, vectors), metadatas=metadatas, ids=ids, bulk_size=1000
            )
            return vectorstore
        except (ConnectionTimeout, OpenSearchConnectionError, TransportError) as exc:
            if attempt == OPENSEARCH_UPLOAD_MAX_ATTEMPTS:
                raise
            delay = 2**attempt
            print(
                f"OpenSearch upload failed (attempt {attempt}/{OPENSEARCH_UPLOAD_MAX_ATTEMPTS}: "
                f"{exc}); reconnecting in {delay}s...",
                flush=True,
            )
            time.sleep(delay)
            if vectorstore is not None:
                vectorstore = build_vectorstore(cfg, embeddings)

    raise RuntimeError("Unreachable OpenSearch upload retry state")
