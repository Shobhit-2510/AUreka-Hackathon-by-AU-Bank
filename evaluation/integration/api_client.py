"""Phase 5 - Reusable Asynchronous HTTPX Client with Rate Limiting, Retries, Streaming, and Secret Redaction."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass
from typing import Any

import httpx

from ingestion.discover_urls import utc_now_iso
from integration.request_builder import (
    build_auth_headers,
    build_session_init_payload,
    redact_headers,
    redact_secret_text,
    validate_target_base_url,
)
from integration.response_parser import (
    NormalizedBackendResponse,
    parse_json_response,
    parse_sse_or_ndjson_lines,
)
from integration.schemas import ConnectionCheckResult


LOGGER = logging.getLogger(__name__)


class BackendUnavailableError(RuntimeError):
    """Raised when the configured AUra backend cannot be reached for live requests."""


class AsyncRateLimiter:
    """Coroutine-safe interval rate limiter capping outbound request rate."""

    def __init__(self, requests_per_second: float) -> None:
        self.min_interval = (1.0 / requests_per_second) if requests_per_second > 0 else 0.0
        self._lock = asyncio.Lock()
        self._next_allowed = 0.0

    async def acquire(self) -> float:
        """Acquire rate-limit slot and return actual wait duration in milliseconds."""
        if self.min_interval <= 0:
            return 0.0
        wait_start = time.perf_counter()
        async with self._lock:
            now = time.monotonic()
            if now < self._next_allowed:
                await asyncio.sleep(self._next_allowed - now)
                now = time.monotonic()
            self._next_allowed = now + self.min_interval
        return round((time.perf_counter() - wait_start) * 1000.0, 2)


@dataclass
class HttpExecutionResult:
    """Result of one chat or session API invocation including timing and failure metadata."""

    ok: bool
    http_status_code: int | None
    end_to_end_latency_ms: float | None
    request_timestamp: str
    response_timestamp: str | None
    retry_count: int
    queue_wait_ms: float = 0.0
    rate_limit_wait_ms: float = 0.0
    total_task_duration_ms: float | None = None
    is_timeout: bool = False
    normalized: NormalizedBackendResponse | None = None
    error_type: str | None = None
    error_details: str | None = None


class AuraAsyncClient:
    """Async httpx client targeting the AUra FastAPI RAG endpoint with bounded retries & isolation."""

    def __init__(
        self,
        *,
        base_url: str,
        chat_endpoint: str = "/api/chat",
        session_endpoint: str = "/api/session",
        health_endpoint: str = "/health",
        timeout_seconds: float = 20.0,
        connect_timeout_seconds: float = 5.0,
        max_retries: int = 2,
        backoff_base_seconds: float = 0.75,
        backoff_max_seconds: float = 8.0,
        retry_status_codes: list[int] | None = None,
        max_concurrency: int = 2,
        requests_per_second: float = 2.0,
        api_key: str | None = None,
        auth_header: str = "Authorization",
        auth_scheme: str = "Bearer",
        allow_production_api: bool = False,
        production_host_patterns: list[str] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = validate_target_base_url(
            base_url,
            allow_production_api=allow_production_api,
            production_host_patterns=production_host_patterns,
        )
        self.chat_endpoint = "/" + chat_endpoint.lstrip("/")
        self.session_endpoint = "/" + session_endpoint.lstrip("/")
        self.health_endpoint = "/" + health_endpoint.lstrip("/")
        self.timeout = httpx.Timeout(timeout_seconds, connect=connect_timeout_seconds)
        self.max_retries = max(0, int(max_retries))
        self.backoff_base_seconds = max(0.0, float(backoff_base_seconds))
        self.backoff_max_seconds = max(self.backoff_base_seconds, float(backoff_max_seconds))
        self.retry_status_codes = set(retry_status_codes or [429, 500, 502, 503, 504])
        self.max_concurrency = max(1, int(max_concurrency))
        self._semaphore = asyncio.Semaphore(self.max_concurrency)
        self._rate_limiter = AsyncRateLimiter(requests_per_second)
        self._api_key = (api_key or "").strip()
        self._headers = build_auth_headers(
            api_key=self._api_key,
            auth_header=auth_header,
            auth_scheme=auth_scheme,
        )
        self._transport = transport
        self._client: httpx.AsyncClient | None = None

    @classmethod
    def from_config(
        cls,
        config: dict[str, Any],
        *,
        base_url_override: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> "AuraAsyncClient":
        api_cfg = config.get("api", {})
        base_url = base_url_override or os.getenv("AURA_API_BASE_URL") or api_cfg.get("base_url", "http://localhost:8000")
        chat_endpoint = os.getenv("AURA_CHAT_ENDPOINT") or api_cfg.get("chat_endpoint", "/api/chat")
        session_endpoint = os.getenv("AURA_SESSION_ENDPOINT") or api_cfg.get("session_endpoint", "/api/session")
        health_endpoint = os.getenv("AURA_HEALTH_ENDPOINT") or api_cfg.get("health_endpoint", "/health")
        api_key = os.getenv("AURA_API_KEY", "")
        auth_header = os.getenv("AURA_API_AUTH_HEADER", "Authorization")
        auth_scheme = os.getenv("AURA_API_AUTH_SCHEME", "Bearer")
        allow_prod_env = os.getenv("AURA_ALLOW_PRODUCTION_API", "").strip().lower() == "true"
        allow_prod = bool(api_cfg.get("allow_production_api", False) or allow_prod_env)

        return cls(
            base_url=base_url,
            chat_endpoint=chat_endpoint,
            session_endpoint=session_endpoint,
            health_endpoint=health_endpoint,
            timeout_seconds=float(api_cfg.get("timeout_seconds", 20.0)),
            connect_timeout_seconds=float(api_cfg.get("connect_timeout_seconds", 5.0)),
            max_retries=int(api_cfg.get("max_retries", 2)),
            backoff_base_seconds=float(api_cfg.get("backoff_base_seconds", 0.75)),
            backoff_max_seconds=float(api_cfg.get("backoff_max_seconds", 8.0)),
            retry_status_codes=[int(x) for x in api_cfg.get("retry_status_codes", [429, 500, 502, 503, 504])],
            max_concurrency=int(api_cfg.get("max_concurrency", 2)),
            requests_per_second=float(api_cfg.get("requests_per_second", 2.0)),
            api_key=api_key,
            auth_header=auth_header,
            auth_scheme=auth_scheme,
            allow_production_api=allow_prod,
            production_host_patterns=api_cfg.get("production_host_patterns", ["aubank.in", "au.bank.in"]),
            transport=transport,
        )

    async def __aenter__(self) -> "AuraAsyncClient":
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=self.timeout,
            headers=self._headers,
            transport=self._transport,
        )
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _client_or_raise(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("AuraAsyncClient must be used inside `async with AuraAsyncClient(...)`.")
        return self._client

    def _redact(self, message: str) -> str:
        secrets = [self._api_key] if self._api_key else []
        return redact_secret_text(message, secrets)

    async def check_connection(self) -> ConnectionCheckResult:
        """Probe backend health and chat endpoint reachability without generating fake answers."""
        client = self._client_or_raise()
        checked_at = utc_now_iso()
        target_url = f"{self.base_url}{self.chat_endpoint}"
        started = time.perf_counter()

        health_status = "not_probed"
        chat_status = "not_probed"
        backend_version: str | None = None
        last_status_code: int | None = None
        error_details: str | None = None
        reachable = False

        try:
            health_resp = await client.get(self.health_endpoint)
            last_status_code = health_resp.status_code
            backend_version = (
                health_resp.headers.get("x-backend-version")
                or health_resp.headers.get("x-app-version")
                or backend_version
            )
            health_status = f"HTTP {health_resp.status_code}"
            reachable = True
        except httpx.HTTPError as exc:
            health_status = f"error:{type(exc).__name__}"
            error_details = self._redact(f"{type(exc).__name__}: {exc}")

        if reachable:
            try:
                opt_resp = await client.options(self.chat_endpoint)
                chat_status = f"OPTIONS HTTP {opt_resp.status_code}"
                backend_version = (
                    opt_resp.headers.get("x-backend-version")
                    or opt_resp.headers.get("x-app-version")
                    or backend_version
                )
            except httpx.HTTPError as exc:
                chat_status = f"error:{type(exc).__name__}"
                error_details = self._redact(f"{type(exc).__name__}: {exc}")
        else:
            try:
                opt_resp = await client.options(self.chat_endpoint)
                last_status_code = opt_resp.status_code
                chat_status = f"OPTIONS HTTP {opt_resp.status_code}"
                backend_version = (
                    opt_resp.headers.get("x-backend-version")
                    or opt_resp.headers.get("x-app-version")
                    or backend_version
                )
                reachable = True
                error_details = None
            except httpx.HTTPError as exc:
                chat_status = f"error:{type(exc).__name__}"
                error_details = self._redact(f"{type(exc).__name__}: {exc}")

        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        blocker_reason = (
            None
            if reachable
            else f"Backend endpoint unreachable at {target_url} ({error_details})."
        )

        LOGGER.info(
            "Connection probe target=%s reachable=%s headers=%s error=%s",
            target_url,
            reachable,
            redact_headers(self._headers),
            error_details,
        )

        return ConnectionCheckResult(
            checked_at=checked_at,
            base_url=self.base_url,
            chat_endpoint=self.chat_endpoint,
            target_url=target_url,
            reachable=reachable,
            http_status_code=last_status_code,
            response_time_ms=elapsed_ms,
            health_probe_status=health_status,
            chat_probe_status=chat_status,
            backend_version=backend_version,
            error_details=error_details,
            blocker_reason=blocker_reason,
        )

    async def init_backend_session(self, raw_language: str) -> str | None:
        """Optionally initialize a session via POST /api/session when configured."""
        client = self._client_or_raise()
        payload = build_session_init_payload(raw_language)
        try:
            async with self._semaphore:
                await self._rate_limiter.acquire()
                resp = await client.post(self.session_endpoint, json=payload)
            if 200 <= resp.status_code < 300:
                data = resp.json() if "application/json" in resp.headers.get("content-type", "") else {}
                if isinstance(data, dict):
                    sid = data.get("session_id") or data.get("sessionId")
                    return str(sid).strip() if sid else None
        except (httpx.HTTPError, ValueError) as exc:
            LOGGER.warning("Optional session init failed: %s", self._redact(str(exc)))
        return None

    async def post_chat(self, payload: dict[str, Any]) -> HttpExecutionResult:
        """
        Execute POST /api/chat with concurrency limits, rate limiting, retries, and streaming/JSON normalization.
        Measures queue wait and rate-limit wait separately so `end_to_end_latency_ms` isolates pure HTTP time.
        """
        client = self._client_or_raise()
        overall_start = time.perf_counter()
        retry_count = 0
        total_queue_wait_ms = 0.0
        total_rate_limit_wait_ms = 0.0
        total_http_latency_ms = 0.0
        last_http_latency_ms: float | None = None
        last_req_ts: str | None = None
        last_status: int | None = None
        last_err_type: str | None = None
        last_err_msg: str | None = None
        last_is_timeout = False

        for attempt in range(self.max_retries + 1):
            should_retry = False
            queue_start = time.perf_counter()
            async with self._semaphore:
                total_queue_wait_ms += (time.perf_counter() - queue_start) * 1000.0
                total_rate_limit_wait_ms += await self._rate_limiter.acquire()

                http_start = time.perf_counter()
                req_ts = utc_now_iso()
                last_req_ts = req_ts
                try:
                    async with client.stream("POST", self.chat_endpoint, json=payload) as resp:
                        last_status = resp.status_code
                        resp_headers = dict(resp.headers)
                        content_type = resp.headers.get("content-type", "").lower()

                        if resp.status_code in self.retry_status_codes:
                            await resp.aread()
                            http_elapsed_ms = (time.perf_counter() - http_start) * 1000.0
                            last_http_latency_ms = round(http_elapsed_ms, 2)
                            total_http_latency_ms += http_elapsed_ms
                            body_preview = self._redact(resp.text[:300])
                            last_err_type = "RetryableHTTPStatus"
                            last_err_msg = f"HTTP {resp.status_code}: {body_preview}"
                            last_is_timeout = False
                            should_retry = attempt < self.max_retries
                        elif resp.status_code >= 400:
                            await resp.aread()
                            http_elapsed_ms = (time.perf_counter() - http_start) * 1000.0
                            body_preview = self._redact(resp.text[:300])
                            return HttpExecutionResult(
                                ok=False,
                                http_status_code=resp.status_code,
                                end_to_end_latency_ms=round(http_elapsed_ms, 2),
                                queue_wait_ms=round(total_queue_wait_ms, 2),
                                rate_limit_wait_ms=round(total_rate_limit_wait_ms, 2),
                                total_task_duration_ms=round((time.perf_counter() - overall_start) * 1000.0, 2),
                                request_timestamp=req_ts,
                                response_timestamp=utc_now_iso(),
                                retry_count=retry_count,
                                is_timeout=False,
                                error_type="HTTPClientOrServerError",
                                error_details=f"HTTP {resp.status_code}: {body_preview}",
                            )
                        elif "text/event-stream" in content_type or "x-ndjson" in content_type:
                            lines: list[str] = []
                            ttft_ms: float | None = None
                            async for line in resp.aiter_lines():
                                if line.strip() and ttft_ms is None and not line.startswith(":"):
                                    ttft_ms = round((time.perf_counter() - http_start) * 1000.0, 2)
                                lines.append(line)
                            http_elapsed_ms = (time.perf_counter() - http_start) * 1000.0
                            normalized = parse_sse_or_ndjson_lines(
                                lines,
                                headers=resp_headers,
                                ttft_ms=ttft_ms,
                            )
                            return HttpExecutionResult(
                                ok=True,
                                http_status_code=resp.status_code,
                                end_to_end_latency_ms=round(http_elapsed_ms, 2),
                                queue_wait_ms=round(total_queue_wait_ms, 2),
                                rate_limit_wait_ms=round(total_rate_limit_wait_ms, 2),
                                total_task_duration_ms=round((time.perf_counter() - overall_start) * 1000.0, 2),
                                request_timestamp=req_ts,
                                response_timestamp=utc_now_iso(),
                                retry_count=retry_count,
                                is_timeout=False,
                                normalized=normalized,
                            )
                        else:
                            await resp.aread()
                            http_elapsed_ms = (time.perf_counter() - http_start) * 1000.0
                            if "application/json" in content_type or resp.text.lstrip().startswith(("{", "[")):
                                try:
                                    parsed_json = json.loads(resp.text)
                                except json.JSONDecodeError as exc:
                                    return HttpExecutionResult(
                                        ok=False,
                                        http_status_code=resp.status_code,
                                        end_to_end_latency_ms=round(http_elapsed_ms, 2),
                                        queue_wait_ms=round(total_queue_wait_ms, 2),
                                        rate_limit_wait_ms=round(total_rate_limit_wait_ms, 2),
                                        total_task_duration_ms=round((time.perf_counter() - overall_start) * 1000.0, 2),
                                        request_timestamp=req_ts,
                                        response_timestamp=utc_now_iso(),
                                        retry_count=retry_count,
                                        is_timeout=False,
                                        error_type="InvalidJSONResponse",
                                        error_details=self._redact(f"JSON decode error: {exc}"),
                                    )
                                normalized = parse_json_response(parsed_json, headers=resp_headers, ttft_ms=None)
                            else:
                                normalized = parse_json_response(resp.text, headers=resp_headers, ttft_ms=None)

                            return HttpExecutionResult(
                                ok=True,
                                http_status_code=resp.status_code,
                                end_to_end_latency_ms=round(http_elapsed_ms, 2),
                                queue_wait_ms=round(total_queue_wait_ms, 2),
                                rate_limit_wait_ms=round(total_rate_limit_wait_ms, 2),
                                total_task_duration_ms=round((time.perf_counter() - overall_start) * 1000.0, 2),
                                request_timestamp=req_ts,
                                response_timestamp=utc_now_iso(),
                                retry_count=retry_count,
                                is_timeout=False,
                                normalized=normalized,
                            )

                except httpx.TimeoutException as exc:
                    http_elapsed_ms = (time.perf_counter() - http_start) * 1000.0
                    last_http_latency_ms = round(http_elapsed_ms, 2)
                    total_http_latency_ms += http_elapsed_ms
                    last_err_type = "TimeoutException"
                    last_err_msg = self._redact(f"{type(exc).__name__}: {exc}")
                    last_status = None
                    last_is_timeout = True
                    should_retry = attempt < self.max_retries
                except httpx.HTTPError as exc:
                    http_elapsed_ms = (time.perf_counter() - http_start) * 1000.0
                    last_http_latency_ms = round(http_elapsed_ms, 2)
                    total_http_latency_ms += http_elapsed_ms
                    last_err_type = type(exc).__name__
                    last_err_msg = self._redact(f"{type(exc).__name__}: {exc}")
                    last_status = None
                    last_is_timeout = False
                    should_retry = attempt < self.max_retries

            if should_retry:
                retry_count += 1
                delay = min(self.backoff_max_seconds, self.backoff_base_seconds * (2 ** attempt))
                await asyncio.sleep(delay)

        final_http_ms = round(total_http_latency_ms, 2) if retry_count > 0 else last_http_latency_ms
        return HttpExecutionResult(
            ok=False,
            http_status_code=last_status,
            end_to_end_latency_ms=final_http_ms,
            queue_wait_ms=round(total_queue_wait_ms, 2),
            rate_limit_wait_ms=round(total_rate_limit_wait_ms, 2),
            total_task_duration_ms=round((time.perf_counter() - overall_start) * 1000.0, 2),
            request_timestamp=last_req_ts or utc_now_iso(),
            response_timestamp=utc_now_iso(),
            retry_count=retry_count,
            is_timeout=last_is_timeout,
            error_type=last_err_type or "RequestFailed",
            error_details=last_err_msg or "Unknown HTTP failure",
        )
