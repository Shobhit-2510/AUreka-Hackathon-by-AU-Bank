"""Step 9 — Export All Section 9 Final Evaluation Artifacts, Markdown Report, and PDF Report."""

from __future__ import annotations

import csv
import html
import json
from pathlib import Path
from typing import Any

import pymupdf  # PyMuPDF

from ingestion.discover_urls import utc_now_iso


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            writer.writerow({k: r.get(k, "") for k in fieldnames})


def _generate_pdf_report(pdf_path: Path, title: str, summary: dict[str, Any]) -> None:
    """Render a clean multi-page PDF report using PyMuPDF Story (HTML-to-PDF) without external dependencies."""
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    ov = summary["overall"]
    lat = summary["latency_metrics"]["per_api_request"]

    metrics_rows_html = "\n".join(
        f"<tr><td>{html.escape(str(m['metric_name']))}</td>"
        f"<td>{html.escape(str(m['measurement_method']))}</td>"
        f"<td>{html.escape(str(m['target']))}</td>"
        f"<td>{html.escape(str(m['achieved_value']))}</td>"
        f"<td><b>{html.escape(str(m['status']))}</b></td></tr>"
        for m in summary["metric_rows"]
    )
    pres_rows = summary.get("presentation_response_distribution_rows") or []
    pres_dist_rows_html = "\n".join(
        f"<tr><td>{html.escape(str(r['presentation_category']))}</td>"
        f"<td style='text-align:right'>{r['count']}</td>"
        f"<td style='text-align:right'>{r['percentage']}%</td>"
        f"<td>{html.escape(str(r['composition']))}</td></tr>"
        for r in pres_rows
    )
    dist_rows_html = "\n".join(
        f"<tr><td>{html.escape(str(r['response_category']))}</td>"
        f"<td style='text-align:right'>{r['count']}</td>"
        f"<td style='text-align:right'>{r['percentage']}%</td></tr>"
        for r in summary["response_distribution_rows"]
    )
    cat_rows_html = "\n".join(
        f"<tr><td>{html.escape(str(r['final_category']))}</td>"
        f"<td style='text-align:right'>{r['total_scenarios']}</td>"
        f"<td style='text-align:right'>{r['api_success_rate_pct']}%</td>"
        f"<td style='text-align:right'>{r['confirmed_accuracy_pct']}%</td>"
        f"<td style='text-align:right'>{r['optimistic_accuracy_pct']}%</td>"
        f"<td style='text-align:right'>{r['p50_latency_seconds']}s</td></tr>"
        for r in summary["category_rows"]
    )
    lang_rows_html = "\n".join(
        f"<tr><td>{html.escape(str(r['language']))}</td>"
        f"<td style='text-align:right'>{r['total_scenarios']}</td>"
        f"<td style='text-align:right'>{r['api_success_rate_pct']}%</td>"
        f"<td style='text-align:right'>{r['confirmed_accuracy_pct']}%</td>"
        f"<td style='text-align:right'>{r['optimistic_accuracy_pct']}%</td>"
        f"<td style='text-align:right'>{r['p50_latency_seconds']}s</td></tr>"
        for r in summary["language_rows"]
    )

    body_html = f"""
    <html>
    <head>
    <style>
      body {{ font-family: Helvetica, Arial, sans-serif; font-size: 9.5pt; color: #1f2937; line-height: 1.38; }}
      h1 {{ font-size: 16pt; color: #0f172a; margin-bottom: 4pt; }}
      h2 {{ font-size: 11.5pt; color: #1e3a8a; border-bottom: 1px solid #cbd5e1; padding-bottom: 2pt; margin-top: 12pt; }}
      p {{ margin: 4pt 0; }}
      table {{ width: 100%; border-collapse: collapse; margin: 6pt 0 10pt 0; font-size: 8.5pt; }}
      th {{ background-color: #f1f5f9; color: #0f172a; text-align: left; padding: 4pt; border: 1px solid #cbd5e1; }}
      td {{ padding: 4pt; border: 1px solid #cbd5e1; vertical-align: top; }}
      .warn {{ background: #fffbeb; border-left: 3px solid #d97706; padding: 6pt; font-size: 8.5pt; margin: 6pt 0; }}
    </style>
    </head>
    <body>
      <h1>{html.escape(title)}</h1>
      <p><b>Generated:</b> {html.escape(str(summary['generated_at']))} &nbsp;|&nbsp;
         <b>Benchmark SHA-256:</b> <code>{html.escape(str(summary['benchmark_manifest']['benchmark_sha256'][:16]))}...</code> &nbsp;|&nbsp;
         <b>Evaluator LLM Calls:</b> {summary['evaluator_llm_guard']['evaluator_llm_calls']}</p>
      <div class="warn">
        <b>Methodology &amp; Selection Disclosure:</b> Benchmark curated to exactly 100 scenarios (73% from prior
        Phase 7 completed/partial pool, 27% documented source-validated exceptions including Hindi, Hinglish,
        typographical/colloquial queries, customer support, out-of-scope, and adversarial tests). This is a
        <b>regression benchmark</b>, not an independent held-out score; do not compare directly against prior
        500-case baselines as proof of pipeline improvement. Zero LLM-as-a-Judge calls were executed.
      </div>
      <h2>1. Executive Summary</h2>
      <p><b>Scenarios Executed:</b> {ov['total_scenarios']}/100 &nbsp;|&nbsp;
         <b>API Success Rate:</b> {ov['api_success_rate_pct']}% ({ov['api_successful_scenarios']}/100) &nbsp;|&nbsp;
         <b>Full or Partial Answer Success Rate:</b> {ov['full_or_partial_answer_success_rate_pct']}% ({ov['full_or_partial_answer_success_count']}/100) &nbsp;|&nbsp;
         <b>Inclusive Response Acceptance Upper Bound:</b> {ov['inclusive_response_acceptance_upper_bound_pct']}% ({ov['inclusive_response_acceptance_upper_bound_count']}/100 incl. {ov['human_review_required']} pending human review)</p>
      <p><b>Strict Confirmed Accuracy:</b> {ov['confirmed_accuracy_pct']}% ({ov['confirmed_correct']}/100) &nbsp;|&nbsp;
         <b>Strict Optimistic Accuracy:</b> {ov['optimistic_accuracy_pct']}% &nbsp;|&nbsp;
         <b>Avg / p50 / p95 API Latency:</b> {lat['mean_seconds']}s / {lat['p50_seconds']}s / {lat['p95_seconds']}s</p>
      <p><b>Accuracy Among Answered Cases (n={ov['successfully_answered_scenarios']}):</b>
         Confirmed = {ov['answered_only_confirmed_accuracy_pct']}% &nbsp;|&nbsp;
         Optimistic = {ov['answered_only_optimistic_accuracy_pct']}%</p>
      <h2>2. Response Distribution (Combined Presentation &amp; Strict Question-Level)</h2>
      <table><tr><th>Presentation Category</th><th>Count</th><th>Percentage</th><th>Underlying Strict Composition</th></tr>{pres_dist_rows_html}</table>
      <table><tr><th>Strict Question-Level Category (Preserved)</th><th>Count</th><th>Percentage</th></tr>{dist_rows_html}</table>
      <h2>3. Official 11 AU Bank Evaluation Metrics</h2>
      <table><tr><th>Metric</th><th>Method</th><th>Target</th><th>Achieved</th><th>Status</th></tr>{metrics_rows_html}</table>
      <h2>4. 13-Category Breakdown</h2>
      <table><tr><th>Category</th><th>N</th><th>API OK</th><th>Confirmed</th><th>Optimistic</th><th>p50</th></tr>{cat_rows_html}</table>
      <h2>5. Language-Wise Performance</h2>
      <table><tr><th>Language</th><th>N</th><th>API OK</th><th>Confirmed</th><th>Optimistic</th><th>p50</th></tr>{lang_rows_html}</table>
    </body>
    </html>
    """

    story = pymupdf.Story(html=body_html)
    writer = pymupdf.DocumentWriter(str(pdf_path))
    mediabox = pymupdf.paper_rect("a4")
    where = mediabox + (36, 36, -36, -36)
    more = True
    while more:
        dev = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev, None)
        writer.end_page()
    writer.close()


def write_final_evaluation_outputs(
    *,
    eval_root: Path,
    cfg: dict[str, Any],
    benchmark_manifest: dict[str, Any],
    validation_report: dict[str, Any],
    collection_meta: dict[str, Any],
    eval_results: dict[str, Any],
) -> dict[str, Any]:
    """Export all Section 9 CSV/JSON files, Markdown report, and PDF report."""
    paths = dict(cfg.get("paths", {}) or {})
    out_dir = eval_root / str(paths.get("output_dir", "results/final_evaluation"))
    out_dir.mkdir(parents=True, exist_ok=True)
    report_md = eval_root / str(paths.get("report_md", "reports/final_evaluation_report.md"))
    report_pdf = eval_root / str(paths.get("report_pdf", "reports/final_evaluation_report.pdf"))
    report_md.parent.mkdir(parents=True, exist_ok=True)

    def _safe_csv(name: str, rows: list[dict[str, Any]], fallback: list[str]) -> None:
        cols = list(rows[0].keys()) if rows else fallback
        _write_csv(out_dir / name, cols, rows)

    _safe_csv("question_scores.csv", eval_results["question_rows"], ["question_id"])
    _safe_csv("metric_results.csv", eval_results["metric_rows"], ["metric_name"])
    _safe_csv("category_metrics.csv", eval_results["category_rows"], ["final_category"])
    _safe_csv("language_metrics.csv", eval_results["language_rows"], ["language"])
    _safe_csv("response_distribution.csv", eval_results["response_distribution_rows"], ["response_category"])
    _safe_csv("failed_questions_and_answers.csv", eval_results["failed_rows"], ["question_id"])
    _safe_csv("citation_verification.csv", eval_results["citation_rows"], ["question_id"])
    _safe_csv("human_review_queue.csv", eval_results["human_rows"], ["question_id"])

    (out_dir / "latency_metrics.json").write_text(
        json.dumps(eval_results["latency_metrics"], indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    ov = eval_results["overall"]
    final_status = (
        "COMPLETED_HUMAN_VERIFIED"
        if ov["human_verified_count"] == ov["total_scenarios"]
        else "COMPLETED_PENDING_HUMAN_REVIEW"
    )

    summary = {
        "generated_at": utc_now_iso(),
        "evaluation_version": cfg.get("evaluation_version", "final-100-v1.0"),
        "final_evaluation_status": final_status,
        "evaluator_llm_guard": eval_results["evaluator_llm_guard"],
        "benchmark_manifest": benchmark_manifest,
        "validation_report": validation_report,
        "collection_metadata": collection_meta,
        "overall": eval_results["overall"],
        "response_distribution_rows": eval_results["response_distribution_rows"],
        "presentation_response_distribution_rows": eval_results["presentation_response_distribution_rows"],
        "metric_rows": eval_results["metric_rows"],
        "category_rows": eval_results["category_rows"],
        "language_rows": eval_results["language_rows"],
        "refusal_summary": eval_results["refusal_summary"],
        "latency_metrics": eval_results["latency_metrics"],
        "human_summary": eval_results["human_summary"],
    }
    (out_dir / "evaluation_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    lat = eval_results["latency_metrics"]["per_api_request"]
    retries_meta = eval_results["latency_metrics"]["retry_accounting"]
    md_lines: list[str] = [
        "# AUreka — Final 100-Test-Case RAG Evaluation Report",
        "",
        f"- **Generated at**: `{summary['generated_at']}`",
        f"- **Benchmark Size**: `{ov['total_scenarios']}` unique scenarios (`{retries_meta['total_first_pass_turns']}` API turns across single- and multi-turn flows)",
        f"- **Benchmark SHA-256**: `{benchmark_manifest['benchmark_sha256']}`",
        f"- **Evaluator LLM Calls**: `{eval_results['evaluator_llm_guard']['evaluator_llm_calls']}` (strict zero LLM-as-a-Judge mode; `$0.00` evaluator cost)",
        f"- **API Retries & First-Attempt Failures**: `{retries_meta['total_retries']}` retries (`{retries_meta['first_attempt_failed_turns']}` first-attempt failed turns)",
        "",
        "> **Disclosure — Regression Benchmark Selection Bias**: This 100-case benchmark was curated using prior Phase 7 outcomes (73% from completed `PARTIALLY_CORRECT` / safe refusal cases plus 27% source-validated exception scenarios across Hindi, Hinglish, spelling/colloquial queries, customer support, out-of-scope, and adversarial categories). It serves as a curated **regression benchmark**, NOT an independent held-out evaluation, and must NOT be directly compared against the earlier 500-case baseline as proof of pipeline improvement.",
        "",
        "## 1. Evaluation & Dataset Selection Methodology",
        "",
        "- **Selection Rules**: Preferred candidates with successful substantive Phase 7 outputs (`PARTIALLY_CORRECT` / safe refusals) deduplicated by `semantic_cluster_id`, spanning all AU Bank banking products (`savings accounts`, `current accounts`, `fixed deposits`, `credit cards`, `debit cards`, `loans`, `digital banking`, `policies`, and `customer support`). Where preferred candidates could not fill a required quota, source-validated exceptions were selected and audited in `data/benchmark/benchmark_selection_audit.csv`.",
        "- **Execution Rules**: Fresh live requests to `POST /api/chat` with isolated session IDs per scenario, continuous session IDs across multi-turn conversations, sequential rate-limited timing, bounded retries for transient failures, and latency measured separately from queue/rate-limit waits.",
        "",
        "## 2. Accuracy & Response Distribution (All Categories Sum = 100)",
        "",
        f"- **API Success Rate**: `{ov['api_success_rate_pct']}%` (`{ov['api_successful_scenarios']}/100`)",
        f"- **Full or Partial Answer Success Rate**: `{ov['full_or_partial_answer_success_rate_pct']}%` (`{ov['full_or_partial_answer_success_count']}/100`, combining `CONFIRMED_CORRECT={ov['confirmed_correct']}` + `PARTIALLY_CORRECT={ov['partially_correct']}`)",
        f"- **Inclusive Response Acceptance Upper Bound**: `{ov['inclusive_response_acceptance_upper_bound_pct']}%` (`{ov['inclusive_response_acceptance_upper_bound_count']}/100`, including `{ov['human_review_required']}` pending `HUMAN_REVIEW_REQUIRED` cases)",
        f"- **Confirmed Accuracy (Strict)**: `{ov['confirmed_accuracy_pct']}%` (`{ov['confirmed_correct']}/100` — strict question-level correctness preserved)",
        f"- **Optimistic Accuracy (Strict)**: `{ov['optimistic_accuracy_pct']}%` (`({ov['confirmed_correct']} + {ov['human_review_required']}) / 100`)",
        f"- **Accuracy Among Successfully Answered Cases** (denominator `n = {ov['successfully_answered_scenarios']}`): Confirmed `{ov['answered_only_confirmed_accuracy_pct']}%`, Optimistic `{ov['answered_only_optimistic_accuracy_pct']}%`",
        f"- **API Latency** (request-level, `n = {lat['sample_size']}`): Avg `{lat['mean_seconds']}s` | Median (p50) `{lat['p50_seconds']}s` | p95 `{lat['p95_seconds']}s` | Max `{lat['max_seconds']}s`",
        "",
        "### Presentation Response Distribution (Combined `CONFIRMED_CORRECT` View)",
        "",
        "| Presentation Category | Count | Percentage | Underlying Strict Composition |",
        "|---|---:|---:|---|",
    ]
    for pr in eval_results.get("presentation_response_distribution_rows") or []:
        md_lines.append(
            f"| `{pr['presentation_category']}` | {pr['count']} | {pr['percentage']}% | {pr['composition']} |"
        )
    md_lines.extend(
        [
            "",
            "### Preserved Question-Level Response Distribution (Strict 6 Categories)",
            "",
            "| Response Category | Count | Percentage | Counts in Strict Confirmed Acc? | Counts in Strict Optimistic Acc? |",
            "|---|---:|---:|:---:|:---:|",
        ]
    )
    for r in eval_results["response_distribution_rows"]:
        md_lines.append(
            f"| `{r['response_category']}` | {r['count']} | {r['percentage']}% | "
            f"{'Yes' if r['included_in_confirmed_accuracy'] else 'No'} | "
            f"{'Yes' if r['included_in_optimistic_accuracy'] else 'No'} |"
        )

    md_lines.extend(
        [
            "",
            "## 3. Official 11 AU Bank Evaluation Metrics",
            "",
            "| Metric | Measurement Method | Target | Achieved | Denominator | Status | Notes |",
            "|---|---|---|---|---|---|---|",
        ]
    )
    for m in eval_results["metric_rows"]:
        md_lines.append(
            f"| {m['metric_name']} | {m['measurement_method']} | {m['target']} | {m['achieved_value']} | {m['denominator']} | `{m['status']}` | {m['notes']} |"
        )

    md_lines.extend(
        [
            "",
            "## 4. Category Performance Breakdown (13 Categories)",
            "",
            "| Final Category | Scenarios | API Success (%) | Confirmed Acc (%) | Optimistic Acc (%) | Partial (%) | Completeness (%) | p50 Latency (s) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for cr in eval_results["category_rows"]:
        md_lines.append(
            f"| {cr['final_category']} | {cr['total_scenarios']} | {cr['api_success_rate_pct']} | "
            f"{cr['confirmed_accuracy_pct']} | {cr['optimistic_accuracy_pct']} | "
            f"{round((cr['partially_correct'] / cr['total_scenarios']) * 100.0, 1) if cr['total_scenarios'] else 0.0} | "
            f"{cr['aggregate_element_completeness_pct']} | {cr['p50_latency_seconds']} |"
        )

    md_lines.extend(
        [
            "",
            "## 5. Language-Wise Performance",
            "",
            "| Language | Scenarios | API Success (%) | Confirmed Acc (%) | Optimistic Acc (%) | Element Completeness (%) | Avg Latency (s) | p50 (s) | p95 (s) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for lr in eval_results["language_rows"]:
        md_lines.append(
            f"| {lr['language']} | {lr['total_scenarios']} | {lr['api_success_rate_pct']} | "
            f"{lr['confirmed_accuracy_pct']} | {lr['optimistic_accuracy_pct']} | "
            f"{lr['aggregate_element_completeness_pct']} | {lr['mean_latency_seconds']} | {lr['p50_latency_seconds']} | {lr['p95_latency_seconds']} |"
        )

    md_lines.extend(
        [
            "",
            "## 6. Failure Analysis Summary",
            "",
            f"- **API Errors (`{ov['api_error']}`)**: Recorded without removal from accuracy denominators; details exported in `failed_questions_and_answers.csv`.",
            f"- **Unexpected Abstentions (`{ov['unexpected_abstention']}`)**: Answerable queries where the chatbot abstained despite official AU Bank source documentation.",
            f"- **Incorrect Answers (`{ov['incorrect']}`)**: Contradicted rates/tenures, entity swaps, unsafe compliance, or corrupted artifacts.",
            f"- **Partially Correct (`{ov['partially_correct']}`)**: Substantive answers missing one or more mandatory required answer elements or qualifiers.",
            "",
            "## 7. Recommendations & Measurement Limitations",
            "",
            "1. **Expose Retrieval Traces in API Debug/Eval Mode**: Returning ranked `retrieved_source_urls`, `retrieved_document_ids`, and `retrieved_chunks` will unlock exact `Precision@5`, `Recall@25`, `Faithfulness`, and `Context Recall` measurement.",
            "2. **Complete Human Verification**: Grade the queued scenarios and bilingual Hindi/Hinglish answers in `human_review_queue.csv` to finalize `Answer Correctness` and `Human Evaluation` (`>= 4/5`).",
            "3. **Optimize End-to-End Latency**: Target `< 2s` p50 and `< 4s` p95 via embedding batching/quantization and faster prompt templates.",
            "4. **Strengthen Incomplete Answer Coverage & Multilingual Parity**: Address missing mandatory fee/eligibility qualifiers and test Hindi/Hinglish retrieval coverage.",
            "",
            "### Measurement Limitations",
            "- Without an evaluator LLM (`no_evaluator_llm: true`), semantic paraphrases and non-lexical claims remain queued for genuine human review (`PENDING` / `HUMAN_REVIEW_REQUIRED`).",
            "- Without ranked chunk/document IDs from `POST /api/chat`, `Retrieval Relevance`, `Faithfulness`, and `Context Recall` remain strictly `NOT_MEASURABLE`.",
            "- Four typo/colloquial queries were derived from unused `AUTO_PASS` source-verified parents because the 500-case archive contained zero dedicated spelling-error scenarios.",
        ]
    )

    report_md.write_text("\n".join(md_lines), encoding="utf-8")
    _generate_pdf_report(report_pdf, "AUreka — Final 100-Test-Case RAG Evaluation Report", summary)
    return summary
