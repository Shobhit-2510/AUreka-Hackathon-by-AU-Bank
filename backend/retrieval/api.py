import asyncio
from contextlib import asynccontextmanager, suppress
import logging
import os
import re
from uuid import uuid4

import anyio
from dotenv import load_dotenv
from fastapi import APIRouter, FastAPI, File, Form, HTTPException, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import ENV_FILE, RetrievalConfig, _clean_env_value, load_retrieval_config
from .document_parser import (
    MAX_UPLOAD_BYTES,
    DocumentValidationError,
    parse_uploaded_document,
)
from .orchestrator import RagOrchestrator
from .schemas import (
    ChatRequest,
    ChatResponse,
    FeedbackRequest,
    FeedbackResponse,
    SessionCreateRequest,
    SessionCreateResponse,
    normalize_language,
)
from .security import SlidingWindowRateLimiter, extract_client_ip

_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_READ_CHUNK_BYTES = 64 * 1024

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["retrieval"])


def _get_runtime_security_settings(request: Request) -> tuple[bool, int, int, int, bool]:
    """Read rate-limit and proxy-trust settings from active config or orchestrator."""
    orchestrator = getattr(request.app.state, "orchestrator", None)
    cfg = getattr(orchestrator, "cfg", None) or getattr(request.app.state, "cfg", None)
    if cfg is not None:
        return (
            bool(cfg.rate_limit_enabled),
            int(cfg.rate_limit_chat_per_min),
            int(cfg.rate_limit_session_per_min),
            int(cfg.rate_limit_feedback_per_min),
            bool(cfg.trust_proxy_headers),
        )
    return (True, 20, 30, 60, False)


def _enforce_rate_limit(request: Request, bucket: str, limit: int) -> None:
    enabled, _, _, _, trust_proxy = _get_runtime_security_settings(request)
    if not enabled or limit <= 0:
        return
    limiter: SlidingWindowRateLimiter | None = getattr(request.app.state, "rate_limiter", None)
    if limiter is None:
        return
    client_ip = extract_client_ip(request, trust_proxy_headers=trust_proxy)
    decision = limiter.check(f"{bucket}:{client_ip}", limit=limit, window_seconds=60)
    if not decision.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please wait before sending more requests.",
            headers={"Retry-After": str(decision.retry_after_seconds)},
        )


def _get_orchestrator(request: Request) -> RagOrchestrator:
    startup_error = getattr(request.app.state, "startup_error", None)
    if startup_error:
        raise HTTPException(status_code=503, detail="Retrieval service unavailable due to startup failure")
    orchestrator = getattr(request.app.state, "orchestrator", None)
    if orchestrator is None:
        raise HTTPException(status_code=503, detail="Retrieval service is not initialized")
    if getattr(request.app.state, "warming_up", False) and not orchestrator.retriever.is_ready:
        raise HTTPException(status_code=503, detail="Retrieval service is warming up")
    return orchestrator


@router.post("/chat", response_model=ChatResponse)
async def chat_endpoint(body: ChatRequest, request: Request) -> ChatResponse:
    """Handle conversational banking discovery queries with hybrid RAG and citations."""
    _, chat_limit, _, _, _ = _get_runtime_security_settings(request)
    _enforce_rate_limit(request, "chat", chat_limit)
    orchestrator = _get_orchestrator(request)
    return await orchestrator.handle_chat(body)


@router.post("/chat/upload", response_model=ChatResponse)
async def chat_upload_endpoint(
    request: Request,
    file: UploadFile = File(...),
    message: str = Form(default=""),
    session_id: str | None = Form(default=None),
    language: str = Form(default="English"),
) -> ChatResponse:
    """Process a PDF, TXT, or DOCX upload in memory alongside a customer question."""
    _, chat_limit, _, _, _ = _get_runtime_security_settings(request)
    _enforce_rate_limit(request, "chat", chat_limit)
    orchestrator = _get_orchestrator(request)

    cleaned_session_id = session_id.strip() if isinstance(session_id, str) and session_id.strip() else None
    if cleaned_session_id is not None and not _SESSION_ID_RE.match(cleaned_session_id):
        raise HTTPException(status_code=400, detail="session_id contains invalid characters")

    cleaned_message = (message or "").strip()
    if len(cleaned_message) > 2000:
        raise HTTPException(status_code=400, detail="message exceeds maximum length of 2000 characters")

    chunks: list[bytes] = []
    total_read = 0
    try:
        while True:
            chunk = await file.read(_READ_CHUNK_BYTES)
            if not chunk:
                break
            total_read += len(chunk)
            if total_read > MAX_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail="File exceeds the maximum allowed size of 5 MB.",
                )
            chunks.append(chunk)
    finally:
        await file.close()

    raw_bytes = b"".join(chunks)
    try:
        parsed_doc = await anyio.to_thread.run_sync(
            lambda: parse_uploaded_document(
                filename=file.filename,
                content_type=file.content_type,
                raw_bytes=raw_bytes,
            )
        )
    except DocumentValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    return await orchestrator.handle_chat_with_document(
        message=cleaned_message,
        session_id=cleaned_session_id,
        language=normalize_language(language),
        uploaded_document=parsed_doc,
    )


@router.post("/session", response_model=SessionCreateResponse)
async def create_session_endpoint(body: SessionCreateRequest, request: Request) -> SessionCreateResponse:
    """Initialize a new client session ID."""
    _, _, session_limit, _, _ = _get_runtime_security_settings(request)
    _enforce_rate_limit(request, "session", session_limit)
    return SessionCreateResponse(session_id=f"aura_{uuid4()}", language=body.language)


@router.post("/feedback", response_model=FeedbackResponse)
async def feedback_endpoint(body: FeedbackRequest, request: Request) -> FeedbackResponse:
    """Record thumbs-up / thumbs-down user feedback."""
    _, _, _, feedback_limit, _ = _get_runtime_security_settings(request)
    _enforce_rate_limit(request, "feedback", feedback_limit)
    orchestrator = _get_orchestrator(request)
    await anyio.to_thread.run_sync(orchestrator.session_store.record_feedback, body)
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
        runtime_cfg = cfg or (orchestrator.cfg if orchestrator is not None else load_retrieval_config())
        runtime_orchestrator = orchestrator or RagOrchestrator(runtime_cfg)
        app_instance.state.cfg = runtime_cfg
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
                        logger.exception("Retrieval warmup failed")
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
    app_instance.state.cfg = cfg
    app_instance.state.rate_limiter = SlidingWindowRateLimiter()
    app_instance.add_middleware(
        CORSMiddleware,
        allow_origins=cors_raw,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Accept", "X-Request-ID"],
    )

    @app_instance.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app_instance.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error in AUra Retrieval API: %s", type(exc).__name__)
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    app_instance.include_router(router)

    @app_instance.get("/health")
    async def health(request: Request) -> dict[str, object]:
        """Report API readiness and OpenSearch connectivity without exposing internal details."""
        startup_error = getattr(request.app.state, "startup_error", None)
        if startup_error:
            return {
                "status": "error",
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
