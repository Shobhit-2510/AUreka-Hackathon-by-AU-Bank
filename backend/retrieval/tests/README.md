# Retrieval & Chat API Tests (`backend/retrieval/tests/`)

Offline pytest suite across [test_retrieval_pipeline.py](test_retrieval_pipeline.py) and [test_security_guardrails.py](test_security_guardrails.py) verifying retrieval configuration, BM25/vector hybrid RRF fusion, citation allowlisting, multi-turn orchestration, LiteLLM JSON parsing, FastAPI endpoint contracts, and layered security/privacy/responsible AI guardrails.

## Prerequisites

Install `pytest`, `pytest-asyncio`, and `httpx` (required for `async def test_*` and FastAPI `TestClient`):

```powershell
pip install pytest pytest-asyncio httpx
```

## Running Tests

From the repository root:

```powershell
python -m pytest backend/retrieval/tests -v
```

## Fixtures & Test Isolation

- [conftest.py](conftest.py) adds `backend/` to `sys.path` so `retrieval.*` imports resolve cleanly from the repo root.
- OpenSearch, `HuggingFaceEmbeddings`, and `litellm.acompletion` are mocked/stubbed so all 9 tests run offline in ~20s without loading `EmbeddingNandi-450M`.

## Test Coverage ([test_retrieval_pipeline.py](test_retrieval_pipeline.py))

1. `test_load_retrieval_config_strips_inline_comments` — verifies inline `#` comment stripping in `RetrievalConfig`.
2. `test_load_retrieval_config_preserves_hash_in_password` — regression test ensuring `#`-prefixed `OPENSEARCH_PASSWORD` values are not truncated.
3. `test_bm25_query_and_hit_normalization` — checks `multi_match` query body, active-chunk filter, and `_source.metadata` unwrapping.
4. `test_hybrid_ensemble_rrf_fuses_bm25_and_vector_docs` — verifies concurrent BM25 + dense k-NN RRF fusion via `EnsembleRetriever`.
5. `test_citation_verification_blocks_external_urls_and_deduplicates` — enforces `au.bank.in` domain allowlist and deduplication in `resolve_citations()`.
6. `test_orchestrator_abstain_and_multi_turn_history` — verifies localized abstention and short-query contextualization (`<= 10` words).
7. `test_fastapi_endpoints_match_frontend_contract` — exercises `/health`, `/api/session`, `/api/chat`, and `/api/feedback` via `TestClient`.
8. `test_initialize_wires_bm25_vector_ensemble_and_end_to_end_retrieval` — tests `HybridRetriever.initialize()` wiring and `aretrieve()`.
9. `test_litellm_json_fence_stripping_and_language_coercion` — verifies markdown code-fence stripping on `GroundedAnswer` JSON and `en`/`hi`/`hinglish` coercion.
