from typing import Any

from langchain.retrievers import ContextualCompressionRetriever, EnsembleRetriever
from langchain.retrievers.document_compressors import CrossEncoderReranker
from langchain_community.cross_encoders import HuggingFaceCrossEncoder
from langchain_community.vectorstores import OpenSearchVectorSearch
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_opensearch import OpenSearchRetriever
from opensearchpy import OpenSearch
from opensearchpy.exceptions import (
    ConnectionError as OpenSearchConnectionError,
    ConnectionTimeout,
    TransportError,
)
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential
import torch

from .config import RetrievalConfig

ACTIVE_CHUNK_FILTER: dict[str, Any] = {
    "bool": {"must_not": [{"term": {"metadata.is_active": False}}]}
}


def create_embeddings(model_name: str) -> HuggingFaceEmbeddings:
    """Initialize HuggingFaceEmbeddings with float32 on CPU to match ingestion."""
    model_kwargs: dict[str, object] = {"trust_remote_code": True}
    if not torch.cuda.is_available():
        model_kwargs["model_kwargs"] = {"dtype": torch.float32}

    return HuggingFaceEmbeddings(
        model_name=model_name,
        model_kwargs=model_kwargs,
        encode_kwargs={"batch_size": 8},
        show_progress=False,
    )


def _opensearch_client_kwargs(cfg: RetrievalConfig) -> dict[str, Any]:
    return {
        "http_auth": cfg.http_auth,
        "use_ssl": True,
        "verify_certs": True,
        "timeout": cfg.opensearch_timeout,
        "max_retries": 5,
        "retry_on_timeout": True,
    }


def _normalize_bm25_docs(docs: list[Document]) -> list[Document]:
    """Unwrap OpenSearchRetriever hit metadata to match OpenSearchVectorSearch documents."""
    normalized: list[Document] = []
    for doc in docs:
        source = doc.metadata.get("_source") if isinstance(doc.metadata, dict) else None
        if isinstance(source, dict) and isinstance(source.get("metadata"), dict):
            normalized.append(Document(page_content=doc.page_content, metadata=dict(source["metadata"])))
        else:
            normalized.append(doc)
    return normalized


def _build_bm25_body(query: str, k: int) -> dict[str, Any]:
    return {
        "size": k,
        "_source": {"excludes": ["vector_field"]},
        "query": {
            "bool": {
                "must": [
                    {
                        "multi_match": {
                            "query": query,
                            "fields": ["text", "metadata.title^2", "metadata.description"],
                        }
                    }
                ],
                "must_not": [{"term": {"metadata.is_active": False}}],
            }
        },
    }


class HybridRetriever:
    """Concurrent BM25 + Dense Vector RRF retriever with optional cross-encoder reranking."""

    def __init__(
        self,
        cfg: RetrievalConfig,
        *,
        retriever: Runnable[str, list[Document]] | None = None,
        os_client: OpenSearch | None = None,
    ) -> None:
        self.cfg = cfg
        self.os_client = os_client
        self._retriever = retriever

    def initialize(self) -> None:
        """Load embeddings, OpenSearch clients, and optional reranker once at startup."""
        if self._retriever is not None:
            return

        client_kwargs = _opensearch_client_kwargs(self.cfg)
        self.os_client = OpenSearch(hosts=[self.cfg.opensearch_url], **client_kwargs)
        embeddings = create_embeddings(self.cfg.embedding_model)

        vectorstore = OpenSearchVectorSearch(
            opensearch_url=self.cfg.opensearch_url,
            index_name=self.cfg.index_name,
            embedding_function=embeddings,
            engine="lucene",
            **client_kwargs,
        )
        vector_retriever = vectorstore.as_retriever(
            search_kwargs={
                "k": self.cfg.retrieval_k,
                "efficient_filter": ACTIVE_CHUNK_FILTER,
            }
        )
        # Work around langchain-opensearch==0.0.2 rejecting document_mapper when content_field is None.
        bm25_retriever = OpenSearchRetriever(
            client=self.os_client,
            index_name=self.cfg.index_name,
            body_func=lambda q: _build_bm25_body(q, self.cfg.retrieval_k),
            content_field="text",
        ) | RunnableLambda(_normalize_bm25_docs)

        base_retriever: BaseRetriever = EnsembleRetriever(
            retrievers=[bm25_retriever, vector_retriever],
            weights=[0.5, 0.5],
            c=60,
        )
        if self.cfg.reranker_model:
            cross_encoder = HuggingFaceCrossEncoder(model_name=self.cfg.reranker_model)
            compressor = CrossEncoderReranker(model=cross_encoder, top_n=self.cfg.final_top_k)
            base_retriever = ContextualCompressionRetriever(
                base_compressor=compressor,
                base_retriever=base_retriever,
            )
        self._retriever = base_retriever

    @property
    def is_ready(self) -> bool:
        return self._retriever is not None

    def ping(self) -> bool:
        """Check whether OpenSearch is reachable."""
        if self.os_client is None:
            return False
        try:
            return bool(self.os_client.ping())
        except Exception:
            return False

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=0.5, min=0.5, max=4),
        retry=retry_if_exception_type(
            (ConnectionTimeout, OpenSearchConnectionError, TransportError)
        ),
    )
    async def aretrieve(self, query: str) -> list[Document]:
        """Retrieve and optionally rerank the top evidence chunks asynchronously."""
        if self._retriever is None:
            self.initialize()
        assert self._retriever is not None
        docs = await self._retriever.ainvoke(query)
        return list(docs)[: self.cfg.final_top_k]
