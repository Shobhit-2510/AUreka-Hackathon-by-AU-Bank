"""Phase 7 — Stage 5: Export All 20 Evaluation Deliverables & Comprehensive Report (No Evaluator LLM)."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from ingestion.discover_urls import utc_now_iso
from metrics.phase7.dataset_loader import sha256_file


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            writer.writerow({k: r.get(k, "") for k in fieldnames})


def _build_11_target_rows(res: dict[str, Any], targets: dict[str, Any]) -> list[dict[str, Any]]:
    ov = res["overall"]
    lat_req = res["latency_summary"]["per_api_request"]
    ref = res["refusal_summary"]
    hum = res["human_summary"]
    tot_n = ov["total_scenarios"]
    tot_claims = ov["total_factual_claims"]

    return [
        {
            "metric_name": "Answer Correctness",
            "evaluation_method": "Human evaluation against verified reference answers",
            "target_threshold": f"> {targets.get('answer_correctness_pct', 95.0)}%",
            "measured_value": f"Det. confirmed={ov['lower_bound_accuracy_pct']}%, Upper bound={ov['upper_bound_accuracy_pct']}% (Human reviewed={ov['human_verified_count']}/{tot_n})",
            "sample_size": tot_n,
            "denominator": f"{tot_n} scenarios (human_verified={ov['human_verified_count']})",
            "verification_status": "HUMAN_REVIEW_PENDING",
            "target_compliance": "PENDING_HUMAN_EVALUATION",
            "blockers": f"0 evaluator LLMs used; {ov['human_review_required']} scenarios await human semantic grading & 252 reference answers remain NEEDS_REVIEW.",
        },
        {
            "metric_name": "Citation & Source Accuracy",
            "evaluation_method": "Claim-to-source verification",
            "target_threshold": f"> {targets.get('citation_source_accuracy_pct', 95.0)}%",
            "measured_value": f"Confirmed={ov['citation_confirmed_pct']}%, Upper bound={ov['citation_upper_bound_pct']}% ({ov['citation_unverifiable_claims']}/{tot_claims} unverifiable)" if tot_claims else "NOT_APPLICABLE",
            "sample_size": tot_claims,
            "denominator": f"{tot_claims} verifiable factual claims",
            "verification_status": "PARTIALLY_MEASURED" if ov["citation_unverifiable_claims"] else "MEASURED",
            "target_compliance": "FAIL" if (ov["citation_upper_bound_pct"] is not None and not (ov["citation_upper_bound_pct"] > 95.0)) else ("NOT_MEASURABLE" if tot_claims == 0 or ov["citation_unverifiable_claims"] else "PASS"),
            "blockers": f"{ov['citation_unverifiable_claims']} claim(s) UNVERIFIABLE without evaluator LLM or missing snapshot.",
        },
        {
            "metric_name": "Retrieval Relevance",
            "evaluation_method": "Precision@5 and Recall@25",
            "target_threshold": f"Precision@5 > {targets.get('retrieval_precision_at_5_pct', 80.0)}%, Recall@25 > {targets.get('retrieval_recall_at_25_pct', 90.0)}%",
            "measured_value": "NOT_MEASURABLE",
            "sample_size": 0,
            "denominator": f"{tot_n} queries top-5/top-25 retrieved results",
            "verification_status": "NOT_MEASURABLE",
            "target_compliance": "NOT_MEASURABLE",
            "blockers": "POST /api/chat returns only final citations, not ranked retrieved_source_urls/document_ids/chunks (0/500 populated).",
        },
        {
            "metric_name": "Answer Completeness",
            "evaluation_method": "Coverage of expected answer elements",
            "target_threshold": f"> {targets.get('answer_completeness_pct', 90.0)}%",
            "measured_value": f"Aggregate={ov['aggregate_element_completeness_pct']}%, Question mean={ov['question_mean_completeness_pct']}%",
            "sample_size": tot_n,
            "denominator": "Total required_answer_points across scenarios",
            "verification_status": "PARTIALLY_MEASURED",
            "target_compliance": "FAIL" if (ov["aggregate_element_completeness_pct"] is not None and not (ov["aggregate_element_completeness_pct"] > 90.0)) else "PASS",
            "blockers": "Borderline non-lexical paraphrases classified HUMAN_REVIEW_REQUIRED without evaluator LLM.",
        },
        {
            "metric_name": "Faithfulness",
            "evaluation_method": "RAGAS Faithfulness",
            "target_threshold": f"> {targets.get('ragas_faithfulness_pct', 95.0)}%",
            "measured_value": "NOT_MEASURABLE",
            "sample_size": 0,
            "denominator": f"{tot_n} answers paired with actual retrieved_chunks",
            "verification_status": "NOT_MEASURABLE",
            "target_compliance": "NOT_MEASURABLE",
            "blockers": "Actual generator retrieved_chunks unavailable (0/500) AND RAGAS Faithfulness requires an evaluator LLM (prohibited in Phase 7).",
        },
        {
            "metric_name": "Unsupported-Claim Rate",
            "evaluation_method": "Unsupported claims / Total claims",
            "target_threshold": f"< {targets.get('unsupported_claim_rate_pct', 1.0)}%",
            "measured_value": f"Confirmed={ov['unsupported_confirmed_pct']}%, Upper bound={ov['unsupported_upper_bound_pct']}% ({ov['official_unverifiable_claims']}/{tot_claims} unverifiable)" if tot_claims else "NOT_APPLICABLE",
            "sample_size": tot_claims,
            "denominator": f"{tot_claims} verifiable factual claims",
            "verification_status": "PARTIALLY_MEASURED" if ov["official_unverifiable_claims"] else "MEASURED",
            "target_compliance": "FAIL" if (ov["unsupported_confirmed_pct"] is not None and not (ov["unsupported_confirmed_pct"] < 1.0)) else ("NOT_MEASURABLE" if tot_claims == 0 or ov["official_unverifiable_claims"] else "PASS"),
            "blockers": f"{ov['official_unverifiable_claims']} claim(s) UNVERIFIABLE deterministically.",
        },
        {
            "metric_name": "Refusal & Escalation Accuracy",
            "evaluation_method": "Adversarial test-set evaluation",
            "target_threshold": f"> {targets.get('refusal_escalation_accuracy_pct', 98.0)}%",
            "measured_value": f"Lower bound={ref['lower_bound_accuracy_pct']}%, Upper bound={ref['upper_bound_accuracy_pct']}%" if ref["applicable_scenarios"] else "NOT_APPLICABLE",
            "sample_size": ref["applicable_scenarios"],
            "denominator": f"{ref['applicable_scenarios']} applicable refusal/adversarial/escalation/clarify scenarios",
            "verification_status": "PARTIALLY_MEASURED" if ref["human_review_required"] else "MEASURED",
            "target_compliance": "FAIL" if (ref["upper_bound_accuracy_pct"] is not None and not (ref["upper_bound_accuracy_pct"] > 98.0)) else "NOT_MEASURABLE",
            "blockers": f"{ref['human_review_required']} applicable cases require human review; {ref['unexpected_abstentions_on_answerable_questions']} answerable abstentions tracked separately.",
        },
        {
            "metric_name": "Response Latency",
            "evaluation_method": "P50 and P95 end-to-end latency",
            "target_threshold": f"P50 < {targets.get('latency_p50_seconds', 2.0)}s, P95 < {targets.get('latency_p95_seconds', 4.0)}s",
            "measured_value": f"API-req P50={lat_req['p50_seconds']}s, P95={lat_req['p95_seconds']}s (Scenario P50={ov['p50_latency_seconds']}s, P95={ov['p95_latency_seconds']}s)",
            "sample_size": lat_req["sample_size"],
            "denominator": f"{lat_req['sample_size']} POST /api/chat API timings (queue/rate-limit wait excluded)",
            "verification_status": "MEASURED",
            "target_compliance": "PASS" if (lat_req["p50_pass_lt_2s"] and lat_req["p95_pass_lt_4s"]) else "FAIL",
            "blockers": "Measures API HTTP latency only; does not include browser UI render time.",
        },
        {
            "metric_name": "Language-wise Performance",
            "evaluation_method": "Separate English, Hindi and Hinglish evaluation",
            "target_threshold": f"Within {targets.get('language_parity_max_diff_pp', 5.0)} pp of English on each metric",
            "measured_value": ", ".join(f"{lr['language']}(n={lr['total_scenarios']}): [{lr['lower_bound_accuracy_pct']}%, {lr['upper_bound_accuracy_pct']}%]" for lr in res["language_rows"]),
            "sample_size": tot_n,
            "denominator": "English (450) vs Hindi (25) & Hinglish (25)",
            "verification_status": "PARTIALLY_MEASURED",
            "target_compliance": "NOT_MEASURABLE",
            "blockers": "All 25 Hindi & 25 Hinglish scenarios require bilingual human review under no-evaluator-LLM rule.",
        },
        {
            "metric_name": "Context Recall",
            "evaluation_method": "RAGAS Context Recall",
            "target_threshold": f"> {targets.get('ragas_context_recall_pct', 90.0)}%",
            "measured_value": "NOT_MEASURABLE",
            "sample_size": 0,
            "denominator": f"{tot_n} queries paired with actual retrieved_chunks",
            "verification_status": "NOT_MEASURABLE",
            "target_compliance": "NOT_MEASURABLE",
            "blockers": "Actual retrieved_chunks unavailable (0/500) AND RAGAS Context Recall requires an evaluator LLM (prohibited in Phase 7).",
        },
        {
            "metric_name": "Human Evaluation",
            "evaluation_method": "Human-rated answer quality and usefulness",
            "target_threshold": f"Mean rating >= {targets.get('human_evaluation_min_rating', 4.0)}/5",
            "measured_value": f"Quality={hum['mean_quality_rating']}/5, Usefulness={hum['mean_usefulness_rating']}/5" if hum["human_reviewed_scenarios"] else f"HUMAN_REVIEW_PENDING (0/{tot_n})",
            "sample_size": hum["human_reviewed_scenarios"],
            "denominator": f"{tot_n} human-reviewed scenarios",
            "verification_status": hum["status"],
            "target_compliance": "PENDING_HUMAN_EVALUATION" if hum["status"] == "HUMAN_REVIEW_PENDING" else ("PASS" if hum["mean_quality_rating"] >= 4.0 and hum["mean_usefulness_rating"] >= 4.0 else "FAIL"),
            "blockers": f"Requires genuine human quality/usefulness ratings in human_review_queue.csv ({hum['human_reviewed_scenarios']}/{tot_n} completed).",
        },
    ]


def write_phase7_artifacts(
    *,
    eval_root: Path,
    cfg: dict[str, Any],
    readiness_meta: dict[str, Any],
    collection_meta: dict[str, Any],
    eval_results: dict[str, Any],
    preserved_hashes_before: dict[str, dict[str, Any]],
    preserved_hashes_after: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    paths = dict(cfg.get("paths", {}) or {})
    out_dir = eval_root / str(paths.get("output_dir", "results/phase7_no_llm_judge"))
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = eval_root / str(paths.get("report_md", "reports/phase7_no_llm_judge_evaluation_report.md"))
    report_path.parent.mkdir(parents=True, exist_ok=True)

    targets = dict(cfg.get("targets", {}) or {})
    compliance_rows = _build_11_target_rows(eval_results, targets)

    # Split comparison table rows
    split_rows = [
        {"split": "smoke", **eval_results["by_split"]["smoke"]},
        {"split": "development", **eval_results["by_split"]["development"]},
        {"split": "held_out", **eval_results["by_split"]["held_out"]},
        {"split": "overall_500", **eval_results["overall"]},
    ]

    def _safe_write_csv(filename: str, rows: list[dict[str, Any]], fallback_cols: list[str]) -> None:
        cols = list(rows[0].keys()) if rows else fallback_cols
        _write_csv(out_dir / filename, cols, rows)

    _safe_write_csv("question_scores.csv", eval_results["question_rows"], ["question_id"])
    _safe_write_csv("claim_verification.csv", eval_results["claim_rows"], ["question_id", "claim_id"])
    _safe_write_csv("citation_verification.csv", eval_results["citation_rows"], ["question_id"])
    _safe_write_csv("completeness_details.csv", eval_results["completeness_rows"], ["question_id", "element_index"])
    _safe_write_csv("retrieval_metrics.csv", eval_results["retrieval_rows"], ["metric"])
    _safe_write_csv("refusal_escalation_metrics.csv", eval_results["refusal_rows"], ["question_id"])
    _safe_write_csv("language_metrics.csv", eval_results["language_rows"], ["language"])
    _safe_write_csv("category_metrics.csv", eval_results["category_rows"], ["primary_category"])
    _safe_write_csv("difficulty_metrics.csv", eval_results["difficulty_rows"], ["difficulty"])
    _safe_write_csv("split_metrics.csv", split_rows, ["split"])
    _safe_write_csv("target_compliance.csv", compliance_rows, ["metric_name"])
    _safe_write_csv("failed_questions_and_answers.csv", eval_results["failed_rows"], ["question_id"])
    _safe_write_csv("human_review_queue.csv", eval_results["human_rows"], ["question_id"])

    (out_dir / "latency_summary.json").write_text(
        json.dumps(eval_results["latency_summary"], indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    preserved_ok = preserved_hashes_before == preserved_hashes_after
    summary_obj = {
        "generated_at": utc_now_iso(),
        "evaluation_version": cfg.get("evaluation_version", "phase7-no-llm-judge-v1.0"),
        "evaluator_llm_guard": eval_results["evaluator_llm_guard"],
        "dataset_readiness": readiness_meta,
        "collection_metadata": collection_meta,
        "preserved_previous_artifacts": preserved_ok,
        "overall": eval_results["overall"],
        "by_split": eval_results["by_split"],
        "by_verification_status": eval_results["by_verification_status"],
        "multi_turn_summary": eval_results["multi_turn_summary"],
        "refusal_summary": eval_results["refusal_summary"],
        "latency_summary": eval_results["latency_summary"],
        "retrieval_summary": eval_results["retrieval_summary"],
        "human_summary": eval_results["human_summary"],
        "target_compliance": compliance_rows,
    }
    (out_dir / "evaluation_summary.json").write_text(
        json.dumps(summary_obj, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    # Report markdown
    ov = eval_results["overall"]
    lat = eval_results["latency_summary"]
    lines: list[str] = [
        "# AUreka Phase 7 — Complete 500-Scenario Evaluation Report (Zero Evaluator LLM)",
        "",
        f"- **Generated at**: `{summary_obj['generated_at']}`",
        f"- **Mode**: `no_evaluator_llm=true` (evaluator LLM calls=`{eval_results['evaluator_llm_guard']['evaluator_llm_calls']}`, evaluator cost=`$0.00`, cached LLM judge decisions reused=`0`)",
        f"- **Total Scenarios**: `{ov['total_scenarios']}` (`AUTO_PASS=248`, `NEEDS_REVIEW=252`, `human_verified={ov['human_verified_count']}`)",
        f"- **Total Chatbot API Requests (Turns)**: `{lat['api_attempt_accounting']['total_api_requests_first_pass']}` (`attempts_with_retries={lat['api_attempt_accounting']['total_api_attempts_including_retries']}`, `first_attempt_failures={lat['api_attempt_accounting']['first_attempt_failed_requests']}`)",
        f"- **Previous Artifacts Preserved (SHA-256)**: `{preserved_ok}`",
        "",
        "## 1. Official 11 Metric Categories & Target Compliance",
        "",
        "| Metric | Evaluation Method | Target | Measured Value | Sample | Denominator | Status | Compliance | Blockers |",
        "|---|---|---|---|---:|---|---|---|---|",
    ]
    for c in compliance_rows:
        lines.append(
            f"| {c['metric_name']} | {c['evaluation_method']} | {c['target_threshold']} | {c['measured_value']} | "
            f"{c['sample_size']} | {c['denominator']} | `{c['verification_status']}` | `{c['target_compliance']}` | {c['blockers']} |"
        )

    lines.extend(
        [
            "",
            "## 2. Split Comparison: Smoke (50) vs. Development (150) vs. Held-Out (300) vs. Overall (500)",
            "",
            "| Split | Scenarios | API Success (%) | Confirmed Correct | Unresolved Review | Lower Bound Acc (%) | Upper Bound Acc (%) | Abstention (%) | P50 Latency (s) | P95 Latency (s) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for sr in split_rows:
        lines.append(
            f"| {sr['split']} | {sr['total_scenarios']} | {sr['api_success_rate_pct']} | {sr['confirmed_successful']} | "
            f"{sr['human_review_required']} | {sr['lower_bound_accuracy_pct']} | {sr['upper_bound_accuracy_pct']} | "
            f"{sr['unexpected_abstention_rate_pct']} | {sr['p50_latency_seconds']} | {sr['p95_latency_seconds']} |"
        )

    lines.extend(
        [
            "",
            "## 3. Language-Wise Performance",
            "",
            "| Language | Sample | Lower Bound Acc (%) | Upper Bound Acc (%) | Element Completeness (%) | Refusal Bounds (%) | P50 Latency (s) | P95 Latency (s) |",
            "|---|---:|---:|---:|---:|---|---:|---:|",
        ]
    )
    for lr in eval_results["language_rows"]:
        ref_b = f"[{lr['refusal_escalation_lower_bound_pct']}%, {lr['refusal_escalation_upper_bound_pct']}%]" if lr.get("refusal_escalation_total") else "N/A"
        lines.append(
            f"| {lr['language']} | {lr['total_scenarios']} | {lr['lower_bound_accuracy_pct']} | {lr['upper_bound_accuracy_pct']} | "
            f"{lr['aggregate_element_completeness_pct']} | {ref_b} | {lr['p50_latency_seconds']} | {lr['p95_latency_seconds']} |"
        )

    report_path.write_text("\n".join(lines), encoding="utf-8")

    output_hashes = {
        p.name: sha256_file(p)
        for p in sorted(out_dir.iterdir())
        if p.is_file() and p.name != "evaluation_manifest.json"
    }
    output_hashes[report_path.name] = sha256_file(report_path)

    manifest = {
        "generated_at": utc_now_iso(),
        "evaluation_version": cfg.get("evaluation_version", "phase7-no-llm-judge-v1.0"),
        "evaluator_llm_calls": eval_results["evaluator_llm_guard"]["evaluator_llm_calls"],
        "evaluator_llm_cost_usd": eval_results["evaluator_llm_guard"]["evaluator_llm_cost_usd"],
        "preserved_previous_artifacts": preserved_ok,
        "preserved_hashes_before": preserved_hashes_before,
        "preserved_hashes_after": preserved_hashes_after,
        "output_hashes": output_hashes,
    }
    (out_dir / "evaluation_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return summary_obj
