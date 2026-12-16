"""Document chunking, embeddings, OpenSearch setup, cleanup, and uploads."""

from indexing.chunker import assign_chunk_ids, create_text_splitter, split_documents_table_aware
from indexing.cleanup import mark_or_delete_url_chunks
from indexing.opensearch_store import create_embeddings, get_opensearch_client, prepare_vectorstore
from indexing.uploader import index_chunks

__all__ = [
    "assign_chunk_ids",
    "create_embeddings",
    "create_text_splitter",
    "get_opensearch_client",
    "index_chunks",
    "mark_or_delete_url_chunks",
    "prepare_vectorstore",
    "split_documents_table_aware",
]
