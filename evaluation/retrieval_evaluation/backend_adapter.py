"""Step 3 & 5 — Read-Only Backend Retrieval Adapter (BM25, Dense, Hybrid RRF, Optional Reranker)."""

from __future__ import annotations

import hashlib
import logging
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from opensearchpy import OpenSearch

BACKEND_ROOT = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.append(str(BACKEND_ROOT))

from langchain_community.vectorstores import OpenSearchVectorSearch  # noqa: E402
from retrieval.config import RetrievalConfig, load_retrieval_config  # noqa: E402
from retrieval.retriever import (  # noqa: E402
    ACTIVE_CHUNK_FILTER,
    _build_bm25_body,
    _opensearch_client_kwargs,
    create_embeddings,
)

from metrics.citation_accuracy import canonicalize_url  # noqa: E402

logger = logging.getLogger(__name__)


def _hit_to_chunk_record(
    hit: dict[str, Any],
    *,
    rank: int,
    bm25_score: float | None = None,
    dense_score: float | None = None,
    rrf_score: float | None = None,
    reranker_score: float | None = None,
) -> dict[str, Any]:
    src = hit.get("_source") if isinstance(hit.get("_source"), dict) else {}
    meta = src.get("metadata") if isinstance(src.get("metadata"), dict) else {}
    text = str(src.get("text") or "")
    raw_url = str(meta.get("canonical_url") or meta.get("source") or meta.get("requested_url") or "").strip()
    canon_url = canonicalize_url(raw_url)
    title = str(meta.get("title") or "").strip()
    chunk_id = str(hit.get("_id") or f"{canon_url}#chunk_{meta.get('chunk_index', rank)}")
    doc_id = str(
        meta.get("content_sha256")
        or (hashlib.sha256(canon_url.encode("utf-8")).hexdigest()[:16] if canon_url else chunk_id)
    )
    return {
        "rank": rank,
        "chunk_id": chunk_id,
        "document_id": doc_id,
        "source_url": raw_url or canon_url,
        "canonical_url": canon_url,
        "title": title,
        "chunk_index": meta.get("chunk_index"),
        "retrieved_text": text,
        "bm25_score": round(float(bm25_score), 6) if bm25_score is not None else None,
        "dense_score": round(float(dense_score), 6) if dense_score is not None else None,
        "rrf_score": round(float(rrf_score), 6) if rrf_score is not None else None,
        "reranker_score": round(float(reranker_score), 6) if reranker_score is not None else None,
    }


class ReadOnlyBackendRetrieverAdapter:
    """
    Strictly read-only adapter executing AUreka backend BM25, Dense EmbeddingNandi-450M k-NN,
    Hybrid RRF (c=60, weights=[0.5, 0.5]), and optional Cross-Encoder Reranking.
    Loads EmbeddingNandi-450M and OpenSearch client at most once in memory.
    Never modifies OpenSearch index data, backend code, or LLM endpoints.
    """

    def __init__(
        self,
        backend_cfg: RetrievalConfig | None = None,
        eval_cfg: dict[str, Any] | None = None,
        *,
        os_client: OpenSearch | None = None,
        embeddings: Any | None = None,
        vectorstore: Any | None = None,
        cross_encoder: Any | None = None,
    ) -> None:
        self.backend_cfg = backend_cfg or load_retrieval_config()
        self.eval_cfg = eval_cfg or {}
        ret_cfg = dict(self.eval_cfg.get("retrieval", {}) or {})
        self.eval_top_k = int(ret_cfg.get("eval_top_k", 25))
        self.eval_k_per_leg = int(ret_cfg.get("eval_k_per_leg", 25))
        self.rrf_weights = [float(w) for w in (ret_cfg.get("rrf_weights") or [0.5, 0.5])]
        self.rrf_c = int(ret_cfg.get("rrf_c", 60))

        override_reranker = str(ret_cfg.get("reranker_model_override") or "").strip()
        self.reranker_model = override_reranker or str(self.backend_cfg.reranker_model or "").strip()

        self.os_client = os_client
        self.embeddings = embeddings
        self.vectorstore = vectorstore
        self.cross_encoder = cross_encoder
        self._query_vector_cache: dict[str, tuple[list[float], float]] = {}

    def ensure_opensearch(self) -> OpenSearch:
        if self.os_client is None:
            kwargs = _opensearch_client_kwargs(self.backend_cfg)
            self.os_client = OpenSearch(hosts=[self.backend_cfg.opensearch_url], **kwargs)
        return self.os_client

    def ensure_dense_components(self) -> tuple[Any, Any]:
        self.ensure_opensearch()
        if self.embeddings is None:
            self.embeddings = create_embeddings(self.backend_cfg.embedding_model)
        if self.vectorstore is None:
            kwargs = _opensearch_client_kwargs(self.backend_cfg)
            self.vectorstore = OpenSearchVectorSearch(
                opensearch_url=self.backend_cfg.opensearch_url,
                index_name=self.backend_cfg.index_name,
                embedding_function=self.embeddings,
                engine="lucene",
                **kwargs,
            )
        return self.embeddings, self.vectorstore

    def ensure_reranker(self) -> Any | None:
        if not self.reranker_model:
            return None
        if self.cross_encoder is None:
            from langchain_community.cross_encoders import HuggingFaceCrossEncoder

            self.cross_encoder = HuggingFaceCrossEncoder(model_name=self.reranker_model)
        return self.cross_encoder

    def inspect_index_readonly(self, expected_urls: set[str]) -> dict[str, Any]:
        """Read-only OpenSearch health, mapping metadata, counts, and URL coverage verification."""
        cli = self.ensure_opensearch()
        ok_ping = bool(cli.ping())
        mapping = cli.indices.get_mapping(index=self.backend_cfg.index_name)
        props = mapping[self.backend_cfg.index_name]["mappings"]["properties"]
        vec_meta = props.get("vector_field", {})
        total_docs = int(cli.count(index=self.backend_cfg.index_name)["count"])
        active_docs = int(cli.count(index=self.backend_cfg.index_name, body={"query": ACTIVE_CHUNK_FILTER})["count"])

        in_index_urls: set[str] = set()
        missing_urls: list[str] = []
        for cu in sorted(expected_urls):
            variants = {
                cu,
                cu.replace("://www.", "://"),
                cu.replace("://", "://www.", 1) if "://www." not in cu else cu,
            }
            cnt = int(
                cli.count(
                    index=self.backend_cfg.index_name,
                    body={
                        "query": {
                            "bool": {
                                "must": [{"terms": {"metadata.canonical_url.keyword": list(variants)}}],
                                "must_not": [{"term": {"metadata.is_active": False}}],
                            }
                        }
                    },
                )["count"]
            )
            if cnt == 0:
                cnt = int(
                    cli.count(
                        index=self.backend_cfg.index_name,
                        body={
                            "query": {
                                "bool": {
                                    "must": [{"terms": {"metadata.source.keyword": list(variants)}}],
                                    "must_not": [{"term": {"metadata.is_active": False}}],
                                }
                            }
                        },
                    )["count"]
                )
            if cnt > 0:
                in_index_urls.add(cu)
            else:
                missing_urls.append(cu)

        return {
            "ping": ok_ping,
            "index_name": self.backend_cfg.index_name,
            "embedding_model": self.backend_cfg.embedding_model,
            "embedding_dimension": vec_meta.get("dimension"),
            "vector_method": vec_meta.get("method"),
            "production_retrieval_k": self.backend_cfg.retrieval_k,
            "production_final_top_k": self.backend_cfg.final_top_k,
            "eval_top_k_override": self.eval_top_k,
            "eval_k_per_leg_override": self.eval_k_per_leg,
            "rrf_weights": self.rrf_weights,
            "rrf_c": self.rrf_c,
            "reranker_model": self.reranker_model or None,
            "reranker_enabled": bool(self.reranker_model),
            "active_chunk_filter": ACTIVE_CHUNK_FILTER,
            "total_indexed_chunks": total_docs,
            "active_indexed_chunks": active_docs,
            "inactive_chunks_excluded": total_docs - active_docs,
            "expected_urls_total": len(expected_urls),
            "expected_urls_in_index": len(in_index_urls),
            "in_index_expected_urls": sorted(in_index_urls),
            "missing_expected_urls": missing_urls,
        }

    def _embed_query_once(self, query: str) -> tuple[list[float], float]:
        if query in self._query_vector_cache:
            return self._query_vector_cache[query]
        embeddings, _ = self.ensure_dense_components()
        t0 = time.perf_counter()
        vec = list(embeddings.embed_query(query))
        emb_ms = (time.perf_counter() - t0) * 1000.0
        self._query_vector_cache[query] = (vec, emb_ms)
        return vec, emb_ms

    def search_bm25(self, query: str, k: int | None = None) -> tuple[list[dict[str, Any]], float, dict[str, Any]]:
        k_val = int(k or self.eval_k_per_leg)
        cli = self.ensure_opensearch()
        body = _build_bm25_body(query, k_val)
        t0 = time.perf_counter()
        res = cli.search(index=self.backend_cfg.index_name, body=body)
        lat_ms = (time.perf_counter() - t0) * 1000.0
        hits = (res.get("hits") or {}).get("hits") or []
        chunks = [
            _hit_to_chunk_record(h, rank=idx, bm25_score=h.get("_score"))
            for idx, h in enumerate(hits, start=1)
        ]
        return chunks, lat_ms, {"bm25_candidates": len(chunks), "opensearch_ms": round(lat_ms, 2)}

    def search_dense(self, query: str, k: int | None = None) -> tuple[list[dict[str, Any]], float, dict[str, Any]]:
        k_val = int(k or self.eval_k_per_leg)
        _, vs = self.ensure_dense_components()
        vec, emb_ms = self._embed_query_once(query)
        t0 = time.perf_counter()
        hits = vs._raw_similarity_search_with_score_by_vector(
            vec,
            k=k_val,
            efficient_filter=ACTIVE_CHUNK_FILTER,
        )
        knn_ms = (time.perf_counter() - t0) * 1000.0
        chunks = [
            _hit_to_chunk_record(h, rank=idx, dense_score=h.get("_score"))
            for idx, h in enumerate(hits, start=1)
        ]
        total_ms = emb_ms + knn_ms
        return chunks, total_ms, {
            "dense_candidates": len(chunks),
            "embedding_ms": round(emb_ms, 2),
            "opensearch_knn_ms": round(knn_ms, 2),
        }

    def fuse_rrf(
        self,
        bm25_chunks: list[dict[str, Any]],
        dense_chunks: list[dict[str, Any]],
        top_k: int | None = None,
    ) -> list[dict[str, Any]]:
        """
        Reproduce LangChain EnsembleRetriever.weighted_reciprocal_rank exactly:
          score(doc) = sum(weight_i / (rank_i + c)), deduplicating on retrieved_text (page_content).
        """
        k_out = int(top_k or self.eval_top_k)
        rrf_scores: dict[str, float] = defaultdict(float)
        by_key: dict[str, dict[str, Any]] = {}

        for chunks, weight in ((bm25_chunks, self.rrf_weights[0]), (dense_chunks, self.rrf_weights[1])):
            for rank, item in enumerate(chunks, start=1):
                key = str(item["retrieved_text"])
                rrf_scores[key] += weight / (rank + self.rrf_c)
                if key not in by_key:
                    by_key[key] = dict(item)
                else:
                    if item.get("bm25_score") is not None and by_key[key].get("bm25_score") is None:
                        by_key[key]["bm25_score"] = item["bm25_score"]
                    if item.get("dense_score") is not None and by_key[key].get("dense_score") is None:
                        by_key[key]["dense_score"] = item["dense_score"]

        ordered_keys = sorted(by_key.keys(), key=lambda key: rrf_scores[key], reverse=True)[:k_out]
        fused: list[dict[str, Any]] = []
        for idx, key in enumerate(ordered_keys, start=1):
            row = dict(by_key[key])
            row["rank"] = idx
            row["rrf_score"] = round(float(rrf_scores[key]), 6)
            fused.append(row)
        return fused

    def search_hybrid_rrf(self, query: str, k: int | None = None) -> tuple[list[dict[str, Any]], float, dict[str, Any]]:
        top_k = int(k or self.eval_top_k)
        bm25_chunks, bm25_ms, bm25_meta = self.search_bm25(query, k=self.eval_k_per_leg)
        dense_chunks, dense_total_ms, dense_meta = self.search_dense(query, k=self.eval_k_per_leg)
        t0 = time.perf_counter()
        fused = self.fuse_rrf(bm25_chunks, dense_chunks, top_k=top_k)
        fusion_ms = (time.perf_counter() - t0) * 1000.0
        # Reflect concurrent BM25 + Dense OpenSearch execution like backend asyncio.gather
        emb_ms = float(dense_meta.get("embedding_ms", 0.0))
        knn_ms = float(dense_meta.get("opensearch_knn_ms", 0.0))
        total_ms = emb_ms + max(bm25_ms, knn_ms) + fusion_ms
        return fused, total_ms, {
            **bm25_meta,
            **dense_meta,
            "fusion_ms": round(fusion_ms, 2),
            "fused_candidates": len(fused),
        }

    def search_reranked(
        self,
        query: str,
        hybrid_chunks: list[dict[str, Any]],
        top_k: int | None = None,
    ) -> tuple[list[dict[str, Any]], float, dict[str, Any]]:
        ce = self.ensure_reranker()
        if ce is None:
            raise RuntimeError("Cross-encoder reranker is disabled (RERANKER_MODEL is empty).")
        t0 = time.perf_counter()
        pairs = [(query, str(c["retrieved_text"])) for c in hybrid_chunks]
        scores = ce.score(pairs)
        ranked = sorted(
            zip(hybrid_chunks, scores),
            key=lambda pair: float(pair[1]),
            reverse=True,
        )[: int(top_k or self.eval_top_k)]
        rerank_ms = (time.perf_counter() - t0) * 1000.0
        out: list[dict[str, Any]] = []
        for idx, (chunk, score) in enumerate(ranked, start=1):
            row = dict(chunk)
            row["rank"] = idx
            row["reranker_score"] = round(float(score), 6)
            out.append(row)
        return out, rerank_ms, {"reranked_candidates": len(out), "rerank_ms": round(rerank_ms, 2)}
