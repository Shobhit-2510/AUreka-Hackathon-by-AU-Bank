"""Step 12 — Export All 15 Retrieval Quality Artifacts, Markdown Report, and PDF Report."""

from __future__ import annotations

import csv
import html
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pymupdf

from retrieval_evaluation.metrics import compute_experiment_metrics


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

EVAL_CATEGORY_GROUPS: tuple[str, ...] = (
    "Simple factual questions",
    "Complex banking questions",
    "Product comparison",
    "Eligibility and documentation",
    "Interest rates, fees and charges",
    "Multi-document questions",
    "Ambiguous and multi-turn questions",
    "Hindi questions",
    "Hinglish questions",
    "Spelling mistakes and colloquial queries",
    "Customer support and escalation",
)


def _write_csv(path: Path, cols: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in cols})


def _compute_category_metrics(
    *,
    queries: list[dict[str, Any]],
    exp_metrics: dict[str, dict[str, Any]],
    results_by_exp: dict[str, dict[str, dict[str, Any]]],
    doc_qrels_by_qid: dict[str, dict[str, dict[str, Any]]],
    chunk_qrels_by_qid: dict[str, dict[str, int]],
    in_index_expected_urls: set[str],
    primary_exp: str = "hybrid_rrf",
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    # 11 categories + Language slices (English, Hindi, Hinglish)
    slices: list[tuple[str, str, list[dict[str, Any]]]] = [
        ("final_category", cat, [q for q in queries if q["final_category"] == cat])
        for cat in EVAL_CATEGORY_GROUPS
    ]
    for lang_code, lang_lbl in (("en", "Language: English"), ("hi", "Language: Hindi"), ("hinglish", "Language: Hinglish")):
        slices.append(("language", lang_lbl, [q for q in queries if str(q.get("language") or "") == lang_code]))

    for slice_type, slice_name, sub_qs in slices:
        if not sub_qs:
            continue
        sub_metrics = compute_experiment_metrics(
            experiment_name=primary_exp,
            queries=sub_qs,
            results_by_qid=results_by_exp.get(primary_exp) or {},
            doc_qrels_by_qid=doc_qrels_by_qid,
            chunk_qrels_by_qid=chunk_qrels_by_qid,
            in_index_expected_urls=in_index_expected_urls,
        )["overall_all_queries"]
        rows.append(
            {
                "slice_type": slice_type,
                "category": slice_name,
                "experiment": primary_exp,
                "sample_size_queries": len(sub_qs),
                "recall_at_5_pct": sub_metrics.get("recall_at_5_pct"),
                "recall_at_10_pct": sub_metrics.get("recall_at_10_pct"),
                "recall_at_25_pct": sub_metrics.get("recall_at_25_pct"),
                "precision_at_5_pct": sub_metrics.get("precision_at_5_pct"),
                "mrr_at_10": sub_metrics.get("mrr_at_10"),
                "ndcg_at_10": sub_metrics.get("ndcg_at_10"),
                "avg_latency_ms": sub_metrics.get("avg_latency_ms"),
                "note": "Small sample size — directional only" if len(sub_qs) < 10 else "",
            }
        )
    return rows


def _render_pdf_report(pdf_path: Path, summary: dict[str, Any]) -> None:
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    ab_rows_html = "\n".join(
        f"<tr><td>{html.escape(str(r['metric']))}</td>"
        f"<td style='text-align:right'>{r['bm25']}</td>"
        f"<td style='text-align:right'>{r['dense']}</td>"
        f"<td style='text-align:right'>{r['hybrid_rrf']}</td>"
        f"<td>{html.escape(str(r['hybrid_reranked']))}</td>"
        f"<td>{html.escape(str(r['target_display']))}</td>"
        f"<td><b>{html.escape(str(r['best_configuration']))}</b></td></tr>"
        for r in summary["ablation_comparison"]["comparison_rows"]
    )
    cat_rows_html = "\n".join(
        f"<tr><td>{html.escape(str(r['category']))}</td>"
        f"<td style='text-align:right'>{r['sample_size_queries']}</td>"
        f"<td style='text-align:right'>{r['recall_at_5_pct']}%</td>"
        f"<td style='text-align:right'>{r['recall_at_10_pct']}%</td>"
        f"<td style='text-align:right'>{r['recall_at_25_pct']}%</td>"
        f"<td style='text-align:right'>{r['precision_at_5_pct']}%</td>"
        f"<td style='text-align:right'>{r['mrr_at_10']}</td>"
        f"<td style='text-align:right'>{r['ndcg_at_10']}</td></tr>"
        for r in summary["category_metrics_rows"]
    )
    arch = summary["backend_architecture"]
    body = f"""
    <html><head><style>
      body {{ font-family: Helvetica, Arial, sans-serif; font-size: 9pt; color: #1f2937; line-height: 1.38; }}
      h1 {{ font-size: 15pt; color: #0f172a; margin-bottom: 4pt; }}
      h2 {{ font-size: 11pt; color: #1e3a8a; border-bottom: 1px solid #cbd5e1; padding-bottom: 2pt; margin-top: 10pt; }}
      table {{ width: 100%; border-collapse: collapse; margin: 5pt 0 9pt 0; font-size: 8.2pt; }}
      th {{ background: #f1f5f9; padding: 4pt; border: 1px solid #cbd5e1; text-align: left; }}
      td {{ padding: 4pt; border: 1px solid #cbd5e1; }}
      .note {{ background: #fffbeb; border-left: 3px solid #d97706; padding: 5pt; font-size: 8.2pt; margin: 6pt 0; }}
    </style></head><body>
      <h1>AUreka — Retrieval Quality Evaluation Report</h1>
      <p><b>Generated:</b> {html.escape(str(summary['generated_at']))} &nbsp;|&nbsp;
         <b>Benchmark SHA-256:</b> <code>{html.escape(str(summary['benchmark_sha256'][:16]))}...</code> &nbsp;|&nbsp;
         <b>OpenSearch Index:</b> {html.escape(str(arch['index_name']))} ({arch['active_indexed_chunks']}/{arch['total_indexed_chunks']} active chunks)</p>
      <p><b>Embedder:</b> {html.escape(str(arch['embedding_model']))} (dim={arch['embedding_dimension']}) &nbsp;|&nbsp;
         <b>Eligible Queries:</b> {summary['query_manifest_summary']['eligible_retrieval_queries_count']} across {summary['query_manifest_summary']['eligible_scenarios_count']} scenarios ({summary['query_manifest_summary']['excluded_scenarios_count']} excluded) &nbsp;|&nbsp;
         <b>Evaluator LLM Calls:</b> 0</p>
      <div class="note">
        <b>Methodology &amp; Index Gap Disclosure:</b> Production uses retrieval_k={arch['production_retrieval_k']}, final_top_k={arch['production_final_top_k']}, RRF weights={arch['rrf_weights']}, c={arch['rrf_c']}, RERANKER_MODEL=disabled. Evaluation used eval_top_k=25 (override). Only {arch['expected_urls_in_index']}/{arch['expected_urls_total']} unique benchmark expected URLs are present in OpenSearch active chunks, capping maximum achievable document recall on missing-URL queries unless alternative pooled official URLs match.
      </div>
      <h2>1. Retrieval Ablation Comparison (All Eligible Queries)</h2>
      <table><tr><th>Metric</th><th>BM25</th><th>Dense</th><th>Hybrid RRF</th><th>Hybrid + Reranker</th><th>Target</th><th>Best</th></tr>{ab_rows_html}</table>
      <h2>2. Category &amp; Language Breakdown (Primary: Hybrid RRF)</h2>
      <table><tr><th>Category / Language</th><th>N</th><th>R@5</th><th>R@10</th><th>R@25</th><th>P@5</th><th>MRR@10</th><th>nDCG@10</th></tr>{cat_rows_html}</table>
      <h2>3. Failure Modes Summary</h2>
      <p>{html.escape(json.dumps(summary['failure_summary']['mode_counts']))}</p>
    </body></html>
    """
    story = pymupdf.Story(html=body)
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


def write_retrieval_evaluation_outputs(
    *,
    eval_root: Path,
    cfg: dict[str, Any],
    query_manifest: dict[str, Any],
    arch_info: dict[str, Any],
    exp_metrics: dict[str, dict[str, Any]],
    exp_status: dict[str, dict[str, Any]],
    ablation: dict[str, Any],
    failures: dict[str, Any],
    results_by_exp: dict[str, dict[str, dict[str, Any]]],
    doc_qrels_by_qid: dict[str, dict[str, dict[str, Any]]],
    chunk_qrels_by_qid: dict[str, dict[str, int]],
    in_index_expected_urls: set[str],
    qrel_rows: list[dict[str, Any]],
    regression_status: str = "VERIFIED",
) -> dict[str, Any]:
    paths = dict(cfg.get("paths", {}) or {})
    out_dir = eval_root / str(paths.get("output_dir", "results/retrieval_evaluation"))
    out_dir.mkdir(parents=True, exist_ok=True)
    rep_md = eval_root / str(paths.get("report_md", "reports/retrieval_evaluation_report.md"))
    rep_pdf = eval_root / str(paths.get("report_pdf", "reports/retrieval_evaluation_report.pdf"))
    rep_md.parent.mkdir(parents=True, exist_ok=True)

    queries = query_manifest["eligible_queries"]
    primary_exp = ablation["best_overall_configuration"] if ablation["best_overall_configuration"] != "NONE" else "hybrid_rrf"
    cat_rows = _compute_category_metrics(
        queries=queries,
        exp_metrics=exp_metrics,
        results_by_exp=results_by_exp,
        doc_qrels_by_qid=doc_qrels_by_qid,
        chunk_qrels_by_qid=chunk_qrels_by_qid,
        in_index_expected_urls=in_index_expected_urls,
        primary_exp="hybrid_rrf" if exp_status.get("hybrid_rrf", {}).get("executed") else primary_exp,
    )

    # Combined per-question comparison table across experiments
    q_scores_rows: list[dict[str, Any]] = []
    by_exp_qid = {
        ename: {r["query_id"]: r for r in m["per_query_rows"]}
        for ename, m in exp_metrics.items()
    }
    for q in queries:
        qid = q["query_id"]
        rb = by_exp_qid.get("bm25", {}).get(qid) or {}
        rd = by_exp_qid.get("dense", {}).get(qid) or {}
        rh = by_exp_qid.get("hybrid_rrf", {}).get(qid) or {}
        q_scores_rows.append(
            {
                "query_id": qid,
                "question_id": q["question_id"],
                "turn_id": q["turn_id"],
                "final_category": q["final_category"],
                "language": q["language"],
                "original_query": q["original_query"],
                "actual_retrieval_query": q["actual_retrieval_query"],
                "expected_urls_in_index": rh.get("expected_urls_in_index", rb.get("expected_urls_in_index", 0)),
                "total_relevant_docs": rh.get("total_relevant_docs", rb.get("total_relevant_docs", 0)),
                "bm25_r5": rb.get("recall_at_5_pct"),
                "bm25_r10": rb.get("recall_at_10_pct"),
                "bm25_mrr10": rb.get("mrr_at_10"),
                "dense_r5": rd.get("recall_at_5_pct"),
                "dense_r10": rd.get("recall_at_10_pct"),
                "dense_mrr10": rd.get("mrr_at_10"),
                "hybrid_r5": rh.get("recall_at_5_pct"),
                "hybrid_r10": rh.get("recall_at_10_pct"),
                "hybrid_r25": rh.get("recall_at_25_pct"),
                "hybrid_p5": rh.get("precision_at_5_pct"),
                "hybrid_mrr10": rh.get("mrr_at_10"),
                "hybrid_ndcg10": rh.get("ndcg_at_10"),
            }
        )

    _write_csv(out_dir / "retrieval_metrics_comparison.csv", list(ablation["comparison_rows"][0].keys()), ablation["comparison_rows"])
    _write_csv(out_dir / "retrieval_question_scores.csv", list(q_scores_rows[0].keys()) if q_scores_rows else ["query_id"], q_scores_rows)
    _write_csv(out_dir / "retrieval_category_metrics.csv", list(cat_rows[0].keys()) if cat_rows else ["category"], cat_rows)
    _write_csv(out_dir / "retrieval_failure_analysis.csv", list(failures["failure_rows"][0].keys()) if failures["failure_rows"] else ["query_id"], failures["failure_rows"])

    latency_summary = {
        ename: {
            "avg_latency_ms": (exp_metrics[ename]["overall_all_queries"]).get("avg_latency_ms"),
            "p50_latency_ms": (exp_metrics[ename]["overall_all_queries"]).get("p50_latency_ms"),
            "p95_latency_ms": (exp_metrics[ename]["overall_all_queries"]).get("p95_latency_ms"),
        }
        for ename in exp_metrics
    }
    (out_dir / "retrieval_latency_metrics.json").write_text(json.dumps(latency_summary, indent=2), encoding="utf-8")

    # Relevance judgment coverage stats
    doc_qrels = [r for r in qrel_rows if r.get("level") == "document"]
    chunk_qrels = [r for r in qrel_rows if r.get("level") == "chunk"]
    ref_exp = "hybrid_rrf" if "hybrid_rrf" in exp_metrics else next(iter(exp_metrics))
    judg_cov = exp_metrics[ref_exp]["overall_all_queries"]["relevance_judgment_coverage_pct"]
    has_provisional_qrels = any(bool(r.get("review_required")) for r in doc_qrels)

    summary = {
        "generated_at": _utc_now_iso(),
        "evaluation_version": cfg.get("evaluation_version", "retrieval-eval-v1.0"),
        "evaluator_llm_calls": 0,
        "benchmark_sha256": query_manifest["benchmark_sha256"],
        "query_manifest_summary": {
            "total_benchmark_scenarios": query_manifest["total_benchmark_scenarios"],
            "eligible_scenarios_count": query_manifest["eligible_scenarios_count"],
            "excluded_scenarios_count": query_manifest["excluded_scenarios_count"],
            "eligible_retrieval_queries_count": query_manifest["eligible_retrieval_queries_count"],
        },
        "executed_queries_per_experiment": len(queries),
        "backend_architecture": arch_info,
        "experiment_status": exp_status,
        "experiment_metrics": {
            ename: {k: v for k, v in em.items() if k != "per_query_rows"}
            for ename, em in exp_metrics.items()
        },
        "ablation_comparison": ablation,
        "category_metrics_rows": cat_rows,
        "latency_summary": latency_summary,
        "judgment_coverage": {
            "overall_judgment_coverage_pct": judg_cov,
            "document_qrels_count": len(doc_qrels),
            "chunk_qrels_count": len(chunk_qrels),
            "doc_grade_counts": dict(sorted(Counter(int(r["relevance_grade"]) for r in doc_qrels).items())),
            "chunk_grade_counts": dict(sorted(Counter(int(r["relevance_grade"]) for r in chunk_qrels).items())),
            "provisional_pooled_judgments_present": has_provisional_qrels,
        },
        "failure_summary": {"mode_counts": failures["mode_counts"]},
        "validation_summary": {
            "regression_tests_status": regression_status,
            "benchmark_integrity": "FROZEN_SHA256_MATCH",
            "opensearch_operations": "READ_ONLY",
        },
        "evaluation_status": "COMPLETED_PROVISIONAL_QRELS" if has_provisional_qrels else "COMPLETED_VERIFIED_QRELS",
    }
    (out_dir / "retrieval_metrics_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    # Write clean Markdown report
    lines: list[str] = [
        "# AUreka — Complete Retrieval Quality Evaluation Report",
        "",
        f"- **Generated at**: `{summary['generated_at']}`",
        f"- **Benchmark SHA-256**: `{summary['benchmark_sha256']}` (`100` frozen scenarios; `{len(queries)}` eligible turn-queries across `{query_manifest['eligible_scenarios_count']}` scenarios; `{query_manifest['excluded_scenarios_count']}` refusal/OOS/adversarial scenarios excluded)",
        f"- **OpenSearch Index**: `{arch_info['index_name']}` (`{arch_info['active_indexed_chunks']}` active / `{arch_info['total_indexed_chunks']}` total chunks, `metadata.is_active != False`)",
        f"- **Embedding & Vector Store**: `{arch_info['embedding_model']}` (`dim={arch_info['embedding_dimension']}`, Lucene k-NN HNSW)",
        f"- **Production vs Evaluation Config**: Production `retrieval_k={arch_info['production_retrieval_k']}`, `final_top_k={arch_info['production_final_top_k']}`, RRF weights `{arch_info['rrf_weights']}`, `c={arch_info['rrf_c']}`, `RERANKER_MODEL={arch_info['reranker_model'] or 'DISABLED'}`. Evaluation applied `eval_top_k={arch_info['eval_top_k_override']}` override per experiment.",
        "- **Evaluator LLM Calls**: `0`",
        "",
        "> **Index Coverage & Provisional Judgment Disclosure**: Only **"
        f"{arch_info['expected_urls_in_index']}/{arch_info['expected_urls_total']}** unique benchmark expected URLs are currently present in OpenSearch active chunks. Pooled alternative AU Bank URLs with verified textual/evidence support were judged deterministically as provisional pooled positives (`review_required=True` in `retrieval_relevance_review_queue.csv`) while ambiguous hits remain `UNJUDGED`.",
        "",
        "## 1. Ablation Comparison Across Configurations",
        "",
        "| Metric | BM25 | Dense | Hybrid RRF | Hybrid + Reranker | Dense vs BM25 | Hybrid vs BM25 | Hybrid vs Dense | Target | Best |",
        "|---|---:|---:|---:|---|---:|---:|---:|---|---|",
    ]
    for r in ablation["comparison_rows"]:
        lines.append(
            f"| {r['metric']} | {r['bm25']} | {r['dense']} | {r['hybrid_rrf']} | {r['hybrid_reranked']} | "
            f"{r['dense_vs_bm25']} | {r['hybrid_vs_bm25']} | {r['hybrid_vs_dense']} | {r['target_display']} | `{r['best_configuration']}` |"
        )

    lines.extend(["", "## 2. Index-Present Subset & Chunk-Level Diagnostics", "", "| Experiment | All Queries R@5 | Index-Present R@5 | Index-Present R@25 | Chunk R@5 | Chunk P@5 | Chunk MRR@10 | Duplicate URL in Top-5 Chunks | Avg Latency |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|"])
    for ename, em in exp_metrics.items():
        ov = em["overall_all_queries"]
        idx_o = em["expected_url_in_index_only"]
        ch = em["chunk_level"]
        lines.append(
            f"| `{ename}` | {ov.get('recall_at_5_pct')}% | {idx_o.get('recall_at_5_pct')}% | {idx_o.get('recall_at_25_pct')}% | "
            f"{ch.get('chunk_recall_at_5_pct')}% | {ch.get('chunk_precision_at_5_pct')}% | {ch.get('chunk_mrr_at_10')} | "
            f"{ch.get('queries_with_duplicate_url_in_top_5_chunks')} | {ov.get('avg_latency_ms')} ms |"
        )

    lines.extend(["", "## 3. Category & Language Breakdown (Hybrid RRF)", "", "| Category / Language | Queries | Recall@5 | Recall@10 | Recall@25 | Precision@5 | MRR@10 | nDCG@10 | Avg Latency (ms) |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|"])
    for cr in cat_rows:
        lines.append(
            f"| {cr['category']} | {cr['sample_size_queries']} | {cr['recall_at_5_pct']}% | {cr['recall_at_10_pct']}% | "
            f"{cr['recall_at_25_pct']}% | {cr['precision_at_5_pct']}% | {cr['mrr_at_10']} | {cr['ndcg_at_10']} | {cr['avg_latency_ms']} |"
        )

    lines.extend(["", "## 4. Failure Modes & Root Causes", ""])
    for mode, cnt in failures["mode_counts"].items():
        lines.append(f"- `{mode}`: **{cnt}** queries")

    lines.extend(
        [
            "",
            "## 5. Actionable Retrieval Pipeline Recommendations",
            "",
            f"1. **Close OpenSearch Ingestion Gap ({arch_info['expected_urls_total'] - arch_info['expected_urls_in_index']}/{arch_info['expected_urls_total']} Missing Official URLs)**: Re-crawl/index missing core AU Bank product pages and PDFs (e.g., BSBDA, NRI Savings, Aarambh Savings product page, Preservation of Documents policy).",
            "2. **Deduplicate Per-URL Chunks Before Final Top-K Cutoff**: Group/cap chunks per canonical URL (e.g. max 1–2 chunks per URL in top-5) so diverse supporting sources reach the generator.",
            "3. **Upgrade Multi-Turn Query Contextualization**: `_contextualize_query` drops Turn 1 context on Turn 3+ because it only prepends the single immediately preceding human turn; retain conversation entity/product anchor across turns.",
            "4. **Enable Lightweight Cross-Encoder Reranking & Quantized Embeddings**: Evaluate `BAAI/bge-reranker-base` (or distilled cross-encoder) once ingested URL coverage is fixed, while measuring memory vs P95 latency.",
        ]
    )

    rep_md.write_text("\n".join(lines), encoding="utf-8")
    _render_pdf_report(rep_pdf, summary)
    return summary
