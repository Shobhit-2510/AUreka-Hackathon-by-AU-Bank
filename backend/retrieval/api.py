import asyncio
from contextlib import asynccontextmanager, suppress
import os
from uuid import uuid4

import anyio
from dotenv import load_dotenv
from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from .config import ENV_FILE, RetrievalConfig, _clean_env_value, load_retrieval_config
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
    startup_error = getattr(request.app.state, "startup_error", None)
    if startup_error:
        raise HTTPException(status_code=503, detail=f"Retrieval service startup failed: {startup_error}")
    orchestrator = getattr(request.app.state, "orchestrator", None)
    if orchestrator is None:
        raise HTTPException(status_code=503, detail="Retrieval service is not initialized")
    if getattr(request.app.state, "warming_up", False) and not orchestrator.retriever.is_ready:
        raise HTTPException(status_code=503, detail="Retrieval service is warming up")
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
    if cfg is None:
        load_dotenv(ENV_FILE)
    raw_origins = str(
        _clean_env_value(os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")) or ""
    )
    cors_raw = (
        cfg.cors_origin_list
        if cfg is not None
        else [origin.strip() for origin in raw_origins.split(",") if origin.strip()]
    )

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        runtime_orchestrator = orchestrator or RagOrchestrator(cfg or load_retrieval_config())
        app_instance.state.orchestrator = runtime_orchestrator
        app_instance.state.startup_error = None
        app_instance.state.warming_up = False
        warmup_task: asyncio.Task[None] | None = None
        if warmup:
            non_blocking = os.getenv("NON_BLOCKING_WARMUP", "").strip().lower() == "true"
            if non_blocking:
                app_instance.state.warming_up = True

                async def _run_warmup() -> None:
                    try:
                        await anyio.to_thread.run_sync(runtime_orchestrator.startup)
                    except Exception as exc:
                        app_instance.state.startup_error = str(exc)
                    finally:
                        app_instance.state.warming_up = False

                warmup_task = asyncio.create_task(_run_warmup())
            else:
                await anyio.to_thread.run_sync(runtime_orchestrator.startup)
        try:
            yield
        finally:
            if warmup_task is not None and not warmup_task.done():
                warmup_task.cancel()
                with suppress(asyncio.CancelledError):
                    await warmup_task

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
        startup_error = getattr(request.app.state, "startup_error", None)
        if startup_error:
            return {
                "status": "error",
                "detail": startup_error,
                "retriever_ready": False,
                "opensearch_reachable": False,
            }
        runtime_orchestrator = getattr(request.app.state, "orchestrator", None)
        if runtime_orchestrator is None:
            return {"status": "initializing", "retriever_ready": False, "opensearch_reachable": False}
        ready = runtime_orchestrator.retriever.is_ready
        warming_up = getattr(request.app.state, "warming_up", False)
        return {
            "status": "warming_up" if warming_up and not ready else "ok",
            "retriever_ready": ready,
            "opensearch_reachable": runtime_orchestrator.retriever.ping(),
        }

    return app_instance


app = create_app()
