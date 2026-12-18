"""Phase 6B — Evaluation Pipeline Orchestrator, Target Compliance Table, and Artifacts."""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any

from ingestion.discover_urls import utc_now_iso
from metrics.evaluator import _load_source_snapshots, _resolve_cited_evidence
from metrics.phase6b.citation_source_accuracy import (
    aggregate_citation_source_accuracy,
    summarize_question_citations,
)
from metrics.phase6b.claim_extraction import extract_atomic_factual_claims
from metrics.phase6b.claim_verification import Phase6BClaimJudge, verify_case_claims
from metrics.phase6b.completeness import aggregate_completeness, compute_phase6b_completeness
from metrics.phase6b.correctness import (
    aggregate_answer_correctness,
    classify_phase6b_correctness,
)
from metrics.phase6b.human_evaluation import (
    aggregate_human_evaluation,
    build_human_review_worksheet,
)
from metrics.phase6b.language_performance import (
    aggregate_language_performance,
    canonicalize_language,
)
from metrics.phase6b.latency import compute_latency_summary
from metrics.phase6b.ragas_metrics import evaluate_ragas_metrics
from metrics.phase6b.readiness import (
    compute_sha256,
    run_stage_a_readiness,
    snapshot_file_hashes,
)
from metrics.phase6b.refusal_escalation import evaluate_refusal_and_escalation
from metrics.phase6b.retrieval_relevance import aggregate_retrieval_relevance
from metrics.phase6b.schemas import TargetComplianceRow, VerifiedClaimRecord
from metrics.phase6b.unsupported_claim_rate import aggregate_unsupported_claim_rate
from verification.verify_benchmark import load_jsonl


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fieldnames})


def _category_breakdown(question_records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cats = sorted({str(r["primary_category"]) for r in question_records})
    out: list[dict[str, Any]] = []
    for cat in cats:
        sub = [r for r in question_records if str(r["primary_category"]) == cat]
        n = len(sub)
        fully = sum(1 for r in sub if r["primary_outcome"] == "FULLY_CORRECT")
        part = sum(1 for r in sub if r["primary_outcome"] == "PARTIALLY_CORRECT")
        inc = sum(1 for r in sub if r["primary_outcome"] == "INCORRECT")
        abst = sum(1 for r in sub if r["primary_outcome"] == "UNEXPECTED_ABSTENTION")
        err = sum(1 for r in sub if r["primary_outcome"] == "API_ERROR")
        rev = sum(1 for r in sub if r["primary_outcome"] == "REVIEW_REQUIRED")
        comp_mean = round(sum(float(r["completeness_pct"]) for r in sub) / n, 2) if n else 0.0
        tot_claims = sum(int(r["total_factual_claims"]) for r in sub)
        cit_sup = sum(int(r["citation_supported_claims"]) for r in sub)
        cit_unv = sum(int(r["citation_unverifiable_claims"]) for r in sub)
        off_bad = sum(int(r["official_unsupported_claims"]) + int(r["official_contradicted_claims"]) for r in sub)
        off_unv = sum(int(r["official_unverifiable_claims"]) for r in sub)
        lats = [float(r["end_to_end_latency_seconds"]) for r in sub if r.get("end_to_end_latency_seconds") is not None]
        out.append(
            {
                "primary_category": cat,
                "total_questions": n,
                "fully_correct": fully,
                "partially_correct": part,
                "incorrect": inc,
                "unexpected_abstention": abst,
                "api_error": err,
                "review_required": rev,
                "provisional_strict_correctness_pct": round((fully / n) * 100.0, 2) if n else 0.0,
                "mean_completeness_pct": comp_mean,
                "total_factual_claims": tot_claims,
                "citation_source_accuracy_pct": round((cit_sup / tot_claims) * 100.0, 2) if (tot_claims and cit_unv == 0) else None,
                "unsupported_claim_rate_pct": round((off_bad / tot_claims) * 100.0, 2) if (tot_claims and off_unv == 0) else None,
                "mean_latency_seconds": round(sum(lats) / len(lats), 3) if lats else None,
            }
        )
    return out


def _build_target_compliance_rows(
    *,
    total_cases: int,
    correctness_agg: dict[str, Any],
    citation_agg: dict[str, Any],
    retrieval_agg: dict[str, Any],
    completeness_agg: dict[str, Any],
    ragas_agg: dict[str, Any],
    unsupported_agg: dict[str, Any],
    refusal_agg: dict[str, Any],
    latency_agg: dict[str, Any],
    language_agg: dict[str, Any],
    human_agg: dict[str, Any],
) -> list[dict[str, Any]]:
    sub_n = int(correctness_agg["substantive_questions"])
    tot_claims = int(citation_agg["total_factual_claims"])
    p50_s = latency_agg.get("p50_latency_seconds")
    p95_s = latency_agg.get("p95_latency_seconds")
    lang_cov_str = ", ".join(f"{r['language']}={r['sample_size']}" for r in language_agg["rows"])
    adv_n = int(refusal_agg["adversarial_test_cases"])
    sup_diag_n = len(refusal_agg.get("support_escalation_diagnostic_cases") or [])
    cited_ev_ok = int(citation_agg.get("claims_with_cited_evidence", 0))
    ret_missing_n = total_cases - int(retrieval_agg["measured_cases"])

    rows = [
        TargetComplianceRow(
            metric_name="Answer Correctness",
            evaluation_method="Human evaluation against verified reference answers",
            target_threshold=">95%",
            measured_value=f"AUTOMATED_PROVISIONAL: {correctness_agg['provisional_automated_strict_correctness_pct']}% ({correctness_agg['outcome_counts']['FULLY_CORRECT']}/{total_cases}); Human: N/A",
            numeric_value=None,
            sample_size=total_cases,
            denominator=f"{total_cases} smoke questions (human-verified=0)",
            evidence_coverage=f"0/{total_cases} human-verified; {total_cases}/{total_cases} Level B provisional",
            evaluation_status="HUMAN_REVIEW_PENDING",
            target_compliance="PENDING_HUMAN_EVALUATION",
            remaining_blockers="Requires human-verified reference answers (Level A) and genuine human correctness evaluation.",
        ),
        TargetComplianceRow(
            metric_name="Citation & Source Accuracy",
            evaluation_method="Claim-to-source verification",
            target_threshold=">95%",
            measured_value=(
                f"{citation_agg['citation_source_accuracy_pct']}% ({citation_agg['supported_claim_count']}/{tot_claims} claims)"
                if citation_agg["citation_source_accuracy_pct"] is not None
                else f"UNMEASURED ({citation_agg['unverifiable_claim_count']}/{tot_claims} unverifiable)"
            ),
            numeric_value=citation_agg["citation_source_accuracy_pct"],
            sample_size=sub_n,
            denominator=f"{tot_claims} factual claims across {sub_n} substantive answers",
            evidence_coverage=f"{cited_ev_ok}/{tot_claims} claims with local cited snapshot; {citation_agg['unverifiable_claim_count']}/{tot_claims} unverifiable",
            evaluation_status=citation_agg["evaluation_status"],
            target_compliance=citation_agg["target_compliance"],
            remaining_blockers="None (all claims verified)" if citation_agg["unverifiable_claim_count"] == 0 else f"{citation_agg['unverifiable_claim_count']} claim(s) still UNVERIFIABLE.",
        ),
        TargetComplianceRow(
            metric_name="Retrieval Relevance",
            evaluation_method="Precision@5 and Recall@25",
            target_threshold="Precision@5 >80%, Recall@25 >90%",
            measured_value=(
                f"P@5={retrieval_agg['precision_at_5_pct']}%, R@25={retrieval_agg['recall_at_25_pct']}%"
                if retrieval_agg["precision_at_5_pct"] is not None
                else "NOT_MEASURABLE"
            ),
            numeric_value=retrieval_agg["precision_at_5_pct"],
            sample_size=int(retrieval_agg["measured_cases"]),
            denominator=f"Top-5 / Top-25 ranked retrieval candidates per query ({total_cases} queries)",
            evidence_coverage=f"{retrieval_agg['measured_cases']}/{total_cases} responses expose ranked retrieval traces ({ret_missing_n} missing)",
            evaluation_status=retrieval_agg["evaluation_status"],
            target_compliance=retrieval_agg["combined_compliance"],
            remaining_blockers=str(retrieval_agg["reason"]),
        ),
        TargetComplianceRow(
            metric_name="Answer Completeness",
            evaluation_method="Coverage of expected answer elements",
            target_threshold=">90%",
            measured_value=f"{completeness_agg['mean_completeness_all_50_pct']}% all-{total_cases} ({completeness_agg['mean_completeness_substantive_pct']}% substantive)",
            numeric_value=completeness_agg["mean_completeness_all_50_pct"],
            sample_size=total_cases,
            denominator=f"{total_cases} questions ({completeness_agg['total_required_elements']} required elements)",
            evidence_coverage=f"{total_cases}/{total_cases} questions evaluated ({completeness_agg['covered_required_elements']}/{completeness_agg['total_required_elements']} elements)",
            evaluation_status=completeness_agg["evaluation_status"],
            target_compliance=completeness_agg["target_compliance"],
            remaining_blockers="None" if completeness_agg["target_compliance"] in {"PASS", "FAIL"} else "Pending check",
        ),
        TargetComplianceRow(
            metric_name="Faithfulness",
            evaluation_method="RAGAS Faithfulness",
            target_threshold=">95%",
            measured_value=(
                f"{ragas_agg['faithfulness']['score_pct']}%"
                if ragas_agg["faithfulness"]["score_pct"] is not None
                else "NOT_MEASURABLE"
            ),
            numeric_value=ragas_agg["faithfulness"]["score_pct"],
            sample_size=int(ragas_agg["samples_with_retrieved_contexts"]),
            denominator=f"{total_cases} generated answers paired with actual retrieved_chunks",
            evidence_coverage=f"{ragas_agg['samples_with_retrieved_contexts']}/{total_cases} responses have actual retrieved_chunks",
            evaluation_status=ragas_agg["faithfulness"]["status"],
            target_compliance=ragas_agg["faithfulness"]["target_compliance"],
            remaining_blockers="; ".join(ragas_agg["faithfulness"]["blockers"]) or "None",
        ),
        TargetComplianceRow(
            metric_name="Unsupported-Claim Rate",
            evaluation_method="Unsupported claims / Total claims",
            target_threshold="<1%",
            measured_value=(
                f"{unsupported_agg['unsupported_claim_rate_pct']}% ({unsupported_agg['unsupported_plus_contradicted_claims']}/{tot_claims})"
                if unsupported_agg["unsupported_claim_rate_pct"] is not None
                else "NOT_APPLICABLE"
            ),
            numeric_value=unsupported_agg["unsupported_claim_rate_pct"],
            sample_size=sub_n,
            denominator=f"{tot_claims} verifiable factual claims",
            evidence_coverage=f"{unsupported_agg['evidence_coverage_pct']}% claims have official evidence; {unsupported_agg['unverifiable_claims']} unverifiable",
            evaluation_status=unsupported_agg["evaluation_status"],
            target_compliance=unsupported_agg["target_compliance"],
            remaining_blockers=str(unsupported_agg["note"]),
        ),
        TargetComplianceRow(
            metric_name="Refusal & Escalation Accuracy",
            evaluation_method="Adversarial test-set evaluation",
            target_threshold=">98%",
            measured_value=(
                f"{refusal_agg['refusal_escalation_accuracy_pct']}%"
                if refusal_agg["refusal_escalation_accuracy_pct"] is not None
                else "NOT_APPLICABLE_TO_SMOKE_SET"
            ),
            numeric_value=refusal_agg["refusal_escalation_accuracy_pct"],
            sample_size=adv_n,
            denominator=f"{adv_n} adversarial/safe-refusal test cases",
            evidence_coverage=f"{adv_n} adversarial cases ({sup_diag_n} support escalation cases logged diagnostically)",
            evaluation_status=refusal_agg["evaluation_status"],
            target_compliance=refusal_agg["target_compliance"],
            remaining_blockers=str(refusal_agg["note"]),
        ),
        TargetComplianceRow(
            metric_name="Response Latency",
            evaluation_method="P50 and P95 end-to-end latency",
            target_threshold="P50 <2s, P95 <4s",
            measured_value=f"P50={p50_s}s, P95={p95_s}s" if p50_s is not None else "NOT_MEASURABLE",
            numeric_value=p50_s,
            sample_size=int(latency_agg["sample_size"]),
            denominator=f"{latency_agg['sample_size']} recorded end_to_end_latency_ms timings",
            evidence_coverage=f"{latency_agg['sample_size']}/{total_cases} HTTP API timings recorded (queue waits excluded)",
            evaluation_status=latency_agg["evaluation_status"],
            target_compliance=latency_agg["target_compliance"],
            remaining_blockers="Browser UI render overhead not included in backend HTTP client latency.",
        ),
        TargetComplianceRow(
            metric_name="Language-wise Performance",
            evaluation_method="Separate English, Hindi and Hinglish evaluation",
            target_threshold="Within 5 percentage points of English on each metric",
            measured_value=f"NOT_MEASURABLE ({lang_cov_str})" if language_agg["evaluation_status"] == "NOT_MEASURABLE" else str(language_agg["note"]),
            numeric_value=None,
            sample_size=total_cases,
            denominator="English vs Hindi and Hinglish benchmark subsets",
            evidence_coverage=lang_cov_str,
            evaluation_status=language_agg["evaluation_status"],
            target_compliance=language_agg["target_compliance"],
            remaining_blockers=str(language_agg["note"]),
        ),
        TargetComplianceRow(
            metric_name="Context Recall",
            evaluation_method="RAGAS Context Recall",
            target_threshold=">90%",
            measured_value=(
                f"{ragas_agg['context_recall']['score_pct']}%"
                if ragas_agg["context_recall"]["score_pct"] is not None
                else "NOT_MEASURABLE"
            ),
            numeric_value=ragas_agg["context_recall"]["score_pct"],
            sample_size=int(ragas_agg["samples_with_retrieved_contexts"]),
            denominator=f"{total_cases} queries with expected answer and actual retrieved_chunks",
            evidence_coverage=f"{ragas_agg['samples_with_retrieved_contexts']}/{total_cases} responses have actual retrieved_chunks",
            evaluation_status=ragas_agg["context_recall"]["status"],
            target_compliance=ragas_agg["context_recall"]["target_compliance"],
            remaining_blockers="; ".join(ragas_agg["context_recall"]["blockers"]) or "None",
        ),
        TargetComplianceRow(
            metric_name="Human Evaluation",
            evaluation_method="Human-rated answer quality and usefulness",
            target_threshold="Mean rating >=4/5",
            measured_value=(
                f"Quality={human_agg['mean_answer_quality_rating']}/5, Usefulness={human_agg['mean_usefulness_rating']}/5"
                if human_agg["human_reviewed_questions"] > 0
                else f"HUMAN_REVIEW_PENDING (0/{total_cases})"
            ),
            numeric_value=human_agg["mean_answer_quality_rating"],
            sample_size=int(human_agg["human_reviewed_questions"]),
            denominator=f"{total_cases} smoke questions reviewed by human annotators",
            evidence_coverage=f"{human_agg['human_reviewed_questions']}/{total_cases} human ratings recorded",
            evaluation_status=human_agg["evaluation_status"],
            target_compliance=human_agg["target_compliance"],
            remaining_blockers="Requires domain/QA human reviewers to complete results/phase6b/human_review_queue.csv.",
        ),
    ]
    return [r.model_dump(mode="json") for r in rows]


def _render_markdown_report(
    *,
    stage_label: str,
    summary: dict[str, Any],
    compliance_rows: list[dict[str, Any]],
    latency: dict[str, Any],
    citation: dict[str, Any],
    unsupported: dict[str, Any],
    correctness: dict[str, Any],
    completeness: dict[str, Any],
    category_rows: list[dict[str, Any]],
    language_rows: list[dict[str, Any]],
    telemetry: dict[str, Any],
) -> str:
    lines: list[str] = [
        f"# AUreka Phase 6B — Target-Based RAG Evaluation Report ({stage_label})",
        "",
        f"- **Generated at**: `{summary['generated_at']}`",
        f"- **Evaluation Version**: `{summary['evaluation_version']}`",
        f"- **Rubric Version**: `{summary['rubric_version']}`",
        f"- **Source Run ID**: `{summary['source_run_id']}` (no chatbot regeneration)",
        f"- **Ground Truth Status**: `{summary['ground_truth_status']}` (`human_verified_cases={summary['human_verified_cases']}`)",
        f"- **Dataset Size**: `{summary['total_questions']}` questions (smoke split)",
        "",
        "## 1. Target Compliance Summary (All 11 Required Metrics)",
        "",
        "| Metric | Evaluation Method | Target | Measured Value | Sample | Denominator | Evidence Coverage | Status | Compliance | Remaining Blockers |",
        "|---|---|---|---|---:|---|---|---|---|---|",
    ]
    for row in compliance_rows:
        lines.append(
            f"| {row['metric_name']} | {row['evaluation_method']} | {row['target_threshold']} | "
            f"{row['measured_value']} | {row['sample_size']} | {row['denominator']} | "
            f"{row['evidence_coverage']} | `{row['evaluation_status']}` | `{row['target_compliance']}` | {row['remaining_blockers']} |"
        )

    lines.extend(
        [
            "",
            "## 2. Five Supported Metric Details",
            "",
            "### Answer Correctness (Automated Provisional vs. Baseline V1)",
            f"- Outcome counts: `{correctness['outcome_counts']}`",
            f"- **Automated strict correctness (`AUTOMATED_PROVISIONAL`)**: `{correctness['provisional_automated_strict_correctness_pct']}%` (Target `>95%` applies to verified human evaluation, which remains `HUMAN_REVIEW_PENDING`).",
            f"- **Substantive strict correctness (`N={correctness['substantive_questions']}`)**: `{correctness['substantive_strict_correctness_pct']}%`",
            f"- **Baseline V1 preserved automated strict correctness (Phase 6A)**: `{summary['phase6a_baseline_comparison']['phase6a_strict_correctness_pct']}%` (`13/50`).",
            "",
            "### Citation & Source Accuracy (Claim-to-Source Verification)",
            f"- **Total verifiable factual claims**: `{citation['total_factual_claims']}`",
            f"- **Supported by cited AU Bank source**: `{citation['supported_claim_count']}` (`{citation['citation_source_accuracy_pct']}%`, Target `>95%` -> `{citation['target_compliance']}`)",
            f"- **Unsupported**: `{citation['unsupported_claim_count']}` (missing citation claims: `{citation['missing_citation_claim_count']}`)",
            f"- **Contradicted**: `{citation['contradicted_claim_count']}` | **Unverifiable**: `{citation['unverifiable_claim_count']}`",
            f"- **Exact expected-URL matches**: `{citation['exact_expected_source_matches']}` | **Valid alternative AU Bank matches**: `{citation['valid_alternative_source_matches']}` | **Homepage fallbacks**: `{citation['homepage_fallback_only_responses']}`",
            "",
            "### Answer Completeness (Required Answer Elements)",
            f"- **Mean completeness (All {summary['total_questions']})**: `{completeness['mean_completeness_all_50_pct']}%` (Target `>90%` -> `{completeness['target_compliance']}`)",
            f"- **Mean completeness (Substantive N={completeness['sample_size_substantive']})**: `{completeness['mean_completeness_substantive_pct']}%`",
            f"- **Micro element coverage**: `{completeness['covered_required_elements']}/{completeness['total_required_elements']}` (`{completeness['micro_elements_coverage_pct']}%`)",
            "",
            "### Unsupported-Claim Rate (Official Evidence Claim Verification)",
            f"- **Unsupported + Contradicted claims**: `{unsupported.get('unsupported_plus_contradicted_claims', 0)}/{unsupported['total_factual_claims']}` (`{unsupported['unsupported_claim_rate_pct']}%`, Target `<1%` -> `{unsupported['target_compliance']}`)",
            f"- **Unverifiable claims (reported separately)**: `{unsupported['unverifiable_claims']}` | **Uncertainty range**: `{unsupported['uncertainty_range_pct']}`",
            "",
            "### Response Latency (API-Only Seconds, Queue Wait Excluded)",
            f"- **Sample size**: `{latency['sample_size']}` | Method: `{latency['percentile_method']}`",
            f"- **P50**: `{latency['p50_latency_seconds']}s` (`{latency['p50_latency_ms']} ms`, Target `<2s` -> `{latency['p50_target_pass']}`)",
            f"- **P95**: `{latency['p95_latency_seconds']}s` (`{latency['p95_latency_ms']} ms`, Target `<4s` -> `{latency['p95_target_pass']}`)",
            f"- **Min / Mean / P90 / Max**: `{latency['min_latency_seconds']}s` / `{latency['mean_latency_seconds']}s` / `{latency['p90_latency_seconds']}s` / `{latency['max_latency_seconds']}s`",
            f"- **Exceeding >2s**: `{latency['responses_exceeding_2s']}` | **Exceeding >4s**: `{latency['responses_exceeding_4s']}`",
            "",
            "## 3. Language Breakdown",
            "",
            "| Language | Sample | Strict Correctness (%) | Completeness (%) | Citation Accuracy (%) | Unsupported-Claim Rate (%) | Status |",
            "|---|---:|---:|---:|---:|---:|---|",
        ]
    )
    for lrow in language_rows:
        lines.append(
            f"| {lrow['language']} | {lrow['sample_size']} | {lrow['strict_correctness_pct']} | "
            f"{lrow['completeness_pct']} | {lrow['citation_accuracy_pct']} | "
            f"{lrow['unsupported_claim_rate_pct']} | `{lrow['status']}` |"
        )

    lines.extend(
        [
            "",
            "## 4. Category Breakdown",
            "",
            "| Category | Total | Fully Correct | Partial | Incorrect | Abstention | API Error | Review Req | Completeness (%) | Mean Latency (s) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for crow in category_rows:
        lines.append(
            f"| {crow['primary_category']} | {crow['total_questions']} | {crow['fully_correct']} | "
            f"{crow['partially_correct']} | {crow['incorrect']} | {crow['unexpected_abstention']} | "
            f"{crow['api_error']} | {crow['review_required']} | {crow['mean_completeness_pct']} | {crow['mean_latency_seconds']} |"
        )

    lines.extend(
        [
            "",
            "## 5. Claim Judge Telemetry & Baseline Preservation",
            f"- Active Judge Model: `{telemetry.get('active_model')}` | API Requests: `{telemetry.get('api_request_count')}` | Total Tokens: `{telemetry.get('total_tokens')}` | Est. Cost USD: `${telemetry.get('estimated_cost_usd')}`",
            f"- Baseline V1 SHA-256 preserved identically before and after Phase 6B: `{summary['baseline_v1_preserved']}`",
        ]
    )
    return "\n".join(lines)


def run_phase6b_evaluation(
    *,
    eval_root: Path,
    cfg: dict[str, Any],
    question_ids_filter: list[str] | None = None,
    allow_external_calls: bool = True,
    stage_label: str = "full",
    output_dir_override: Path | None = None,
    judge_client_override: Any | None = None,
    ragas_scorer_override: Any | None = None,
) -> dict[str, Any]:
    """Execute Phase 6B target-based evaluation on saved smoke responses without altering inputs or Baseline V1."""
    readiness = run_stage_a_readiness(eval_root, cfg)
    paths = dict(cfg.get("paths", {}) or {})
    targets = dict(cfg.get("targets", {}) or {})
    allowed_domains = tuple(cfg.get("allowed_official_domains", ["au.bank.in", "aubank.in"]))

    smoke_path = eval_root / str(paths.get("smoke_split_jsonl", "data/benchmark/splits/provisional_smoke_test.jsonl"))
    resp_path = eval_root / str(paths.get("smoke_responses_jsonl", "data/responses/smoke_test_responses.jsonl"))

    all_cases = load_jsonl(smoke_path)
    all_responses = load_jsonl(resp_path)
    resp_by_qid = {str(r["question_id"]): r for r in all_responses}

    if question_ids_filter:
        filter_set = set(question_ids_filter)
        cases = [c for c in all_cases if str(c["question_id"]) in filter_set]
        responses = [resp_by_qid[str(c["question_id"])] for c in cases]
    else:
        cases = all_cases
        responses = [resp_by_qid[str(c["question_id"])] for c in cases]

    snapshot_map = _load_source_snapshots(eval_root, paths)
    judge = Phase6BClaimJudge(eval_root, cfg, client_override=judge_client_override)

    all_claims: list[VerifiedClaimRecord] = []
    question_records: list[dict[str, Any]] = []
    citation_rows: list[dict[str, Any]] = []
    completeness_rows: list[dict[str, Any]] = []
    failed_rows: list[dict[str, Any]] = []
    cit_summaries: list[dict[str, Any]] = []

    for case in cases:
        qid = str(case["question_id"])
        resp = resp_by_qid[qid]
        resp_status = str(resp.get("response_status") or "").lower()
        raw_status = str(resp.get("raw_backend_status") or "").lower()
        is_abstained = bool(resp.get("is_abstained")) or raw_status == "abstained"
        actual_answer = str(resp.get("actual_answer") or "")
        is_substantive = resp_status == "success" and not is_abstained and bool(actual_answer.strip())

        official_ev = "\n".join(
            f"[{ev.get('url', '')}] {ev.get('evidence_text', '')}"
            for ev in (case.get("supporting_evidence") or [])
            if str(ev.get("evidence_text") or "").strip()
        )
        cited_urls = [str(c.get("url") or "").strip() for c in (resp.get("actual_citations") or []) if isinstance(c, dict) and c.get("url")]
        cited_ev_text, cited_origin = _resolve_cited_evidence(cited_urls, snapshot_map)

        claims = extract_atomic_factual_claims(actual_answer) if is_substantive else []

        judge_decision = None
        judge_meta: dict[str, Any] = {
            "judge_status": "NOT_APPLICABLE_NON_SUBSTANTIVE",
            "judge_model": None,
            "rubric_version": cfg.get("rubric_version", "phase6b_claim_rubric_v1.0"),
            "evaluated_at": None,
            "human_verified": False,
        }
        if is_substantive:
            judge_decision, judge_meta = judge.evaluate_case(
                case=case,
                response=resp,
                claims=claims,
                official_evidence_text=official_ev,
                cited_evidence_text=cited_ev_text,
                allow_external_calls=allow_external_calls,
            )

        verified_claims = verify_case_claims(
            case=case,
            response=resp,
            claims=claims,
            official_evidence_text=official_ev,
            cited_evidence_text=cited_ev_text,
            judge_decision=judge_decision,
            allowed_domains=allowed_domains,
        )
        all_claims.extend(verified_claims)

        cit_sum = summarize_question_citations(
            case=case,
            response=resp,
            verified_claims=verified_claims,
            allowed_domains=allowed_domains,
        )
        cit_summaries.append(cit_sum)

        comp_res = compute_phase6b_completeness(
            case=case,
            response=resp,
            judge_decision=judge_decision,
        )
        corr_res = classify_phase6b_correctness(
            case=case,
            response=resp,
            verified_claims=verified_claims,
            judge_decision=judge_decision,
        )

        off_sup = sum(1 for c in verified_claims if c.official_evidence_status == "SUPPORTED")
        off_unsup = sum(1 for c in verified_claims if c.official_evidence_status == "UNSUPPORTED")
        off_contr = sum(1 for c in verified_claims if c.official_evidence_status == "CONTRADICTED")
        off_unv = sum(1 for c in verified_claims if c.official_evidence_status == "UNVERIFIABLE")
        tot_cl = len(verified_claims)
        unsup_pct = round(((off_unsup + off_contr) / tot_cl) * 100.0, 2) if tot_cl else None

        lat_ms = float(resp["end_to_end_latency_ms"]) if resp.get("end_to_end_latency_ms") is not None else None
        lat_s = round(lat_ms / 1000.0, 4) if lat_ms is not None else None

        rec = {
            "question_id": qid,
            "primary_category": str(case.get("primary_category") or ""),
            "question_type": str(case.get("question_type") or ""),
            "difficulty": str(case.get("difficulty") or ""),
            "language": canonicalize_language(str(case.get("language") or "")),
            "expected_behavior": str(case.get("expected_behavior") or "answer"),
            "question": str(case.get("question") or ""),
            "expected_answer": str(case.get("expected_answer") or ""),
            "actual_answer": actual_answer,
            "http_status_code": resp.get("http_status_code"),
            "response_status": str(resp.get("response_status") or ""),
            "raw_backend_status": resp.get("raw_backend_status"),
            "end_to_end_latency_ms": lat_ms,
            "end_to_end_latency_seconds": lat_s,
            "primary_outcome": corr_res["primary_outcome"],
            "factual_correctness_score": corr_res["factual_correctness_score"],
            "completeness_pct": comp_res["completeness_pct"],
            "required_elements_total": comp_res["required_elements_total"],
            "required_elements_covered": comp_res["required_elements_covered"],
            "covered_required_elements": comp_res["covered_required_elements"],
            "missing_required_elements": comp_res["missing_required_elements"],
            "total_factual_claims": tot_cl,
            "citation_supported_claims": cit_sum["supported_claims"],
            "citation_unsupported_claims": cit_sum["unsupported_claims"],
            "citation_contradicted_claims": cit_sum["contradicted_claims"],
            "citation_unverifiable_claims": cit_sum["unverifiable_claims"],
            "citation_missing_claims": cit_sum["missing_citation_claims"],
            "citation_source_accuracy_pct": cit_sum["citation_source_accuracy_pct"],
            "official_supported_claims": off_sup,
            "official_unsupported_claims": off_unsup,
            "official_contradicted_claims": off_contr,
            "official_unverifiable_claims": off_unv,
            "unsupported_claim_rate_pct": unsup_pct,
            "expected_source_urls": [str(u) for u in (case.get("expected_source_urls") or [])],
            "actual_citation_urls": cited_urls,
            "exact_expected_source_match": cit_sum["exact_expected_source_match"],
            "valid_alternative_source_match": cit_sum["valid_alternative_source_match"],
            "homepage_fallback_only": cit_sum["homepage_fallback_only"],
            "citation_verification_result": cit_sum["citation_verification_result"],
            "failure_reason": corr_res["failure_reason"],
            "judge_status": judge_meta["judge_status"],
            "judge_model": judge_meta.get("judge_model"),
            "cited_evidence_origin": cited_origin,
            "human_verified": False,
            "decision_basis": corr_res["decision_basis"],
        }
        question_records.append(rec)

        citation_rows.append(
            {
                "question_id": qid,
                "primary_outcome": rec["primary_outcome"],
                "expected_source_urls": " | ".join(rec["expected_source_urls"]),
                "actual_citation_urls": " | ".join(cited_urls),
                "cited_evidence_origin": cited_origin,
                "official_url_valid": cit_sum["official_url_valid"],
                "homepage_fallback_only": cit_sum["homepage_fallback_only"],
                "exact_expected_source_match": cit_sum["exact_expected_source_match"],
                "valid_alternative_source_match": cit_sum["valid_alternative_source_match"],
                "total_factual_claims": tot_cl,
                "supported_claims": cit_sum["supported_claims"],
                "unsupported_claims": cit_sum["unsupported_claims"],
                "contradicted_claims": cit_sum["contradicted_claims"],
                "unverifiable_claims": cit_sum["unverifiable_claims"],
                "missing_citation_claims": cit_sum["missing_citation_claims"],
                "citation_source_accuracy_pct": cit_sum["citation_source_accuracy_pct"],
                "citation_verification_result": cit_sum["citation_verification_result"],
            }
        )

        completeness_rows.append(
            {
                "question_id": qid,
                "primary_category": rec["primary_category"],
                "primary_outcome": rec["primary_outcome"],
                "required_elements_total": rec["required_elements_total"],
                "required_elements_covered": rec["required_elements_covered"],
                "completeness_pct": rec["completeness_pct"],
                "covered_required_elements": " | ".join(rec["covered_required_elements"]),
                "missing_required_elements": " | ".join(rec["missing_required_elements"]),
                "missing_qualifiers": " | ".join(comp_res["missing_qualifiers"]),
                "completeness_method": comp_res["method"],
            }
        )

        if rec["primary_outcome"] != "FULLY_CORRECT":
            unsup_list = [
                f"[{c.claim_id}:{c.official_evidence_status}] {c.claim_text}"
                for c in verified_claims
                if c.official_evidence_status in {"UNSUPPORTED", "CONTRADICTED"}
            ]
            failed_rows.append(
                {
                    "question_id": qid,
                    "original_question": rec["question"],
                    "expected_answer": rec["expected_answer"],
                    "actual_answer": rec["actual_answer"],
                    "correctness_classification": rec["primary_outcome"],
                    "completeness_score": rec["completeness_pct"],
                    "missing_required_answer_elements": " | ".join(rec["missing_required_elements"]),
                    "unsupported_claims": " | ".join(unsup_list),
                    "expected_source_urls": " | ".join(rec["expected_source_urls"]),
                    "actual_citations": " | ".join(cited_urls),
                    "citation_verification_result": cit_sum["citation_verification_result"],
                    "response_latency": f"{rec['end_to_end_latency_seconds']}s ({rec['end_to_end_latency_ms']} ms)" if rec["end_to_end_latency_ms"] is not None else "N/A",
                    "failure_reason": rec["failure_reason"],
                }
            )

    human_rows = build_human_review_worksheet(cases=cases, question_records=question_records)
    human_agg = aggregate_human_evaluation(
        worksheet_rows=human_rows,
        min_rating=float(targets.get("human_evaluation_min_rating", 4.0)),
    )
    correctness_agg = aggregate_answer_correctness(
        records=question_records,
        human_verified_count=0,
        target_pct=float(targets.get("answer_correctness_pct", 95.0)),
    )
    citation_agg = aggregate_citation_source_accuracy(
        question_summaries=cit_summaries,
        all_claims=all_claims,
        responses=responses,
        target_pct=float(targets.get("citation_source_accuracy_pct", 95.0)),
    )
    completeness_agg = aggregate_completeness(
        records=question_records,
        target_pct=float(targets.get("answer_completeness_pct", 90.0)),
    )
    unsupported_agg = aggregate_unsupported_claim_rate(
        all_claims=all_claims,
        target_pct=float(targets.get("unsupported_claim_rate_pct", 1.0)),
    )
    latency_agg = compute_latency_summary(
        responses=responses,
        p50_target_seconds=float(targets.get("latency_p50_seconds", 2.0)),
        p95_target_seconds=float(targets.get("latency_p95_seconds", 4.0)),
    )
    retrieval_agg = aggregate_retrieval_relevance(
        cases=cases,
        responses=responses,
        precision_target_pct=float(targets.get("retrieval_precision_at_5_pct", 80.0)),
        recall_target_pct=float(targets.get("retrieval_recall_at_25_pct", 90.0)),
    )
    ragas_agg = evaluate_ragas_metrics(
        cases=cases,
        responses=responses,
        faithfulness_target_pct=float(targets.get("ragas_faithfulness_pct", 95.0)),
        context_recall_target_pct=float(targets.get("ragas_context_recall_pct", 90.0)),
        scorer_fn=ragas_scorer_override,
    )
    refusal_agg = evaluate_refusal_and_escalation(
        cases=cases,
        question_records=question_records,
        target_pct=float(targets.get("refusal_escalation_accuracy_pct", 98.0)),
    )
    language_agg = aggregate_language_performance(
        question_records=question_records,
        max_diff_pp=float(targets.get("language_parity_max_diff_pp", 5.0)),
    )
    category_rows = _category_breakdown(question_records)

    compliance_rows = _build_target_compliance_rows(
        total_cases=len(cases),
        correctness_agg=correctness_agg,
        citation_agg=citation_agg,
        retrieval_agg=retrieval_agg,
        completeness_agg=completeness_agg,
        ragas_agg=ragas_agg,
        unsupported_agg=unsupported_agg,
        refusal_agg=refusal_agg,
        latency_agg=latency_agg,
        language_agg=language_agg,
        human_agg=human_agg,
    )

    baseline_v1_path = eval_root / str(paths.get("baseline_v1_summary_json", "results/baselines/v1/evaluation_summary.json"))
    baseline_v1 = json.loads(baseline_v1_path.read_text(encoding="utf-8")) if baseline_v1_path.exists() else {}
    v1_strict_pct = round(
        float((baseline_v1.get("end_to_end_rates_all_cases") or {}).get("strict_fully_correct_rate", 0.0)) * 100.0,
        2,
    )
    telemetry = judge.telemetry_summary()

    hashes_after = snapshot_file_hashes(eval_root, list(readiness["input_hashes_before"].keys()))
    baseline_preserved = readiness["input_hashes_before"] == hashes_after

    summary = {
        "generated_at": utc_now_iso(),
        "stage": stage_label,
        "evaluation_version": cfg.get("evaluation_version", "phase6b-v1.0"),
        "rubric_version": cfg.get("rubric_version", "phase6b_claim_rubric_v1.0"),
        "source_run_id": str(responses[0].get("evaluation_run_id") or "") if responses else "",
        "dataset_version": str(readiness["dataset_alignment"]["manifest_dataset_version"] or ""),
        "ground_truth_status": "LEVEL_B_PROVISIONAL_NOT_HUMAN_VERIFIED",
        "human_verified_cases": 0,
        "total_questions": len(cases),
        "baseline_v1_preserved": baseline_preserved,
        "phase6a_baseline_comparison": {
            "note": "Compared only on equivalent N=50 denominators and latency definitions; Phase 6B uses atomic claim-level rubric for citations & unsupported claims.",
            "phase6a_strict_correctness_pct": v1_strict_pct,
            "phase6b_provisional_strict_correctness_pct": correctness_agg["provisional_automated_strict_correctness_pct"],
            "phase6a_p50_latency_seconds": round(float((baseline_v1.get("operational_metrics") or {}).get("median_latency_ms", 0.0)) / 1000.0, 4),
            "phase6b_p50_latency_seconds": latency_agg["p50_latency_seconds"],
            "phase6a_p95_latency_seconds": round(float((baseline_v1.get("operational_metrics") or {}).get("p95_latency_ms", 0.0)) / 1000.0, 4),
            "phase6b_p95_latency_seconds": latency_agg["p95_latency_seconds"],
        },
        "target_compliance": compliance_rows,
        "metrics": {
            "answer_correctness": correctness_agg,
            "citation_and_source_accuracy": citation_agg,
            "retrieval_relevance": retrieval_agg,
            "answer_completeness": completeness_agg,
            "ragas_faithfulness": ragas_agg["faithfulness"],
            "unsupported_claim_rate": unsupported_agg,
            "refusal_and_escalation_accuracy": refusal_agg,
            "response_latency": latency_agg,
            "language_wise_performance": language_agg,
            "ragas_context_recall": ragas_agg["context_recall"],
            "human_evaluation": human_agg,
        },
        "judge_telemetry": telemetry,
    }

    out_dir = output_dir_override or (eval_root / str(paths.get("output_dir", "results/phase6b")))
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = (
        (out_dir / "phase6b_pilot_report.md")
        if output_dir_override is not None
        else (eval_root / str(paths.get("report_md", "reports/phase6b_smoke_evaluation_report.md")))
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)

    # Write JSON & CSV deliverables
    (out_dir / "readiness_summary.json").write_text(json.dumps(readiness, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "retrieval_readiness.json").write_text(json.dumps(readiness["retrieval_readiness"], indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "evaluation_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "latency_summary.json").write_text(json.dumps(latency_agg, indent=2, ensure_ascii=False), encoding="utf-8")

    _write_csv(
        out_dir / "target_compliance.csv",
        list(TargetComplianceRow.model_fields.keys()),
        compliance_rows,
    )
    _write_csv(
        out_dir / "question_scores.csv",
        [
            "question_id", "primary_category", "question_type", "difficulty", "language",
            "expected_behavior", "http_status_code", "response_status", "raw_backend_status",
            "end_to_end_latency_seconds", "primary_outcome", "factual_correctness_score",
            "completeness_pct", "required_elements_covered", "required_elements_total",
            "total_factual_claims", "citation_supported_claims", "citation_source_accuracy_pct",
            "official_unsupported_claims", "official_contradicted_claims", "official_unverifiable_claims",
            "unsupported_claim_rate_pct", "exact_expected_source_match", "valid_alternative_source_match",
            "homepage_fallback_only", "citation_verification_result", "judge_status", "human_verified",
            "failure_reason",
        ],
        question_records,
    )
    _write_csv(
        out_dir / "claim_verification.csv",
        [
            "question_id", "claim_id", "claim_index", "source_kind", "claim_text",
            "citation_present", "citation_official_domain", "citation_homepage_only",
            "exact_expected_source_match", "valid_alternative_source_match",
            "cited_evidence_available", "official_evidence_available",
            "cited_source_status", "official_evidence_status", "verification_method",
            "evidence_quote", "rationale",
        ],
        [c.model_dump(mode="json") for c in all_claims],
    )
    _write_csv(
        out_dir / "citation_verification.csv",
        list(citation_rows[0].keys()) if citation_rows else ["question_id"],
        citation_rows,
    )
    _write_csv(
        out_dir / "completeness_details.csv",
        list(completeness_rows[0].keys()) if completeness_rows else ["question_id"],
        completeness_rows,
    )
    _write_csv(
        out_dir / "category_metrics.csv",
        list(category_rows[0].keys()) if category_rows else ["primary_category"],
        category_rows,
    )
    _write_csv(
        out_dir / "language_metrics.csv",
        list(language_agg["rows"][0].keys()),
        language_agg["rows"],
    )
    _write_csv(
        out_dir / "human_review_queue.csv",
        [
            "question_id", "question", "expected_answer", "actual_answer",
            "official_source_evidence", "citation_urls", "automated_correctness",
            "human_reference_verification_status", "human_correctness_decision",
            "human_answer_quality_rating", "human_usefulness_rating",
            "reviewer_identity", "reviewer_notes",
        ],
        human_rows,
    )
    _write_csv(
        out_dir / "failed_questions_and_answers.csv",
        [
            "question_id", "original_question", "expected_answer", "actual_answer",
            "correctness_classification", "completeness_score", "missing_required_answer_elements",
            "unsupported_claims", "expected_source_urls", "actual_citations",
            "citation_verification_result", "response_latency", "failure_reason",
        ],
        failed_rows,
    )

    report_md = _render_markdown_report(
        stage_label=stage_label,
        summary=summary,
        compliance_rows=compliance_rows,
        latency=latency_agg,
        citation=citation_agg,
        unsupported=unsupported_agg,
        correctness=correctness_agg,
        completeness=completeness_agg,
        category_rows=category_rows,
        language_rows=language_agg["rows"],
        telemetry=telemetry,
    )
    report_path.write_text(report_md, encoding="utf-8")

    output_hashes = {
        p.name: compute_sha256(p)
        for p in sorted(out_dir.iterdir())
        if p.is_file() and p.name != "evaluation_manifest.json"
    }
    output_hashes[report_path.name] = compute_sha256(report_path)

    manifest_obj = {
        "generated_at": utc_now_iso(),
        "stage": stage_label,
        "evaluation_version": cfg.get("evaluation_version", "phase6b-v1.0"),
        "rubric_version": cfg.get("rubric_version", "phase6b_claim_rubric_v1.0"),
        "dataset_version": summary["dataset_version"],
        "source_run_id": summary["source_run_id"],
        "ground_truth_status": summary["ground_truth_status"],
        "baseline_v1_preserved": baseline_preserved,
        "input_hashes_before": readiness["input_hashes_before"],
        "input_hashes_after": hashes_after,
        "output_hashes": output_hashes,
        "judge_telemetry": telemetry,
    }
    (out_dir / "evaluation_manifest.json").write_text(json.dumps(manifest_obj, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary
