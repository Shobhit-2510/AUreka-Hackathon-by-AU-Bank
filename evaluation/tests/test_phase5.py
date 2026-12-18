"""Comprehensive Unit & Integration Tests for Phase 5 RAG API Integration & Guards."""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

EVAL_ROOT = Path(__file__).resolve().parents[1]
if str(EVAL_ROOT) not in sys.path:
    sys.path.insert(0, str(EVAL_ROOT))

from integration.api_client import AuraAsyncClient, BackendUnavailableError
from integration.checkpoint_manager import (
    load_blocked_question_ids,
    load_existing_responses,
    load_verified_benchmark_cases,
    verify_dataset_manifest,
)
from integration.discover_backend import discover_backend
from integration.request_builder import (
    assert_no_ground_truth_leakage,
    build_auth_headers,
    build_chat_payload,
    map_language_for_api,
    redact_headers,
    redact_secret_text,
    validate_target_base_url,
)
from integration.response_collector import Phase5IntegrationPipeline
from integration.response_parser import parse_json_response, parse_sse_or_ndjson_lines
from integration.session_manager import SessionManager


def _load_cfg() -> dict[str, Any]:
    return yaml.safe_load((EVAL_ROOT / "config" / "integration.yaml").read_text(encoding="utf-8"))


def _make_isolated_eval_copy(tmp_path: Path) -> Path:
    """Copy verified Phase 4C manifest & split inputs into tmp_path so tests never write production logs/data."""
    dest = tmp_path / "evaluation"
    (dest / "config").mkdir(parents=True)
    (dest / "results").mkdir(parents=True)
    (dest / "data" / "benchmark" / "splits").mkdir(parents=True)

    for rel in (
        "config/integration.yaml",
        "results/dataset_manifest.json",
        "results/evaluation_readiness_summary.json",
        "data/benchmark/provisional_ground_truth.jsonl",
        "data/benchmark/unresolved_cases.jsonl",
        "data/benchmark/splits/provisional_smoke_test.jsonl",
        "data/benchmark/splits/provisional_development_test.jsonl",
        "data/benchmark/splits/heldout_split_plan.json",
    ):
        src = EVAL_ROOT / rel
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
    return dest


def test_request_construction_and_no_ground_truth_leakage() -> None:
    """Payload must match frontend/src/services/chatService.js and never leak ground-truth fields."""
    case = {
        "question_id": "AURA_Q_0001",
        "question": "Minimum balance for AU Digital Savings Account?",
        "language": "hi",
        "expected_answer": "Zero balance account.",
        "supporting_evidence": [{"url_id": "AURA_URL_001", "evidence_text": "zero balance"}],
        "required_answer_points": ["Zero balance"],
    }
    payload = build_chat_payload(case, session_id="aura_eval_smoke_AURA_Q_0001_1234")
    assert payload == {
        "message": "Minimum balance for AU Digital Savings Account?",
        "session_id": "aura_eval_smoke_AURA_Q_0001_1234",
        "language": "Hindi",
    }
    assert map_language_for_api("hinglish") == "Hinglish"
    with pytest.raises(ValueError, match="leaked"):
        assert_no_ground_truth_leakage({"message": "hi", "expected_answer": "secret"})


def test_response_normalization_citations_and_missing_observability() -> None:
    """Parser must handle frontend aliases & leave unexposed retrieval fields null without fabrication."""
    raw = {
        "reply": "AU Value Savings Account requires ₹10,000 AMB in Urban branches.",
        "citations": [
            {"name": "AU Savings", "link": "https://www.au.bank.in/savings"},
            "https://www.au.bank.in/service-fee",
        ],
        "follow_up_questions": ["What are core branch rules?"],
        "status": "success",
    }
    norm = parse_json_response(raw)
    assert "₹10,000 AMB" in norm.actual_answer
    assert len(norm.actual_citations) == 2
    assert norm.actual_citations[0].title == "AU Savings"
    assert norm.actual_citations[1].url == "https://www.au.bank.in/service-fee"
    assert norm.suggested_questions == ["What are core branch rules?"]
    assert norm.retrieved_document_ids is None
    assert norm.retrieved_chunks is None
    assert norm.retrieval_scores is None
    assert norm.reranking_scores is None
    assert "retrieved_document_ids" in norm.unavailable_metrics
    assert "retrieval_scores" in norm.unavailable_metrics


def test_streaming_sse_parsing_and_client_ttft() -> None:
    """Streaming SSE parser & async httpx client must reconstruct tokens and capture TTFT."""
    sse_lines = [
        'data: {"delta": "AU Bank offers "}',
        'data: {"delta": "fixed deposits.", "sources": [{"title": "FD Rates", "url": "https://www.au.bank.in/fd"}]}',
        "data: [DONE]",
    ]
    parsed = parse_sse_or_ndjson_lines(sse_lines, ttft_ms=14.5)
    assert parsed.actual_answer == "AU Bank offers fixed deposits."
    assert parsed.ttft_ms == 14.5
    assert parsed.actual_citations[0].title == "FD Rates"

    async def _run() -> Any:
        def handler(request: httpx.Request) -> httpx.Response:
            body = b'data: {"delta": "Hello "}\n\ndata: {"delta": "world!", "status": "ok"}\n\ndata: [DONE]\n\n'
            return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

        async with AuraAsyncClient(
            base_url="http://localhost:8000",
            transport=httpx.MockTransport(handler),
        ) as client:
            return await client.post_chat({"message": "Hi", "session_id": "s1", "language": "English"})

    res = asyncio.run(_run())
    assert res.ok is True
    assert res.normalized is not None
    assert res.normalized.actual_answer == "Hello world!"
    assert res.normalized.ttft_ms is not None


def test_timeout_and_retry_handling() -> None:
    """Client must retry transient 503/timeouts bounded by max_retries with accurate retry_count."""
    calls = {"count": 0}

    async def _run_retry_success() -> Any:
        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            if calls["count"] == 1:
                return httpx.Response(503, text="Service busy")
            return httpx.Response(200, json={"answer": "Recovered", "sources": [], "status": "success"})

        async with AuraAsyncClient(
            base_url="http://localhost:8000",
            max_retries=2,
            backoff_base_seconds=0.01,
            requests_per_second=0,
            transport=httpx.MockTransport(handler),
        ) as client:
            return await client.post_chat({"message": "Test", "session_id": "s1", "language": "English"})

    res_ok = asyncio.run(_run_retry_success())
    assert res_ok.ok is True
    assert res_ok.retry_count == 1
    assert res_ok.normalized is not None
    assert res_ok.normalized.actual_answer == "Recovered"

    async def _run_timeout_fail() -> Any:
        def timeout_handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("Timed out", request=request)

        async with AuraAsyncClient(
            base_url="http://localhost:8000",
            max_retries=1,
            backoff_base_seconds=0.01,
            requests_per_second=0,
            transport=httpx.MockTransport(timeout_handler),
        ) as client:
            return await client.post_chat({"message": "Test", "session_id": "s1", "language": "English"})

    res_fail = asyncio.run(_run_timeout_fail())
    assert res_fail.ok is False
    assert res_fail.error_type == "TimeoutException"
    assert res_fail.retry_count == 1


def test_session_isolation_and_synthetic_multiturn_adapter(tmp_path: Path) -> None:
    """Each case must use a distinct isolated session_id; multi-turn adapter reuses within same case only."""
    mgr = SessionManager("run_001")
    s1 = mgr.get_or_create_session("AURA_Q_0001", "smoke")
    s2 = mgr.get_or_create_session("AURA_Q_0002", "smoke")
    assert s1 != s2
    assert mgr.get_or_create_session("AURA_Q_0001", "smoke") == s1

    observed_requests: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "healthy"})
        if request.method == "OPTIONS":
            return httpx.Response(204)
        body = json.loads(request.content.decode("utf-8"))
        observed_requests.append(body)
        return httpx.Response(
            200,
            json={
                "answer": f"Reply to: {body['message']}",
                "sources": [{"title": "AU Docs", "url": "https://www.au.bank.in/docs"}],
                "status": "success",
            },
        )

    from integration.response_collector import execute_single_or_multiturn_case

    async def _run_multi() -> Any:
        cfg = _load_cfg()
        synthetic_case = {
            "question_id": "SYNTH_MT_001",
            "question": "Tell me about savings accounts.",
            "question_type": "ambiguous_multi_turn",
            "language": "en",
            "difficulty": "medium",
            "conversation_turns": [
                {"turn_number": 2, "user_query": "What is its minimum balance?"},
                {"turn_number": 1, "user_query": "Which savings account suits students?"},
            ],
        }
        async with AuraAsyncClient(
            base_url="http://localhost:8000",
            requests_per_second=0,
            transport=httpx.MockTransport(handler),
        ) as client:
            return await execute_single_or_multiturn_case(
                synthetic_case,
                client=client,
                session_manager=mgr,
                config=cfg,
                dataset_split="synthetic_multiturn",
                dataset_version="test_ver",
                evaluation_run_id="run_sync_test",
            )

    rec = asyncio.run(_run_multi())
    assert rec.is_multi_turn is True
    assert len(rec.turn_responses) == 2
    # Must execute ordered turns 1 then 2 sharing the exact same isolated session_id
    assert [r["message"] for r in observed_requests] == [
        "Which savings account suits students?",
        "What is its minimum balance?",
    ]
    assert observed_requests[0]["session_id"] == observed_requests[1]["session_id"]


def test_checkpoint_recovery_duplicate_prevention_and_pilot_reuse(tmp_path: Path) -> None:
    """Smoke 5-case pilot followed by 5-case resume & 10-case limit reuses pilot without duplicates."""
    eval_copy = _make_isolated_eval_copy(tmp_path)
    cfg = _load_cfg()
    cfg["api"]["requests_per_second"] = 0
    cfg["api"]["backoff_base_seconds"] = 0.01

    requested_messages: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.method == "OPTIONS":
            return httpx.Response(204)
        body = json.loads(request.content.decode("utf-8"))
        requested_messages.append(body["message"])
        return httpx.Response(
            200,
            json={
                "answer": f"Grounded answer for {body['message'][:25]}",
                "sources": [{"title": "AU Official", "url": "https://www.au.bank.in/"}],
                "suggested_questions": ["Follow up?"],
                "retrieved_document_ids": ["AURA_URL_001"],
                "retrieval_scores": [0.91],
                "status": "success",
            },
            headers={"X-Backend-Version": "v-test-1"},
        )

    transport = httpx.MockTransport(handler)
    pipeline1 = Phase5IntegrationPipeline(eval_copy, cfg, transport=transport)
    pilot_sum = asyncio.run(pipeline1.collect_dataset("smoke", sample=5))
    assert pilot_sum["attempted_count"] == 5
    assert pilot_sum["succeeded_count"] == 5
    assert len(requested_messages) == 5

    # Run 10-case smoke reusing 5 pilot records -> only 5 new API requests fired!
    pipeline2 = Phase5IntegrationPipeline(eval_copy, cfg, transport=transport)
    smoke_sum = asyncio.run(pipeline2.collect_dataset("smoke", limit=10, reuse_pilot=True))
    assert smoke_sum["attempted_count"] == 10
    assert smoke_sum["reused_from_pilot_count"] == 5
    assert len(requested_messages) == 10

    # Resume same 10-case run -> 0 duplicate API calls fired!
    pipeline3 = Phase5IntegrationPipeline(eval_copy, cfg, transport=transport)
    resumed_sum = asyncio.run(pipeline3.collect_dataset("smoke", limit=10, resume=True))
    assert resumed_sum["attempted_count"] == 10
    assert len(requested_messages) == 10

    saved = load_existing_responses(eval_copy / "data" / "responses" / "smoke_test_responses.jsonl")
    assert len(saved) == 10


def test_dataset_hash_validation_and_heldout_unresolved_protection(tmp_path: Path) -> None:
    """Dataset loader must reject manifest SHA-256 tamper and block held-out/unresolved cases."""
    eval_copy = _make_isolated_eval_copy(tmp_path)
    cfg = _load_cfg()

    smoke_cases, manifest = load_verified_benchmark_cases(eval_copy, cfg, "smoke", limit=50)
    assert len(smoke_cases) == 50
    assert manifest["dataset_version"].startswith("phase4c-")

    blocked = load_blocked_question_ids(eval_copy, cfg)
    assert len(blocked["heldout"]) == 48
    assert len(blocked["unresolved"]) == 252
    smoke_ids = {c["question_id"] for c in smoke_cases}
    assert smoke_ids.isdisjoint(blocked["heldout"])
    assert smoke_ids.isdisjoint(blocked["unresolved"])

    # Held-out / unresolved dataset names rejected cleanly
    with pytest.raises(ValueError, match="forbidden"):
        load_verified_benchmark_cases(eval_copy, cfg, "held_out")
    with pytest.raises(ValueError, match="forbidden"):
        load_verified_benchmark_cases(eval_copy, cfg, "unresolved")

    # Tampered split triggers SHA-256 verification error
    smoke_file = eval_copy / "data" / "benchmark" / "splits" / "provisional_smoke_test.jsonl"
    smoke_file.write_text(smoke_file.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
        verify_dataset_manifest(eval_copy, cfg)


def test_secret_redaction_and_production_host_blocker() -> None:
    """Auth secrets must be masked in headers/logs and production AU Bank hosts must be blocked by default."""
    headers = build_auth_headers(api_key="super-secret-token-9876")
    redacted = redact_headers(headers)
    assert redacted["Authorization"] == "***REDACTED***"
    assert "super-secret-token-9876" not in redact_secret_text("Failed token=super-secret-token-9876", ["super-secret-token-9876"])

    with pytest.raises(PermissionError, match="live production host"):
        validate_target_base_url("https://www.au.bank.in", allow_production_api=False)


def test_discovery_reports_actual_repo_state() -> None:
    """Discovery inspects actual workspace without hallucinating nonexistent backend modules."""
    report, obs = discover_backend(EVAL_ROOT.parent)
    assert report.backend_dir_status in {"placeholder_readme_only", "python_modules_present"}
    assert "POST" == report.http_method
    assert report.chat_endpoint.startswith("/")
    assert "actual_answer" in obs["expected_contract_metrics"]


def test_empty_response_and_failed_requests_logged(tmp_path: Path) -> None:
    """Failed HTTP responses write to failed_requests.jsonl and empty answers are flagged, never discarded."""
    eval_copy = _make_isolated_eval_copy(tmp_path)
    cfg = _load_cfg()
    cfg["api"]["requests_per_second"] = 0
    cfg["api"]["max_retries"] = 0

    idx = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.method == "OPTIONS":
            return httpx.Response(204)
        idx["n"] += 1
        if idx["n"] == 1:
            return httpx.Response(200, json={"answer": "   ", "sources": [], "status": "ok"})
        return httpx.Response(422, json={"detail": "Validation failure"})

    pipeline = Phase5IntegrationPipeline(eval_copy, cfg, transport=httpx.MockTransport(handler))
    summary = asyncio.run(pipeline.collect_dataset("smoke", sample=2))
    assert summary["attempted_count"] == 2
    assert summary["empty_response_count"] == 1
    assert summary["failed_count"] == 1
    assert summary["error_rate"] == 0.5
    failed_file = eval_copy / "data" / "responses" / "failed_requests.jsonl"
    assert failed_file.exists()
    failed_lines = [json.loads(line) for line in failed_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(failed_lines) == 1
    assert failed_lines[0]["http_status_code"] == 422


def test_unavailable_backend_aborts_without_mock_answers(tmp_path: Path) -> None:
    """When backend is unreachable, collection raises BackendUnavailableError and writes honest blocked report."""
    eval_copy = _make_isolated_eval_copy(tmp_path)
    cfg = _load_cfg()
    cfg["api"]["connect_timeout_seconds"] = 0.2

    def failing_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    pipeline = Phase5IntegrationPipeline(eval_copy, cfg, transport=httpx.MockTransport(failing_handler))
    with pytest.raises(BackendUnavailableError, match="unreachable"):
        asyncio.run(pipeline.collect_dataset("smoke", sample=5))

    smoke_sum = json.loads((eval_copy / "results" / "smoke_test_summary.json").read_text(encoding="utf-8"))
    assert smoke_sum["status"] == "BLOCKED_BACKEND_UNAVAILABLE"
    assert smoke_sum["smoke_attempted"] == 0
    assert not (eval_copy / "data" / "responses" / "smoke_pilot_responses.jsonl").exists()


def test_latency_excludes_semaphore_queue_and_rate_limiter_wait() -> None:
    """Actual HTTP latency must exclude both semaphore queue waits and rate-limiter sleeps."""
    import time

    handler_durations: dict[str, float] = {}

    async def _run_queued() -> list[Any]:
        async def slow_handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8"))
            t0 = time.perf_counter()
            await asyncio.sleep(0.12)
            handler_durations[body["message"]] = (time.perf_counter() - t0) * 1000.0
            return httpx.Response(200, json={"answer": "OK", "sources": [], "status": "success"})

        async with AuraAsyncClient(
            base_url="http://127.0.0.1:8000",
            max_concurrency=1,
            requests_per_second=0,
            max_retries=0,
            transport=httpx.MockTransport(slow_handler),
        ) as client:
            return await asyncio.gather(
                client.post_chat({"message": "Q1", "session_id": "s1", "language": "English"}),
                client.post_chat({"message": "Q2", "session_id": "s2", "language": "English"}),
                client.post_chat({"message": "Q3", "session_id": "s3", "language": "English"}),
            )

    queued_results = asyncio.run(_run_queued())
    assert len(queued_results) == 3
    # Pure HTTP latency must closely match inner handler duration, excluding queue wait!
    for label, res in zip(("Q1", "Q2", "Q3"), queued_results):
        assert res.ok is True
        assert abs((res.end_to_end_latency_ms or 0.0) - handler_durations[label]) < 60.0
    assert queued_results[0].queue_wait_ms < 50.0
    assert queued_results[1].queue_wait_ms >= 90.0
    assert queued_results[2].queue_wait_ms >= 180.0
    assert queued_results[2].total_task_duration_ms > queued_results[2].end_to_end_latency_ms + 150.0

    rl_durations: dict[str, float] = {}

    async def _run_rate_limited() -> list[Any]:
        async def fast_handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8"))
            t0 = time.perf_counter()
            await asyncio.sleep(0.02)
            rl_durations[body["message"]] = (time.perf_counter() - t0) * 1000.0
            return httpx.Response(200, json={"answer": "Fast", "sources": [], "status": "success"})

        # 5 req/s => >=200ms spacing between request starts
        async with AuraAsyncClient(
            base_url="http://127.0.0.1:8000",
            max_concurrency=2,
            requests_per_second=5.0,
            max_retries=0,
            transport=httpx.MockTransport(fast_handler),
        ) as client:
            return await asyncio.gather(
                client.post_chat({"message": "R1", "session_id": "a1", "language": "English"}),
                client.post_chat({"message": "R2", "session_id": "a2", "language": "English"}),
            )

    rl_results = asyncio.run(_run_rate_limited())
    for label, r in zip(("R1", "R2"), rl_results):
        assert abs((r.end_to_end_latency_ms or 0.0) - rl_durations[label]) < 60.0
    assert max(r.rate_limit_wait_ms for r in rl_results) >= 120.0


def test_abstention_fallback_timeout_and_summary_metrics(tmp_path: Path) -> None:
    """Abstained answers, homepage fallbacks, timeouts, and API errors compute distinct accurate rates."""
    eval_copy = _make_isolated_eval_copy(tmp_path)
    cfg = _load_cfg()
    cfg["api"]["max_concurrency"] = 1
    cfg["api"]["requests_per_second"] = 0
    cfg["api"]["max_retries"] = 0

    call_idx = {"n": 0}

    async def mixed_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.method == "OPTIONS":
            return httpx.Response(405)
        call_idx["n"] += 1
        n = call_idx["n"]
        await asyncio.sleep(0.03)
        if n == 1:
            # Substantive answered + substantive deep citation
            return httpx.Response(
                200,
                json={
                    "answer": "AU Value Savings requires ₹10,000 AMB.",
                    "sources": [{"title": "Savings", "url": "https://www.au.bank.in/savings"}],
                    "status": "success",
                },
            )
        if n == 2:
            # Abstained + homepage fallback citation (must NOT count as substantive answer/evidence!)
            return httpx.Response(
                200,
                json={
                    "answer": "Unable to find specific rules; please check AU Bank website.",
                    "sources": [{"title": "AU Bank Official Website", "url": "https://www.au.bank.in/"}],
                    "status": "abstained",
                },
            )
        if n == 3:
            # Timeout error
            raise httpx.ReadTimeout("Timed out reading response", request=request)
        if n == 4:
            # Non-timeout HTTP API error
            return httpx.Response(500, text="Internal Server Error")
        # Empty response body
        return httpx.Response(200, json={"answer": "   ", "sources": [], "status": "success"})

    pipeline = Phase5IntegrationPipeline(eval_copy, cfg, transport=httpx.MockTransport(mixed_handler))
    summary = asyncio.run(pipeline.collect_dataset("smoke", sample=5))

    assert summary["attempted_count"] == 5
    assert summary["unique_question_count"] == 5
    assert summary["http_api_success_count"] == 3  # answered + abstained + empty HTTP 200
    assert summary["http_api_success_rate"] == 0.6
    assert summary["backend_answered_count"] == 1  # ONLY n==1 is substantive answered
    assert summary["backend_answer_success_rate"] == 0.2
    assert summary["backend_abstained_count"] == 1
    assert summary["backend_abstention_rate"] == 0.2
    assert summary["empty_response_count"] == 1
    assert summary["empty_answer_rate"] == 0.2
    assert summary["timeout_count"] == 1
    assert summary["timeout_rate"] == 0.2
    assert summary["api_error_count"] == 1
    assert summary["api_error_rate"] == 0.2
    assert summary["citations_present_count"] == 2
    assert summary["citation_availability_rate"] == 0.4
    assert summary["homepage_fallback_citation_count"] == 1
    assert summary["homepage_fallback_citation_rate"] == 0.2
    assert summary["substantive_citation_count"] == 1
    assert summary["substantive_citation_rate"] == 0.2
    assert summary["min_latency_ms"] is not None
    assert summary["p50_latency_ms"] is not None
    assert summary["max_latency_ms"] >= summary["min_latency_ms"]
    assert summary["benchmark_wall_clock_ms"] is not None


def test_revalidated_pilot_preserves_legacy_pilot_and_prefers_revalidated_for_smoke(tmp_path: Path) -> None:
    """Revalidated pilot preserves legacy Phase 5D file and is preferred during 50-case smoke reuse."""
    eval_copy = _make_isolated_eval_copy(tmp_path)
    cfg = _load_cfg()
    cfg["api"]["requests_per_second"] = 0
    cfg["api"]["max_retries"] = 0

    legacy_pilot = eval_copy / "data" / "responses" / "smoke_pilot_responses.jsonl"
    legacy_pilot.parent.mkdir(parents=True, exist_ok=True)
    legacy_record = {
        "question_id": "AURA_Q_0094",
        "original_question": "Legacy q",
        "question_type": "complex_banking",
        "language": "en",
        "difficulty": "easy",
        "dataset_split": "smoke_pilot",
        "actual_answer": "Legacy answer",
        "actual_citations": [],
        "http_status_code": 200,
        "end_to_end_latency_ms": 9999.0,
        "session_id": "legacy_sess_1",
        "request_timestamp": "2026-12-18T10:00:00+00:00",
        "response_status": "success",
        "dataset_version": "phase4c-2026-12-18-9b743e8cac",
        "evaluation_run_id": "phase5_legacy",
    }
    legacy_text = json.dumps(legacy_record) + "\n"
    legacy_pilot.write_text(legacy_text, encoding="utf-8")

    def ok_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.method == "OPTIONS":
            return httpx.Response(405)
        return httpx.Response(
            200,
            json={
                "answer": "Clean revalidated answer",
                "sources": [{"title": "AU Docs", "url": "https://www.au.bank.in/docs"}],
                "status": "success",
            },
        )

    transport = httpx.MockTransport(ok_handler)
    p1 = Phase5IntegrationPipeline(eval_copy, cfg, transport=transport)
    reval_sum = asyncio.run(p1.collect_dataset("smoke", sample=5, revalidated_pilot=True))

    # Legacy file untouched byte-for-byte
    assert legacy_pilot.read_text(encoding="utf-8") == legacy_text
    reval_file = eval_copy / "data" / "responses" / "smoke_pilot_revalidated_responses.jsonl"
    assert reval_file.exists()
    assert reval_sum["dataset_split"] == "smoke_pilot_revalidated"
    assert reval_sum["unique_question_count"] == 5
    assert (eval_copy / "results" / "phase5e_pilot_revalidation_summary.json").exists()

    # Subsequent smoke run reuses revalidated pilot answers (not legacy), keeping unique_question_count==7
    p2 = Phase5IntegrationPipeline(eval_copy, cfg, transport=transport)
    smoke_sum = asyncio.run(p2.collect_dataset("smoke", limit=7, reuse_pilot=True))
    assert smoke_sum["unique_question_count"] == 7
    assert smoke_sum["reused_from_pilot_count"] == 5
    saved_smoke = load_existing_responses(eval_copy / "data" / "responses" / "smoke_test_responses.jsonl")
    assert saved_smoke["AURA_Q_0094"].actual_answer == "Clean revalidated answer"


def test_phase5f_smoke_metrics_breakdowns_and_preliminary_patterns(tmp_path: Path) -> None:
    """Phase 5F computes P90, >20s timeout count, normalized URL match, breakdowns, patterns, and report."""
    from integration.response_collector import compute_latency_and_observability_stats

    eval_copy = _make_isolated_eval_copy(tmp_path)
    cfg = _load_cfg()
    cfg["api"]["requests_per_second"] = 0
    cfg["api"]["max_retries"] = 0

    post_calls = 0

    def pilot_handler(request: httpx.Request) -> httpx.Response:
        nonlocal post_calls
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.method == "OPTIONS":
            return httpx.Response(405)
        post_calls += 1
        return httpx.Response(
            200,
            json={
                "answer": "Corporate email OTP, offer letter, latest salary slip, or employee ID card.",
                "sources": [
                    {
                        "title": "Salary Account",
                        "url": "HTTPS://WWW.AU.BANK.IN/personal-banking/salary-account/au-salary-account-platinum/",
                    }
                ],
                "status": "success",
            },
        )

    p1 = Phase5IntegrationPipeline(eval_copy, cfg, transport=httpx.MockTransport(pilot_handler))
    asyncio.run(p1.collect_dataset("smoke", sample=5, revalidated_pilot=True))
    assert post_calls == 5

    def smoke_handler(request: httpx.Request) -> httpx.Response:
        nonlocal post_calls
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.method == "OPTIONS":
            return httpx.Response(405)
        post_calls += 1
        idx = post_calls - 5
        if idx == 1:
            # Unexpected abstention
            return httpx.Response(
                200,
                json={"answer": "Not enough info.", "sources": [{"title": "Home", "url": "https://www.au.bank.in/"}], "status": "abstained"},
            )
        if idx == 2:
            # Missing citations & missing required points
            return httpx.Response(
                200,
                json={"answer": "Short vague text.", "sources": [], "status": "success"},
            )
        if idx == 3:
            # Homepage fallback
            return httpx.Response(
                200,
                json={"answer": "Detailed account answer", "sources": [{"title": "Home", "url": "https://www.aubank.in/"}], "status": "success"},
            )
        # Alternative deep link URL (not exact expected URL)
        return httpx.Response(
            200,
            json={
                "answer": "Detailed banking product response.",
                "sources": [{"title": "Other AU Page", "url": "https://www.au.bank.in/personal-banking/other-product"}],
                "status": "success",
            },
        )

    p2 = Phase5IntegrationPipeline(eval_copy, cfg, transport=httpx.MockTransport(smoke_handler))
    smoke_sum = asyncio.run(p2.collect_dataset("smoke", limit=10, reuse_pilot=True))

    # Exactly 5 pilot reused + 5 newly executed = 10 unique
    assert post_calls == 10
    assert smoke_sum["unique_question_count"] == 10
    assert smoke_sum["reused_from_pilot_count"] == 5
    assert smoke_sum["newly_executed_count"] == 5
    assert smoke_sum["backend_abstained_count"] == 1
    assert smoke_sum["homepage_fallback_citation_count"] == 2
    assert smoke_sum["deep_link_citation_count"] == 7
    assert smoke_sum["exact_expected_source_url_match_count"] >= 1
    assert smoke_sum["p90_latency_ms"] is not None
    assert "by_primary_category" in smoke_sum
    assert "by_difficulty_breakdown" in smoke_sum
    assert "by_question_type_breakdown" in smoke_sum

    pat_path = eval_copy / "results" / "smoke_preliminary_patterns.json"
    rep_path = eval_copy / "reports" / "phase5f_smoke_execution_report.md"
    assert pat_path.exists()
    assert rep_path.exists()
    patterns = json.loads(pat_path.read_text(encoding="utf-8"))
    assert patterns["counts"]["unexpected_abstentions"] == 1
    assert patterns["counts"]["missing_citations"] == 1
    assert patterns["counts"]["homepage_fallback_citations"] == smoke_sum["homepage_fallback_citation_count"] == 2
    assert patterns["counts"]["abstained_homepage_fallback_citations"] == 1
    assert patterns["counts"]["non_abstained_homepage_fallback_citations"] == 1
    assert patterns["counts"]["alternative_source_citations"] >= 1
    rep_text = rep_path.read_text(encoding="utf-8")
    assert "PROVISIONAL SMOKE EXECUTION METRICS ONLY" in rep_text
    assert "By Primary Banking Category" in rep_text

    # Direct verification of >20s frontend timeout threshold & P90 computation
    saved = list(load_existing_responses(eval_copy / "data" / "responses" / "smoke_test_responses.jsonl").values())
    slow_rec = saved[0].model_copy(update={"end_to_end_latency_ms": 21500.5})
    fast_recs = [r.model_copy(update={"end_to_end_latency_ms": 1000.0 * (i + 1)}) for i, r in enumerate(saved[1:])]
    stats_slow, _ = compute_latency_and_observability_stats([slow_rec, *fast_recs])
    assert stats_slow["responses_exceeding_frontend_20s_timeout_count"] == 1
    assert stats_slow["responses_exceeding_frontend_20s_timeout_rate"] == 0.1
    assert stats_slow["p90_latency_ms"] == 10250.05


def test_phase5f1_corrected_report_reconciles_homepage_fallback_and_preserves_original(tmp_path: Path) -> None:
    """Regression test: Phase 5F.1 reconciles homepage fallback counts without overwriting original report."""
    from integration.response_collector import generate_corrected_smoke_report_from_saved

    eval_copy = _make_isolated_eval_copy(tmp_path)
    cfg = _load_cfg()
    cfg["api"]["requests_per_second"] = 0
    cfg["api"]["max_retries"] = 0

    def all_abstained_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.method == "OPTIONS":
            return httpx.Response(405)
        return httpx.Response(
            200,
            json={
                "answer": "Abstained response.",
                "sources": [{"title": "AU Bank Official Website", "url": "https://www.au.bank.in/"}],
                "status": "abstained",
            },
        )

    pipeline = Phase5IntegrationPipeline(eval_copy, cfg, transport=httpx.MockTransport(all_abstained_handler))
    summary = asyncio.run(pipeline.collect_dataset("smoke", limit=3, reuse_pilot=False))
    assert summary["homepage_fallback_citation_count"] == 3

    orig_rep = eval_copy / "reports" / "phase5f_smoke_execution_report.md"
    orig_pat = eval_copy / "results" / "smoke_preliminary_patterns.json"
    orig_rep_text = orig_rep.read_text(encoding="utf-8")
    orig_pat_text = orig_pat.read_text(encoding="utf-8")

    # Simulate legacy stale pattern file with bug (homepage_fallback_citations == 0)
    stale_pat = json.loads(orig_pat_text)
    stale_pat["counts"]["homepage_fallback_citations"] = 0
    stale_pat["patterns"]["homepage_fallback_citations"] = []
    orig_pat.write_text(json.dumps(stale_pat, indent=2), encoding="utf-8")

    corr_pat_path, corr_rep_path = generate_corrected_smoke_report_from_saved(eval_copy, cfg)
    assert orig_rep.read_text(encoding="utf-8") == orig_rep_text
    assert json.loads(orig_pat.read_text(encoding="utf-8"))["counts"]["homepage_fallback_citations"] == 0
    corr_pat = json.loads(corr_pat_path.read_text(encoding="utf-8"))
    assert corr_pat["counts"]["homepage_fallback_citations"] == 3
    assert corr_pat["counts"]["abstained_homepage_fallback_citations"] == 3
    assert corr_pat["counts"]["non_abstained_homepage_fallback_citations"] == 0
    assert "| `homepage_fallback_citations` | 3 |" in corr_rep_path.read_text(encoding="utf-8")




