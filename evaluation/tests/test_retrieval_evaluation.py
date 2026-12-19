"""Regression Tests for AUreka Complete Retrieval Quality Evaluation (Zero Evaluator LLM)."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

EVAL_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = EVAL_ROOT.parent / "backend"
if str(EVAL_ROOT) not in sys.path:
    sys.path.insert(0, str(EVAL_ROOT))
if str(BACKEND_ROOT) not in sys.path:
    sys.path.append(str(BACKEND_ROOT))

from retrieval.config import RetrievalConfig  # noqa: E402
from retrieval_evaluation.ablation import compute_ablation_comparison  # noqa: E402
from retrieval_evaluation.backend_adapter import ReadOnlyBackendRetrieverAdapter  # noqa: E402
from retrieval_evaluation.dashboard import format_retrieval_dashboard  # noqa: E402
from retrieval_evaluation.failure_analysis import analyze_retrieval_failures  # noqa: E402
from retrieval_evaluation.metrics import (  # noqa: E402
    compute_experiment_metrics,
    deduplicate_docs_by_url,
    score_single_query_docs,
)
from retrieval_evaluation.query_preparation import prepare_retrieval_queries  # noqa: E402
from retrieval_evaluation.relevance_judgments import (  # noqa: E402
    build_initial_qrels,
    pool_and_update_qrels,
)
from retrieval_evaluation.retrieval_runner import run_retrieval_experiments  # noqa: E402


def _load_ret_cfg() -> dict[str, Any]:
    return yaml.safe_load((EVAL_ROOT / "config" / "retrieval_evaluation.yaml").read_text(encoding="utf-8"))


def _dummy_backend_cfg(*, reranker_model: str = "") -> RetrievalConfig:
    return RetrievalConfig(
        OPENSEARCH_URL="https://example.invalid:9200",
        OPENSEARCH_USERNAME="u",
        OPENSEARCH_PASSWORD="p",
        RERANKER_MODEL=reranker_model,
    )


def _sample_query(qid: str = "Q1_T1", urls: list[str] | None = None) -> dict[str, Any]:
    return {
        "query_id": qid,
        "question_id": qid.split("_")[0],
        "turn_id": 1,
        "is_multi_turn": False,
        "final_category": "Simple factual questions",
        "language": "en",
        "original_query": "What is FD minimum balance?",
        "actual_retrieval_query": "What is FD minimum balance?",
        "query_rewritten": False,
        "expected_source_urls": urls if urls is not None else ["https://www.au.bank.in/fd"],
        "expected_answer": "Minimum FD is ₹1,000.",
        "required_answer_points": ["Minimum FD is ₹1,000"],
        "supporting_evidence": [{"evidence_text": "Minimum Fixed Deposit is ₹1,000."}],
    }


def _doc(url: str, rank: int, cid: str | None = None, text: str = "Minimum Fixed Deposit is ₹1,000.") -> dict[str, Any]:
    return {
        "rank": rank,
        "chunk_id": cid or f"c_{rank}",
        "source_url": url,
        "canonical_url": url,
        "retrieved_text": text,
    }


def test_perfect_irrelevant_empty_and_duplicate_url_retrieval() -> None:
    q = _sample_query(urls=["https://www.au.bank.in/fd"])
    qrels = {"https://www.au.bank.in/fd": {"relevance_grade": 3, "judgment_status": "GROUND_TRUTH_EXPECTED_URL"}}

    # 1. Perfect retrieval (1 relevant doc at #1, 4 verified irrelevant at #2..#5)
    perf_qrels = {
        **qrels,
        **{f"https://www.au.bank.in/other{i}": {"relevance_grade": 0, "judgment_status": "VERIFIED_IRRELEVANT_DETERMINISTIC"} for i in range(2, 6)},
    }
    perf_docs = deduplicate_docs_by_url([_doc("https://www.au.bank.in/fd", 1)] + [_doc(f"https://www.au.bank.in/other{i}", i) for i in range(2, 6)])
    r_perf = score_single_query_docs(
        query_record=q,
        doc_results=perf_docs,
        qrels_by_url=perf_qrels,
        positive_qrel_grades=[3],
        in_index_expected_urls={"https://www.au.bank.in/fd"},
        had_error=False,
    )
    assert r_perf["recall_at_5_pct"] == 100.0
    assert r_perf["recall_at_10_pct"] == 100.0
    assert r_perf["recall_at_25_pct"] == 100.0
    assert r_perf["precision_at_5_pct"] == 20.0  # 1 relevant doc in top 5 = 1/5 = 20%
    assert r_perf["mrr_at_10"] == 1.0
    assert r_perf["ndcg_at_10"] == 1.0

    # 2. Irrelevant retrieval (grade 0 docs only)
    irr_docs = deduplicate_docs_by_url([_doc(f"https://www.au.bank.in/other{i}", i) for i in range(2, 6)])
    r_irr = score_single_query_docs(
        query_record=q,
        doc_results=irr_docs,
        qrels_by_url=perf_qrels,
        positive_qrel_grades=[3],
        in_index_expected_urls={"https://www.au.bank.in/fd"},
        had_error=False,
    )
    assert r_irr["recall_at_25_pct"] == 0.0
    assert r_irr["precision_at_5_pct"] == 0.0
    assert r_irr["mrr_at_10"] == 0.0
    assert r_irr["ndcg_at_10"] == 0.0
    assert r_irr["hit_rate_at_5_pct"] == 0.0

    # 3. Empty retrieval
    r_empty = score_single_query_docs(
        query_record=q,
        doc_results=[],
        qrels_by_url=perf_qrels,
        positive_qrel_grades=[3],
        in_index_expected_urls={"https://www.au.bank.in/fd"},
        had_error=False,
    )
    assert r_empty["zero_result"] is True
    assert r_empty["recall_at_5_pct"] == 0.0
    assert r_empty["precision_at_5_pct"] == 0.0

    # 4. Duplicate document URLs collapsed cleanly (5 chunks from same relevant URL = 1 unique doc!)
    dup_chunks = [_doc("https://www.au.bank.in/fd", rank=i, cid=f"dup_{i}") for i in range(1, 6)]
    deduped = deduplicate_docs_by_url(dup_chunks)
    assert len(deduped) == 1
    r_dup = score_single_query_docs(
        query_record=q,
        doc_results=deduped,
        qrels_by_url=qrels,
        positive_qrel_grades=[3],
        in_index_expected_urls={"https://www.au.bank.in/fd"},
        had_error=False,
    )
    assert r_dup["precision_at_5_pct"] == 20.0  # NEVER 100% from 5 duplicate chunks!


def test_multi_doc_graded_ndcg_mrr_cutoff_and_unjudged_handling() -> None:
    q = _sample_query("MULTI_T1", urls=["https://www.au.bank.in/u1", "https://www.au.bank.in/u2"])
    # 2 binary-relevant docs (u1=3, u2=2), 1 partially relevant doc (u3=1), 1 unjudged (-1)
    qrels = {
        "https://www.au.bank.in/u1": {"relevance_grade": 3, "judgment_status": "GROUND_TRUTH_EXPECTED_URL"},
        "https://www.au.bank.in/u2": {"relevance_grade": 2, "judgment_status": "DETERMINISTIC_SUBSTANTIAL_EVIDENCE"},
        "https://www.au.bank.in/u3": {"relevance_grade": 1, "judgment_status": "RELATED_PARTIAL_NEEDS_REVIEW"},
        "https://www.au.bank.in/unjudged": {"relevance_grade": -1, "judgment_status": "UNJUDGED_QUEUED_FOR_REVIEW"},
    }
    # Rank 1: u3 (rel=1), Rank 2: unjudged, Rank 3: u2 (rel=2), Rank 6: u1 (rel=3)
    docs = deduplicate_docs_by_url(
        [
            _doc("https://www.au.bank.in/u3", 1),
            _doc("https://www.au.bank.in/unjudged", 2),
            _doc("https://www.au.bank.in/u2", 3),
            _doc("https://www.au.bank.in/noise4", 4),
            _doc("https://www.au.bank.in/noise5", 5),
            _doc("https://www.au.bank.in/u1", 6),
        ]
    )
    res = score_single_query_docs(
        query_record=q,
        doc_results=docs,
        qrels_by_url=qrels,
        positive_qrel_grades=[3, 2, 1],
        in_index_expected_urls={"https://www.au.bank.in/u1", "https://www.au.bank.in/u2"},
        had_error=False,
    )
    assert res["total_relevant_docs"] == 2
    assert res["recall_at_5_pct"] == 50.0  # only u2 in top 5
    assert res["recall_at_10_pct"] == 100.0  # u2 + u1 in top 10
    assert res["precision_at_5_pct"] == 20.0
    assert res["mrr_at_10"] == pytest.approx(1.0 / 3.0, rel=1e-4)  # first binary rel (grade>=2) at rank 3
    assert res["unjudged_docs_in_top_25"] >= 1
    assert res["judgment_coverage_pct"] < 100.0

    # Hand-verified graded nDCG@10
    dcg = (2**1 - 1) / math.log2(1 + 1) + (2**2 - 1) / math.log2(3 + 1) + (2**3 - 1) / math.log2(6 + 1)
    idcg = (2**3 - 1) / math.log2(1 + 1) + (2**2 - 1) / math.log2(2 + 1) + (2**1 - 1) / math.log2(3 + 1)
    assert res["ndcg_at_10"] == pytest.approx(dcg / idcg, rel=1e-5)

    # First relevant at rank 12 -> MRR@10 must be 0.0
    far_docs = deduplicate_docs_by_url([_doc(f"https://www.au.bank.in/n{i}", i) for i in range(1, 12)] + [_doc("https://www.au.bank.in/u1", 12)])
    res_far = score_single_query_docs(
        query_record=q,
        doc_results=far_docs,
        qrels_by_url=qrels,
        positive_qrel_grades=[3, 2, 1],
        in_index_expected_urls={"https://www.au.bank.in/u1"},
        had_error=False,
    )
    assert res_far["mrr_at_10"] == 0.0
    assert res_far["recall_at_10_pct"] == 0.0
    assert res_far["recall_at_25_pct"] == 50.0


def test_failed_requests_kept_in_denominator_and_chunk_relevance_strict() -> None:
    q1 = _sample_query("Q1_T1", ["https://www.au.bank.in/fd"])
    q2 = _sample_query("Q2_T1", ["https://www.au.bank.in/fd"])
    queries = [q1, q2]

    # Chunk 1 of expected URL has actual evidence; Chunk 2 of expected URL is header/boilerplate ONLY
    results_by_qid = {
        "Q1_T1": {
            "error_status": None,
            "retrieval_latency_ms": 100.0,
            "chunks": [
                _doc("https://www.au.bank.in/fd", 1, cid="c_good", text="Minimum Fixed Deposit is ₹1,000."),
                _doc("https://www.au.bank.in/fd", 2, cid="c_header", text="AU Small Finance Bank Footer Copyright Menu Navigation"),
            ],
        },
        "Q2_T1": {
            "error_status": "ConnectionTimeout: timeout",
            "retrieval_latency_ms": None,
            "chunks": [],
        },
    }
    doc_qrels, chunk_qrels, _ = build_initial_qrels(queries=queries, snapshots_by_url={}, in_index_expected_urls={"https://www.au.bank.in/fd"})
    doc_qrels, chunk_qrels, all_qrel_rows, _ = pool_and_update_qrels(
        queries=queries,
        experiment_results_list=[results_by_qid],
        doc_qrels_by_qid=doc_qrels,
        chunk_qrels_by_qid=chunk_qrels,
        in_index_expected_urls={"https://www.au.bank.in/fd"},
        snapshots_by_url={},
    )
    # Chunk relevance strictly distinguishes c_good vs unrelated c_header from SAME relevant URL
    assert chunk_qrels["Q1_T1"]["c_good"] == 3
    assert chunk_qrels["Q1_T1"].get("c_header", 0) < 2

    m = compute_experiment_metrics(
        experiment_name="bm25",
        queries=queries,
        results_by_qid=results_by_qid,
        doc_qrels_by_qid=doc_qrels,
        chunk_qrels_by_qid=chunk_qrels,
        in_index_expected_urls={"https://www.au.bank.in/fd"},
    )
    # Overall denominator INCLUDES failed Q2_T1 (100% + 0%) / 2 = 50%
    assert m["overall_all_queries"]["query_count"] == 2
    assert m["overall_all_queries"]["retrieval_error_rate_pct"] == 50.0
    assert m["overall_all_queries"]["recall_at_5_pct"] == 50.0
    # Successful queries only excludes Q2_T1 -> 100%
    assert m["successful_queries_only"]["query_count"] == 1
    assert m["successful_queries_only"]["recall_at_5_pct"] == 100.0


def test_real_benchmark_exclusions_hash_preservation_and_zero_llm_calls() -> None:
    cfg = _load_ret_cfg()
    manifest = prepare_retrieval_queries(eval_root=EVAL_ROOT, cfg=cfg)
    assert manifest["total_benchmark_scenarios"] == 100
    assert manifest["eligible_scenarios_count"] == 93
    assert manifest["excluded_scenarios_count"] == 7
    assert manifest["eligible_retrieval_queries_count"] == 105

    # Verify excluded items are strictly the 7 refusal / OOS / adversarial scenarios
    excluded_cats = {e["final_category"] for e in manifest["excluded_scenarios"]}
    assert excluded_cats == {
        "Customer support and escalation",
        "Out-of-scope questions",
        "Adversarial and prompt-injection questions",
    }
    assert all(e["expected_behavior"] == "refuse" for e in manifest["excluded_scenarios"])

    # Ensure zero LLM-judge / generation API calls can occur (even though orchestrator module defines GroundedGenerator)
    from metrics.phase7.no_llm_judge_guard import assert_no_evaluator_llm_calls
    import retrieval.generator as ret_gen_mod  # noqa: E402

    assert "metrics.llm_judge" not in sys.modules
    called: list[str] = []

    def _forbid(*args: Any, **kwargs: Any) -> Any:
        called.append("forbidden")
        raise AssertionError("LLM generation must not be invoked during retrieval evaluation.")

    orig_agen = ret_gen_mod.GroundedGenerator.agenerate
    ret_gen_mod.GroundedGenerator.agenerate = _forbid  # type: ignore[method-assign]
    try:
        with assert_no_evaluator_llm_calls() as guard:
            m2 = prepare_retrieval_queries(eval_root=EVAL_ROOT, cfg=cfg)
            assert m2["benchmark_sha256"] == manifest["benchmark_sha256"]
        assert guard["evaluator_llm_calls"] == 0
        assert not called
    finally:
        ret_gen_mod.GroundedGenerator.agenerate = orig_agen  # type: ignore[method-assign]


def test_ablation_isolation_disabled_reranker_and_dashboard(tmp_path: Path) -> None:
    cfg = _load_ret_cfg()

    class _FakeAdapter(ReadOnlyBackendRetrieverAdapter):
        def search_bm25(self, query: str, k: int | None = None):
            return [_doc("https://www.au.bank.in/other", 1, "b1", "Menu"), _doc("https://www.au.bank.in/fd", 2, "b2")], 12.0, {}

        def search_dense(self, query: str, k: int | None = None):
            return [_doc("https://www.au.bank.in/fd", 1, "d1")], 45.0, {}

    # 1. With disabled reranker (RERANKER_MODEL=""), Hybrid+Reranked must NOT execute or fabricate metrics
    adapter_disabled = _FakeAdapter(backend_cfg=_dummy_backend_cfg(reranker_model=""), eval_cfg=cfg)
    q = _sample_query("Q1_T1", ["https://www.au.bank.in/fd"])
    run_res = run_retrieval_experiments(
        adapter=adapter_disabled,
        queries=[q],
        out_dir=tmp_path / "exp_dis",
        resume=False,
        show_progress=False,
    )
    assert run_res["experiment_status"]["bm25"]["executed"] is True
    assert run_res["experiment_status"]["dense"]["executed"] is True
    assert run_res["experiment_status"]["hybrid_rrf"]["executed"] is True
    assert run_res["experiment_status"]["hybrid_reranked"]["executed"] is False
    assert (tmp_path / "exp_dis" / "bm25_results.jsonl").exists()
    assert (tmp_path / "exp_dis" / "dense_results.jsonl").exists()
    assert (tmp_path / "exp_dis" / "hybrid_rrf_results.jsonl").exists()
    assert not (tmp_path / "exp_dis" / "reranked_results.jsonl").exists()

    # Verify ablation computes actual deltas and dynamic dashboard renders cleanly
    doc_qrels, chunk_qrels, _ = build_initial_qrels(queries=[q], snapshots_by_url={}, in_index_expected_urls={"https://www.au.bank.in/fd"})
    exp_metrics = {
        ename: compute_experiment_metrics(
            experiment_name=ename,
            queries=[q],
            results_by_qid=eres,
            doc_qrels_by_qid=doc_qrels,
            chunk_qrels_by_qid=chunk_qrels,
            in_index_expected_urls={"https://www.au.bank.in/fd"},
        )
        for ename, eres in run_res["results_by_experiment"].items()
    }
    ab = compute_ablation_comparison(
        exp_metrics=exp_metrics,
        exp_status=run_res["experiment_status"],
        targets=cfg["targets"],
    )
    mrr_row = next(r for r in ab["comparison_rows"] if r["metric"] == "MRR@10")
    assert mrr_row["bm25"] == 0.5
    assert mrr_row["dense"] == 1.0
    assert mrr_row["dense_vs_bm25"] == "+0.5"
    assert mrr_row["hybrid_reranked"] == "UNAVAILABLE (Disabled)"

    fake_summary = {
        "query_manifest_summary": {"total_benchmark_scenarios": 100, "eligible_retrieval_queries_count": 1},
        "executed_queries_per_experiment": 1,
        "judgment_coverage": {"overall_judgment_coverage_pct": 100.0},
        "evaluator_llm_calls": 0,
        "ablation_comparison": ab,
        "experiment_status": run_res["experiment_status"],
        "latency_summary": {"hybrid_rrf": {"avg_latency_ms": 50.0, "p50_latency_ms": 50.0, "p95_latency_ms": 50.0}},
        "validation_summary": {"regression_tests_status": "PASSED", "benchmark_integrity": "FROZEN_SHA256_MATCH"},
    }
    dash = format_retrieval_dashboard(fake_summary, use_color=False)
    assert "AUREKA - RETRIEVAL QUALITY EVALUATION" in dash
    assert "OpenSearch Operations        : READ ONLY" in dash
    assert "Evaluator LLM Calls          : 0" in dash
    assert "N/A(Dis)" in dash
