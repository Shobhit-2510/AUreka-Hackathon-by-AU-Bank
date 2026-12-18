"""Phase 6A - Step 2: Operational Latency, Success, Abstention, and Error Metrics."""

from __future__ import annotations

from typing import Any

from integration.response_collector import _percentile, _rate
from metrics.schemas import OperationalMetricsSummary


def compute_operational_metrics(
    responses: list[dict[str, Any]],
    *,
    smoke_summary: dict[str, Any] | None = None,
    frontend_timeout_ms: float = 20000.0,
) -> OperationalMetricsSummary:
    total = len(responses)
    succeeded_or_empty = sum(1 for r in responses if str(r.get("response_status")) in {"success", "empty_response"})
    abstained = sum(
        1
        for r in responses
        if str(r.get("response_status")) == "success"
        and (bool(r.get("is_abstained")) or str(r.get("raw_backend_status") or "").lower() == "abstained")
    )
    substantive = sum(
        1
        for r in responses
        if str(r.get("response_status")) == "success"
        and not (bool(r.get("is_abstained")) or str(r.get("raw_backend_status") or "").lower() == "abstained")
    )
    server_errors = sum(
        1
        for r in responses
        if str(r.get("response_status")) == "failed" and not bool(r.get("is_timeout"))
    )
    timeouts = sum(
        1
        for r in responses
        if str(r.get("response_status")) == "failed" and bool(r.get("is_timeout"))
    )
    empty = sum(1 for r in responses if str(r.get("response_status")) == "empty_response")

    lats = sorted(float(r["end_to_end_latency_ms"]) for r in responses if r.get("end_to_end_latency_ms") is not None)
    over_20s = sum(
        1
        for r in responses
        if r.get("end_to_end_latency_ms") is not None and float(r["end_to_end_latency_ms"]) > frontend_timeout_ms
    )

    return OperationalMetricsSummary(
        total_questions=total,
        http_api_success_count=succeeded_or_empty,
        api_success_rate=_rate(succeeded_or_empty, total) or 0.0,
        substantive_answer_count=substantive,
        substantive_answer_rate=_rate(substantive, total) or 0.0,
        unexpected_abstention_count=abstained,
        unexpected_abstention_rate=_rate(abstained, total) or 0.0,
        server_error_count=server_errors,
        server_error_rate=_rate(server_errors, total) or 0.0,
        timeout_count=timeouts,
        timeout_rate=_rate(timeouts, total) or 0.0,
        empty_response_count=empty,
        min_latency_ms=round(min(lats), 2) if lats else None,
        mean_latency_ms=round(sum(lats) / len(lats), 2) if lats else None,
        median_latency_ms=_percentile(lats, 50.0),
        p90_latency_ms=_percentile(lats, 90.0),
        p95_latency_ms=_percentile(lats, 95.0),
        max_latency_ms=round(max(lats), 2) if lats else None,
        responses_exceeding_frontend_20s_timeout=over_20s,
    )
