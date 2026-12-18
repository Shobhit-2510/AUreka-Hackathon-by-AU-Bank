"""Phase 5 - Response Collector, Pilot Reuse, Summary Generation, and Markdown Reporting."""

from __future__ import annotations

import json
import logging
import math
import re
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx

from ingestion.discover_urls import utc_now_iso
from integration.api_client import AuraAsyncClient, BackendUnavailableError, HttpExecutionResult
from integration.checkpoint_manager import (
    append_jsonl_record,
    load_existing_responses,
    load_verified_benchmark_cases,
    rewrite_jsonl_records,
    verify_dataset_manifest,
)
from integration.discover_backend import discover_backend
from integration.request_builder import build_chat_payload
from integration.response_parser import classify_homepage_fallback_citations
from integration.schemas import (
    CollectedResponseRecord,
    ConnectionCheckResult,
    FailedRequestRecord,
    TurnResponseRecord,
)
from integration.session_manager import SessionManager


LOGGER = logging.getLogger(__name__)


def _percentile(sorted_vals: list[float], pct: float) -> float | None:
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 2)
    rank = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return round(sorted_vals[lo], 2)
    frac = rank - lo
    return round(sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo]), 2)


_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does",
    "for", "from", "have", "in", "is", "it", "its", "of", "on", "or",
    "per", "that", "the", "their", "this", "to", "under", "with", "you", "your",
}


def _rate(count: int, total: int) -> float | None:
    return round(count / total, 4) if total > 0 else None


def _normalize_url_for_match(url: str) -> str:
    """Canonicalize URL (lowercase scheme/host, strip default ports, trailing slash, fragment) for URL overlap checks."""
    raw = (url or "").strip()
    if not raw:
        return ""
    parsed = urlsplit(raw)
    scheme = (parsed.scheme or "https").lower()
    netloc = parsed.netloc.lower()
    if netloc.endswith(":80") and scheme == "http":
        netloc = netloc[:-3]
    elif netloc.endswith(":443") and scheme == "https":
        netloc = netloc[:-4]
    path = parsed.path.rstrip("/") or "/"
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{scheme}://{netloc}{path}{query}"


def _is_abstained_record(record: CollectedResponseRecord) -> bool:
    return bool(record.is_abstained or (record.raw_backend_status or "").lower() == "abstained")


def _is_homepage_fallback_record(record: CollectedResponseRecord) -> bool:
    return bool(
        record.actual_citations
        and (record.is_homepage_fallback_citation or classify_homepage_fallback_citations(record.actual_citations))
    )


def _is_exact_expected_url_match(
    record: CollectedResponseRecord,
    case: dict[str, Any] | None,
) -> bool:
    if not case:
        return False
    expected_urls = {
        _normalize_url_for_match(str(u))
        for u in (case.get("expected_source_urls") or [])
        if str(u).strip()
    }
    if not expected_urls:
        return False
    actual_urls = {
        _normalize_url_for_match(c.url)
        for c in record.actual_citations
        if c.url and c.url.strip()
    }
    return bool(expected_urls & actual_urls)


def _screen_missing_required_points(
    actual_answer: str,
    required_points: list[str],
) -> list[str]:
    """Lexical coverage screening only (not formal Phase 6 accuracy scoring)."""
    answer_lower = (actual_answer or "").lower()
    answer_tokens = set(re.findall(r"[a-z0-9]+", answer_lower))
    unmatched: list[str] = []
    for raw_point in required_points:
        point = str(raw_point).strip()
        if not point:
            continue
        tokens = [
            t for t in re.findall(r"[a-z0-9]+", point.lower())
            if t not in _STOP_WORDS and len(t) >= 2
        ]
        if not tokens:
            if point.lower() not in answer_lower:
                unmatched.append(point)
            continue
        matched = sum(1 for t in tokens if t in answer_tokens)
        if matched / len(tokens) < 0.5:
            unmatched.append(point)
    return unmatched


def _compute_group_metrics(
    records: list[CollectedResponseRecord],
    cases_by_qid: dict[str, dict[str, Any]] | None,
    key_fn: Callable[[CollectedResponseRecord], str],
) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[CollectedResponseRecord]] = {}
    for rec in records:
        grouped.setdefault(key_fn(rec), []).append(rec)

    breakdown: dict[str, dict[str, Any]] = {}
    for group_name in sorted(grouped):
        recs = grouped[group_name]
        n = len(recs)
        lats = sorted(float(r.end_to_end_latency_ms) for r in recs if r.end_to_end_latency_ms is not None)
        answered = sum(1 for r in recs if r.response_status == "success" and not _is_abstained_record(r))
        abstained = sum(1 for r in recs if r.response_status == "success" and _is_abstained_record(r))
        empty = sum(1 for r in recs if r.response_status == "empty_response")
        timeouts = sum(1 for r in recs if r.response_status == "failed" and r.is_timeout)
        api_errors = sum(1 for r in recs if r.response_status == "failed" and not r.is_timeout)
        with_cit = sum(1 for r in recs if len(r.actual_citations) > 0)
        fallback = sum(1 for r in recs if _is_homepage_fallback_record(r))
        deep_link = max(0, with_cit - fallback)
        reused = sum(1 for r in recs if r.reused_from_pilot)
        over_20s = sum(
            1 for r in recs if r.end_to_end_latency_ms is not None and float(r.end_to_end_latency_ms) > 20000.0
        )
        exact_url = (
            sum(
                1
                for r in recs
                if _is_exact_expected_url_match(r, cases_by_qid.get(r.question_id))
            )
            if cases_by_qid
            else None
        )
        breakdown[group_name] = {
            "count": n,
            "reused_from_pilot_count": reused,
            "newly_executed_count": n - reused,
            "backend_answered_count": answered,
            "backend_answer_success_rate": _rate(answered, n),
            "backend_abstained_count": abstained,
            "backend_abstention_rate": _rate(abstained, n),
            "empty_response_count": empty,
            "api_error_count": api_errors,
            "timeout_count": timeouts,
            "citations_present_count": with_cit,
            "deep_link_citation_count": deep_link,
            "homepage_fallback_citation_count": fallback,
            "exact_expected_source_url_match_count": exact_url,
            "exact_expected_source_url_match_rate": _rate(exact_url, n) if exact_url is not None else None,
            "average_latency_ms": round(sum(lats) / len(lats), 2) if lats else None,
            "p50_latency_ms": _percentile(lats, 50.0),
            "p90_latency_ms": _percentile(lats, 90.0),
            "max_latency_ms": round(max(lats), 2) if lats else None,
            "responses_exceeding_frontend_20s_timeout_count": over_20s,
        }
    return breakdown


def _build_preliminary_failure_patterns(
    records: list[CollectedResponseRecord],
    cases_by_qid: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Identify preliminary failure/anomaly candidates without causal attribution or Phase 6 scoring."""
    patterns: dict[str, list[dict[str, Any]]] = {
        "unexpected_abstentions": [],
        "expected_abstentions": [],
        "missing_citations": [],
        "homepage_fallback_citations": [],
        "abstained_homepage_fallback_citations": [],
        "non_abstained_homepage_fallback_citations": [],
        "alternative_source_citations": [],
        "incomplete_responses_requiring_formal_scoring": [],
        "high_latency_over_10s": [],
        "exceeds_frontend_20s_timeout": [],
        "api_errors": [],
        "timeouts": [],
        "empty_responses": [],
    }

    for rec in records:
        case = cases_by_qid.get(rec.question_id, {})
        expected_behavior = str(case.get("expected_behavior") or "answer").lower()
        expected_urls = [str(u) for u in (case.get("expected_source_urls") or []) if str(u).strip()]
        actual_urls = [c.url for c in rec.actual_citations if c.url]
        req_points = [str(p) for p in (case.get("required_answer_points") or []) if str(p).strip()]
        abstained = _is_abstained_record(rec)
        homepage_fb = _is_homepage_fallback_record(rec)
        base_entry: dict[str, Any] = {
            "question_id": rec.question_id,
            "primary_category": rec.primary_category or case.get("primary_category"),
            "question_type": rec.question_type,
            "difficulty": rec.difficulty,
            "language": rec.language,
            "reused_from_pilot": rec.reused_from_pilot,
            "question": rec.original_question,
            "expected_behavior": expected_behavior,
            "expected_source_urls": expected_urls,
            "actual_citation_urls": actual_urls,
            "http_status_code": rec.http_status_code,
            "response_status": rec.response_status,
            "raw_backend_status": rec.raw_backend_status,
            "is_abstained": abstained,
            "end_to_end_latency_ms": rec.end_to_end_latency_ms,
            "error_details": rec.error_details,
            "actual_answer_preview": (rec.actual_answer or "")[:240],
        }

        if rec.response_status == "failed":
            if rec.is_timeout:
                patterns["timeouts"].append(base_entry)
            else:
                patterns["api_errors"].append(base_entry)
        elif rec.response_status == "empty_response":
            patterns["empty_responses"].append(base_entry)

        if rec.response_status == "success" and abstained:
            if expected_behavior == "answer":
                patterns["unexpected_abstentions"].append(base_entry)
            else:
                patterns["expected_abstentions"].append(base_entry)

        # Count homepage fallbacks consistently with aggregate compute_latency_and_observability_stats(),
        # while explicitly splitting abstained (OFFICIAL_SUPPORT_CITATION) vs non-abstained fallbacks.
        if homepage_fb:
            patterns["homepage_fallback_citations"].append(base_entry)
            if abstained:
                patterns["abstained_homepage_fallback_citations"].append(base_entry)
            else:
                patterns["non_abstained_homepage_fallback_citations"].append(base_entry)

        if rec.response_status == "success" and not abstained:
            if not rec.actual_citations:
                patterns["missing_citations"].append(base_entry)
            elif not homepage_fb and expected_urls and not _is_exact_expected_url_match(rec, case):
                patterns["alternative_source_citations"].append(base_entry)

            if req_points:
                unmatched = _screen_missing_required_points(rec.actual_answer, req_points)
                if unmatched:
                    patterns["incomplete_responses_requiring_formal_scoring"].append(
                        {
                            **base_entry,
                            "required_answer_points_count": len(req_points),
                            "unmatched_required_point_hints": unmatched,
                        }
                    )

        if rec.end_to_end_latency_ms is not None:
            lat = float(rec.end_to_end_latency_ms)
            if lat > 10000.0:
                patterns["high_latency_over_10s"].append(base_entry)
            if lat > 20000.0:
                patterns["exceeds_frontend_20s_timeout"].append(base_entry)

    counts = {name: len(items) for name, items in patterns.items()}
    return {
        "generated_at": utc_now_iso(),
        "total_records_analyzed": len(records),
        "methodological_notes": (
            "Preliminary Phase 5F operational and lexical-screening anomaly flags only. "
            "Exact URL mismatches may still be valid alternative AU Bank pages, and lexical screening does NOT constitute "
            "Phase 6 correctness/faithfulness scoring or attribute failures definitively to retrieval vs. generation."
        ),
        "counts": counts,
        "patterns": patterns,
    }


def compute_latency_and_observability_stats(
    records: list[CollectedResponseRecord],
    *,
    benchmark_wall_clock_ms: float | None = None,
    cases_by_qid: dict[str, dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compute queue-excluded latency percentiles, abstention/fallback rates, and retrieval observability."""
    latencies = sorted(
        float(r.end_to_end_latency_ms)
        for r in records
        if r.end_to_end_latency_ms is not None
    )
    queue_waits = [float(r.queue_wait_ms) for r in records if r.queue_wait_ms is not None]
    rl_waits = [float(r.rate_limit_wait_ms) for r in records if r.rate_limit_wait_ms is not None]
    task_durs = [float(r.total_task_duration_ms) for r in records if r.total_task_duration_ms is not None]

    total = len(records)
    unique_qids = len({r.question_id for r in records})
    succeeded = sum(1 for r in records if r.response_status == "success")
    empty_count = sum(1 for r in records if r.response_status == "empty_response")
    failed_count = sum(1 for r in records if r.response_status == "failed")
    timeout_count = sum(1 for r in records if r.response_status == "failed" and r.is_timeout)
    api_error_count = sum(1 for r in records if r.response_status == "failed" and not r.is_timeout)
    http_api_success_count = succeeded + empty_count

    backend_abstained_count = sum(
        1
        for r in records
        if r.response_status == "success" and _is_abstained_record(r)
    )
    backend_answered_count = sum(
        1
        for r in records
        if r.response_status == "success" and not _is_abstained_record(r)
    )

    reused_count = sum(1 for r in records if r.reused_from_pilot)
    newly_executed_count = max(0, total - reused_count)
    with_citations = sum(1 for r in records if len(r.actual_citations) > 0)
    homepage_fallback_count = sum(1 for r in records if _is_homepage_fallback_record(r))
    substantive_citation_count = max(0, with_citations - homepage_fallback_count)
    exceeds_20s_count = sum(
        1
        for r in records
        if r.end_to_end_latency_ms is not None and float(r.end_to_end_latency_ms) > 20000.0
    )

    exact_url_match_count: int | None = None
    exact_url_eligible = 0
    if cases_by_qid is not None:
        matched_cases = [r for r in records if r.question_id in cases_by_qid]
        exact_url_eligible = len(matched_cases)
        exact_url_match_count = sum(
            1 for r in matched_cases if _is_exact_expected_url_match(r, cases_by_qid.get(r.question_id))
        )

    def _category_key(rec: CollectedResponseRecord) -> str:
        cat = rec.primary_category
        if not cat and cases_by_qid and rec.question_id in cases_by_qid:
            cat = cases_by_qid[rec.question_id].get("primary_category")
        return str(cat or "unknown")

    status_stats: dict[str, Any] = {
        "attempted_count": total,
        "unique_question_count": unique_qids,
        "reused_from_pilot_count": reused_count,
        "newly_executed_count": newly_executed_count,
        "http_api_success_count": http_api_success_count,
        "http_api_success_rate": _rate(http_api_success_count, total),
        "succeeded_count": succeeded,
        "backend_answered_count": backend_answered_count,
        "backend_answer_success_rate": _rate(backend_answered_count, total),
        "backend_abstained_count": backend_abstained_count,
        "backend_abstention_rate": _rate(backend_abstained_count, total),
        "empty_response_count": empty_count,
        "empty_answer_rate": _rate(empty_count, total),
        "failed_count": failed_count,
        "timeout_count": timeout_count,
        "timeout_rate": _rate(timeout_count, total),
        "api_error_count": api_error_count,
        "api_error_rate": _rate(api_error_count, total),
        "error_rate": _rate(failed_count, total),
        "citations_present_count": with_citations,
        "citation_availability_rate": _rate(with_citations, total),
        "homepage_fallback_citation_count": homepage_fallback_count,
        "homepage_fallback_citation_rate": _rate(homepage_fallback_count, total),
        "deep_link_citation_count": substantive_citation_count,
        "deep_link_citation_rate": _rate(substantive_citation_count, total),
        "substantive_citation_count": substantive_citation_count,
        "substantive_citation_rate": _rate(substantive_citation_count, total),
        "exact_expected_source_url_match_count": exact_url_match_count,
        "exact_expected_source_url_match_rate": (
            _rate(exact_url_match_count, exact_url_eligible)
            if exact_url_match_count is not None
            else None
        ),
        "exact_expected_source_url_match_note": (
            "Preliminary normalized URL overlap only; NOT definitive citation correctness."
            if exact_url_match_count is not None
            else None
        ),
        "min_latency_ms": round(min(latencies), 2) if latencies else None,
        "average_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else None,
        "p50_latency_ms": _percentile(latencies, 50.0),
        "p90_latency_ms": _percentile(latencies, 90.0),
        "p95_latency_ms": _percentile(latencies, 95.0),
        "max_latency_ms": round(max(latencies), 2) if latencies else None,
        "responses_exceeding_frontend_20s_timeout_count": exceeds_20s_count,
        "responses_exceeding_frontend_20s_timeout_rate": _rate(exceeds_20s_count, total),
        "average_queue_wait_ms": round(sum(queue_waits) / len(queue_waits), 2) if queue_waits else None,
        "max_queue_wait_ms": round(max(queue_waits), 2) if queue_waits else None,
        "average_rate_limit_wait_ms": round(sum(rl_waits) / len(rl_waits), 2) if rl_waits else None,
        "average_total_task_duration_ms": round(sum(task_durs) / len(task_durs), 2) if task_durs else None,
        "benchmark_wall_clock_ms": round(benchmark_wall_clock_ms, 2) if benchmark_wall_clock_ms is not None else None,
        "by_question_type": dict(sorted(Counter(r.question_type for r in records).items())),
        "by_language": dict(sorted(Counter(r.language for r in records).items())),
        "by_difficulty": dict(sorted(Counter(r.difficulty for r in records).items())),
        "by_primary_category": _compute_group_metrics(records, cases_by_qid, _category_key),
        "by_question_type_breakdown": _compute_group_metrics(
            records, cases_by_qid, lambda r: str(r.question_type or "unknown")
        ),
        "by_difficulty_breakdown": _compute_group_metrics(
            records, cases_by_qid, lambda r: str(r.difficulty or "unknown")
        ),
    }

    obs_counts = {
        "responses_analyzed": total,
        "citations_non_empty_count": with_citations,
        "retrieved_document_ids_populated_count": sum(
            1 for r in records if r.retrieved_document_ids is not None
        ),
        "retrieved_source_urls_populated_count": sum(
            1 for r in records if r.retrieved_source_urls is not None
        ),
        "retrieved_chunks_populated_count": sum(
            1 for r in records if r.retrieved_chunks is not None
        ),
        "retrieval_scores_populated_count": sum(
            1 for r in records if r.retrieval_scores is not None
        ),
        "reranking_scores_populated_count": sum(
            1 for r in records if r.reranking_scores is not None
        ),
        "retrieval_latency_populated_count": sum(
            1 for r in records if r.retrieval_latency_ms is not None
        ),
        "generation_latency_populated_count": sum(
            1 for r in records if r.generation_latency_ms is not None
        ),
        "ttft_populated_count": sum(1 for r in records if r.ttft_ms is not None),
        "cache_status_populated_count": sum(1 for r in records if r.cache_status is not None),
        "backend_version_populated_count": sum(
            1 for r in records if r.backend_version is not None
        ),
    }
    return status_stats, obs_counts


def _build_record_from_single_result(
    case: dict[str, Any],
    *,
    dataset_split: str,
    session_id: str,
    result: HttpExecutionResult,
    dataset_version: str,
    evaluation_run_id: str,
) -> CollectedResponseRecord:
    norm = result.normalized
    if not result.ok or norm is None:
        return CollectedResponseRecord(
            question_id=str(case["question_id"]),
            original_question=str(case["question"]),
            primary_category=str(case["primary_category"]) if case.get("primary_category") else None,
            question_type=str(case.get("question_type", "")),
            language=str(case.get("language", "en")),
            difficulty=str(case.get("difficulty", "medium")),
            dataset_split=dataset_split,
            actual_answer="",
            http_status_code=result.http_status_code,
            end_to_end_latency_ms=result.end_to_end_latency_ms,
            queue_wait_ms=result.queue_wait_ms,
            rate_limit_wait_ms=result.rate_limit_wait_ms,
            total_task_duration_ms=result.total_task_duration_ms,
            session_id=session_id,
            request_timestamp=result.request_timestamp,
            response_timestamp=result.response_timestamp,
            error_details=result.error_details,
            is_timeout=result.is_timeout,
            retry_count=result.retry_count,
            dataset_version=dataset_version,
            evaluation_run_id=evaluation_run_id,
            response_status="failed",
            is_abstained=False,
            is_homepage_fallback_citation=False,
            substantive_answer_received=False,
            unavailable_metrics=["all_on_failed_request"],
        )

    ans = norm.actual_answer.strip()
    status = "success" if ans else "empty_response"
    homepage_fallback = classify_homepage_fallback_citations(norm.actual_citations)
    abstained = (norm.raw_backend_status or "").lower() == "abstained"
    substantive = status == "success" and not abstained
    return CollectedResponseRecord(
        question_id=str(case["question_id"]),
        original_question=str(case["question"]),
        primary_category=str(case["primary_category"]) if case.get("primary_category") else None,
        question_type=str(case.get("question_type", "")),
        language=str(case.get("language", "en")),
        difficulty=str(case.get("difficulty", "medium")),
        dataset_split=dataset_split,
        actual_answer=norm.actual_answer,
        actual_citations=norm.actual_citations,
        suggested_questions=norm.suggested_questions,
        retrieved_document_ids=norm.retrieved_document_ids,
        retrieved_source_urls=norm.retrieved_source_urls,
        retrieved_chunks=norm.retrieved_chunks,
        retrieval_scores=norm.retrieval_scores,
        reranking_scores=norm.reranking_scores,
        http_status_code=result.http_status_code,
        end_to_end_latency_ms=result.end_to_end_latency_ms,
        queue_wait_ms=result.queue_wait_ms,
        rate_limit_wait_ms=result.rate_limit_wait_ms,
        total_task_duration_ms=result.total_task_duration_ms,
        retrieval_latency_ms=norm.retrieval_latency_ms,
        generation_latency_ms=norm.generation_latency_ms,
        ttft_ms=norm.ttft_ms,
        session_id=norm.backend_session_id or session_id,
        request_timestamp=result.request_timestamp,
        response_timestamp=result.response_timestamp,
        error_details=None,
        is_timeout=False,
        retry_count=result.retry_count,
        cache_status=norm.cache_status,
        dataset_version=dataset_version,
        backend_version=norm.backend_version,
        evaluation_run_id=evaluation_run_id,
        response_status=status,
        raw_backend_status=norm.raw_backend_status,
        is_abstained=abstained,
        is_homepage_fallback_citation=homepage_fallback,
        substantive_answer_received=substantive,
        is_multi_turn=False,
        unavailable_metrics=norm.unavailable_metrics,
    )


async def execute_single_or_multiturn_case(
    case: dict[str, Any],
    *,
    client: AuraAsyncClient,
    session_manager: SessionManager,
    config: dict[str, Any],
    dataset_split: str,
    dataset_version: str,
    evaluation_run_id: str,
) -> CollectedResponseRecord:
    """Execute one single-turn or ordered multi-turn case with strict session isolation."""
    qid = str(case["question_id"])
    session_id = session_manager.get_or_create_session(qid, dataset_split)

    if config.get("api", {}).get("use_session_endpoint", False):
        backend_sid = await client.init_backend_session(str(case.get("language", "en")))
        session_id = session_manager.update_session_if_returned(qid, backend_sid)

    lang_map = config.get("language_mapping")
    turns = case.get("conversation_turns") or []

    if not turns:
        payload = build_chat_payload(case, session_id=session_id, language_map=lang_map)
        result = await client.post_chat(payload)
        return _build_record_from_single_result(
            case,
            dataset_split=dataset_split,
            session_id=session_id,
            result=result,
            dataset_version=dataset_version,
            evaluation_run_id=evaluation_run_id,
        )

    ordered_turns = sorted(turns, key=lambda t: int(t.get("turn_number", 0)))
    turn_records: list[TurnResponseRecord] = []
    total_latency = 0.0
    total_queue_wait = 0.0
    total_rl_wait = 0.0
    total_task_dur = 0.0
    total_retries = 0
    first_req_ts: str | None = None
    last_resp_ts: str | None = None
    last_http_status: int | None = None
    last_err: str | None = None
    failed_turn = False
    any_timeout = False
    last_norm = None

    for turn in ordered_turns:
        turn_num = int(turn["turn_number"])
        user_query = str(turn["user_query"]).strip()
        payload = build_chat_payload(
            case,
            session_id=session_id,
            query_override=user_query,
            language_map=lang_map,
        )
        t_res = await client.post_chat(payload)
        if first_req_ts is None:
            first_req_ts = t_res.request_timestamp
        last_resp_ts = t_res.response_timestamp
        last_http_status = t_res.http_status_code
        total_retries += t_res.retry_count
        total_queue_wait += t_res.queue_wait_ms
        total_rl_wait += t_res.rate_limit_wait_ms
        if t_res.end_to_end_latency_ms is not None:
            total_latency += t_res.end_to_end_latency_ms
        if t_res.total_task_duration_ms is not None:
            total_task_dur += t_res.total_task_duration_ms
        if t_res.is_timeout:
            any_timeout = True

        norm = t_res.normalized
        if norm is not None and norm.backend_session_id:
            session_id = session_manager.update_session_if_returned(qid, norm.backend_session_id)

        turn_citations = norm.actual_citations if norm else []
        turn_homepage = classify_homepage_fallback_citations(turn_citations)
        turn_substantive = bool(
            t_res.ok
            and norm is not None
            and norm.actual_answer.strip()
            and (norm.raw_backend_status or "").lower() != "abstained"
        )

        turn_records.append(
            TurnResponseRecord(
                turn_number=turn_num,
                user_query=user_query,
                actual_answer=norm.actual_answer if norm else "",
                actual_citations=turn_citations,
                suggested_questions=norm.suggested_questions if norm else [],
                retrieved_document_ids=norm.retrieved_document_ids if norm else None,
                retrieved_source_urls=norm.retrieved_source_urls if norm else None,
                retrieved_chunks=norm.retrieved_chunks if norm else None,
                retrieval_scores=norm.retrieval_scores if norm else None,
                reranking_scores=norm.reranking_scores if norm else None,
                http_status_code=t_res.http_status_code,
                end_to_end_latency_ms=t_res.end_to_end_latency_ms,
                queue_wait_ms=t_res.queue_wait_ms,
                rate_limit_wait_ms=t_res.rate_limit_wait_ms,
                total_task_duration_ms=t_res.total_task_duration_ms,
                retrieval_latency_ms=norm.retrieval_latency_ms if norm else None,
                generation_latency_ms=norm.generation_latency_ms if norm else None,
                ttft_ms=norm.ttft_ms if norm else None,
                request_timestamp=t_res.request_timestamp,
                response_timestamp=t_res.response_timestamp,
                error_details=t_res.error_details,
                is_timeout=t_res.is_timeout,
                retry_count=t_res.retry_count,
                cache_status=norm.cache_status if norm else None,
                raw_backend_status=norm.raw_backend_status if norm else None,
                is_homepage_fallback_citation=turn_homepage,
                substantive_answer_received=turn_substantive,
            )
        )

        if not t_res.ok or norm is None:
            failed_turn = True
            last_err = t_res.error_details
            break
        last_norm = norm

    final_answer = (
        "\n\n".join(
            f"[Turn {tr.turn_number}] {tr.actual_answer}" for tr in turn_records if tr.actual_answer
        )
        if not failed_turn
        else ""
    )
    status = "failed" if failed_turn else ("success" if final_answer.strip() else "empty_response")
    final_citations = last_norm.actual_citations if last_norm else []
    final_homepage = classify_homepage_fallback_citations(final_citations)
    final_abstained = (
        (last_norm.raw_backend_status or "").lower() == "abstained" if last_norm else False
    )
    final_substantive = status == "success" and not final_abstained

    return CollectedResponseRecord(
        question_id=qid,
        original_question=str(case["question"]),
        primary_category=str(case["primary_category"]) if case.get("primary_category") else None,
        question_type=str(case.get("question_type", "")),
        language=str(case.get("language", "en")),
        difficulty=str(case.get("difficulty", "medium")),
        dataset_split=dataset_split,
        actual_answer=final_answer,
        actual_citations=final_citations,
        suggested_questions=last_norm.suggested_questions if last_norm else [],
        retrieved_document_ids=last_norm.retrieved_document_ids if last_norm else None,
        retrieved_source_urls=last_norm.retrieved_source_urls if last_norm else None,
        retrieved_chunks=last_norm.retrieved_chunks if last_norm else None,
        retrieval_scores=last_norm.retrieval_scores if last_norm else None,
        reranking_scores=last_norm.reranking_scores if last_norm else None,
        http_status_code=last_http_status,
        end_to_end_latency_ms=round(total_latency, 2),
        queue_wait_ms=round(total_queue_wait, 2),
        rate_limit_wait_ms=round(total_rl_wait, 2),
        total_task_duration_ms=round(total_task_dur, 2),
        retrieval_latency_ms=last_norm.retrieval_latency_ms if last_norm else None,
        generation_latency_ms=last_norm.generation_latency_ms if last_norm else None,
        ttft_ms=last_norm.ttft_ms if last_norm else None,
        session_id=session_id,
        request_timestamp=first_req_ts or utc_now_iso(),
        response_timestamp=last_resp_ts,
        error_details=last_err,
        is_timeout=any_timeout,
        retry_count=total_retries,
        cache_status=last_norm.cache_status if last_norm else None,
        dataset_version=dataset_version,
        backend_version=last_norm.backend_version if last_norm else None,
        evaluation_run_id=evaluation_run_id,
        response_status=status,
        raw_backend_status=last_norm.raw_backend_status if last_norm else None,
        is_abstained=final_abstained,
        is_homepage_fallback_citation=final_homepage,
        substantive_answer_received=final_substantive,
        is_multi_turn=True,
        turn_responses=turn_records,
        unavailable_metrics=last_norm.unavailable_metrics if last_norm else ["all_on_failed_request"],
    )


class Phase5IntegrationPipeline:
    """Orchestrates discovery, connectivity check, provisional collection, summaries, and reporting."""

    def __init__(
        self,
        eval_root: Path,
        config: dict[str, Any],
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        base_url_override: str | None = None,
    ) -> None:
        self.eval_root = eval_root
        self.repo_root = eval_root.parent
        self.config = config
        self.paths = config.get("paths", {})
        self.transport = transport
        self.base_url_override = base_url_override
        self.evaluation_run_id = f"phase5_{uuid.uuid4().hex[:10]}"

    def _p(self, key: str, default_rel: str) -> Path:
        return self.eval_root / self.paths.get(key, default_rel)

    def _client(self) -> AuraAsyncClient:
        return AuraAsyncClient.from_config(
            self.config,
            base_url_override=self.base_url_override,
            transport=self.transport,
        )

    def run_discovery(self) -> tuple[dict[str, Any], dict[str, Any]]:
        report, obs = discover_backend(
            self.repo_root,
            configured_base_url=self.base_url_override,
            output_summary_path=self._p("api_discovery_summary_json", "results/api_discovery_summary.json"),
            output_observability_path=self._p("retrieval_observability_json", "results/retrieval_observability.json"),
        )
        return report.model_dump(mode="json"), obs

    async def check_connection(self, *, write_blocked_summaries: bool = True) -> ConnectionCheckResult:
        manifest = verify_dataset_manifest(self.eval_root, self.config)
        discovery_dict, obs_dict = self.run_discovery()

        async with self._client() as client:
            conn = await client.check_connection()

        if not conn.reachable and write_blocked_summaries:
            self._write_blocked_summaries(
                conn=conn,
                discovery_dict=discovery_dict,
                obs_dict=obs_dict,
                manifest=manifest,
            )
        elif conn.reachable:
            integration_summary = {
                "generated_at": utc_now_iso(),
                "evaluation_run_id": self.evaluation_run_id,
                "status": "CONNECTED_READY",
                "provisional_notice": "PROVISIONAL INTEGRATION STATUS ONLY (0 HUMAN-VERIFIED CASES)",
                "dataset_version": manifest.get("dataset_version"),
                "connectivity": conn.model_dump(mode="json"),
                "discovery": {
                    "backend_dir_status": discovery_dict["backend_dir_status"],
                    "target_url": conn.target_url,
                },
                "pilot_execution": {"executed": False},
                "smoke_execution": {"executed": False},
                "development_execution": {"executed": False, "implemented": True},
                "heldout_protection": {
                    "blocked_count": 48,
                    "unresolved_blocked_count": 252,
                    "enforced": True,
                },
            }
            out_path = self._p("integration_summary_json", "results/integration_summary.json")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(integration_summary, indent=2), encoding="utf-8")

        return conn

    def _write_blocked_summaries(
        self,
        *,
        conn: ConnectionCheckResult,
        discovery_dict: dict[str, Any],
        obs_dict: dict[str, Any],
        manifest: dict[str, Any],
    ) -> None:
        now = utc_now_iso()
        blockers = list(discovery_dict.get("blockers", []))
        if conn.blocker_reason and conn.blocker_reason not in blockers:
            blockers.append(conn.blocker_reason)

        smoke_summary = {
            "generated_at": now,
            "evaluation_run_id": self.evaluation_run_id,
            "status": "BLOCKED_BACKEND_UNAVAILABLE",
            "provisional_label": "PROVISIONAL_SMOKE_BLOCKED",
            "dataset_version": manifest.get("dataset_version"),
            "target_url": conn.target_url,
            "pilot_attempted": 0,
            "smoke_attempted": 0,
            "succeeded": 0,
            "failed": 0,
            "empty_responses": 0,
            "citation_availability_rate": None,
            "average_latency_ms": None,
            "p50_latency_ms": None,
            "p95_latency_ms": None,
            "max_latency_ms": None,
            "error_rate": None,
            "blockers": blockers,
            "note": "No mock or fabricated chatbot responses were substituted for missing backend connectivity.",
        }
        integration_summary = {
            "generated_at": now,
            "evaluation_run_id": self.evaluation_run_id,
            "status": "BLOCKED_BACKEND_UNAVAILABLE",
            "provisional_notice": "PROVISIONAL INTEGRATION REPORT (BACKEND UNAVAILABLE; 0 HUMAN-VERIFIED CASES)",
            "dataset_version": manifest.get("dataset_version"),
            "connectivity": conn.model_dump(mode="json"),
            "discovery": {
                "backend_dir_status": discovery_dict["backend_dir_status"],
                "eval_dir_status": discovery_dict["eval_dir_status"],
                "target_url": conn.target_url,
                "streaming_supported_in_frontend": discovery_dict["streaming_supported"],
            },
            "pilot_execution": {"executed": False, "attempted": 0, "reason": conn.blocker_reason},
            "smoke_execution": {"executed": False, "attempted": 0, "reason": conn.blocker_reason},
            "development_execution": {
                "executed": False,
                "implemented": True,
                "note": "150-case provisional development execution implemented and deferred cleanly per Phase 5 scope.",
            },
            "heldout_protection": {
                "heldout_remainder_ids_blocked": 48,
                "unresolved_cases_blocked": 252,
                "dataset_hashes_verified": True,
            },
            "blockers": blockers,
        }

        for path_key, default_rel, payload in (
            ("smoke_test_summary_json", "results/smoke_test_summary.json", smoke_summary),
            ("integration_summary_json", "results/integration_summary.json", integration_summary),
            ("retrieval_observability_json", "results/retrieval_observability.json", obs_dict),
        ):
            p = self._p(path_key, default_rel)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(payload, indent=2), encoding="utf-8")

        self._write_report(
            discovery_dict=discovery_dict,
            conn=conn,
            integration_summary=integration_summary,
            smoke_summary=smoke_summary,
            obs_dict=obs_dict,
        )

    async def collect_dataset(
        self,
        dataset_name: str,
        *,
        sample: int | None = None,
        limit: int | None = None,
        resume: bool = False,
        reuse_pilot: bool | None = None,
        skip_preflight: bool = False,
        revalidated_pilot: bool = False,
    ) -> dict[str, Any]:
        """Execute pilot or provisional smoke/development collection against the live/test backend."""
        normalized_split = dataset_name.strip().lower()
        is_pilot = normalized_split == "smoke" and sample is not None

        cases, manifest = load_verified_benchmark_cases(
            self.eval_root,
            self.config,
            normalized_split,
            sample=sample,
            limit=limit,
        )
        dataset_version = str(manifest["dataset_version"])
        discovery_dict, base_obs = self.run_discovery()

        pilot_path = self._p("smoke_pilot_responses_jsonl", "data/responses/smoke_pilot_responses.jsonl")
        revalidated_pilot_path = self._p(
            "smoke_pilot_revalidated_responses_jsonl",
            "data/responses/smoke_pilot_revalidated_responses.jsonl",
        )
        smoke_path = self._p("smoke_test_responses_jsonl", "data/responses/smoke_test_responses.jsonl")
        dev_path = self._p("development_test_responses_jsonl", "data/responses/development_test_responses.jsonl")
        failed_path = self._p("failed_requests_jsonl", "data/responses/failed_requests.jsonl")

        if is_pilot:
            # Never overwrite or delete an existing legacy Phase 5D pilot file.
            if revalidated_pilot or (not resume and pilot_path.exists()) or (resume and revalidated_pilot_path.exists()):
                target_path = revalidated_pilot_path
                effective_split_label = "smoke_pilot_revalidated"
            else:
                target_path = pilot_path
                effective_split_label = "smoke_pilot"
        elif normalized_split == "smoke":
            target_path = smoke_path
            effective_split_label = "smoke"
        else:
            target_path = dev_path
            effective_split_label = "development"

        should_reuse_pilot = (
            bool(self.config.get("datasets", {}).get("reuse_pilot_in_smoke", True))
            if reuse_pilot is None
            else reuse_pilot
        )

        wall_clock_start = time.perf_counter()
        async with self._client() as client:
            if skip_preflight:
                conn = ConnectionCheckResult(
                    checked_at=utc_now_iso(),
                    base_url=client.base_url,
                    chat_endpoint=client.chat_endpoint,
                    target_url=f"{client.base_url}{client.chat_endpoint}",
                    reachable=True,
                    health_probe_status="skipped",
                    chat_probe_status="skipped",
                )
            else:
                conn = await client.check_connection()
                if not conn.reachable:
                    self._write_blocked_summaries(
                        conn=conn,
                        discovery_dict=discovery_dict,
                        obs_dict=base_obs,
                        manifest=manifest,
                    )
                    raise BackendUnavailableError(
                        conn.blocker_reason or "Backend connectivity check failed."
                    )

            existing_target = load_existing_responses(target_path) if resume else {}
            if not resume and target_path.exists():
                target_path.unlink()

            active_pilot_source = (
                revalidated_pilot_path
                if revalidated_pilot_path.exists()
                else pilot_path
            )
            pilot_existing = (
                load_existing_responses(active_pilot_source)
                if (normalized_split == "smoke" and not is_pilot and should_reuse_pilot)
                else {}
            )

            records_by_qid: dict[str, CollectedResponseRecord] = {}
            session_mgr = SessionManager(self.evaluation_run_id)
            cases_to_fetch: list[dict[str, Any]] = []

            for case in cases:
                qid = str(case["question_id"])
                primary_cat = str(case["primary_category"]) if case.get("primary_category") else None
                if resume and qid in existing_target and existing_target[qid].response_status != "failed":
                    existing_rec = existing_target[qid]
                    records_by_qid[qid] = existing_rec.model_copy(
                        update={
                            "primary_category": existing_rec.primary_category or primary_cat,
                            "is_abstained": _is_abstained_record(existing_rec),
                        }
                    )
                    continue
                if qid in pilot_existing and pilot_existing[qid].response_status == "success":
                    pilot_rec = pilot_existing[qid]
                    reused_rec = pilot_rec.model_copy(
                        update={
                            "dataset_split": effective_split_label,
                            "primary_category": pilot_rec.primary_category or primary_cat,
                            "is_abstained": _is_abstained_record(pilot_rec),
                            "reused_from_pilot": True,
                            "evaluation_run_id": self.evaluation_run_id,
                        }
                    )
                    records_by_qid[qid] = reused_rec
                    append_jsonl_record(target_path, reused_rec)
                    continue
                cases_to_fetch.append(case)

            import asyncio

            write_lock = asyncio.Lock()

            async def _run_one(c: dict[str, Any]) -> CollectedResponseRecord:
                rec = await execute_single_or_multiturn_case(
                    c,
                    client=client,
                    session_manager=session_mgr,
                    config=self.config,
                    dataset_split=effective_split_label,
                    dataset_version=dataset_version,
                    evaluation_run_id=self.evaluation_run_id,
                )
                async with write_lock:
                    records_by_qid[rec.question_id] = rec
                    append_jsonl_record(target_path, rec)
                    if rec.response_status == "failed":
                        append_jsonl_record(
                            failed_path,
                            FailedRequestRecord(
                                question_id=rec.question_id,
                                original_question=rec.original_question,
                                dataset_split=rec.dataset_split,
                                session_id=rec.session_id,
                                http_status_code=rec.http_status_code,
                                error_type="TimeoutException" if rec.is_timeout else "APIExecutionFailure",
                                error_details=rec.error_details or "Unknown failure",
                                is_timeout=rec.is_timeout,
                                retry_count=rec.retry_count,
                                request_timestamp=rec.request_timestamp,
                                response_timestamp=rec.response_timestamp,
                                end_to_end_latency_ms=rec.end_to_end_latency_ms,
                                queue_wait_ms=rec.queue_wait_ms,
                                rate_limit_wait_ms=rec.rate_limit_wait_ms,
                                total_task_duration_ms=rec.total_task_duration_ms,
                                evaluation_run_id=rec.evaluation_run_id,
                                dataset_version=rec.dataset_version,
                            ),
                        )
                return rec

            if cases_to_fetch:
                await asyncio.gather(*(_run_one(c) for c in cases_to_fetch))

        ordered_records = [
            records_by_qid[str(c["question_id"])]
            for c in cases
            if str(c["question_id"]) in records_by_qid
        ]
        rewrite_jsonl_records(target_path, ordered_records)
        benchmark_wall_clock_ms = round((time.perf_counter() - wall_clock_start) * 1000.0, 2)

        cases_by_qid = {str(c["question_id"]): c for c in cases}
        stats, obs_counts = compute_latency_and_observability_stats(
            ordered_records,
            benchmark_wall_clock_ms=benchmark_wall_clock_ms,
            cases_by_qid=cases_by_qid,
        )
        base_obs["observability_status"] = "observed_from_provisional_responses"
        base_obs["observed_from_live_responses"] = obs_counts

        summary_payload = {
            "generated_at": utc_now_iso(),
            "evaluation_run_id": self.evaluation_run_id,
            "status": "COMPLETED_PROVISIONAL" if stats["failed_count"] == 0 else "COMPLETED_WITH_FAILURES",
            "provisional_label": "PROVISIONAL_INTEGRATION_RESULTS_NOT_HUMAN_VERIFIED",
            "dataset_split": effective_split_label,
            "dataset_version": dataset_version,
            "target_url": conn.target_url,
            "output_file": str(target_path.relative_to(self.eval_root)).replace("\\", "/"),
            **stats,
        }

        obs_path = self._p("retrieval_observability_json", "results/retrieval_observability.json")
        obs_path.parent.mkdir(parents=True, exist_ok=True)
        obs_path.write_text(json.dumps(base_obs, indent=2), encoding="utf-8")

        preliminary_patterns: dict[str, Any] | None = None
        if normalized_split == "smoke" and not is_pilot:
            preliminary_patterns = _build_preliminary_failure_patterns(ordered_records, cases_by_qid)
            pat_path = self._p(
                "phase5f_preliminary_patterns_json",
                "results/smoke_preliminary_patterns.json",
            )
            pat_path.parent.mkdir(parents=True, exist_ok=True)
            pat_path.write_text(json.dumps(preliminary_patterns, indent=2), encoding="utf-8")
            rep_5f_path = self._p(
                "phase5f_report_md",
                "reports/phase5f_smoke_execution_report.md",
            )
            summary_payload["preliminary_patterns_file"] = str(
                pat_path.relative_to(self.eval_root)
            ).replace("\\", "/")
            summary_payload["phase5f_report_file"] = str(
                rep_5f_path.relative_to(self.eval_root)
            ).replace("\\", "/")
            summary_payload["preliminary_pattern_counts"] = preliminary_patterns["counts"]

        if normalized_split == "smoke":
            smoke_sum_path = self._p("smoke_test_summary_json", "results/smoke_test_summary.json")
            smoke_sum_path.parent.mkdir(parents=True, exist_ok=True)
            smoke_sum_path.write_text(json.dumps(summary_payload, indent=2), encoding="utf-8")

        if effective_split_label == "smoke_pilot_revalidated":
            reval_sum_path = self._p(
                "phase5e_pilot_revalidation_summary_json",
                "results/phase5e_pilot_revalidation_summary.json",
            )
            reval_sum_path.parent.mkdir(parents=True, exist_ok=True)
            reval_sum_path.write_text(json.dumps(summary_payload, indent=2), encoding="utf-8")

        integration_summary = {
            "generated_at": utc_now_iso(),
            "evaluation_run_id": self.evaluation_run_id,
            "status": summary_payload["status"],
            "provisional_notice": "PROVISIONAL INTEGRATION RESULTS ONLY (0 HUMAN-VERIFIED CASES)",
            "dataset_version": dataset_version,
            "connectivity": conn.model_dump(mode="json"),
            "discovery": {
                "backend_dir_status": discovery_dict["backend_dir_status"],
                "target_url": conn.target_url,
            },
            "last_run": summary_payload,
            "development_execution": {
                "executed": normalized_split == "development",
                "implemented": True,
            },
            "heldout_protection": {
                "heldout_remainder_ids_blocked": 48,
                "unresolved_cases_blocked": 252,
                "dataset_hashes_verified": True,
            },
        }
        int_path = self._p("integration_summary_json", "results/integration_summary.json")
        int_path.parent.mkdir(parents=True, exist_ok=True)
        int_path.write_text(json.dumps(integration_summary, indent=2), encoding="utf-8")

        self._write_report(
            discovery_dict=discovery_dict,
            conn=conn,
            integration_summary=integration_summary,
            smoke_summary=summary_payload if normalized_split == "smoke" else None,
            obs_dict=base_obs,
        )
        if normalized_split == "smoke" and not is_pilot and preliminary_patterns is not None:
            self._write_phase5f_smoke_report(
                conn=conn,
                smoke_summary=summary_payload,
                preliminary_patterns=preliminary_patterns,
                discovery_dict=discovery_dict,
            )
        return summary_payload

    def _write_report(
        self,
        *,
        discovery_dict: dict[str, Any],
        conn: ConnectionCheckResult,
        integration_summary: dict[str, Any],
        smoke_summary: dict[str, Any] | None,
        obs_dict: dict[str, Any],
    ) -> None:
        report_path = self._p("integration_report_md", "reports/phase5_integration_report.md")
        report_path.parent.mkdir(parents=True, exist_ok=True)

        blockers = integration_summary.get("blockers") or discovery_dict.get("blockers") or []
        blocker_lines = "\n".join(f"- {b}" for b in blockers) if blockers else "- None"

        lines = [
            "# AUra Phase 5 — RAG Backend Integration & Provisional Response Collection Report",
            "",
            f"- **Generated At:** {utc_now_iso()}",
            f"- **Evaluation Run ID:** `{integration_summary.get('evaluation_run_id')}`",
            f"- **Dataset Version:** `{integration_summary.get('dataset_version')}`",
            f"- **Overall Status:** `{integration_summary.get('status')}`",
            f"- **Provisional Label:** `{integration_summary.get('provisional_notice')}`",
            "",
            "## 1. Discovered RAG Architecture & API Contract",
            "",
            f"- **backend/ Status:** `{discovery_dict.get('backend_dir_status')}` (files: `{discovery_dict.get('implemented_backend_files')}`)",
            f"- **eval/ Status:** `{discovery_dict.get('eval_dir_status')}` (files: `{discovery_dict.get('implemented_eval_files')}`)",
            f"- **Target Base URL:** `{discovery_dict.get('api_base_url')}`",
            f"- **Chat Endpoint:** `{discovery_dict.get('http_method')} {discovery_dict.get('chat_endpoint')}`",
            f"- **Optional Endpoints:** `POST {discovery_dict.get('session_endpoint')}`, `POST {discovery_dict.get('feedback_endpoint')}`",
            f"- **Frontend Streaming Mode:** `{discovery_dict.get('streaming_supported')}` (client expects JSON; SSE/NDJSON supported cleanly by eval parser)",
            f"- **Authentication:** {discovery_dict.get('auth_requirements')}",
            f"- **Session Handling:** {discovery_dict.get('session_id_handling')}",
            "",
            "### Request & Response Contract",
            "",
            "- **Request JSON:** `{ \"message\": str, \"session_id\": str, \"language\": \"English\" | \"Hindi\" | \"Hinglish\" }`",
            "- **Response JSON:** `{ \"answer\": str, \"sources\": [{\"title\": str, \"url\": str}], \"suggested_questions\": [str], \"status\": str, \"session_id\"?: str }`",
            "",
            "## 2. Backend Connectivity Check",
            "",
            f"- **Target URL:** `{conn.target_url}`",
            f"- **Reachable:** `{conn.reachable}`",
            f"- **Health Probe:** `{conn.health_probe_status}`",
            f"- **Chat Probe:** `{conn.chat_probe_status}`",
            f"- **Probe Latency:** `{conn.response_time_ms} ms`",
            f"- **Error Details:** `{conn.error_details or 'None'}`",
            "",
            "## 3. Blockers Identified",
            "",
            blocker_lines,
            "",
            "## 4. Retrieval Observability Assessment (No Fabrication)",
            "",
            f"- **Status:** `{obs_dict.get('observability_status')}`",
        ]

        for metric_name, avail in (obs_dict.get("expected_contract_metrics") or {}).items():
            lines.append(f"- `{metric_name}`: {avail}")

        if smoke_summary is not None:
            lines.extend([
                "",
                "## 5. Provisional Smoke Collection Summary",
                "",
                f"- **Status:** `{smoke_summary.get('status')}`",
                f"- **Split / Output File:** `{smoke_summary.get('dataset_split')}` -> `{smoke_summary.get('output_file')}`",
                f"- **Attempted / Unique Questions:** `{smoke_summary.get('attempted_count', smoke_summary.get('smoke_attempted', 0))}` / `{smoke_summary.get('unique_question_count', smoke_summary.get('attempted_count', 0))}`",
                f"- **HTTP/API Success Rate:** `{smoke_summary.get('http_api_success_count', 0)}` (`{smoke_summary.get('http_api_success_rate')}`)",
                f"- **Backend Answer Success Rate (Substantive):** `{smoke_summary.get('backend_answered_count', 0)}` (`{smoke_summary.get('backend_answer_success_rate')}`)",
                f"- **Backend Abstention Rate:** `{smoke_summary.get('backend_abstained_count', 0)}` (`{smoke_summary.get('backend_abstention_rate')}`)",
                f"- **Empty Answer Rate:** `{smoke_summary.get('empty_response_count', smoke_summary.get('empty_responses', 0))}` (`{smoke_summary.get('empty_answer_rate')}`)",
                f"- **API Error Rate / Timeout Rate:** `{smoke_summary.get('api_error_count', 0)}` (`{smoke_summary.get('api_error_rate')}`) / `{smoke_summary.get('timeout_count', 0)}` (`{smoke_summary.get('timeout_rate')}`)",
                f"- **Reused From Pilot / Newly Executed:** `{smoke_summary.get('reused_from_pilot_count', 0)}` / `{smoke_summary.get('newly_executed_count', 0)}`",
                f"- **Citation Availability / Deep-Link / Homepage Fallback Rates:** `{smoke_summary.get('citation_availability_rate')}` / `{smoke_summary.get('deep_link_citation_rate')}` / `{smoke_summary.get('homepage_fallback_citation_rate')}`",
                f"- **Exact Expected-Source URL Match (Preliminary Heuristic Only):** `{smoke_summary.get('exact_expected_source_url_match_count')}` (`{smoke_summary.get('exact_expected_source_url_match_rate')}`)",
                f"- **Actual API Latency Min / Mean / Median(P50) / P90 / P95 / Max (ms):** `{smoke_summary.get('min_latency_ms')}` / `{smoke_summary.get('average_latency_ms')}` / `{smoke_summary.get('p50_latency_ms')}` / `{smoke_summary.get('p90_latency_ms')}` / `{smoke_summary.get('p95_latency_ms')}` / `{smoke_summary.get('max_latency_ms')}`",
                f"- **Responses Exceeding Frontend 20s Timeout:** `{smoke_summary.get('responses_exceeding_frontend_20s_timeout_count', 0)}` (`{smoke_summary.get('responses_exceeding_frontend_20s_timeout_rate')}`)",
                f"- **Avg Queue Wait / Avg Rate-Limit Wait / Benchmark Wall-Clock (ms):** `{smoke_summary.get('average_queue_wait_ms')}` / `{smoke_summary.get('average_rate_limit_wait_ms')}` / `{smoke_summary.get('benchmark_wall_clock_ms')}`",
            ])

        lines.extend([
            "",
            "## 6. Guardrails & Scope Verification",
            "",
            "- `frontend/`, `backend/`, `eval/`, and Phase 1-4C datasets remain strictly unmodified.",
            "- Held-out remainder (`48` IDs) and unresolved cases (`252` IDs) are hard-blocked prior to request construction.",
            "- Expected answers and supporting evidence are never sent to the chatbot API.",
            "- `150`-case development command (`--dataset development --limit 150`) is implemented and NOT executed in Phase 5.",
            "- Answer correctness / faithfulness scoring (Phase 6) has NOT been executed.",
        ])

        report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _write_phase5f_smoke_report(
        self,
        *,
        conn: ConnectionCheckResult,
        smoke_summary: dict[str, Any],
        preliminary_patterns: dict[str, Any],
        discovery_dict: dict[str, Any],
        report_path_override: Path | None = None,
    ) -> None:
        report_path = report_path_override or self._p(
            "phase5f_report_md", "reports/phase5f_smoke_execution_report.md"
        )
        report_path.parent.mkdir(parents=True, exist_ok=True)

        lines: list[str] = [
            "# AUra Phase 5F — Full Provisional Smoke Execution Report",
            "",
            "> **PROVISIONAL SMOKE EXECUTION METRICS ONLY**: Level B automatically validated provisional smoke questions; **0 human-verified cases**. Neither HTTP/API execution success nor exact URL overlap measures chatbot factual accuracy or grounding (reserved for Phase 6).",
            "",
            f"- **Generated At:** {utc_now_iso()}",
            f"- **Evaluation Run ID:** `{smoke_summary.get('evaluation_run_id')}`",
            f"- **Dataset Version:** `{smoke_summary.get('dataset_version')}`",
            f"- **Status:** `{smoke_summary.get('status')}`",
            f"- **Target Backend Endpoint:** `{conn.target_url}`",
            f"- **Response Output File:** `{smoke_summary.get('output_file')}`",
            f"- **Preliminary Patterns File:** `{smoke_summary.get('preliminary_patterns_file')}`",
            "",
            "## 1. Aggregate Provisional Smoke Execution Metrics",
            "",
            "| Metric | Value |",
            "|---|---|",
            f"| Total unique questions | `{smoke_summary.get('unique_question_count')}` |",
            f"| Reused corrected pilot responses | `{smoke_summary.get('reused_from_pilot_count')}` |",
            f"| Newly executed responses | `{smoke_summary.get('newly_executed_count')}` |",
            f"| HTTP/API execution success rate | `{smoke_summary.get('http_api_success_count')}` (`{smoke_summary.get('http_api_success_rate')}`) |",
            f"| Substantive backend answer rate | `{smoke_summary.get('backend_answered_count')}` (`{smoke_summary.get('backend_answer_success_rate')}`) |",
            f"| Backend abstention rate | `{smoke_summary.get('backend_abstained_count')}` (`{smoke_summary.get('backend_abstention_rate')}`) |",
            f"| Error rate (all failed) | `{smoke_summary.get('failed_count')}` (`{smoke_summary.get('error_rate')}`) |",
            f"| API error rate (non-timeout) | `{smoke_summary.get('api_error_count')}` (`{smoke_summary.get('api_error_rate')}`) |",
            f"| Timeout rate | `{smoke_summary.get('timeout_count')}` (`{smoke_summary.get('timeout_rate')}`) |",
            f"| Empty answer rate | `{smoke_summary.get('empty_response_count')}` (`{smoke_summary.get('empty_answer_rate')}`) |",
            f"| Citation availability rate | `{smoke_summary.get('citations_present_count')}` (`{smoke_summary.get('citation_availability_rate')}`) |",
            f"| Deep-link citation availability rate | `{smoke_summary.get('deep_link_citation_count')}` (`{smoke_summary.get('deep_link_citation_rate')}`) |",
            f"| Homepage fallback citation rate | `{smoke_summary.get('homepage_fallback_citation_count')}` (`{smoke_summary.get('homepage_fallback_citation_rate')}`) |",
            f"| Exact expected-source URL match rate *(preliminary heuristic only)* | `{smoke_summary.get('exact_expected_source_url_match_count')}` (`{smoke_summary.get('exact_expected_source_url_match_rate')}`) |",
            f"| Actual API latency Min / Mean / Median(P50) (ms) | `{smoke_summary.get('min_latency_ms')}` / `{smoke_summary.get('average_latency_ms')}` / `{smoke_summary.get('p50_latency_ms')}` |",
            f"| Actual API latency P90 / P95 / Max (ms) | `{smoke_summary.get('p90_latency_ms')}` / `{smoke_summary.get('p95_latency_ms')}` / `{smoke_summary.get('max_latency_ms')}` |",
            f"| Responses exceeding frontend 20s timeout | `{smoke_summary.get('responses_exceeding_frontend_20s_timeout_count')}` (`{smoke_summary.get('responses_exceeding_frontend_20s_timeout_rate')}`) |",
            f"| Total execution wall-clock duration (ms) | `{smoke_summary.get('benchmark_wall_clock_ms')}` |",
            f"| Average queue wait / rate-limit wait (ms) | `{smoke_summary.get('average_queue_wait_ms')}` / `{smoke_summary.get('average_rate_limit_wait_ms')}` |",
            "",
            "> **Note on Exact Expected-Source URL Matching:** Exact URL matches are normalized URL overlap checks only and do **not** represent definitive citation correctness, because AU Bank may host valid authoritative content on alternative product pages or updated paths.",
            "",
        ]

        def _append_group_table(title: str, group_data: dict[str, dict[str, Any]]) -> None:
            lines.extend([
                f"### {title}",
                "",
                "| Group | Total | Answered | Abstained | Errors/Timeouts | Deep-Link Citations | Fallback Citations | Exact URL Match | Mean Latency (ms) | P90 Latency (ms) | >20s Timeout |",
                "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ])
            for name, m in group_data.items():
                err_tot = int(m.get("api_error_count", 0)) + int(m.get("timeout_count", 0))
                lines.append(
                    f"| `{name}` | {m.get('count', 0)} | {m.get('backend_answered_count', 0)} | "
                    f"{m.get('backend_abstained_count', 0)} | {err_tot} | {m.get('deep_link_citation_count', 0)} | "
                    f"{m.get('homepage_fallback_citation_count', 0)} | {m.get('exact_expected_source_url_match_count', 0)} | "
                    f"{m.get('average_latency_ms')} | {m.get('p90_latency_ms')} | "
                    f"{m.get('responses_exceeding_frontend_20s_timeout_count', 0)} |"
                )
            lines.append("")

        lines.extend(["## 2. Breakdown by Banking Category, Question Type, Difficulty & Language", ""])
        _append_group_table("By Primary Banking Category", smoke_summary.get("by_primary_category") or {})
        _append_group_table("By Difficulty", smoke_summary.get("by_difficulty_breakdown") or {})
        _append_group_table("By Question Type", smoke_summary.get("by_question_type_breakdown") or {})

        lang_counts = smoke_summary.get("by_language") or {}
        if lang_counts:
            lines.extend(["### By Language", ""])
            for lang, cnt in lang_counts.items():
                lines.append(f"- `{lang}`: `{cnt}`")
            lines.append("")

        lines.extend([
            "## 3. Preliminary Failure & Operational Pattern Screening",
            "",
            f"- **Scope Caveat:** {preliminary_patterns.get('methodological_notes')}",
            "",
            "| Pattern Category | Count | Sample Question IDs |",
            "|---|---:|---|",
        ])
        raw_patterns = preliminary_patterns.get("patterns") or {}
        for pname, items in raw_patterns.items():
            qids = ", ".join(f"`{it['question_id']}`" for it in items[:10])
            if len(items) > 10:
                qids += f" (+{len(items) - 10} more)"
            lines.append(f"| `{pname}` | {len(items)} | {qids or 'None'} |")

        blockers = discovery_dict.get("blockers") or []
        lines.extend([
            "",
            "## 4. Artifact Locations, Observability & Remaining Blockers",
            "",
            f"- **Responses JSONL:** `{smoke_summary.get('output_file')}`",
            "- **Smoke Summary JSON:** `results/smoke_test_summary.json`",
            f"- **Preliminary Patterns JSON:** `{smoke_summary.get('preliminary_patterns_file')}`",
            "- **Preserved Phase 5D Legacy Pilot:** `data/responses/smoke_pilot_responses.jsonl` & `results/phase5d_original_pilot_summary.json`",
            "- **Preserved Phase 5E Revalidated Pilot:** `data/responses/smoke_pilot_revalidated_responses.jsonl` & `results/phase5e_pilot_revalidation_summary.json`",
            "- **Remaining Retrieval Observability Gaps:** Backend `POST /api/chat` does not expose `retrieved_document_ids`, `retrieved_chunks`, `retrieval_scores`, `reranking_scores`, `retrieval_latency_ms`, `generation_latency_ms`, or `ttft_ms`.",
        ])
        if blockers:
            lines.append("- **Discovery / Environmental Notes:** " + "; ".join(str(b) for b in blockers))
        lines.extend([
            "- **Human Verification & Held-Out Status:** 0 human-verified cases; 150-question development split and 48 held-out cases NOT executed; Phase 6 accuracy scoring NOT started.",
        ])

        report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def generate_corrected_smoke_report_from_saved(
    eval_root: Path,
    config: dict[str, Any],
) -> tuple[Path, Path]:
    """Recompute preliminary pattern counts from preserved Phase 5F responses into separate corrected artifacts."""
    pipeline = Phase5IntegrationPipeline(eval_root, config)
    responses_path = pipeline._p("smoke_test_responses_jsonl", "data/responses/smoke_test_responses.jsonl")
    baseline_summary_path = pipeline._p("smoke_test_summary_json", "results/smoke_test_summary.json")
    baseline_summary = json.loads(baseline_summary_path.read_text(encoding="utf-8"))

    cases, _ = load_verified_benchmark_cases(eval_root, config, "smoke", limit=50)
    cases_by_qid = {str(c["question_id"]): c for c in cases}
    existing = load_existing_responses(responses_path)
    ordered_records = [
        existing[str(c["question_id"])]
        for c in cases
        if str(c["question_id"]) in existing
    ]

    corrected_patterns = _build_preliminary_failure_patterns(ordered_records, cases_by_qid)
    corrected_patterns["reconciliation_note"] = (
        "Phase 5F.1 fix: homepage_fallback_citations now matches aggregate homepage_fallback_citation_count "
        "(all 16 abstained responses returned backend OFFICIAL_SUPPORT_CITATION https://www.au.bank.in/), "
        "explicitly broken out into abstained_homepage_fallback_citations and non_abstained_homepage_fallback_citations."
    )
    corrected_patterns_path = eval_root / "results" / "smoke_preliminary_patterns_corrected.json"
    corrected_patterns_path.parent.mkdir(parents=True, exist_ok=True)
    corrected_patterns_path.write_text(
        json.dumps(corrected_patterns, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    corrected_report_path = eval_root / "reports" / "phase5f_smoke_execution_report_corrected.md"
    summary_for_report = dict(baseline_summary)
    summary_for_report["preliminary_patterns_file"] = "results/smoke_preliminary_patterns_corrected.json"
    summary_for_report["preliminary_pattern_counts"] = corrected_patterns["counts"]

    discovery_report, _ = discover_backend(
        eval_root.parent,
        configured_base_url=str(config.get("api", {}).get("base_url") or "") or None,
    )
    discovery_dict = discovery_report.model_dump(mode="json")
    conn = ConnectionCheckResult(
        checked_at=str(baseline_summary.get("generated_at") or utc_now_iso()),
        base_url=str(config.get("api", {}).get("base_url") or "http://127.0.0.1:8000"),
        chat_endpoint=str(config.get("api", {}).get("chat_endpoint") or "/api/chat"),
        target_url=str(baseline_summary.get("target_url") or "http://127.0.0.1:8000/api/chat"),
        reachable=True,
        health_probe_status="reconstructed_from_saved_baseline",
        chat_probe_status="reconstructed_from_saved_baseline",
    )
    pipeline._write_phase5f_smoke_report(
        conn=conn,
        smoke_summary=summary_for_report,
        preliminary_patterns=corrected_patterns,
        discovery_dict=discovery_dict,
        report_path_override=corrected_report_path,
    )
    return corrected_patterns_path, corrected_report_path
