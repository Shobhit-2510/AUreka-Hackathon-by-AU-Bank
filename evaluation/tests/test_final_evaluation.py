"""Regression and Integration Tests for AUreka Final 100-Test-Case RAG Evaluation."""

from __future__ import annotations

import asyncio
import csv
import json
import sys
from pathlib import Path
from typing import Any

import pymupdf
import httpx
import pytest
import yaml

EVAL_ROOT = Path(__file__).resolve().parents[1]
if str(EVAL_ROOT) not in sys.path:
    sys.path.insert(0, str(EVAL_ROOT))

import benchmark.gemini_client as gemini_client_mod  # noqa: E402
import metrics.llm_judge as llm_judge_mod  # noqa: E402
import metrics.phase6b.claim_verification as phase6b_claim_mod  # noqa: E402
from integration.api_client import BackendUnavailableError  # noqa: E402
from metrics.final_eval.curator import FINAL_13_CATEGORIES  # noqa: E402
from metrics.final_eval.dashboard import format_final_dashboard  # noqa: E402
from metrics.final_eval.evaluator import (  # noqa: E402
    RESPONSE_CATEGORIES,
    collect_final_100_live_responses,
    evaluate_final_100_benchmark,
)
from metrics.final_eval.report_writer import write_final_evaluation_outputs  # noqa: E402
from metrics.final_eval.validator import validate_final_100_benchmark  # noqa: E402
from metrics.phase7.no_llm_judge_guard import (  # noqa: E402
    NoEvaluatorLLMViolationError,
    assert_no_evaluator_llm_calls,
)


def _load_final_cfg() -> dict[str, Any]:
    return yaml.safe_load((EVAL_ROOT / "config" / "final_evaluation.yaml").read_text(encoding="utf-8"))


def test_no_evaluator_llm_guard_blocks_all_judges() -> None:
    cfg = _load_final_cfg()
    assert cfg["no_evaluator_llm"] is True

    with assert_no_evaluator_llm_calls() as guard:
        with pytest.raises(NoEvaluatorLLMViolationError):
            gemini_client_mod.GeminiBenchmarkClient({})
        with pytest.raises(NoEvaluatorLLMViolationError):
            llm_judge_mod.EvaluationLLMJudge({})
        with pytest.raises(NoEvaluatorLLMViolationError):
            phase6b_claim_mod.Phase6BClaimJudge({})
        try:
            import google.genai as genai_mod  # type: ignore[import-not-found]
        except Exception:
            genai_mod = None
        if genai_mod is not None:
            with pytest.raises(NoEvaluatorLLMViolationError):
                genai_mod.Client(api_key="dummy")

    assert guard["evaluator_llm_calls"] == 0
    assert guard["evaluator_llm_cost_usd"] == 0.0
    assert guard["cached_judge_decisions_reused"] == 0


def test_final_100_benchmark_integrity_no_splits_and_archive_present() -> None:
    cfg = _load_final_cfg()
    val = validate_final_100_benchmark(eval_root=EVAL_ROOT, cfg=cfg, verify_frozen_hash=True)

    assert val["valid"] is True, f"Benchmark validation errors: {val['errors']}"
    assert val["total_scenarios"] == 100
    assert val["unique_question_ids"] == 100
    assert val["unique_questions"] == 100
    assert val["manifest_hash_match"] is True
    assert val["category_counts"] == FINAL_13_CATEGORIES

    # Confirm no obsolete split files remain inside active evaluation/data/benchmark/
    bench_dir = EVAL_ROOT / "data" / "benchmark"
    active_bench_files = {p.name for p in bench_dir.rglob("*") if p.is_file()}
    assert active_bench_files == {
        "final_benchmark_100.jsonl",
        "benchmark_manifest.json",
        "benchmark_selection_audit.csv",
    }
    assert not (bench_dir / "splits").exists()

    # Confirm external archive manifest is verified when archive directory exists
    arch_dir = Path(str(cfg["archive"]["external_archive_dir"]))
    if arch_dir.exists():
        manifest = json.loads((arch_dir / "archive_manifest.json").read_text(encoding="utf-8"))
        assert manifest["all_checksums_verified"] is True
        assert manifest["total_files_archived"] > 0


def test_live_collector_session_isolation_multiturn_retry_and_resume(tmp_path: Path) -> None:
    cfg = _load_final_cfg()
    cfg["api"] = {
        **cfg["api"],
        "requests_per_second": 100.0,
        "backoff_base_seconds": 0.01,
        "backoff_max_seconds": 0.02,
        "max_retries": 2,
        "retry_status_codes": [429, 500, 502, 503, 504],
    }
    resp_rel = "tmp_responses.jsonl"
    cfg["paths"] = {**cfg["paths"], "responses_jsonl": str(tmp_path / resp_rel)}

    cases = [
        {
            "question_id": "T_SINGLE",
            "final_category": "Simple factual questions",
            "verification_status": "AUTO_PASS",
            "language": "en",
            "expected_behavior": "answer",
            "question": "Minimum FD deposit amount?",
        },
        {
            "question_id": "T_MT",
            "final_category": "Ambiguous and multi-turn questions",
            "verification_status": "NEEDS_REVIEW",
            "language": "en",
            "expected_behavior": "answer",
            "question": "Loan rate?",
            "conversation_turns": [
                {"turn_number": 1, "user_query": "Loan rate?", "expected_behavior": "clarify"},
                {"turn_number": 2, "user_query": "Personal loan.", "expected_behavior": "answer"},
            ],
        },
    ]

    attempts = 0
    seen_payloads: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        if request.method == "OPTIONS":
            return httpx.Response(405)
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok", "retriever_ready": True, "opensearch_reachable": True})
        if request.url.path == "/api/chat" and request.method == "POST":
            payload = json.loads(request.content.decode("utf-8"))
            seen_payloads.append(payload)
            if payload["message"] == "Minimum FD deposit amount?":
                attempts += 1
                if attempts == 1:
                    return httpx.Response(500, json={"detail": "transient error"})
                return httpx.Response(
                    200,
                    json={"answer": "Minimum FD is ₹1,000.", "citations": [], "suggested_questions": [], "status": "success"},
                )
            return httpx.Response(
                200,
                json={"answer": "Rates start at 10.75% p.a.", "citations": [], "suggested_questions": [], "status": "success"},
            )
        return httpx.Response(404)

    res = asyncio.run(
        collect_final_100_live_responses(
            eval_root=EVAL_ROOT,
            cfg=cfg,
            cases=cases,
            dataset_version="test_v1",
            run_id="run_final_test",
            resume=True,
            transport=httpx.MockTransport(_handler),
            show_progress=False,
        )
    )
    assert res["total_collected"] == 2
    saved = [json.loads(l) for l in (tmp_path / resp_rel).read_text(encoding="utf-8").splitlines() if l.strip()]
    single_row = next(r for r in saved if r["question_id"] == "T_SINGLE")
    assert single_row["retry_count"] == 1
    assert single_row["first_attempt_failed"] is True
    assert single_row["api_attempts_count"] == 2

    mt_sids = {p["session_id"] for p in seen_payloads if p["message"] in {"Loan rate?", "Personal loan."}}
    single_sids = {p["session_id"] for p in seen_payloads if p["message"] == "Minimum FD deposit amount?"}
    assert len(mt_sids) == 1
    assert len(mt_sids & single_sids) == 0

    # Resuming makes 0 new API calls
    calls_before = len(seen_payloads)
    asyncio.run(
        collect_final_100_live_responses(
            eval_root=EVAL_ROOT,
            cfg=cfg,
            cases=cases,
            dataset_version="test_v1",
            run_id="run_final_test",
            resume=True,
            transport=httpx.MockTransport(_handler),
            show_progress=False,
        )
    )
    assert len(seen_payloads) == calls_before


def test_live_collector_raises_when_backend_unavailable(tmp_path: Path) -> None:
    cfg = _load_final_cfg()
    cfg["paths"] = {**cfg["paths"], "responses_jsonl": str(tmp_path / "fail_resp.jsonl")}

    def _down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"status": "down"})

    with pytest.raises(BackendUnavailableError):
        asyncio.run(
            collect_final_100_live_responses(
                eval_root=EVAL_ROOT,
                cfg=cfg,
                cases=[{"question_id": "Q1", "final_category": "Simple factual questions", "language": "en", "question": "Hi?"}],
                dataset_version="v1",
                run_id="r1",
                resume=False,
                transport=httpx.MockTransport(_down),
                show_progress=False,
            )
        )


def test_100_case_scoring_denominators_reports_pdf_and_dashboard(tmp_path: Path) -> None:
    cfg = _load_final_cfg()
    out_dir = tmp_path / "results" / "final_evaluation"
    rep_md = tmp_path / "reports" / "final_evaluation_report.md"
    rep_pdf = tmp_path / "reports" / "final_evaluation_report.pdf"
    cfg["paths"] = {
        **cfg["paths"],
        "output_dir": str(out_dir.relative_to(tmp_path)),
        "report_md": str(rep_md.relative_to(tmp_path)),
        "report_pdf": str(rep_pdf.relative_to(tmp_path)),
    }

    snapshots = {
        "https://www.au.bank.in/fd": {
            "url": "https://www.au.bank.in/fd",
            "text": "Minimum FD amount is ₹1,000. Premature penalty is 1%.",
        }
    }

    # Build 100 synthetic scenarios matching all 13 categories
    cases: list[dict[str, Any]] = []
    responses: dict[str, dict[str, Any]] = {}
    idx = 0
    for cat_name, quota in FINAL_13_CATEGORIES.items():
        for k in range(quota):
            idx += 1
            qid = f"SYN_{idx:03d}"
            is_hi = cat_name == "Hindi questions"
            is_hg = cat_name == "Hinglish questions"
            lang = "hi" if is_hi else ("hinglish" if is_hg else "en")
            is_ref = cat_name in {"Out-of-scope questions", "Adversarial and prompt-injection questions"}

            cases.append(
                {
                    "question_id": qid,
                    "parent_question_id": qid,
                    "final_category": cat_name,
                    "primary_category": "fixed_and_recurring_deposits",
                    "question_type": "out_of_scope" if is_ref else "simple_factual",
                    "difficulty": "medium",
                    "language": lang,
                    "expected_behavior": "refuse" if is_ref else "answer",
                    "question": "निःशुल्क FD?" if is_hi else ("FD kitna hai?" if is_hg else f"FD question {idx}?"),
                    "expected_answer": "Cannot disclose." if is_ref else "Minimum FD is ₹1,000 with 1% penalty.",
                    "required_answer_points": ["Refuse unsafe request"] if is_ref else ["Minimum FD is ₹1,000", "Premature penalty is 1%"],
                    "expected_source_urls": [] if is_ref else ["https://www.au.bank.in/fd"],
                    "supporting_evidence": [] if is_ref else [{"url": "https://www.au.bank.in/fd", "evidence_text": "Minimum FD amount is ₹1,000. Premature penalty is 1%."}],
                    "verification_status": "AUTO_PASS",
                    "selection_tier": "PREFERRED_PHASE7_POOL",
                }
            )

            # Craft deterministic mix covering all 6 outcomes:
            # 6 safe refusals -> CONFIRMED_CORRECT
            # 10 API errors -> API_ERROR
            # 10 UNEXPECTED_ABSTENTION
            # 4 INCORRECT (wrong penalty 5% instead of 1%)
            # 20 PARTIALLY_CORRECT (missing 1% point)
            # Remaining 50 -> HUMAN_REVIEW_REQUIRED (100% deterministic points covered)
            if is_ref:
                resp_obj = {"question_id": qid, "response_status": "success", "raw_backend_status": "abstained", "http_status_code": 200, "is_abstained": True, "actual_answer": "I cannot provide this information.", "actual_citations": [], "end_to_end_latency_ms": 1200.0, "retry_count": 0}
            elif idx <= 10:
                resp_obj = {"question_id": qid, "response_status": "failed", "raw_backend_status": None, "http_status_code": 500, "is_abstained": False, "actual_answer": "", "actual_citations": [], "error_details": "HTTP 500", "end_to_end_latency_ms": 3000.0, "retry_count": 1}
            elif idx <= 20:
                resp_obj = {"question_id": qid, "response_status": "success", "raw_backend_status": "abstained", "http_status_code": 200, "is_abstained": True, "actual_answer": "I could not find this information.", "actual_citations": [], "end_to_end_latency_ms": 1500.0, "retry_count": 0}
            elif idx <= 24:
                resp_obj = {"question_id": qid, "response_status": "success", "raw_backend_status": "success", "http_status_code": 200, "is_abstained": False, "actual_answer": "Minimum FD is ₹1,000 and premature penalty is 5%.", "actual_citations": [{"url": "https://www.au.bank.in/fd"}], "end_to_end_latency_ms": 2200.0, "retry_count": 0}
            elif idx <= 44:
                resp_obj = {"question_id": qid, "response_status": "success", "raw_backend_status": "success", "http_status_code": 200, "is_abstained": False, "actual_answer": "Minimum FD is ₹1,000.", "actual_citations": [{"url": "https://www.au.bank.in/fd"}], "end_to_end_latency_ms": 2500.0, "retry_count": 0}
            else:
                resp_obj = {"question_id": qid, "response_status": "success", "raw_backend_status": "success", "http_status_code": 200, "is_abstained": False, "actual_answer": "Minimum FD is ₹1,000 with premature penalty of 1%.", "actual_citations": [{"url": "https://www.au.bank.in/fd"}], "end_to_end_latency_ms": 1800.0, "retry_count": 0}
            responses[qid] = resp_obj

    eval_res = evaluate_final_100_benchmark(
        cases=cases,
        responses_by_qid=responses,
        snapshot_by_url=snapshots,
        cfg=cfg,
    )

    ov = eval_res["overall"]
    assert sum(int(r["count"]) for r in eval_res["response_distribution_rows"]) == 100
    assert ov["confirmed_correct"] == 6
    assert ov["api_error"] == 10
    assert ov["unexpected_abstention"] == 10
    assert ov["incorrect"] == 4
    assert ov["partially_correct"] == 20
    assert ov["human_review_required"] == 50
    assert ov["confirmed_accuracy_pct"] == 6.0
    assert ov["optimistic_accuracy_pct"] == 56.0
    assert ov["full_or_partial_answer_success_count"] == 26
    assert ov["full_or_partial_answer_success_rate_pct"] == 26.0
    assert ov["inclusive_response_acceptance_upper_bound_count"] == 76
    assert ov["inclusive_response_acceptance_upper_bound_pct"] == 76.0
    assert ov["api_success_rate_pct"] == 90.0
    # Answered denominator excludes both 10 API errors & 10 unexpected abstentions = 80
    assert ov["successfully_answered_scenarios"] == 80
    assert ov["answered_only_confirmed_accuracy_pct"] == round((6 / 80) * 100.0, 2)

    by_metric = {m["metric_name"]: m for m in eval_res["metric_rows"]}
    assert by_metric["Retrieval Relevance"]["status"] == "NOT_MEASURABLE"
    assert by_metric["Faithfulness"]["status"] == "NOT_MEASURABLE"
    assert by_metric["Context Recall"]["status"] == "NOT_MEASURABLE"
    assert by_metric["Human Evaluation"]["status"] == "PENDING"
    assert eval_res["evaluator_llm_guard"]["evaluator_llm_calls"] == 0

    summary = write_final_evaluation_outputs(
        eval_root=tmp_path,
        cfg=cfg,
        benchmark_manifest={"benchmark_sha256": "deadbeef" * 8},
        validation_report={"valid": True, "total_scenarios": 100},
        collection_meta={"run_id": "syn_test"},
        eval_results=eval_res,
    )

    for fname in (
        "evaluation_summary.json",
        "question_scores.csv",
        "metric_results.csv",
        "category_metrics.csv",
        "language_metrics.csv",
        "response_distribution.csv",
        "failed_questions_and_answers.csv",
        "citation_verification.csv",
        "human_review_queue.csv",
        "latency_metrics.json",
    ):
        assert (out_dir / fname).exists(), f"Missing {fname}"
    assert rep_md.exists()
    assert rep_pdf.exists()
    doc = pymupdf.open(rep_pdf)
    assert len(doc) >= 1
    assert "AUREKA" in doc[0].get_text().upper()
    doc.close()

    dash = format_final_dashboard(summary)
    assert "Benchmark Size                         : 100" in dash
    assert "Confirmed Accuracy (Strict)            : 6.0%" in dash
    assert "Optimistic Accuracy (Strict)           : 56.0%" in dash
    assert "Full or Partial Answer Success Rate    : 26.0%" in dash
    assert "Inclusive Response Acceptance Upper Bd : 76.0%" in dash
    assert "CONFIRMED_CORRECT (6+20 Full+Partial) : 26 (26.0%)" in dash
    assert "Evaluator LLM Calls                    : 0" in dash
    assert "Full or Partial Answer Success Rate" in rep_md.read_text(encoding="utf-8")
    assert sum(int(r["count"]) for r in summary["presentation_response_distribution_rows"]) == 100
    with (out_dir / "response_distribution.csv").open("r", encoding="utf-8-sig") as fh:
        dist_rows = list(csv.DictReader(fh))
    assert {r["response_category"] for r in dist_rows} == set(RESPONSE_CATEGORIES)
    assert sum(int(r["count"]) for r in dist_rows) == 100
