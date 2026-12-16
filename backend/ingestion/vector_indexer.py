from collections import Counter
import hashlib
import time

from langchain_community.vectorstores import OpenSearchVectorSearch
from langchain_core.documents import Document
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from opensearchpy import OpenSearch
from opensearchpy.exceptions import (
    ConnectionError as OpenSearchConnectionError,
    ConnectionTimeout,
    TransportError,
)
import torch

from config import CHUNK_OVERLAP, CHUNK_SIZE, EMBEDDING_MODEL, INDEX_NAME, IngestConfig

UPLOAD_MAX_ATTEMPTS = 3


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
    return RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
    )


def create_embeddings() -> HuggingFaceEmbeddings:
    """Initialize HuggingFaceEmbeddings with float32 on CPU to avoid slow bfloat16 emulation."""
    model_kwargs: dict[str, object] = {"trust_remote_code": True}
    if not torch.cuda.is_available():
        model_kwargs["model_kwargs"] = {"dtype": torch.float32}

    return HuggingFaceEmbeddings(
        model_name=EMBEDDING_MODEL,
        model_kwargs=model_kwargs,
        encode_kwargs={"batch_size": 8},
        show_progress=True,
    )


def _opensearch_client_kwargs(config: IngestConfig) -> dict[str, object]:
    return {
        "http_auth": config.http_auth,
        "use_ssl": True,
        "verify_certs": True,
        "timeout": config.opensearch_timeout,
        "max_retries": 5,
        "retry_on_timeout": True,
    }


def _build_vectorstore(
    config: IngestConfig,
    embeddings: HuggingFaceEmbeddings,
) -> OpenSearchVectorSearch:
    return OpenSearchVectorSearch(
        opensearch_url=config.opensearch_url,
        index_name=INDEX_NAME,
        embedding_function=embeddings,
        engine="lucene",
        **_opensearch_client_kwargs(config),
    )


def prepare_vectorstore(
    config: IngestConfig,
    embeddings: HuggingFaceEmbeddings,
    has_valid_records: bool,
) -> OpenSearchVectorSearch | None:
    """Delete stale index when resetting/starting fresh, or attach to an existing OpenSearch index."""
    os_client = OpenSearch(
        hosts=[config.opensearch_url],
        **_opensearch_client_kwargs(config),
    )
    index_exists = os_client.indices.exists(index=INDEX_NAME)
    if index_exists and (config.reset_index or not has_valid_records):
        print(f"Deleting stale OpenSearch index '{INDEX_NAME}' before fresh ingestion", flush=True)
        os_client.indices.delete(index=INDEX_NAME)
        return None

    if not index_exists:
        return None

    return _build_vectorstore(config, embeddings)


def index_chunks(
    vectorstore: OpenSearchVectorSearch | None,
    chunks: list[Document],
    embeddings: HuggingFaceEmbeddings,
    config: IngestConfig,
) -> OpenSearchVectorSearch:
    """Embed chunks once and upload to OpenSearch with reconnect retries on transient failures."""
    texts = [doc.page_content for doc in chunks]
    metadatas = [doc.metadata for doc in chunks]
    ids = [doc.id for doc in chunks] if any(doc.id for doc in chunks) else None
    vectors = embeddings.embed_documents(texts)

    for attempt in range(1, UPLOAD_MAX_ATTEMPTS + 1):
        try:
            if vectorstore is None:
                return OpenSearchVectorSearch.from_embeddings(
                    embeddings=vectors,
                    texts=texts,
                    embedding=embeddings,
                    metadatas=metadatas,
                    ids=ids,
                    opensearch_url=config.opensearch_url,
                    index_name=INDEX_NAME,
                    engine="lucene",
                    **_opensearch_client_kwargs(config),
                )

            vectorstore.add_embeddings(
                text_embeddings=zip(texts, vectors),
                metadatas=metadatas,
                ids=ids,
            )
            return vectorstore
        except (ConnectionTimeout, OpenSearchConnectionError, TransportError) as exc:
            if attempt == UPLOAD_MAX_ATTEMPTS:
                raise
            delay = 2**attempt
            print(
                f"OpenSearch upload failed (attempt {attempt}/{UPLOAD_MAX_ATTEMPTS}: {exc}); "
                f"reconnecting in {delay}s...",
                flush=True,
            )
            time.sleep(delay)
            if vectorstore is not None:
                vectorstore = _build_vectorstore(config, embeddings)

    raise RuntimeError("Unreachable OpenSearch upload retry state")
