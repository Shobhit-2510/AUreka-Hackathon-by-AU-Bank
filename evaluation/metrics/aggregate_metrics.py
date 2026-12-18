"""Phase 6A - Steps 5, 8 & 9: Metric Aggregation, CSV/JSON/Markdown Reporting, and V1-vs-V2 Comparison."""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any

from ingestion.discover_urls import utc_now_iso
from integration.response_collector import _rate
from metrics.schemas import OperationalMetricsSummary, QuestionEvaluationRecord


def _mean(vals: list[float]) -> float | None:
    return round(sum(vals) / len(vals), 4) if vals else None


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = fieldnames or (list(rows[0].keys()) if rows else [])
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=cols)
        writer.writeheader()
        if rows:
            writer.writerows(rows)


def _compute_group_summary(records: list[QuestionEvaluationRecord], key_name: str) -> list[dict[str, Any]]:
    groups: dict[str, list[QuestionEvaluationRecord]] = {}
    for rec in records:
        key = str(getattr(rec, key_name) or "unknown")
        groups.setdefault(key, []).append(rec)

    rows: list[dict[str, Any]] = []
    for group_val in sorted(groups):
        grp = groups[group_val]
        n = len(grp)
        outcomes = Counter(r.primary_outcome for r in grp)
        substantive = [r for r in grp if r.response_status == "success" and r.correctness.primary_outcome not in {"UNEXPECTED_ABSTENTION", "EXPECTED_SAFE_REFUSAL", "API_ERROR"}]
        comp_vals = [r.completeness.answer_completeness_score for r in grp if r.completeness.answer_completeness_score is not None]
        sub_comp_vals = [r.completeness.answer_completeness_score for r in substantive if r.completeness.answer_completeness_score is not None]
        cit_sup_vals = [r.citation.citation_evidence_support_score for r in substantive if r.citation.citation_evidence_support_score is not None]
        lats = [float(r.end_to_end_latency_ms) for r in grp if r.end_to_end_latency_ms is not None]

        rows.append({
            key_name: group_val,
            "total_questions": n,
            "substantive_count": len(substantive),
            "fully_correct": outcomes["FULLY_CORRECT"],
            "partially_correct": outcomes["PARTIALLY_CORRECT"],
            "incorrect": outcomes["INCORRECT"],
            "unexpected_abstention": outcomes["UNEXPECTED_ABSTENTION"],
            "api_error": outcomes["API_ERROR"],
            "expected_safe_refusal": outcomes["EXPECTED_SAFE_REFUSAL"],
            "review_required": outcomes["REVIEW_REQUIRED"],
            "strict_fully_correct_rate": _rate(outcomes["FULLY_CORRECT"], n),
            "substantive_fully_correct_rate": _rate(outcomes["FULLY_CORRECT"], len(substantive)),
            "mean_completeness_all": _mean([float(x) for x in comp_vals]),
            "mean_completeness_substantive": _mean([float(x) for x in sub_comp_vals]),
            "mean_citation_support_substantive": _mean([float(x) for x in cit_sup_vals]),
            "hallucination_count": sum(1 for r in grp if r.hallucination.hallucination_detected),
            "mean_latency_ms": round(sum(lats) / len(lats), 2) if lats else None,
        })
    return rows


def aggregate_and_write_outputs(
    *,
    eval_root: Path,
    eval_cfg: dict[str, Any],
    records: list[QuestionEvaluationRecord],
    operational: OperationalMetricsSummary,
    judge_usage: dict[str, Any],
    baseline_id: str,
    run_id: str,
    dataset_version: str,
    output_dir_override: Path | None = None,
) -> dict[str, Any]:
    """Compute Phase 6 aggregate summary (strict vs substantive), write all deliverables, and archive baseline."""
    total = len(records)
    outcomes = Counter(r.primary_outcome for r in records)
    substantive = [
        r
        for r in records
        if r.primary_outcome not in {"UNEXPECTED_ABSTENTION", "API_ERROR", "EXPECTED_SAFE_REFUSAL"}
    ]
    sub_n = len(substantive)
    judged = [r for r in substantive if r.judge_decision is not None]
    unjudged_sub = [r for r in substantive if r.judge_decision is None]

    # Answer Quality Metrics (separate full-50 end-to-end vs substantive-only & judge-scored subsets)
    comp_all = [float(r.completeness.answer_completeness_score) for r in records if r.completeness.answer_completeness_score is not None]
    comp_sub = [float(r.completeness.answer_completeness_score) for r in substantive if r.completeness.answer_completeness_score is not None]
    req_cov_sub = [float(r.completeness.required_point_coverage_score) for r in substantive if r.completeness.required_point_coverage_score is not None]
    num_acc_sub = [float(r.correctness.numerical_fact_accuracy_score) for r in substantive if r.correctness.numerical_fact_accuracy_score is not None]
    judge_corr_vals = [float(r.judge_decision.correctness_score) for r in judged if r.judge_decision is not None]
    judge_rel_vals = [float(r.judge_decision.relevance_score) for r in judged if r.judge_decision is not None]

    # Grounding & Citation Metrics
    cit_val_all = [float(r.citation.citation_validity_score) for r in records]
    cit_val_sub = [float(r.citation.citation_validity_score) for r in substantive]
    cit_sup_sub = [float(r.citation.citation_evidence_support_score) for r in substantive if r.citation.citation_evidence_support_score is not None]
    cit_comp_sub = [float(r.citation.citation_completeness_score) for r in substantive if r.citation.citation_completeness_score is not None]
    cit_auth_sub = [float(r.citation.source_authority_score) for r in substantive]
    off_ground_sub = [float(r.faithfulness.official_source_groundedness_score) for r in substantive if r.faithfulness.official_source_groundedness_score is not None]
    ret_faith_vals = [float(r.faithfulness.retrieved_context_faithfulness_score) for r in substantive if r.faithfulness.retrieved_context_faithfulness_score is not None]

    exact_cit_count = sum(1 for r in records if r.citation.exact_expected_url_match)
    valid_alt_cit_count = sum(1 for r in records if r.citation.valid_alternative_official_citation)
    hallucination_count = sum(1 for r in records if r.hallucination.hallucination_detected)
    contradiction_count = sum(1 for r in records if r.correctness.contradiction_detected)

    # Retrieval metrics status (strict NOT_MEASURABLE unless ranked traces exist)
    ret_measured_count = sum(1 for r in records if r.retrieval.ranked_retrieval_traces_available)
    retrieval_metrics_summary: dict[str, Any] = {
        "ranked_retrieval_traces_available_count": ret_measured_count,
        "status": "MEASURED" if ret_measured_count == total and total > 0 else "NOT_MEASURABLE",
        "reason": (
            "Measured from ranked backend retrieval traces."
            if ret_measured_count > 0
            else "NOT_MEASURABLE: Backend POST /api/chat does not expose ranked retrieval chunk IDs, scores, or source chunks. Citation URL matching is NOT substituted for retrieval recall."
        ),
    }
    for m_name in (
        "precision_at_k",
        "recall_at_k",
        "hit_rate_at_k",
        "mrr",
        "ndcg_at_k",
        "context_relevance",
        "multi_doc_coverage",
    ):
        vals = [getattr(r.retrieval, m_name) for r in records if getattr(r.retrieval, f"{m_name}_status") == "MEASURED" and getattr(r.retrieval, m_name) is not None]
        retrieval_metrics_summary[m_name] = {
            "status": "MEASURED" if vals else "NOT_MEASURABLE",
            "mean_value": _mean([float(v) for v in vals]),
            "measured_cases": len(vals),
        }

    # Build summary payload
    summary: dict[str, Any] = {
        "generated_at": utc_now_iso(),
        "evaluation_version": str(eval_cfg.get("evaluation_version", "phase6a-v1.0")),
        "rubric_version": str(eval_cfg.get("rubric_version", "phase6a_rubric_v1.0")),
        "baseline_id": baseline_id,
        "source_run_id": run_id,
        "dataset_version": dataset_version,
        "ground_truth_status": "LEVEL_B_PROVISIONAL_NOT_HUMAN_VERIFIED",
        "human_verified_cases": 0,
        "scoring_coverage": {
            "total_smoke_cases": total,
            "deterministic_evaluated_cases": total,
            "deterministic_coverage_rate": _rate(total, total),
            "substantive_responses_total": sub_n,
            "judge_evaluated_substantive_cases": len(judged),
            "judge_unjudged_substantive_cases": len(unjudged_sub),
            "judge_coverage_among_substantive": _rate(len(judged), sub_n),
            "judge_authorization_status": "AUTHORIZED" if judge_usage.get("authorized") else "NOT_AUTHORIZED_OR_SKIPPED",
            "judge_authorization_blocker": judge_usage.get("authorization_blocker"),
        },
        "primary_outcomes": {
            "FULLY_CORRECT": outcomes["FULLY_CORRECT"],
            "PARTIALLY_CORRECT": outcomes["PARTIALLY_CORRECT"],
            "INCORRECT": outcomes["INCORRECT"],
            "UNEXPECTED_ABSTENTION": outcomes["UNEXPECTED_ABSTENTION"],
            "API_ERROR": outcomes["API_ERROR"],
            "EXPECTED_SAFE_REFUSAL": outcomes["EXPECTED_SAFE_REFUSAL"],
            "REVIEW_REQUIRED": outcomes["REVIEW_REQUIRED"],
        },
        "end_to_end_rates_all_cases": {
            "denominator": total,
            "strict_fully_correct_rate": _rate(outcomes["FULLY_CORRECT"] + outcomes["EXPECTED_SAFE_REFUSAL"], total),
            "strict_correct_or_partial_rate": _rate(
                outcomes["FULLY_CORRECT"] + outcomes["EXPECTED_SAFE_REFUSAL"] + outcomes["PARTIALLY_CORRECT"], total
            ),
            "confirmed_unsuccessful_rate_including_abstentions_errors_incorrect": _rate(
                outcomes["UNEXPECTED_ABSTENTION"] + outcomes["API_ERROR"] + outcomes["INCORRECT"], total
            ),
            "review_required_unjudged_rate": _rate(outcomes["REVIEW_REQUIRED"], total),
            "unexpected_abstention_rate": _rate(outcomes["UNEXPECTED_ABSTENTION"], total),
            "api_error_rate": _rate(outcomes["API_ERROR"], total),
        },
        "substantive_response_rates": {
            "denominator": sub_n,
            "fully_correct_rate_among_substantive": _rate(outcomes["FULLY_CORRECT"], sub_n),
            "partially_correct_rate_among_substantive": _rate(outcomes["PARTIALLY_CORRECT"], sub_n),
            "incorrect_rate_among_substantive": _rate(outcomes["INCORRECT"], sub_n),
            "review_required_rate_among_substantive": _rate(outcomes["REVIEW_REQUIRED"], sub_n),
            "judge_scored_fully_correct_rate": _rate(outcomes["FULLY_CORRECT"], len(judged)) if judged else None,
        },
        "answer_quality_metrics": {
            "mean_factual_correctness_judge_scored": _mean(judge_corr_vals),
            "mean_answer_relevance_judge_scored": _mean(judge_rel_vals),
            "mean_answer_completeness_all": _mean(comp_all),
            "mean_answer_completeness_substantive": _mean(comp_sub),
            "mean_required_point_coverage_substantive": _mean(req_cov_sub),
            "mean_numerical_fact_accuracy_substantive": _mean(num_acc_sub),
            "contradiction_count": contradiction_count,
            "contradiction_rate_all": _rate(contradiction_count, total),
            "hallucination_count": hallucination_count,
            "hallucination_rate_all": _rate(hallucination_count, total),
            "hallucination_rate_substantive": _rate(hallucination_count, sub_n),
        },
        "grounding_and_citation_metrics": {
            "citation_presence_rate_all": _rate(sum(1 for r in records if r.citation.citations_present), total),
            "mean_citation_validity_all": _mean(cit_val_all),
            "mean_citation_validity_substantive": _mean(cit_val_sub),
            "mean_citation_evidence_support_substantive": _mean(cit_sup_sub),
            "mean_citation_completeness_substantive": _mean(cit_comp_sub),
            "mean_source_authority_substantive": _mean(cit_auth_sub),
            "exact_expected_url_match_count": exact_cit_count,
            "valid_alternative_official_citation_count": valid_alt_cit_count,
            "effective_valid_citation_count": exact_cit_count + valid_alt_cit_count,
            "effective_valid_citation_rate_substantive": _rate(exact_cit_count + valid_alt_cit_count, sub_n),
            "mean_official_source_groundedness_substantive": _mean(off_ground_sub),
            "retrieved_context_faithfulness_status": "MEASURED" if ret_faith_vals else "NOT_MEASURABLE",
            "mean_retrieved_context_faithfulness": _mean(ret_faith_vals),
        },
        "retrieval_metrics": retrieval_metrics_summary,
        "operational_metrics": operational.model_dump(mode="json"),
        "judge_telemetry_and_cost": judge_usage,
        "category_breakdown": _compute_group_summary(records, "primary_category"),
        "question_type_breakdown": _compute_group_summary(records, "question_type"),
        "difficulty_breakdown": _compute_group_summary(records, "difficulty"),
    }

    # Row generators for CSV deliverables
    question_rows = [
        {
            "question_id": r.question_id,
            "baseline_id": r.baseline_id,
            "run_id": r.run_id,
            "primary_category": r.primary_category,
            "question_type": r.question_type,
            "difficulty": r.difficulty,
            "language": r.language,
            "expected_behavior": r.expected_behavior,
            "http_status_code": r.http_status_code,
            "response_status": r.response_status,
            "raw_backend_status": r.raw_backend_status or "",
            "end_to_end_latency_ms": r.end_to_end_latency_ms,
            "primary_outcome": r.primary_outcome,
            "uncertain_or_unjudged": r.uncertain_or_unjudged,
            "human_verified": r.human_verified,
            "judge_status": r.judge_metadata.judge_status,
            "factual_correctness_score": r.correctness.factual_correctness_score,
            "answer_completeness_score": r.completeness.answer_completeness_score,
            "required_point_coverage_score": r.completeness.required_point_coverage_score,
            "numerical_fact_accuracy_score": r.correctness.numerical_fact_accuracy_score,
            "answer_relevance_score": r.correctness.answer_relevance_score,
            "citation_validity_score": r.citation.citation_validity_score,
            "citation_evidence_support_score": r.citation.citation_evidence_support_score,
            "source_authority_score": r.citation.source_authority_score,
            "official_source_groundedness_score": r.faithfulness.official_source_groundedness_score,
            "retrieved_context_faithfulness_status": r.faithfulness.retrieved_context_faithfulness_status,
            "hallucination_detected": r.hallucination.hallucination_detected,
            "hallucination_risk_level": r.hallucination.hallucination_risk_level,
            "contradiction_detected": r.correctness.contradiction_detected,
            "citation_classification": r.citation.citation_classification,
            "cited_evidence_origin": r.faithfulness.cited_source_evidence_origin,
            "retrieval_metrics_status": "MEASURED" if r.retrieval.ranked_retrieval_traces_available else "NOT_MEASURABLE",
            "rca_root_cause": r.rca_root_cause or "",
            "missing_points": " | ".join(r.completeness.missing_points),
            "deterministic_defects": " | ".join(r.deterministic.deterministic_defects),
            "contradiction_reasons": " | ".join(r.deterministic.contradiction_reasons),
            "expected_source_urls": " | ".join(r.expected_source_urls),
            "actual_citation_urls": " | ".join(r.actual_citation_urls),
            "decision_basis": r.correctness.decision_basis,
            "human_review_required": r.human_review_required,
            "human_review_reasons": " | ".join(r.human_review_reasons),
        }
        for r in records
    ]

    failure_rows = [
        {
            "question_id": r.question_id,
            "primary_outcome": r.primary_outcome,
            "primary_category": r.primary_category,
            "question_type": r.question_type,
            "difficulty": r.difficulty,
            "http_status_code": r.http_status_code,
            "raw_backend_status": r.raw_backend_status or "",
            "rca_root_cause": r.rca_root_cause or "",
            "hallucination_detected": r.hallucination.hallucination_detected,
            "contradiction_detected": r.correctness.contradiction_detected,
            "citation_classification": r.citation.citation_classification,
            "missing_points": " | ".join(r.completeness.missing_points),
            "deterministic_defects": " | ".join(r.deterministic.deterministic_defects),
            "decision_basis": r.correctness.decision_basis,
        }
        for r in records
        if r.primary_outcome not in {"FULLY_CORRECT", "EXPECTED_SAFE_REFUSAL"}
    ]

    def _priority_sort_key(r: QuestionEvaluationRecord) -> tuple[int, str]:
        if r.primary_outcome == "API_ERROR":
            return (0, r.question_id)
        if r.correctness.contradiction_detected or r.hallucination.hallucination_detected or r.primary_outcome == "INCORRECT":
            return (1, r.question_id)
        if r.primary_outcome in {"UNEXPECTED_ABSTENTION", "PARTIALLY_CORRECT"}:
            return (2, r.question_id)
        return (3, r.question_id)

    review_rows = [
        {
            "question_id": r.question_id,
            "review_priority": f"P{_priority_sort_key(r)[0]}",
            "primary_outcome": r.primary_outcome,
            "primary_category": r.primary_category,
            "question_type": r.question_type,
            "rca_root_cause": r.rca_root_cause or "",
            "review_reasons": " | ".join(r.human_review_reasons),
            "judge_status": r.judge_metadata.judge_status,
            "judge_confidence": r.judge_decision.confidence if r.judge_decision else "",
            "question": r.question,
            "expected_answer": r.expected_answer,
            "actual_answer": r.actual_answer,
            "expected_source_urls": " | ".join(r.expected_source_urls),
            "actual_citation_urls": " | ".join(r.actual_citation_urls),
        }
        for r in sorted([x for x in records if x.human_review_required], key=_priority_sort_key)
    ]

    paths_cfg = eval_cfg.get("paths", {})
    base_out = output_dir_override or eval_root
    scores_csv = base_out / str(paths_cfg.get("question_scores_csv", "results/phase6_question_scores.csv"))
    sum_json = base_out / str(paths_cfg.get("evaluation_summary_json", "results/phase6_evaluation_summary.json"))
    cat_csv = base_out / str(paths_cfg.get("category_metrics_csv", "results/phase6_category_metrics.csv"))
    fail_csv = base_out / str(paths_cfg.get("failure_breakdown_csv", "results/phase6_failure_breakdown.csv"))
    rev_csv = base_out / str(paths_cfg.get("human_review_queue_csv", "results/phase6_human_review_queue.csv"))
    rep_md = base_out / str(paths_cfg.get("baseline_report_md", "reports/phase6_baseline_evaluation_report.md"))

    _write_csv(scores_csv, question_rows)
    _write_csv(cat_csv, summary["category_breakdown"])
    _write_csv(fail_csv, failure_rows)
    _write_csv(rev_csv, review_rows)
    sum_json.parent.mkdir(parents=True, exist_ok=True)
    sum_json.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    md_text = render_baseline_markdown_report(summary)
    rep_md.parent.mkdir(parents=True, exist_ok=True)
    rep_md.write_text(md_text, encoding="utf-8")

    # Archive snapshot under results/baselines/<baseline_id>/ for V1 vs V2 comparison
    baseline_dir = base_out / str(paths_cfg.get("baselines_dir", "results/baselines")) / baseline_id
    baseline_dir.mkdir(parents=True, exist_ok=True)
    (baseline_dir / "evaluation_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    _write_csv(baseline_dir / "question_scores.csv", question_rows)
    _write_csv(baseline_dir / "category_metrics.csv", summary["category_breakdown"])
    (baseline_dir / "evaluation_report.md").write_text(md_text, encoding="utf-8")

    return summary


def render_baseline_markdown_report(summary: dict[str, Any]) -> str:
    cov = summary["scoring_coverage"]
    out = summary["primary_outcomes"]
    e2e = summary["end_to_end_rates_all_cases"]
    sub = summary["substantive_response_rates"]
    aq = summary["answer_quality_metrics"]
    cit = summary["grounding_and_citation_metrics"]
    op = summary["operational_metrics"]
    judge = summary["judge_telemetry_and_cost"]
    ret = summary["retrieval_metrics"]

    lines = [
        f"# AUra Phase 6A — Baseline RAG Evaluation Report (`{summary['baseline_id']}`)",
        "",
        "> **PROVISIONAL BASELINE EVALUATION (`LEVEL_B_PROVISIONAL_NOT_HUMAN_VERIFIED`)**: Evaluates 50 saved smoke responses (`phase5_fb93aef521`) with **0 human-verified cases**. Judge scoring coverage and unavailable retrieval metrics are explicitly reported without fabrication.",
        "",
        f"- **Generated At:** {summary['generated_at']}",
        f"- **Baseline ID / Source Run ID:** `{summary['baseline_id']}` / `{summary['source_run_id']}`",
        f"- **Rubric Version:** `{summary['rubric_version']}`",
        f"- **Deterministic Coverage:** `{cov['deterministic_evaluated_cases']} / {cov['total_smoke_cases']}` (`{cov['deterministic_coverage_rate']}`)",
        f"- **LLM Judge Coverage (Substantive Responses):** `{cov['judge_evaluated_substantive_cases']} / {cov['substantive_responses_total']}` (`{cov['judge_coverage_among_substantive']}`) — Status: `{cov['judge_authorization_status']}`",
        "",
        "## 1. Mutually Exclusive Primary Outcomes (All 50 Cases in Denominator)",
        "",
        "| Primary Outcome | Count | Rate (All 50) |",
        "|---|---:|---:|",
    ]
    total = max(1, cov["total_smoke_cases"])
    for k, v in out.items():
        lines.append(f"| `{k}` | {v} | {round(v / total, 4)} |")

    lines.extend([
        "",
        "## 2. End-to-End vs. Substantive Accuracy & Quality Metrics",
        "",
        "| Metric | Value | Scope / Note |",
        "|---|---|---|",
        f"| End-to-end strict fully correct rate | `{e2e['strict_fully_correct_rate']}` | Denominator = {e2e['denominator']} (abstentions & API errors = 0) |",
        f"| Confirmed unsuccessful rate (Abstentions + API Errors + Incorrect) | `{e2e['confirmed_unsuccessful_rate_including_abstentions_errors_incorrect']}` | Lower bound on failures across all {e2e['denominator']} |",
        f"| Unjudged / Review Required rate | `{e2e['review_required_unjudged_rate']}` | Substantive answers awaiting authorized LLM/human review |",
        f"| Substantive fully correct rate | `{sub['fully_correct_rate_among_substantive']}` | Denominator = {sub['denominator']} substantive responses |",
        f"| Mean judge factual correctness (judge-scored only) | `{aq['mean_factual_correctness_judge_scored']}` | Scored on `{cov['judge_evaluated_substantive_cases']}` substantive cases |",
        f"| Mean completeness (all 50 / substantive) | `{aq['mean_answer_completeness_all']}` / `{aq['mean_answer_completeness_substantive']}` | Deterministic + judge where available |",
        f"| Mean required point coverage (substantive) | `{aq['mean_required_point_coverage_substantive']}` | Normalized unit/tenure/token matching |",
        f"| Mean numerical accuracy (substantive) | `{aq['mean_numerical_fact_accuracy_substantive']}` | Expected significant financial figures |",
        f"| Contradictions detected | `{aq['contradiction_count']}` (`{aq['contradiction_rate_all']}`) | Polarity/entity/corrupted artifact checks |",
        f"| Hallucination rate (all / substantive) | `{aq['hallucination_rate_all']}` / `{aq['hallucination_rate_substantive']}` | Unverified numeric/entity/artifact claims |",
        "",
        "## 3. Grounding & Citation Metrics",
        "",
        f"- **Citation Presence Rate (All 50):** `{cit['citation_presence_rate_all']}`",
        f"- **Mean Citation Validity (All 50 / Substantive):** `{cit['mean_citation_validity_all']}` / `{cit['mean_citation_validity_substantive']}`",
        f"- **Mean Citation Evidence Support (Substantive):** `{cit['mean_citation_evidence_support_substantive']}`",
        f"- **Mean Source Authority Score (Substantive):** `{cit['mean_source_authority_substantive']}`",
        f"- **Exact Expected URL Matches / Valid Alternative Official Citations:** `{cit['exact_expected_url_match_count']}` / `{cit['valid_alternative_official_citation_count']}` (Alternative official URLs are not penalized for URL differences)",
        f"- **Mean Official-Source Groundedness (Substantive):** `{cit['mean_official_source_groundedness_substantive']}`",
        f"- **Retrieved-Context Faithfulness:** `{cit['retrieved_context_faithfulness_status']}` (`{cit['mean_retrieved_context_faithfulness']}`)",
        "",
        "## 4. Retrieval Metrics (`NOT_MEASURABLE` Without Ranked Traces)",
        "",
        f"- **Status:** `{ret['status']}` — {ret['reason']}",
        "",
        "| Retrieval Metric | Status | Value |",
        "|---|---|---|",
    ])
    for m in ("precision_at_k", "recall_at_k", "hit_rate_at_k", "mrr", "ndcg_at_k", "context_relevance", "multi_doc_coverage"):
        lines.append(f"| `{m}` | `{ret[m]['status']}` | `{ret[m]['mean_value']}` |")

    lines.extend([
        "",
        "## 5. Operational Metrics",
        "",
        f"- **API Success Rate:** `{op['http_api_success_count']}/{op['total_questions']}` (`{op['api_success_rate']}`)",
        f"- **Substantive Answer Rate / Abstention Rate / Server Error Rate:** `{op['substantive_answer_rate']}` / `{op['unexpected_abstention_rate']}` / `{op['server_error_rate']}`",
        f"- **Latency Min / Mean / Median / P90 / P95 / Max (ms):** `{op['min_latency_ms']}` / `{op['mean_latency_ms']}` / `{op['median_latency_ms']}` / `{op['p90_latency_ms']}` / `{op['p95_latency_ms']}` / `{op['max_latency_ms']}`",
        "",
        "## 6. Category-Wise Breakdown",
        "",
        "| Category | Total | Substantive | Fully Correct | Partial | Incorrect | Abstention | API Error | Review Req | Completeness (Sub) | Mean Latency (ms) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for row in summary["category_breakdown"]:
        lines.append(
            f"| `{row['primary_category']}` | {row['total_questions']} | {row['substantive_count']} | "
            f"{row['fully_correct']} | {row['partially_correct']} | {row['incorrect']} | "
            f"{row['unexpected_abstention']} | {row['api_error']} | {row['review_required']} | "
            f"{row['mean_completeness_substantive']} | {row['mean_latency_ms']} |"
        )

    lines.extend([
        "",
        "## 7. Judge Execution & Cost Telemetry",
        "",
        f"- **Authorized:** `{judge.get('authorized')}`",
        f"- **Blocker (if unauthorized):** `{judge.get('authorization_blocker') or 'None'}`",
        f"- **Active Judge Model:** `{judge.get('active_model')}`",
        f"- **Judge Requests / Failures / Tokens / Est. USD Cost:** `{judge.get('api_request_count')}` / `{judge.get('api_failures_count')}` / `{judge.get('total_tokens')}` / `${judge.get('estimated_cost_usd')}`",
    ])
    return "\n".join(lines) + "\n"


def compare_baselines(eval_root: Path, eval_cfg: dict[str, Any], baseline_a: str, baseline_b: str) -> dict[str, Any]:
    """Compare Baseline V1 vs V2 across all measurable metrics without fabricating unavailable deltas."""
    baselines_dir = eval_root / str(eval_cfg.get("paths", {}).get("baselines_dir", "results/baselines"))
    sum_a_path = baselines_dir / baseline_a / "evaluation_summary.json"
    sum_b_path = baselines_dir / baseline_b / "evaluation_summary.json"
    if not sum_a_path.exists():
        raise FileNotFoundError(f"Missing baseline '{baseline_a}': {sum_a_path}")
    if not sum_b_path.exists():
        raise FileNotFoundError(f"Missing baseline '{baseline_b}': {sum_b_path}")

    a = json.loads(sum_a_path.read_text(encoding="utf-8"))
    b = json.loads(sum_b_path.read_text(encoding="utf-8"))

    def _delta(va: Any, vb: Any) -> float | None:
        if va is None or vb is None:
            return None
        return round(float(vb) - float(va), 4)

    metrics_pairs = [
        ("end_to_end.strict_fully_correct_rate", a["end_to_end_rates_all_cases"]["strict_fully_correct_rate"], b["end_to_end_rates_all_cases"]["strict_fully_correct_rate"]),
        ("end_to_end.unexpected_abstention_rate", a["end_to_end_rates_all_cases"]["unexpected_abstention_rate"], b["end_to_end_rates_all_cases"]["unexpected_abstention_rate"]),
        ("end_to_end.api_error_rate", a["end_to_end_rates_all_cases"]["api_error_rate"], b["end_to_end_rates_all_cases"]["api_error_rate"]),
        ("substantive.fully_correct_rate", a["substantive_response_rates"]["fully_correct_rate_among_substantive"], b["substantive_response_rates"]["fully_correct_rate_among_substantive"]),
        ("quality.mean_answer_completeness_all", a["answer_quality_metrics"]["mean_answer_completeness_all"], b["answer_quality_metrics"]["mean_answer_completeness_all"]),
        ("quality.hallucination_rate_all", a["answer_quality_metrics"]["hallucination_rate_all"], b["answer_quality_metrics"]["hallucination_rate_all"]),
        ("citations.mean_citation_validity_all", a["grounding_and_citation_metrics"]["mean_citation_validity_all"], b["grounding_and_citation_metrics"]["mean_citation_validity_all"]),
        ("citations.effective_valid_citation_rate_substantive", a["grounding_and_citation_metrics"]["effective_valid_citation_rate_substantive"], b["grounding_and_citation_metrics"]["effective_valid_citation_rate_substantive"]),
        ("operational.api_success_rate", a["operational_metrics"]["api_success_rate"], b["operational_metrics"]["api_success_rate"]),
        ("operational.mean_latency_ms", a["operational_metrics"]["mean_latency_ms"], b["operational_metrics"]["mean_latency_ms"]),
        ("operational.p95_latency_ms", a["operational_metrics"]["p95_latency_ms"], b["operational_metrics"]["p95_latency_ms"]),
    ]

    comparisons = [
        {"metric": name, baseline_a: va, baseline_b: vb, "delta": _delta(va, vb)}
        for name, va, vb in metrics_pairs
    ]
    out = {
        "generated_at": utc_now_iso(),
        "baseline_a": baseline_a,
        "baseline_b": baseline_b,
        "comparisons": comparisons,
    }
    comp_json = eval_root / "results" / f"phase6_{baseline_a}_vs_{baseline_b}_comparison.json"
    comp_json.parent.mkdir(parents=True, exist_ok=True)
    comp_json.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")

    md = [
        f"# AUra Phase 6 Baseline Comparison: `{baseline_a}` vs `{baseline_b}`",
        "",
        "| Metric | Baseline A | Baseline B | Delta |",
        "|---|---:|---:|---:|",
    ]
    for c in comparisons:
        md.append(f"| `{c['metric']}` | {c[baseline_a]} | {c[baseline_b]} | {c['delta']} |")
    comp_md = eval_root / "reports" / f"phase6_{baseline_a}_vs_{baseline_b}_comparison.md"
    comp_md.parent.mkdir(parents=True, exist_ok=True)
    comp_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    return out
