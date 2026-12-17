from contextlib import asynccontextmanager
import os
from uuid import uuid4

import anyio
from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from .config import RetrievalConfig, load_retrieval_config
from .orchestrator import RagOrchestrator
from .schemas import (
    ChatRequest,
    ChatResponse,
    FeedbackRequest,
    FeedbackResponse,
    SessionCreateRequest,
    SessionCreateResponse,
)

router = APIRouter(prefix="/api", tags=["retrieval"])


def _get_orchestrator(request: Request) -> RagOrchestrator:
    orchestrator = getattr(request.app.state, "orchestrator", None)
    if orchestrator is None:
        raise HTTPException(status_code=503, detail="Retrieval service is not initialized")
    return orchestrator


@router.post("/chat", response_model=ChatResponse)
async def chat_endpoint(body: ChatRequest, request: Request) -> ChatResponse:
    """Handle conversational banking discovery queries with hybrid RAG and citations."""
    orchestrator = _get_orchestrator(request)
    return await orchestrator.handle_chat(body)


@router.post("/session", response_model=SessionCreateResponse)
async def create_session_endpoint(body: SessionCreateRequest) -> SessionCreateResponse:
    """Initialize a new client session ID."""
    return SessionCreateResponse(session_id=f"aura_{uuid4()}", language=body.language)


@router.post("/feedback", response_model=FeedbackResponse)
async def feedback_endpoint(body: FeedbackRequest, request: Request) -> FeedbackResponse:
    """Record thumbs-up / thumbs-down user feedback."""
    orchestrator = _get_orchestrator(request)
    orchestrator.session_store.record_feedback(body)
    return FeedbackResponse(message_id=body.message_id)


def create_app(
    cfg: RetrievalConfig | None = None,
    *,
    orchestrator: RagOrchestrator | None = None,
    warmup: bool = True,
) -> FastAPI:
    """Create a standalone FastAPI application for AUra retrieval and chat."""
    cors_raw = (
        cfg.cors_origin_list
        if cfg is not None
        else [
            origin.strip()
            for origin in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
            if origin.strip()
        ]
    )

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        runtime_orchestrator = orchestrator or RagOrchestrator(cfg or load_retrieval_config())
        app_instance.state.orchestrator = runtime_orchestrator
        if warmup:
            await anyio.to_thread.run_sync(runtime_orchestrator.startup)
        yield

    app_instance = FastAPI(title="AUra Retrieval API", lifespan=lifespan)
    app_instance.add_middleware(
        CORSMiddleware,
        allow_origins=cors_raw,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app_instance.include_router(router)

    @app_instance.get("/health")
    async def health(request: Request) -> dict[str, object]:
        """Report API readiness and OpenSearch connectivity."""
        runtime_orchestrator = getattr(request.app.state, "orchestrator", None)
        if runtime_orchestrator is None:
            return {"status": "initializing", "retriever_ready": False, "opensearch_reachable": False}
        return {
            "status": "ok",
            "retriever_ready": runtime_orchestrator.retriever.is_ready,
            "opensearch_reachable": runtime_orchestrator.retriever.ping(),
        }

    return app_instance


app = create_app()
