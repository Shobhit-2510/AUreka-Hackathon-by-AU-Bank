from langchain_community.vectorstores import OpenSearchVectorSearch
from langchain_huggingface import HuggingFaceEmbeddings
from opensearchpy import OpenSearch
import torch

from settings.constants import (
    EMBED_BATCH_SIZE,
    EMBEDDING_MODEL,
    INDEX_NAME,
    OPENSEARCH_ENGINE,
    OPENSEARCH_MAX_RETRIES,
)
from settings.loader import IngestConfig


def create_embeddings() -> HuggingFaceEmbeddings:
    """Initialize HuggingFaceEmbeddings with float32 on CPU to avoid slow bfloat16 emulation."""
    model_kwargs: dict[str, object] = {"trust_remote_code": True}
    if not torch.cuda.is_available():
        model_kwargs["model_kwargs"] = {"dtype": torch.float32}

    return HuggingFaceEmbeddings(
        model_name=EMBEDDING_MODEL,
        model_kwargs=model_kwargs,
        encode_kwargs={"batch_size": EMBED_BATCH_SIZE},
        show_progress=True,
    )


def opensearch_client_kwargs(cfg: IngestConfig) -> dict[str, object]:
    """Return shared OpenSearch client connection parameters."""
    return {
        "http_auth": cfg.http_auth,
        "use_ssl": True,
        "verify_certs": True,
        "timeout": cfg.opensearch_timeout,
        "max_retries": OPENSEARCH_MAX_RETRIES,
        "retry_on_timeout": True,
    }


def get_opensearch_client(cfg: IngestConfig) -> OpenSearch:
    """Create a configured OpenSearch client."""
    return OpenSearch(hosts=[cfg.opensearch_url], **opensearch_client_kwargs(cfg))


def build_vectorstore(cfg: IngestConfig, embeddings: HuggingFaceEmbeddings) -> OpenSearchVectorSearch:
    """Instantiate an OpenSearchVectorSearch wrapper bound to INDEX_NAME."""
    return OpenSearchVectorSearch(
        opensearch_url=cfg.opensearch_url,
        index_name=INDEX_NAME,
        embedding_function=embeddings,
        engine=OPENSEARCH_ENGINE,
        **opensearch_client_kwargs(cfg),
    )


def prepare_vectorstore(
    cfg: IngestConfig,
    embeddings: HuggingFaceEmbeddings,
    has_valid_records: bool,
) -> OpenSearchVectorSearch | None:
    """Delete stale index when resetting/starting fresh, or attach to an existing OpenSearch index."""
    os_client = get_opensearch_client(cfg)
    if not os_client.indices.exists(index=INDEX_NAME):
        return None
    if cfg.reset_index or not has_valid_records:
        print(f"Deleting stale OpenSearch index '{INDEX_NAME}' before fresh ingestion", flush=True)
        os_client.indices.delete(index=INDEX_NAME)
        return None
    return build_vectorstore(cfg, embeddings)
