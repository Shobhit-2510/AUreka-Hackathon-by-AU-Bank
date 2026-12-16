from pathlib import Path
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
from langchain.retrievers import EnsembleRetriever
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from opensearchpy import OpenSearch
import pytest

from retrieval.api import create_app
from retrieval.config import RetrievalConfig, load_retrieval_config
from retrieval.generator import GroundedGenerator, is_allowed_au_url, resolve_citations
from retrieval.orchestrator import RagOrchestrator
from retrieval.retriever import HybridRetriever, _build_bm25_body, _normalize_bm25_docs
from retrieval.schemas import ChatRequest, GroundedAnswer


class _StubRetriever(BaseRetriever):
    docs: list[Document]

    def _get_relevant_documents(self, query: str, *, run_manager=None) -> list[Document]:
        return list(self.docs)


def _make_config() -> RetrievalConfig:
    return RetrievalConfig(
        OPENSEARCH_URL="https://example-opensearch.invalid",
        OPENSEARCH_USERNAME="user",
        OPENSEARCH_PASSWORD="password",
        LLM_MODEL="gemini/gemini-2.5-flash",
        FINAL_TOP_K=3,
    )


def test_load_retrieval_config_strips_inline_comments(tmp_path: Path, monkeypatch) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        'OPENSEARCH_URL="https://os.example.com" # cluster url\n'
        "OPENSEARCH_USERNAME=admin # user\n"
        "OPENSEARCH_PASSWORD=secret\n"
        "RETRIEVAL_K=20 # top k\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("OPENSEARCH_URL", raising=False)
    monkeypatch.delenv("OPENSEARCH_USERNAME", raising=False)
    monkeypatch.delenv("OPENSEARCH_PASSWORD", raising=False)
    monkeypatch.delenv("RETRIEVAL_K", raising=False)

    cfg = load_retrieval_config(env_file)
    assert cfg.opensearch_url == "https://os.example.com"
    assert cfg.http_auth == ("admin", "secret")
    assert cfg.retrieval_k == 20


def test_load_retrieval_config_preserves_hash_in_password(tmp_path: Path, monkeypatch) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        'OPENSEARCH_URL="https://os.example.com"\n'
        'OPENSEARCH_USERNAME="admin"\n'
        'OPENSEARCH_PASSWORD="#secretPassword123"\n',
        encoding="utf-8",
    )
    monkeypatch.delenv("OPENSEARCH_URL", raising=False)
    monkeypatch.delenv("OPENSEARCH_USERNAME", raising=False)
    monkeypatch.delenv("OPENSEARCH_PASSWORD", raising=False)

    cfg = load_retrieval_config(env_file)
    assert cfg.http_auth == ("admin", "#secretPassword123")


def test_bm25_query_and_hit_normalization() -> None:
    body = _build_bm25_body("savings minimum balance", k=10)
    assert body["size"] == 10
    assert body["_source"] == {"excludes": ["vector_field"]}
    assert body["query"]["bool"]["must_not"] == [{"term": {"metadata.is_active": False}}]

    raw_doc = Document(
        page_content="AU Value Savings Account requires Rs 10,000 AMB in urban branches.",
        metadata={
            "_index": "website-documents",
            "_source": {
                "metadata": {"source": "https://www.au.bank.in/savings", "title": "Savings"}
            },
        },
    )
    docs = _normalize_bm25_docs([raw_doc])
    assert "10,000" in docs[0].page_content
    assert docs[0].metadata == {"source": "https://www.au.bank.in/savings", "title": "Savings"}


@pytest.mark.asyncio
async def test_hybrid_ensemble_rrf_fuses_bm25_and_vector_docs() -> None:
    shared = Document(
        page_content="AU Value Savings Account urban AMB is Rs 10,000.",
        metadata={"source": "https://www.au.bank.in/savings", "title": "AU Value Savings"},
    )
    bm25_only = Document(
        page_content="Service charges apply for non-maintenance.",
        metadata={"source": "https://www.au.bank.in/charges", "title": "Service Charges"},
    )
    vec_only = Document(
        page_content="BSBDA has zero minimum balance requirement.",
        metadata={"source": "https://www.au.bank.in/bsbda", "title": "BSBDA Account"},
    )

    ensemble = EnsembleRetriever(
        retrievers=[
            _StubRetriever(docs=[bm25_only, shared]),
            _StubRetriever(docs=[vec_only, shared]),
        ],
        weights=[0.5, 0.5],
        c=60,
    )
    retriever = HybridRetriever(_make_config(), retriever=ensemble)
    results = await retriever.aretrieve("savings minimum balance")

    assert results[0].page_content == shared.page_content
    assert len(results) == 3


def test_citation_verification_blocks_external_urls_and_deduplicates() -> None:
    assert is_allowed_au_url("https://www.au.bank.in/savings")
    assert not is_allowed_au_url("https://evil.example.com/phish")
    assert not is_allowed_au_url("javascript:alert(1)")

    evidence_map = {
        "E1": Document(
            page_content="fact 1",
            metadata={"source": "https://www.au.bank.in/savings", "title": "Savings"},
        ),
        "E2": Document(
            page_content="fact 2",
            metadata={"source": "https://www.au.bank.in/savings", "title": "Savings"},
        ),
        "E3": Document(
            page_content="bad url",
            metadata={"source": "https://not-au.example.com/page", "title": "External"},
        ),
    }

    citations = resolve_citations(["E1", "E2", "E3", "E99"], evidence_map, cannot_answer=False)
    assert len(citations) == 1
    assert citations[0].url == "https://www.au.bank.in/savings"


@pytest.mark.asyncio
async def test_orchestrator_abstain_and_multi_turn_history() -> None:
    cfg = _make_config()
    doc = Document(
        page_content="AU Value Savings Account has an Urban AMB of Rs 10,000.",
        metadata={"source": "https://www.au.bank.in/value-savings", "title": "AU Value Savings"},
    )

    seen_queries: list[str] = []

    class _FakeHybrid(HybridRetriever):
        async def aretrieve(self, query: str) -> list[Document]:
            seen_queries.append(query)
            if "cryptocurrency" in query.lower():
                return []
            return [doc]

    async def fake_completion(*, messages, cfg):
        return GroundedAnswer(
            answer="**AU Value Savings Account** requires Rs 10,000 AMB in urban branches.",
            cited_evidence_ids=["E1"],
            suggested_questions=["What about core branches?"],
            cannot_answer=False,
        )

    orchestrator = RagOrchestrator(
        cfg,
        retriever=_FakeHybrid(cfg),
        generator=GroundedGenerator(cfg, completion_fn=fake_completion),
    )

    # Turn 1
    res1 = await orchestrator.handle_chat(
        ChatRequest(message="Tell me about AU Value Savings", session_id="s1", language="english")
    )
    assert res1.status == "success"
    assert res1.sources[0].url == "https://www.au.bank.in/value-savings"

    # Turn 2 follow-up should incorporate Turn 1 context into retrieval query
    res2 = await orchestrator.handle_chat(
        ChatRequest(message="What is its minimum balance?", session_id="s1", language="Hinglish")
    )
    assert "AU Value Savings" in seen_queries[1]
    assert res2.session_id == "s1"

    # Empty retrieval -> clean abstention with official AU Bank fallback citation
    res_abstain = await orchestrator.handle_chat(
        ChatRequest(message="Does AU Bank trade cryptocurrency?", session_id="s2")
    )
    assert res_abstain.status == "abstained"
    assert res_abstain.sources[0].url == "https://www.au.bank.in/"


def test_fastapi_endpoints_match_frontend_contract() -> None:
    cfg = _make_config()
    doc = Document(
        page_content="AU BSBDA Savings Account requires zero minimum balance.",
        metadata={"source": "https://www.au.bank.in/bsbda", "title": "AU BSBDA"},
    )

    mock_os = MagicMock()
    mock_os.ping.return_value = True
    retriever = HybridRetriever(cfg, retriever=_StubRetriever(docs=[doc]), os_client=mock_os)

    async def fake_completion(*, messages, cfg):
        return GroundedAnswer(
            answer="• **AU BSBDA Savings Account**: No minimum balance required.",
            cited_evidence_ids=["E1"],
            suggested_questions=["Eligibility criteria"],
            cannot_answer=False,
        )

    orchestrator = RagOrchestrator(
        cfg,
        retriever=retriever,
        generator=GroundedGenerator(cfg, completion_fn=fake_completion),
    )
    app = create_app(cfg, orchestrator=orchestrator, warmup=True)

    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["opensearch_reachable"] is True

        sess = client.post("/api/session", json={"language": "Hindi"})
        assert sess.status_code == 200
        session_id = sess.json()["session_id"]
        assert session_id.startswith("aura_")

        chat = client.post(
            "/api/chat",
            json={"message": "BSBDA minimum balance?", "session_id": session_id, "language": "English"},
        )
        assert chat.status_code == 200
        payload = chat.json()
        assert set(["answer", "sources", "suggested_questions", "status", "session_id"]).issubset(payload)
        assert payload["sources"] == [{"title": "AU BSBDA", "url": "https://www.au.bank.in/bsbda"}]
        assert payload["suggested_questions"] == ["Eligibility criteria"]

        fb = client.post(
            "/api/feedback",
            json={"message_id": "ai_1", "session_id": session_id, "rating": "like"},
        )
        assert fb.status_code == 200
        assert fb.json()["status"] == "recorded"
        assert len(orchestrator.session_store.feedback_log) == 1


@pytest.mark.asyncio
async def test_initialize_wires_bm25_vector_ensemble_and_end_to_end_retrieval(monkeypatch) -> None:
    fake_embeddings = object()
    vec_doc = Document(
        page_content="BSBDA has zero minimum balance.",
        metadata={"source": "https://www.au.bank.in/bsbda", "title": "BSBDA"},
    )
    fake_vector_retriever = _StubRetriever(docs=[vec_doc])
    fake_vectorstore = MagicMock()
    fake_vectorstore.as_retriever.return_value = fake_vector_retriever

    fake_os_client = MagicMock(spec=OpenSearch)
    fake_os_client.search.return_value = {
        "hits": {
            "hits": [
                {
                    "_index": "website-documents",
                    "_source": {
                        "text": "AU Value Savings requires Rs 10,000 AMB.",
                        "metadata": {"source": "https://www.au.bank.in/value", "title": "Value"},
                    },
                }
            ]
        }
    }

    monkeypatch.setattr("retrieval.retriever.OpenSearch", lambda **kwargs: fake_os_client)
    monkeypatch.setattr("retrieval.retriever.create_embeddings", lambda model: fake_embeddings)
    monkeypatch.setattr(
        "retrieval.retriever.OpenSearchVectorSearch",
        lambda **kwargs: fake_vectorstore,
    )

    cfg = _make_config()
    retriever = HybridRetriever(cfg)
    retriever.initialize()
    assert retriever.is_ready
    assert isinstance(retriever._retriever, EnsembleRetriever)
    assert fake_vectorstore.as_retriever.call_args.kwargs["search_kwargs"]["k"] == cfg.retrieval_k

    docs = await retriever.aretrieve("minimum balance")
    assert len(docs) == 2
    assert {d.metadata["source"] for d in docs} == {
        "https://www.au.bank.in/value",
        "https://www.au.bank.in/bsbda",
    }


@pytest.mark.asyncio
async def test_litellm_json_fence_stripping_and_language_coercion(monkeypatch) -> None:
    req = ChatRequest(message="  Minimum balance?  ", language="hindi")
    assert req.message == "Minimum balance?"
    assert req.language == "Hindi"
    assert ChatRequest(message="hi", language="unknown").language == "English"

    fake_response = MagicMock()
    fake_response.choices = [
        MagicMock(
            message=MagicMock(
                content=(
                    '```json\n'
                    '{"answer": "Rs 10,000 AMB.", "cited_evidence_ids": ["E1"], '
                    '"suggested_questions": ["Charges?"], "cannot_answer": false}\n'
                    '```'
                )
            )
        )
    ]

    async def fake_acompletion(**kwargs):
        return fake_response

    monkeypatch.setattr("retrieval.generator.litellm.acompletion", fake_acompletion)
    generator = GroundedGenerator(_make_config())
    doc = Document(
        page_content="Rs 10,000 AMB.",
        metadata={"source": "https://www.au.bank.in/savings", "title": "Savings"},
    )
    answer, sources, suggestions, cannot_answer = await generator.agenerate(
        query="Minimum balance?",
        language="English",
        history=[],
        docs=[doc],
    )
    assert answer == "Rs 10,000 AMB."
    assert len(sources) == 1 and sources[0].url == "https://www.au.bank.in/savings"
    assert suggestions == ["Charges?"]
    assert cannot_answer is False

