"""Phase 5 - Step 2: Automated Discovery of Existing Backend, Frontend Contract, and RAG Observability."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ingestion.discover_urls import utc_now_iso
from integration.schemas import BackendDiscoveryReport


ALLOWED_FRONTEND_ENV_KEYS = {
    "VITE_API_BASE_URL",
    "VITE_CHAT_ENDPOINT",
    "VITE_SESSION_ENDPOINT",
    "VITE_FEEDBACK_ENDPOINT",
    "VITE_API_TIMEOUT_MS",
    "VITE_VOICE_PROTOCOL",
    "VITE_VOICE_WS_URL",
    "VITE_VOICE_WEBRTC_URL",
    "VITE_DEFAULT_LANGUAGE",
}


def _read_non_secret_frontend_env(frontend_dir: Path) -> dict[str, str]:
    """Read only explicitly allowlisted non-secret VITE URL/endpoint keys from frontend .env/.env.example."""
    values: dict[str, str] = {}
    for candidate_name in (".env.example", ".env"):
        env_path = frontend_dir / candidate_name
        if not env_path.exists():
            continue
        for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, raw_val = stripped.split("=", 1)
            key = key.strip()
            if key in ALLOWED_FRONTEND_ENV_KEYS:
                values[key] = raw_val.strip().strip('"').strip("'")
    return values


def _list_relative_files(base_dir: Path) -> list[str]:
    if not base_dir.exists():
        return []
    files: list[str] = []
    for path in sorted(base_dir.rglob("*")):
        if not path.is_file():
            continue
        if any(part in {"__pycache__", ".venv", "node_modules", ".pytest_cache", ".git"} for part in path.parts):
            continue
        if path.name == ".env" or path.name.endswith(".env.local"):
            continue
        files.append(str(path.relative_to(base_dir)).replace("\\", "/"))
    return files


def _probe_tcp(base_url: str, timeout_s: float = 1.5) -> tuple[bool, str | None]:
    try:
        parsed = urlparse(base_url)
        host = parsed.hostname or "localhost"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        with socket.create_connection((host, port), timeout=timeout_s):
            return True, None
    except OSError as exc:
        return False, f"{type(exc).__name__}: {exc}"


def _detect_git_commit(repo_root: Path) -> str | None:
    if not (repo_root / ".git").exists():
        return None
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode == 0:
            val = proc.stdout.strip()
            return val or None
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def _inspect_backend_python_routes(backend_dir: Path, backend_files: list[str]) -> dict[str, Any]:
    """Scan any Python backend files (if present) for FastAPI routes and retrieval components."""
    py_files = [f for f in backend_files if f.endswith(".py")]
    routes: list[str] = []
    imports_found: set[str] = set()
    entrypoint: str | None = None

    for rel in py_files:
        text = (backend_dir / rel).read_text(encoding="utf-8", errors="ignore")
        if "FastAPI(" in text and entrypoint is None:
            entrypoint = rel
        for match in re.finditer(r"@(?:app|router)\.(get|post|put|delete|websocket)\([\"']([^\"']+)[\"']", text):
            routes.append(f"{match.group(1).upper()} {match.group(2)}")
        for mod in ("fastapi", "uvicorn", "opensearch", "pgvector", "psycopg", "qdrant", "faiss", "chroma", "langchain", "google.genai", "openai"):
            if mod in text:
                imports_found.add(mod)

    return {
        "python_file_count": len(py_files),
        "entrypoint": entrypoint,
        "routes": sorted(set(routes)),
        "detected_libraries": sorted(imports_found),
    }


def discover_backend(
    repo_root: Path,
    configured_base_url: str | None = None,
    output_summary_path: Path | None = None,
    output_observability_path: Path | None = None,
) -> tuple[BackendDiscoveryReport, dict[str, Any]]:
    """Inspect backend/, frontend/, eval/, READMEs, and live port status to map actual architecture."""
    backend_dir = repo_root / "backend"
    frontend_dir = repo_root / "frontend"
    eval_dir = repo_root / "eval"

    backend_files = _list_relative_files(backend_dir)
    eval_files = _list_relative_files(eval_dir)
    frontend_service_files = [
        f"src/services/{p}"
        for p in _list_relative_files(frontend_dir / "src" / "services")
    ]

    frontend_env = _read_non_secret_frontend_env(frontend_dir)
    base_url = (
        configured_base_url
        or os.getenv("AURA_API_BASE_URL")
        or frontend_env.get("VITE_API_BASE_URL")
        or "http://localhost:8000"
    ).rstrip("/")
    chat_endpoint = os.getenv("AURA_CHAT_ENDPOINT") or frontend_env.get("VITE_CHAT_ENDPOINT") or "/api/chat"
    session_endpoint = os.getenv("AURA_SESSION_ENDPOINT") or frontend_env.get("VITE_SESSION_ENDPOINT") or "/api/session"
    feedback_endpoint = os.getenv("AURA_FEEDBACK_ENDPOINT") or frontend_env.get("VITE_FEEDBACK_ENDPOINT") or "/api/feedback"

    py_scan = _inspect_backend_python_routes(backend_dir, backend_files)
    tcp_open, probe_err = _probe_tcp(base_url)
    git_commit = _detect_git_commit(repo_root)

    blockers: list[str] = []
    if py_scan["python_file_count"] == 0:
        backend_status = "placeholder_readme_only"
        blockers.append(
            "backend/ directory contains only backend/README.md; no FastAPI application, "
            "RAG retrieval pipeline, reranker, vector index, or startup entrypoint is present in this workspace."
        )
        startup_cmd = None
        arch_summary = (
            "Frontend React + Vite application and client service contracts exist in frontend/, "
            "while backend/ and eval/ currently contain only placeholder README files. "
            "Expected backend architecture documented in READMEs is a Python FastAPI RAG service "
            "exposing POST /api/chat on http://localhost:8000."
        )
    else:
        backend_status = "python_modules_present"
        startup_cmd = f"uvicorn {Path(py_scan['entrypoint']).stem}:app --host 0.0.0.0 --port 8000" if py_scan["entrypoint"] else None
        arch_summary = (
            f"Detected Python backend in backend/ with entrypoint={py_scan['entrypoint']} "
            f"and routes={py_scan['routes']}."
        )

    if len([f for f in eval_files if f != "README.md"]) == 0:
        eval_status = "placeholder_readme_only"
    else:
        eval_status = "modules_present"

    if not tcp_open:
        blockers.append(
            f"Target backend endpoint {base_url}{chat_endpoint} is not reachable locally ({probe_err})."
        )

    report = BackendDiscoveryReport(
        discovered_at=utc_now_iso(),
        repository_root=str(repo_root),
        backend_dir_status=backend_status,
        eval_dir_status=eval_status,
        implemented_backend_files=backend_files,
        implemented_eval_files=eval_files,
        frontend_service_files=frontend_service_files,
        actual_architecture_summary=arch_summary,
        api_base_url=base_url,
        chat_endpoint=chat_endpoint,
        session_endpoint=session_endpoint,
        feedback_endpoint=feedback_endpoint,
        voice_endpoints={
            "ws": frontend_env.get("VITE_VOICE_WS_URL", "ws://localhost:8000/ws/voice"),
            "webrtc": frontend_env.get("VITE_VOICE_WEBRTC_URL", "http://localhost:8000/api/voice/offer"),
        },
        http_method="POST",
        request_payload_schema={
            "required_fields": {
                "message": "string (user question or current turn query)",
                "session_id": "string (client/backend conversation session ID, e.g. aura_<uuid>)",
                "language": "string (English | Hindi | Hinglish)",
            },
            "optional_fields": {
                "attachment": "object | null (supported by chatService.js; omitted when null)",
            },
            "source_files": ["frontend/src/services/chatService.js", "frontend/README.md", "backend/README.md"],
        },
        response_payload_schema={
            "primary_contract": {
                "answer": "string",
                "sources": [{"title": "string", "url": "string"}],
                "suggested_questions": ["string"],
                "status": "string (e.g. success)",
                "session_id": "string | null (optional override from backend)",
            },
            "frontend_fallback_aliases": {
                "answer": ["answer", "response", "reply", "message", "content"],
                "sources": ["sources", "citations", "references"],
                "suggested_questions": ["suggested_questions", "follow_up_questions", "followUps", "suggestions"],
                "session_id": ["session_id", "sessionId"],
            },
            "source_files": ["frontend/src/services/chatService.js", "frontend/src/services/mockData.js", "frontend/README.md"],
        },
        auth_requirements=(
            "No authentication headers configured in frontend/src/services/api.js (standard unauthenticated JSON request to local FastAPI). "
            "Evaluation client additionally supports optional env-configured Bearer/API-key auth headers."
        ),
        session_id_handling=(
            "Frontend generates client session IDs formatted `aura_<uuid>` in sessionService.js (`window.sessionStorage`), "
            "passes `session_id` on every `POST /api/chat`, updates local `sessionId` if backend returns one, "
            "and optionally supports `POST /api/session` with `{ language }`."
        ),
        streaming_supported=False,
        streaming_notes=(
            "frontend/src/services/api.js reads JSON via `response.json()` / `response.text()` (non-streaming REST POST). "
            "Evaluation api_client also includes optional SSE/NDJSON stream accumulation so TTFT can be recorded if the backend adds streaming later."
        ),
        citation_structure={
            "schema": {"title": "string", "url": "string"},
            "ui_validation": "SourceCitations.jsx requires http/https URLs; optional title/name/label and url/link/href normalized in chatService.js.",
        },
        retrieved_document_availability=(
            "Not exposed in the documented `{ answer, sources, suggested_questions, status }` contract; "
            "only final cited source `{ title, url }` objects are specified. Extended metadata fields "
            "(`retrieved_document_ids`, `retrieved_chunks`) will be captured if returned by backend, else recorded as null."
        ),
        retrieval_scores_availability=(
            "Not exposed in the documented frontend/backend contract (`retrieval_scores`, `reranking_scores`, `cache_status`). "
            "Recorded as null unless exposed by backend."
        ),
        latency_and_tracing_availability=(
            "Frontend logs only `VITE_API_TIMEOUT_MS=20000` timeouts locally; backend `retrieval_latency_ms`, "
            "`generation_latency_ms`, and `backend_version` are not specified in contract (end_to_end_latency_ms is measured client-side)."
        ),
        local_backend_startup_command=startup_cmd,
        external_service_dependencies=py_scan["detected_libraries"]
        if py_scan["detected_libraries"]
        else ["Not inspectable in repository: backend/ implementation has not been committed yet."],
        git_commit=git_commit,
        tcp_port_open=tcp_open,
        connectivity_probe_error=probe_err,
        blockers=blockers,
        notes=[
            "frontend/ never silently falls back to mockData.js at runtime; mockData.js is test-only.",
            "Language codes in Phase 4C splits (`en`, `hi`, `hinglish`) are mapped to (`English`, `Hindi`, `Hinglish`) in outbound requests.",
            "Do not send requests to live production domains without explicit authorization.",
        ],
    )

    observability_summary: dict[str, Any] = {
        "generated_at": utc_now_iso(),
        "observability_status": "contract_discovered_only_backend_unavailable" if not tcp_open else "backend_reachable_pending_execution",
        "backend_implemented_in_repo": py_scan["python_file_count"] > 0,
        "backend_reachable": tcp_open,
        "endpoint": f"{base_url}{chat_endpoint}",
        "expected_contract_metrics": {
            "actual_answer": "available_in_contract (answer/response/reply/message/content)",
            "actual_citations": "available_in_contract (sources: [{title, url}])",
            "suggested_questions": "available_in_contract (suggested_questions)",
            "session_id": "available_in_contract (request + optional response override)",
            "http_status_code": "measurable_by_eval_client",
            "end_to_end_latency_ms": "measurable_by_eval_client",
            "retrieved_document_ids": "unexposed_in_contract (optional extension field if backend adds it; else null)",
            "retrieved_source_urls": "unexposed_directly (derivable only from citations if retrieval list absent)",
            "retrieved_chunks": "unexposed_in_contract (null unless backend adds retrieved_chunks/contexts)",
            "retrieval_scores": "unexposed_in_contract (null unless backend adds retrieval_scores)",
            "reranking_scores": "unexposed_in_contract (null unless backend adds reranking_scores)",
            "retrieval_latency_ms": "unexposed_in_contract (null unless backend adds retrieval_latency_ms)",
            "generation_latency_ms": "unexposed_in_contract (null unless backend adds generation_latency_ms)",
            "ttft_ms": "unavailable_non_streaming_contract (measurable only if backend serves SSE/NDJSON)",
            "cache_status": "unexposed_in_contract (null unless backend exposes cache header/field)",
            "backend_version": "unexposed_in_contract (checked via X-Backend-Version header or response metadata)",
        },
        "observed_from_live_responses": {
            "responses_analyzed": 0,
            "citations_non_empty_count": 0,
            "retrieved_document_ids_populated_count": 0,
            "retrieved_chunks_populated_count": 0,
            "retrieval_scores_populated_count": 0,
            "reranking_scores_populated_count": 0,
            "retrieval_latency_populated_count": 0,
            "generation_latency_populated_count": 0,
            "ttft_populated_count": 0,
            "cache_status_populated_count": 0,
        },
        "limitations_for_phase6": [
            "Retrieval-only diagnostics (Context Recall@K, MRR, NDCG on raw pre-rerank/post-rerank chunks) cannot be computed unless the backend exposes `retrieved_document_ids`, `retrieved_chunks`, and `retrieval_scores`/`reranking_scores`.",
            "Source-citation accuracy and end-to-end RAG faithfulness/correctness CAN be evaluated from `actual_answer` + `actual_citations` once the backend server is available.",
        ],
    }

    if output_summary_path is not None:
        output_summary_path.parent.mkdir(parents=True, exist_ok=True)
        output_summary_path.write_text(
            json.dumps(report.model_dump(mode="json"), indent=2),
            encoding="utf-8",
        )
    if output_observability_path is not None:
        output_observability_path.parent.mkdir(parents=True, exist_ok=True)
        output_observability_path.write_text(
            json.dumps(observability_summary, indent=2),
            encoding="utf-8",
        )

    return report, observability_summary
