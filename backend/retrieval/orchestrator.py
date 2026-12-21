from collections import OrderedDict
from collections.abc import Callable
import hashlib
import logging
import re
from uuid import uuid4

from langchain_core.chat_history import BaseChatMessageHistory, InMemoryChatMessageHistory
from langchain_core.messages import BaseMessage

from db.repositories import record_chat_feedback

from .config import RetrievalConfig
from .document_parser import ParsedUploadedDocument
from .generator import DEFAULT_SUGGESTIONS, OFFICIAL_SUPPORT_CITATION, GroundedGenerator
from .retriever import HybridRetriever
from .schemas import ChatRequest, ChatResponse, FeedbackRequest, SupportedLanguage
from .security import GENERAL_INFO_DISCLAIMER, PRIVACY_REDACTION_NOTICE, SecurityGuardrails

_DEFAULT_UPLOAD_PROMPTS: dict[SupportedLanguage, str] = {
    "English": "Please summarize the uploaded document and highlight any AU Bank-relevant points or actions.",
    "Hindi": "कृपया अपलोड किए गए दस्तावेज़ का सारांश बताएं और AU Bank से जुड़े मुख्य बिंदु समझाएं।",
    "Hinglish": "Please upload kiye gaye document ka summary batayein aur AU Bank se jude key points explain karein.",
}

logger = logging.getLogger(__name__)
MAX_IN_MEMORY_SESSIONS = 1000


class InMemorySessionStore:
    """Bounded session history store using LangChain BaseChatMessageHistory.

    Swap get_history() for RedisChatMessageHistory when enabling Redis later.
    """

    def __init__(self, max_sessions: int = MAX_IN_MEMORY_SESSIONS) -> None:
        self._max_sessions = max_sessions
        self._sessions: OrderedDict[str, BaseChatMessageHistory] = OrderedDict()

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
        record_chat_feedback(
            message_id=feedback.message_id,
            session_id=feedback.session_id,
            rating=feedback.rating,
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
    """End-to-end RAG orchestrator with layered guardrails, cache, and reranking hooks."""

    def __init__(
        self,
        cfg: RetrievalConfig,
        *,
        retriever: HybridRetriever | None = None,
        generator: GroundedGenerator | None = None,
        session_store: InMemorySessionStore | None = None,
        pre_check: Callable[[str], str] | None = None,
        guardrails: SecurityGuardrails | None = None,
    ) -> None:
        self.cfg = cfg
        self.retriever = retriever or HybridRetriever(cfg)
        self.guardrails = guardrails or SecurityGuardrails()
        self.generator = generator or GroundedGenerator(cfg, guardrails=self.guardrails)
        self.session_store = session_store or InMemorySessionStore()
        self._pre_check = pre_check

    def startup(self) -> None:
        """Warm up retriever models and OpenSearch client during FastAPI lifespan."""
        self.retriever.initialize()

    async def handle_chat(self, request: ChatRequest) -> ChatResponse:
        """Process a customer question through layered security, retrieval, and citation gates."""
        session_id = request.session_id or f"aura_{uuid4()}"
        session_hash = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:12]

        inspection = self.guardrails.inspect_input(request.message, request.language)
        if not inspection.allowed:
            logger.warning(
                "Chat input blocked session_hash=%s reason=%s flags=%s",
                session_hash,
                inspection.block_reason,
                inspection.safety_flags,
            )
            return ChatResponse(
                answer=inspection.refusal_message or "",
                sources=[OFFICIAL_SUPPORT_CITATION],
                suggested_questions=list(DEFAULT_SUGGESTIONS[request.language]),
                status="blocked",
                session_id=session_id,
                disclaimer=inspection.disclaimer or GENERAL_INFO_DISCLAIMER[request.language],
                safety_flags=list(inspection.safety_flags),
            )

        clean_query = self._pre_check(inspection.clean_query) if self._pre_check else inspection.clean_query
        if inspection.safety_flags:
            logger.info(
                "Chat input sanitized session_hash=%s flags=%s",
                session_hash,
                inspection.safety_flags,
            )

        history_store = self.session_store.get_history(session_id)
        recent_history = (
            history_store.messages[-self.cfg.history_window :]
            if self.cfg.history_window > 0
            else []
        )

        # Extension point: check response cache here before retrieval when Redis is added.
        retrieval_query = _contextualize_query(clean_query, recent_history)
        docs = await self.retriever.aretrieve(retrieval_query)

        if hasattr(self.generator, "agenerate_checked"):
            answer, sources, suggestions, cannot_answer, gen_flags = await self.generator.agenerate_checked(
                query=clean_query,
                language=request.language,
                history=recent_history,
                docs=docs,
            )
        else:
            answer, sources, suggestions, cannot_answer = await self.generator.agenerate(
                query=clean_query,
                language=request.language,
                history=recent_history,
                docs=docs,
            )
            gen_flags = []

        # Defense-in-depth post-check in case a custom/mock generator bypassed GroundedGenerator
        output_check = self.guardrails.validate_output(
            answer,
            suggestions,
            request.language,
            default_suggestions=DEFAULT_SUGGESTIONS[request.language],
        )
        answer = output_check.answer
        suggestions = output_check.suggested_questions
        output_blocked = output_check.blocked or any(flag.endswith("_blocked") for flag in gen_flags)
        if output_check.blocked:
            cannot_answer = True
            sources = [OFFICIAL_SUPPORT_CITATION]

        combined_flags = list(
            dict.fromkeys([*inspection.safety_flags, *gen_flags, *output_check.safety_flags])
        )
        if gen_flags or output_check.safety_flags:
            logger.warning(
                "Chat output adjusted session_hash=%s flags=%s",
                session_hash,
                [*gen_flags, *output_check.safety_flags],
            )

        if not output_blocked:
            if inspection.advice_mode == "hybrid" and not cannot_answer:
                answer = f"{answer}\n\n**Note:** {GENERAL_INFO_DISCLAIMER[request.language]}"
            if "pii_redacted" in inspection.safety_flags:
                answer = f"**Privacy Notice:** {PRIVACY_REDACTION_NOTICE[request.language]}\n\n{answer}"

        history_store.add_user_message(clean_query)
        history_store.add_ai_message(answer)

        status = "blocked" if output_blocked else ("abstained" if cannot_answer else "success")
        disclaimer = inspection.disclaimer or GENERAL_INFO_DISCLAIMER[request.language]

        return ChatResponse(
            answer=answer,
            sources=sources,
            suggested_questions=suggestions,
            status=status,
            session_id=session_id,
            disclaimer=disclaimer,
            safety_flags=combined_flags,
        )

    async def handle_chat_with_document(
        self,
        *,
        message: str,
        session_id: str | None,
        language: SupportedLanguage,
        uploaded_document: ParsedUploadedDocument,
    ) -> ChatResponse:
        """Process a customer question and sanitized document through layered security and RAG."""
        active_session_id = session_id or f"aura_{uuid4()}"
        session_hash = hashlib.sha256(active_session_id.encode("utf-8")).hexdigest()[:12]
        raw_query = (message or "").strip() or _DEFAULT_UPLOAD_PROMPTS[language]

        inspection = self.guardrails.inspect_input(raw_query, language)
        if not inspection.allowed:
            logger.warning(
                "Upload chat input blocked session_hash=%s reason=%s flags=%s",
                session_hash,
                inspection.block_reason,
                inspection.safety_flags,
            )
            return ChatResponse(
                answer=inspection.refusal_message or "",
                sources=[OFFICIAL_SUPPORT_CITATION],
                suggested_questions=list(DEFAULT_SUGGESTIONS[language]),
                status="blocked",
                session_id=active_session_id,
                disclaimer=inspection.disclaimer or GENERAL_INFO_DISCLAIMER[language],
                safety_flags=list(dict.fromkeys([*inspection.safety_flags, *uploaded_document.safety_flags])),
                attachment_info=uploaded_document.to_metadata(),
            )

        clean_query = self._pre_check(inspection.clean_query) if self._pre_check else inspection.clean_query
        history_store = self.session_store.get_history(active_session_id)
        recent_history = (
            history_store.messages[-self.cfg.history_window :]
            if self.cfg.history_window > 0
            else []
        )

        doc_snippet = uploaded_document.extracted_text[:400].replace("\n", " ").strip()
        retrieval_base = (
            clean_query
            if len(clean_query.split()) >= 6
            else f"{clean_query} {doc_snippet}".strip()
        )
        retrieval_query = _contextualize_query(retrieval_base, recent_history)
        docs = await self.retriever.aretrieve(retrieval_query)

        if hasattr(self.generator, "agenerate_checked"):
            answer, sources, suggestions, cannot_answer, gen_flags = await self.generator.agenerate_checked(
                query=clean_query,
                language=language,
                history=recent_history,
                docs=docs,
                uploaded_document=uploaded_document,
            )
        else:
            answer, sources, suggestions, cannot_answer = await self.generator.agenerate(
                query=clean_query,
                language=language,
                history=recent_history,
                docs=docs,
                uploaded_document=uploaded_document,
            )
            gen_flags = []

        output_check = self.guardrails.validate_output(
            answer,
            suggestions,
            language,
            default_suggestions=DEFAULT_SUGGESTIONS[language],
        )
        answer = output_check.answer
        suggestions = output_check.suggested_questions
        output_blocked = output_check.blocked or any(flag.endswith("_blocked") for flag in gen_flags)
        if output_check.blocked:
            cannot_answer = True
            sources = [OFFICIAL_SUPPORT_CITATION]

        combined_flags = list(
            dict.fromkeys(
                [
                    *inspection.safety_flags,
                    *uploaded_document.safety_flags,
                    *gen_flags,
                    *output_check.safety_flags,
                ]
            )
        )

        if not output_blocked:
            if inspection.advice_mode == "hybrid" and not cannot_answer:
                answer = f"{answer}\n\n**Note:** {GENERAL_INFO_DISCLAIMER[language]}"
            if "pii_redacted" in inspection.safety_flags:
                answer = f"**Privacy Notice:** {PRIVACY_REDACTION_NOTICE[language]}\n\n{answer}"

        history_store.add_user_message(f"[Uploaded {uploaded_document.filename}] {clean_query}")
        history_store.add_ai_message(answer)

        chat_status = "blocked" if output_blocked else ("abstained" if cannot_answer else "success")
        disclaimer = inspection.disclaimer or GENERAL_INFO_DISCLAIMER[language]

        return ChatResponse(
            answer=answer,
            sources=sources,
            suggested_questions=suggestions,
            status=chat_status,
            session_id=active_session_id,
            disclaimer=disclaimer,
            safety_flags=combined_flags,
            attachment_info=uploaded_document.to_metadata(),
        )
