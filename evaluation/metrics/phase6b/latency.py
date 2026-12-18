"""Phase 6B — Metric 5: Response Latency (P50 < 2s, P95 < 4s Targets)."""

from __future__ import annotations

from typing import Any

from integration.response_collector import _percentile


def compute_latency_summary(
    *,
    responses: list[dict[str, Any]],
    p50_target_seconds: float = 2.0,
    p95_target_seconds: float = 4.0,
) -> dict[str, Any]:
    """
    Use saved end_to_end_latency_ms strictly excluding queue_wait_ms and rate_limit_wait_ms.
    Converts milliseconds to seconds for reporting and verifies P50 < 2s and P95 < 4s.
    """
    all_ms = sorted(
        float(r["end_to_end_latency_ms"])
        for r in responses
        if r.get("end_to_end_latency_ms") is not None
    )
    succ_ms = sorted(
        float(r["end_to_end_latency_ms"])
        for r in responses
        if r.get("end_to_end_latency_ms") is not None and str(r.get("response_status")) == "success"
    )
    fail_ms = sorted(
        float(r["end_to_end_latency_ms"])
        for r in responses
        if r.get("end_to_end_latency_ms") is not None and str(r.get("response_status")) != "success"
    )

    def _ms_to_s(val: float | None) -> float | None:
        return round(val / 1000.0, 4) if val is not None else None

    p50_ms = _percentile(all_ms, 50.0)
    p90_ms = _percentile(all_ms, 90.0)
    p95_ms = _percentile(all_ms, 95.0)
    min_ms = round(min(all_ms), 2) if all_ms else None
    max_ms = round(max(all_ms), 2) if all_ms else None
    mean_ms = round(sum(all_ms) / len(all_ms), 2) if all_ms else None

    p50_s = _ms_to_s(p50_ms)
    p95_s = _ms_to_s(p95_ms)

    over_2s = sum(1 for v in all_ms if v > 2000.0)
    over_4s = sum(1 for v in all_ms if v > 4000.0)

    p50_pass = (p50_s < p50_target_seconds) if p50_s is not None else False
    p95_pass = (p95_s < p95_target_seconds) if p95_s is not None else False

    return {
        "sample_size": len(all_ms),
        "successful_sample_size": len(succ_ms),
        "failed_sample_size": len(fail_ms),
        "percentile_method": "Linear interpolation (R-7, rank = (pct/100) * (N - 1))",
        "latency_scope": (
            "HTTP client-to-FastAPI POST /api/chat end_to_end_latency_ms "
            "(strictly excludes queue_wait_ms and rate_limit_wait_ms; excludes browser UI rendering latency)."
        ),
        "min_latency_ms": min_ms,
        "mean_latency_ms": mean_ms,
        "p50_latency_ms": p50_ms,
        "p90_latency_ms": p90_ms,
        "p95_latency_ms": p95_ms,
        "max_latency_ms": max_ms,
        "min_latency_seconds": _ms_to_s(min_ms),
        "mean_latency_seconds": _ms_to_s(mean_ms),
        "p50_latency_seconds": p50_s,
        "p90_latency_seconds": _ms_to_s(p90_ms),
        "p95_latency_seconds": p95_s,
        "max_latency_seconds": _ms_to_s(max_ms),
        "successful_response_mean_seconds": _ms_to_s(round(sum(succ_ms) / len(succ_ms), 2) if succ_ms else None),
        "successful_response_p50_seconds": _ms_to_s(_percentile(succ_ms, 50.0)),
        "successful_response_p95_seconds": _ms_to_s(_percentile(succ_ms, 95.0)),
        "failed_request_mean_seconds": _ms_to_s(round(sum(fail_ms) / len(fail_ms), 2) if fail_ms else None),
        "responses_exceeding_2s": over_2s,
        "responses_exceeding_4s": over_4s,
        "p50_target_pass": p50_pass,
        "p95_target_pass": p95_pass,
        "evaluation_status": "MEASURED" if all_ms else "NOT_MEASURABLE",
        "target_compliance": ("PASS" if (p50_pass and p95_pass) else "FAIL") if all_ms else "NOT_MEASURABLE",
    }
