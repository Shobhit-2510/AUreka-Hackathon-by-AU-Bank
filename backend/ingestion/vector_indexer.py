from collections import Counter
import hashlib

from langchain_community.vectorstores import OpenSearchVectorSearch
from langchain_core.documents import Document
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from opensearchpy import OpenSearch
import torch

from config import CHUNK_OVERLAP, CHUNK_SIZE, EMBEDDING_MODEL, INDEX_NAME, IngestConfig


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


def prepare_vectorstore(
    config: IngestConfig,
    embeddings: HuggingFaceEmbeddings,
    has_valid_records: bool,
) -> OpenSearchVectorSearch | None:
    """Delete stale index when resetting/starting fresh, or attach to an existing OpenSearch index."""
    os_client = OpenSearch(
        hosts=[config.opensearch_url],
        http_auth=config.http_auth,
        use_ssl=True,
        verify_certs=True,
    )
    index_exists = os_client.indices.exists(index=INDEX_NAME)
    if index_exists and (config.reset_index or not has_valid_records):
        print(f"Deleting stale OpenSearch index '{INDEX_NAME}' before fresh ingestion", flush=True)
        os_client.indices.delete(index=INDEX_NAME)
        return None

    if not index_exists:
        return None

    return OpenSearchVectorSearch(
        opensearch_url=config.opensearch_url,
        index_name=INDEX_NAME,
        embedding_function=embeddings,
        engine="lucene",
        http_auth=config.http_auth,
        use_ssl=True,
        verify_certs=True,
    )


def index_chunks(
    vectorstore: OpenSearchVectorSearch | None,
    chunks: list[Document],
    embeddings: HuggingFaceEmbeddings,
    config: IngestConfig,
) -> OpenSearchVectorSearch:
    """Create the OpenSearch index on first batch or append chunks to the existing vectorstore."""
    if vectorstore is None:
        return OpenSearchVectorSearch.from_documents(
            documents=chunks,
            embedding=embeddings,
            opensearch_url=config.opensearch_url,
            index_name=INDEX_NAME,
            engine="lucene",
            http_auth=config.http_auth,
            use_ssl=True,
            verify_certs=True,
        )

    vectorstore.add_documents(chunks)
    return vectorstore
