"""Section 10 — Format Exact PowerShell Terminal Dashboard From Actual Computed Results."""

from __future__ import annotations

from typing import Any


def format_final_dashboard(summary: dict[str, Any]) -> str:
    """Format the exact AUreka Final RAG Evaluation PowerShell dashboard from computed metrics."""
    ov = summary["overall"]
    lat = summary["latency_metrics"]["per_api_request"]
    guard = summary["evaluator_llm_guard"]
    metrics = summary["metric_rows"]

    executed = ov["total_scenarios"]
    api_sr = f"{ov['api_success_rate_pct']}%"
    conf_acc = f"{ov['confirmed_accuracy_pct']}%"
    opt_acc = f"{ov['optimistic_accuracy_pct']}%"
    full_partial_rate = f"{ov['full_or_partial_answer_success_rate_pct']}%"
    incl_upper_bound = f"{ov['inclusive_response_acceptance_upper_bound_pct']}%"
    comb_ok_cnt = int(ov["full_or_partial_answer_success_count"])
    avg_lat = f"{lat['mean_seconds']}s" if lat.get("mean_seconds") is not None else "N/A"
    p50_lat = f"{lat['p50_seconds']}s" if lat.get("p50_seconds") is not None else "N/A"
    p95_lat = f"{lat['p95_seconds']}s" if lat.get("p95_seconds") is not None else "N/A"

    lines: list[str] = [
        "==================================================",
        "        AUREKA - FINAL RAG EVALUATION",
        "==================================================",
        "",
        f"Benchmark Size                         : {executed}",
        f"Test Cases Executed                    : {executed}",
        f"API Success Rate                       : {api_sr}",
        f"Confirmed Accuracy (Strict)            : {conf_acc}",
        f"Optimistic Accuracy (Strict)           : {opt_acc}",
        f"Full or Partial Answer Success Rate    : {full_partial_rate}",
        f"Inclusive Response Acceptance Upper Bd : {incl_upper_bound}",
        f"Average API Latency                    : {avg_lat}",
        f"Median API Latency                     : {p50_lat}",
        f"P95 API Latency                        : {p95_lat}",
        f"Evaluator LLM Calls                    : {guard['evaluator_llm_calls']}",
        "",
        "---------------- RESPONSE DISTRIBUTION ------------",
        "",
        f"CONFIRMED_CORRECT ({ov['confirmed_correct']}+{ov['partially_correct']} Full+Partial) : {comb_ok_cnt} ({full_partial_rate})",
        f"Human Review Required                  : {ov['human_review_required']} ({round((ov['human_review_required']/executed)*100.0, 2) if executed else 0.0}%)",
        f"Incorrect Answers                      : {ov['incorrect']} ({round((ov['incorrect']/executed)*100.0, 2) if executed else 0.0}%)",
        f"Unexpected Abstentions                 : {ov['unexpected_abstention']} ({round((ov['unexpected_abstention']/executed)*100.0, 2) if executed else 0.0}%)",
        f"API Errors                             : {ov['api_error']} ({round((ov['api_error']/executed)*100.0, 2) if executed else 0.0}%)",
        f"Strict Question-Level Counts           : Confirmed={ov['confirmed_correct']}, Partial={ov['partially_correct']}, HumanReview={ov['human_review_required']}, Incorrect={ov['incorrect']}, Abstention={ov['unexpected_abstention']}, APIError={ov['api_error']}",
        "",
        "---------------- EVALUATION METRICS ---------------",
        "",
    ]

    for m in metrics:
        lines.append(f"{m['metric_name']:<30}: {m['achieved_value']} [{m['status']}] (Target: {m['target']})")

    lines.extend(
        [
            "",
            "==================================================",
            f"FINAL EVALUATION STATUS : {summary.get('final_evaluation_status', 'COMPLETED_PENDING_HUMAN_REVIEW')}",
            "==================================================",
        ]
    )
    return "\n".join(lines)
