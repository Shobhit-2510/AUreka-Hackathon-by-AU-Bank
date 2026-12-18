from collections import OrderedDict
from collections.abc import Callable
import re
from uuid import uuid4

from langchain_core.chat_history import BaseChatMessageHistory, InMemoryChatMessageHistory
from langchain_core.messages import BaseMessage

from .config import RetrievalConfig
from .generator import GroundedGenerator
from .retriever import HybridRetriever
from .schemas import ChatRequest, ChatResponse, FeedbackRequest

MAX_IN_MEMORY_SESSIONS = 1000


class InMemorySessionStore:
    """Bounded session history store using LangChain BaseChatMessageHistory.

    Swap get_history() for RedisChatMessageHistory when enabling Redis later.
    """

    def __init__(self, max_sessions: int = MAX_IN_MEMORY_SESSIONS) -> None:
        self._max_sessions = max_sessions
        self._sessions: OrderedDict[str, BaseChatMessageHistory] = OrderedDict()
        self.feedback_log: list[dict[str, str | None]] = []

    def get_history(self, session_id: str) -> BaseChatMessageHistory:
        if session_id in self._sessions:
            self._sessions.move_to_end(session_id)
            return self._sessions[session_id]

        history = InMemoryChatMessageHistory()
        self._sessions[session_id] = history
        if len(self._sessions) > self._max_sessions:
            self._sessions.popitem(last=False)
        return history

    def record_feedback(self, feedback: FeedbackRequest) -> None:
        self.feedback_log.append(
            {
                "message_id": feedback.message_id,
                "session_id": feedback.session_id,
                "rating": feedback.rating,
            }
        )


_FOLLOW_UP_RE = re.compile(
    r"\b(it|its|they|their|them|this|that|these|those|same|above|previous|more|also|else|"
    r"iska|iske|iski|uske|uska|uski|unke|unki|aur|bhi)\b",
    re.IGNORECASE,
)


def _contextualize_query(query: str, history: list[BaseMessage]) -> str:
    """Expand short referential follow-ups using the previous user turn without polluting topic switches."""
    words = query.split()
    if not history or len(words) > 10:
        return query
    if len(words) > 3 and not _FOLLOW_UP_RE.search(query):
        return query
    for msg in reversed(history):
        if msg.type == "human" and str(msg.content).strip():
            return f"{msg.content} {query}".strip()
    return query


class RagOrchestrator:
    """End-to-end RAG orchestrator with clean hooks for guardrails, cache, and reranking."""

    def __init__(
        self,
        cfg: RetrievalConfig,
        *,
        retriever: HybridRetriever | None = None,
        generator: GroundedGenerator | None = None,
        session_store: InMemorySessionStore | None = None,
        pre_check: Callable[[str], str] | None = None,
    ) -> None:
        self.cfg = cfg
        self.retriever = retriever or HybridRetriever(cfg)
        self.generator = generator or GroundedGenerator(cfg)
        self.session_store = session_store or InMemorySessionStore()
        self._pre_check = pre_check

    def startup(self) -> None:
        """Warm up retriever models and OpenSearch client during FastAPI lifespan."""
        self.retriever.initialize()

    async def handle_chat(self, request: ChatRequest) -> ChatResponse:
        """Process a customer question from input to cited, session-aware response."""
        session_id = request.session_id or f"aura_{uuid4()}"
        clean_query = self._pre_check(request.message) if self._pre_check else request.message

        history_store = self.session_store.get_history(session_id)
        recent_history = (
            history_store.messages[-self.cfg.history_window :]
            if self.cfg.history_window > 0
            else []
        )

        # Extension point: check response cache here before retrieval when Redis is added.
        retrieval_query = _contextualize_query(clean_query, recent_history)
        docs = await self.retriever.aretrieve(retrieval_query)

        answer, sources, suggestions, cannot_answer = await self.generator.agenerate(
            query=clean_query,
            language=request.language,
            history=recent_history,
            docs=docs,
        )

        history_store.add_user_message(clean_query)
        history_store.add_ai_message(answer)

        return ChatResponse(
            answer=answer,
            sources=sources,
            suggested_questions=suggestions,
            status="abstained" if cannot_answer else "success",
            session_id=session_id,
        )
