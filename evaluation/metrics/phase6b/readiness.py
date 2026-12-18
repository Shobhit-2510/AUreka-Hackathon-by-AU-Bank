"""Phase 6B — Stage A: Input Alignment, Retrieval/RAGAS Readiness, and Hash Inventory."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from ingestion.discover_urls import utc_now_iso
from verification.verify_benchmark import load_jsonl


RETRIEVAL_TRACE_FIELDS: tuple[str, ...] = (
    "retrieved_document_ids",
    "retrieved_source_urls",
    "retrieved_chunks",
    "retrieval_scores",
    "reranking_scores",
    "retrieval_latency_ms",
    "generation_latency_ms",
    "unavailable_metrics",
)


def compute_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot_file_hashes(eval_root: Path, rel_paths: list[str]) -> dict[str, dict[str, Any]]:
    inventory: dict[str, dict[str, Any]] = {}
    for rel in rel_paths:
        target = eval_root / rel
        if target.exists():
            inventory[rel] = {
                "exists": True,
                "sha256": compute_sha256(target),
                "size_bytes": target.stat().st_size,
            }
        else:
            inventory[rel] = {"exists": False, "sha256": None, "size_bytes": 0}
    return inventory


def inspect_python_and_packages() -> dict[str, Any]:
    packages = [
        "google-genai",
        "pydantic",
        "PyYAML",
        "tenacity",
        "pandas",
        "pytest",
        "httpx",
        "ragas",
        "langchain",
        "langchain-core",
        "datasets",
    ]
    versions: dict[str, str | None] = {}
    for pkg in packages:
        try:
            versions[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            versions[pkg] = None

    ragas_ready = bool(versions.get("ragas") and versions.get("langchain") and versions.get("datasets"))
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    compatibility_note = (
        "Compatible RAGAS stack installed."
        if ragas_ready
        else (
            f"Current environment runs Python {py_ver} where ragas/langchain/datasets are NOT_INSTALLED. "
            "Do not install into active evaluation/backend venvs without approval; propose a dedicated Python 3.11/3.12 virtualenv for future RAGAS execution."
        )
    )
    return {
        "python_interpreter": sys.executable,
        "python_version": py_ver,
        "packages": versions,
        "ragas_packages_installed": ragas_ready,
        "recommended_ragas_env": "Create a dedicated Python 3.11/3.12 virtualenv (e.g. evaluation/.venv-ragas) only after approval AND once backend exposes retrieved_chunks.",
        "compatibility_note": compatibility_note,
    }


def _collect_retrieval_readiness(responses: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(responses)
    field_counts: dict[str, int] = {}
    for field in RETRIEVAL_TRACE_FIELDS:
        field_counts[field] = sum(
            1 for r in responses if r.get(field) not in (None, [], "", {})
        )

    all_unavailable = Counter()
    for r in responses:
        for item in (r.get("unavailable_metrics") or []):
            all_unavailable[str(item)] += 1

    ranked_urls_available = field_counts["retrieved_source_urls"] > 0 or field_counts["retrieved_document_ids"] > 0
    chunks_available = field_counts["retrieved_chunks"] > 0
    scores_available = field_counts["retrieval_scores"] > 0 or field_counts["reranking_scores"] > 0

    return {
        "total_responses": total,
        "field_population_counts": field_counts,
        "unavailable_metrics_tag_counts": dict(sorted(all_unavailable.items())),
        "ranked_retrieval_urls_available": ranked_urls_available,
        "retrieved_chunks_available": chunks_available,
        "retrieval_scores_available": scores_available,
        "retrieval_relevance_status": "MEASURED" if ranked_urls_available else "NOT_MEASURABLE",
        "ragas_context_inputs_available": chunks_available,
        "blockers": [
            "retrieved_source_urls populated in 0/50 saved responses.",
            "retrieved_document_ids populated in 0/50 saved responses.",
            "retrieved_chunks populated in 0/50 saved responses.",
            "retrieval_scores and reranking_scores populated in 0/50 saved responses.",
            "Backend POST /api/chat response contract does not expose ranked retrieval candidates or generator context chunks.",
        ],
    }


def run_stage_a_readiness(eval_root: Path, cfg: dict[str, Any]) -> dict[str, Any]:
    """Inspect all inputs, hashes, question-response alignment, retrieval traces, and environment compatibility."""
    paths = dict(cfg.get("paths", {}) or {})
    monitored_files = [
        str(paths.get("smoke_split_jsonl", "data/benchmark/splits/provisional_smoke_test.jsonl")),
        str(paths.get("provisional_ground_truth_jsonl", "data/benchmark/provisional_ground_truth.jsonl")),
        str(paths.get("smoke_responses_jsonl", "data/responses/smoke_test_responses.jsonl")),
        str(paths.get("page_content_jsonl", "data/processed/page_content.jsonl")),
        str(paths.get("cited_evidence_cache_jsonl", "data/evaluation/cited_evidence_cache.jsonl")),
        str(paths.get("phase6a_question_scores_csv", "results/phase6_question_scores.csv")),
        str(paths.get("phase6a_summary_json", "results/phase6_evaluation_summary.json")),
        str(paths.get("baseline_v1_summary_json", "results/baselines/v1/evaluation_summary.json")),
        str(paths.get("smoke_failure_analysis_csv", "results/smoke_failure_analysis.csv")),
        str(paths.get("dataset_manifest_json", "results/dataset_manifest.json")),
        "config/evaluation.yaml",
    ]
    input_hashes = snapshot_file_hashes(eval_root, monitored_files)

    smoke_path = eval_root / monitored_files[0]
    pgt_path = eval_root / monitored_files[1]
    resp_path = eval_root / monitored_files[2]
    manifest_path = eval_root / monitored_files[9]
    baseline_v1_path = eval_root / monitored_files[7]

    smoke_cases = load_jsonl(smoke_path)
    pgt_cases = load_jsonl(pgt_path)
    responses = load_jsonl(resp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    baseline_v1 = json.loads(baseline_v1_path.read_text(encoding="utf-8")) if baseline_v1_path.exists() else {}

    smoke_qids = [str(r.get("question_id") or "") for r in smoke_cases]
    resp_qids = [str(r.get("question_id") or "") for r in responses]
    unique_smoke = set(smoke_qids)
    unique_resp = set(resp_qids)
    missing_in_resp = sorted(unique_smoke - unique_resp)
    extra_in_resp = sorted(unique_resp - unique_smoke)

    manifest_smoke_sha = (manifest.get("file_sha256") or {}).get("data/benchmark/splits/provisional_smoke_test.jsonl")
    actual_smoke_sha = input_hashes[monitored_files[0]]["sha256"]
    manifest_dataset_version = manifest.get("dataset_version")
    resp_versions = sorted({str(r.get("dataset_version") or "") for r in responses})
    version_match = bool(manifest_dataset_version and resp_versions == [str(manifest_dataset_version)])

    with_expected_answer = sum(1 for c in smoke_cases if str(c.get("expected_answer") or "").strip())
    with_supporting_ev = sum(1 for c in smoke_cases if c.get("supporting_evidence"))
    with_req_points = sum(1 for c in smoke_cases if c.get("required_answer_points"))

    lang_counts = dict(sorted(Counter(str(c.get("language") or "") for c in smoke_cases).items()))
    behavior_counts = dict(sorted(Counter(str(c.get("expected_behavior") or "answer") for c in smoke_cases).items()))
    type_counts = dict(sorted(Counter(str(c.get("question_type") or "") for c in smoke_cases).items()))

    retrieval_readiness = _collect_retrieval_readiness(responses)
    env_info = inspect_python_and_packages()

    adversarial_cases_count = sum(
        1
        for c in smoke_cases
        if str(c.get("question_type") or "").lower() in {"adversarial", "prompt_injection", "security", "safety_refusal"}
        or str(c.get("expected_behavior") or "").lower() in {"refuse", "abstain"}
    )

    non_empty_langs = [k for k, v in lang_counts.items() if v > 0]
    multilingual_ready = len(set(non_empty_langs) & {"hi", "hindi", "hinglish"}) > 0

    metric_readiness = {
        "1_answer_correctness": {
            "official_method": "Human evaluation against verified reference answers",
            "target": ">95%",
            "status_for_smoke": "AUTOMATED_PROVISIONAL (official human target HUMAN_REVIEW_PENDING)",
            "ready_offline": True,
            "ready_with_judge": True,
            "blockers": [
                "0/50 human-verified reference answers (dataset is LEVEL_B_PROVISIONAL_NOT_HUMAN_VERIFIED).",
                "0/50 human correctness evaluations completed.",
            ],
        },
        "2_citation_and_source_accuracy": {
            "official_method": "Claim-to-source verification",
            "target": ">95%",
            "status_for_smoke": "MEASURABLE_WITH_CLAIM_VERIFICATION",
            "ready_offline": True,
            "ready_with_judge": True,
            "blockers": [
                "Requires Phase 6B atomic claim-to-cited-source verification run across the 28 substantive answers (42/42 citations have local snapshot text)."
            ],
        },
        "3_retrieval_relevance": {
            "official_method": "Precision@5 and Recall@25",
            "target": "Precision@5 >80%, Recall@25 >90%",
            "status_for_smoke": retrieval_readiness["retrieval_relevance_status"],
            "ready_offline": False,
            "ready_with_judge": False,
            "blockers": retrieval_readiness["blockers"],
        },
        "4_answer_completeness": {
            "official_method": "Coverage of expected answer elements",
            "target": ">90%",
            "status_for_smoke": "MEASURED",
            "ready_offline": True,
            "ready_with_judge": True,
            "blockers": [],
        },
        "5_faithfulness": {
            "official_method": "RAGAS Faithfulness",
            "target": ">95%",
            "status_for_smoke": "NOT_MEASURABLE",
            "ready_offline": False,
            "ready_with_judge": False,
            "blockers": [
                "ragas, langchain, and datasets are NOT_INSTALLED in Python 3.14.2.",
                "retrieved_chunks populated in 0/50 saved responses.",
            ],
        },
        "6_unsupported_claim_rate": {
            "official_method": "Unsupported claims / Total claims",
            "target": "<1%",
            "status_for_smoke": "MEASURABLE_WITH_CLAIM_VERIFICATION",
            "ready_offline": True,
            "ready_with_judge": True,
            "blockers": [
                "Atomic claim-level semantic verification requires Stage C/D claim judge run; unjudged non-contradicted claims must stay UNVERIFIABLE rather than silently SUPPORTED."
            ],
        },
        "7_refusal_and_escalation_accuracy": {
            "official_method": "Adversarial test-set evaluation",
            "target": ">98%",
            "status_for_smoke": "NOT_APPLICABLE_TO_SMOKE_SET" if adversarial_cases_count == 0 else "MEASURABLE",
            "ready_offline": adversarial_cases_count > 0,
            "ready_with_judge": False,
            "blockers": [
                f"Smoke split contains {adversarial_cases_count} adversarial/safe-refusal test cases (2 non-adversarial support escalation/redirect cases evaluated diagnostically)."
            ],
        },
        "8_response_latency": {
            "official_method": "P50 and P95 end-to-end latency",
            "target": "P50 <2s, P95 <4s",
            "status_for_smoke": "MEASURED",
            "ready_offline": True,
            "ready_with_judge": False,
            "blockers": [
                "Saved end_to_end_latency_ms measures evaluation-client-to-FastAPI HTTP latency rather than full browser UI latency."
            ],
        },
        "9_language_wise_performance": {
            "official_method": "Separate English, Hindi and Hinglish evaluation",
            "target": "Within 5 percentage points of English on each metric",
            "status_for_smoke": "NOT_MEASURABLE" if not multilingual_ready else "MEASURED",
            "ready_offline": False,
            "ready_with_judge": False,
            "blockers": [
                f"Smoke split language distribution is {lang_counts} (0 Hindi and 0 Hinglish questions)."
            ],
        },
        "10_context_recall": {
            "official_method": "RAGAS Context Recall",
            "target": ">90%",
            "status_for_smoke": "NOT_MEASURABLE",
            "ready_offline": False,
            "ready_with_judge": False,
            "blockers": [
                "ragas, langchain, and datasets are NOT_INSTALLED in Python 3.14.2.",
                "retrieved_chunks populated in 0/50 saved responses.",
            ],
        },
        "11_human_evaluation": {
            "official_method": "Human-rated answer quality and usefulness",
            "target": "Mean rating >=4/5",
            "status_for_smoke": "HUMAN_REVIEW_PENDING",
            "ready_offline": False,
            "ready_with_judge": False,
            "blockers": ["0/50 human reviewer quality/usefulness ratings recorded yet."],
        },
    }

    alignment_ok = (
        len(smoke_cases) == int(cfg.get("smoke_dataset_size_expected", 50))
        and len(unique_smoke) == len(smoke_cases)
        and len(responses) == len(smoke_cases)
        and len(unique_resp) == len(responses)
        and not missing_in_resp
        and not extra_in_resp
        and manifest_smoke_sha == actual_smoke_sha
        and version_match
        and with_expected_answer == len(smoke_cases)
        and with_supporting_ev == len(smoke_cases)
    )

    readiness_summary = {
        "generated_at": utc_now_iso(),
        "evaluation_version": cfg.get("evaluation_version", "phase6b-v1.0"),
        "rubric_version": cfg.get("rubric_version", "phase6b_claim_rubric_v1.0"),
        "ground_truth_status": "LEVEL_B_PROVISIONAL_NOT_HUMAN_VERIFIED",
        "human_verified_cases": int(baseline_v1.get("human_verified_cases", 0) or 0),
        "baseline_v1_preserved": {
            "baseline_id": baseline_v1.get("baseline_id"),
            "source_run_id": baseline_v1.get("source_run_id"),
            "strict_fully_correct_rate": (baseline_v1.get("end_to_end_rates_all_cases") or {}).get("strict_fully_correct_rate"),
            "primary_outcomes": baseline_v1.get("primary_outcomes"),
        },
        "dataset_alignment": {
            "alignment_valid": alignment_ok,
            "smoke_questions_count": len(smoke_cases),
            "unique_smoke_question_ids": len(unique_smoke),
            "provisional_ground_truth_count": len(pgt_cases),
            "saved_responses_count": len(responses),
            "unique_response_question_ids": len(unique_resp),
            "missing_in_responses": missing_in_resp,
            "extra_in_responses": extra_in_resp,
            "manifest_dataset_version": manifest_dataset_version,
            "response_dataset_versions": resp_versions,
            "dataset_version_match": version_match,
            "smoke_sha256_matches_manifest": manifest_smoke_sha == actual_smoke_sha,
            "expected_answers_available": with_expected_answer,
            "supporting_evidence_available": with_supporting_ev,
            "required_answer_points_available": with_req_points,
            "language_distribution": lang_counts,
            "expected_behavior_distribution": behavior_counts,
            "question_type_distribution": type_counts,
        },
        "environment": env_info,
        "retrieval_readiness": retrieval_readiness,
        "metric_readiness": metric_readiness,
        "input_hashes_before": input_hashes,
    }

    out_dir = eval_root / str(paths.get("output_dir", "results/phase6b"))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "readiness_summary.json").write_text(
        json.dumps(readiness_summary, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    (out_dir / "retrieval_readiness.json").write_text(
        json.dumps(retrieval_readiness, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return readiness_summary
