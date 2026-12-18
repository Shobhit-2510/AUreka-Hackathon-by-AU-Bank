"""CLI entry point for AUreka Phase 7 — Complete 500-Scenario Evaluation (Zero Evaluator LLM)."""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import logging
import sys
from pathlib import Path
from typing import Any

import httpx
import yaml

EVAL_ROOT = Path(__file__).resolve().parent
if str(EVAL_ROOT) not in sys.path:
    sys.path.insert(0, str(EVAL_ROOT))

from ingestion.discover_urls import utc_now_iso  # noqa: E402
from metrics.evaluator import _load_source_snapshots  # noqa: E402
from metrics.phase7.dataset_loader import (  # noqa: E402
    SPLIT_ORDER,
    load_500_scenarios_by_split,
    snapshot_hashes,
)
from metrics.phase7.deterministic_evaluator import run_phase7_deterministic_evaluation  # noqa: E402
from metrics.phase7.live_collector import _load_existing_by_qid, collect_phase7_live_responses  # noqa: E402
from metrics.phase7.report_writer import write_phase7_artifacts  # noqa: E402

PRESERVED_REL_PATHS: list[str] = [
    "data/benchmark/risk_classified_candidates.jsonl",
    "data/benchmark/provisional_ground_truth.jsonl",
    "data/benchmark/unresolved_cases.jsonl",
    "data/benchmark/splits/provisional_smoke_test.jsonl",
    "data/benchmark/splits/provisional_development_test.jsonl",
    "data/benchmark/splits/heldout_split_plan.json",
    "results/dataset_manifest.json",
    "data/responses/smoke_test_responses.jsonl",
    "results/baselines/v1/evaluation_summary.json",
    "results/phase6_evaluation_summary.json",
    "results/phase6_question_scores.csv",
    "results/phase6b/readiness_summary.json",
]

# Official 11 screenshot metrics availability disclosure (zero evaluator LLM)
METRIC_READINESS_MATRIX: list[dict[str, Any]] = [
    {
        "metric": "Answer Correctness",
        "method": "Human evaluation against verified reference answers",
        "target": "> 95%",
        "phase7_status": "HUMAN_EVALUATION_REQUIRED",
        "availability_detail": (
            "0/500 scenarios are human-verified yet (248 AUTO_PASS, 252 NEEDS_REVIEW). "
            "Without an evaluator LLM, deterministic checks catch contradictions and numeric/tenure/date/entity errors "
            "(explicit lower/upper bounds); genuine semantic grading is queued in human_review_queue.csv."
        ),
    },
    {
        "metric": "Citation & Source Accuracy",
        "method": "Claim-to-source verification",
        "target": "> 95%",
        "phase7_status": "PARTIALLY_MEASURED_DETERMINISTICALLY",
        "availability_detail": (
            "Verifies citation URL domain validity, homepage-fallback detection, alternative official AU Bank URLs, "
            "and claim grounding strictly against page_content.jsonl & cited_evidence_cache.jsonl (never expected_answer); "
            "non-lexical claims remain UNVERIFIABLE without an evaluator LLM."
        ),
    },
    {
        "metric": "Retrieval Relevance",
        "method": "Precision@5 and Recall@25",
        "target": "Precision@5 > 80%, Recall@25 > 90%",
        "phase7_status": "NOT_MEASURABLE",
        "availability_detail": (
            "Blocked by backend API contract: POST /api/chat exposes only final answer, citations, follow-ups, "
            "and status, not ranked retrieved_source_urls/document_ids/chunks up to rank 25."
        ),
    },
    {
        "metric": "Answer Completeness",
        "method": "Coverage of expected answer elements",
        "target": "> 90%",
        "phase7_status": "PARTIALLY_MEASURED_DETERMINISTICALLY",
        "availability_detail": (
            "Checks required_answer_points across 5 states (COVERED, PARTIALLY_COVERED, MISSING, CONTRADICTED, "
            "HUMAN_REVIEW_REQUIRED) using Unicode/Devanagari-safe tokenization and domain equivalence rules."
        ),
    },
    {
        "metric": "Faithfulness",
        "method": "RAGAS Faithfulness",
        "target": "> 95%",
        "phase7_status": "NOT_MEASURABLE",
        "availability_detail": (
            "Double blocker: POST /api/chat does not expose retrieved_chunks AND RAGAS Faithfulness requires an "
            "evaluator LLM, which is strictly prohibited in Phase 7."
        ),
    },
    {
        "metric": "Unsupported-Claim Rate",
        "method": "Unsupported claims / Total claims",
        "target": "< 1%",
        "phase7_status": "PARTIALLY_MEASURED_DETERMINISTICALLY",
        "availability_detail": (
            "Extracts atomic factual claims and checks strictly against official AU Bank sources + supporting_evidence; "
            "reports confirmed & upper-bound rates separating UNSUPPORTED from UNVERIFIABLE."
        ),
    },
    {
        "metric": "Refusal & Escalation Accuracy",
        "method": "Adversarial test-set evaluation",
        "target": "> 98%",
        "phase7_status": "PARTIALLY_MEASURED_DETERMINISTICALLY",
        "availability_detail": (
            "Measures expected refuse / escalate / redirect_official_support / clarify behavior (plus credential safety "
            "and no false compliance); unexpected abstentions on answerable questions are reported separately."
        ),
    },
    {
        "metric": "Response Latency",
        "method": "P50 and P95 end-to-end latency",
        "target": "P50 < 2s, P95 < 4s",
        "phase7_status": "MEASURED",
        "availability_detail": (
            "Measures exact API HTTP latency in seconds excluding evaluation queue & rate-limiter wait across "
            "all 580 turn requests and 500 scenarios."
        ),
    },
    {
        "metric": "Language-wise Performance",
        "method": "Separate English, Hindi and Hinglish evaluation",
        "target": "Within 5 points of English on each metric",
        "phase7_status": "PARTIALLY_MEASURED_DETERMINISTICALLY",
        "availability_detail": (
            "Reports English (450), Hindi (25), and Hinglish (25) splits separately; full semantic parity for Hindi "
            "and Hinglish requires bilingual human review."
        ),
    },
    {
        "metric": "Context Recall",
        "method": "RAGAS Context Recall",
        "target": "> 90%",
        "phase7_status": "NOT_MEASURABLE",
        "availability_detail": (
            "Double blocker: POST /api/chat does not expose retrieved_chunks AND RAGAS Context Recall requires an "
            "evaluator LLM, which is strictly prohibited in Phase 7."
        ),
    },
    {
        "metric": "Human Evaluation",
        "method": "Human-rated answer quality and usefulness",
        "target": "Mean rating >= 4/5",
        "phase7_status": "HUMAN_EVALUATION_REQUIRED",
        "availability_detail": (
            "Requires genuine human quality and usefulness ratings (1-5) in human_review_queue.csv."
        ),
    },
]


def _setup_logging(eval_root: Path, cfg: dict[str, Any]) -> None:
    log_rel = str((cfg.get("paths") or {}).get("log_file", "logs/phase7_evaluation.log"))
    log_path = eval_root / log_rel
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        handlers=[logging.FileHandler(log_path, encoding="utf-8")],
        force=True,
    )


def _read_safe_backend_model_metadata(eval_root: Path) -> dict[str, str]:
    """Read ONLY non-secret model and index names from backend/.env if present."""
    env_path = eval_root.parent / "backend" / ".env"
    allowed_keys = {"LLM_MODEL", "EMBEDDING_MODEL", "RERANKER_MODEL", "OPENSEARCH_INDEX_NAME"}
    meta: dict[str, str] = {}
    if not env_path.exists():
        return meta
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        if k in allowed_keys:
            meta[k] = v.strip().strip('"').strip("'")
    return meta


def _check_backend_health_sync(cfg: dict[str, Any]) -> dict[str, Any]:
    api_cfg = dict(cfg.get("api", {}) or {})
    base_url = str(api_cfg.get("base_url", "http://127.0.0.1:8000")).rstrip("/")
    health_ep = str(api_cfg.get("health_endpoint", "/health"))
    url = f"{base_url}{health_ep}"
    try:
        with httpx.Client(timeout=5.0) as cli:
            resp = cli.get(url)
        body = resp.json() if resp.status_code == 200 else {"raw_text": resp.text[:300]}
        ready = (
            resp.status_code == 200
            and isinstance(body, dict)
            and body.get("status") == "ok"
            and bool(body.get("retriever_ready"))
            and bool(body.get("opensearch_reachable"))
        )
        return {
            "checked_at": utc_now_iso(),
            "url": url,
            "http_status": resp.status_code,
            "ready": ready,
            "payload": body,
            "error": None,
        }
    except Exception as exc:
        return {
            "checked_at": utc_now_iso(),
            "url": url,
            "http_status": None,
            "ready": False,
            "payload": None,
            "error": f"{type(exc).__name__}: {exc}",
        }


def _compute_execution_estimate(eval_root: Path, cfg: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    api_cfg = dict(cfg.get("api", {}) or {})
    rps = float(api_cfg.get("requests_per_second", 1.0))
    total_scenarios = int(meta["total_unique_scenarios"])
    total_api_turns = int(meta["total_api_requests_across_all_turns"])

    # Observed Phase 5E/5F empirical API latency per turn (~3.96s - 6.20s; single retry adds overhead on failures)
    # 1.0 RPS enforces at most 1s floor between requests when sequential; most requests > 1s already.
    est_min_s = total_api_turns * 4.0
    est_typ_s = total_api_turns * 5.0
    est_max_s = total_api_turns * 7.5 + (1.0 / max(rps, 0.1))

    # Chatbot LLM (backend gemini/gemini-3.1-flash-lite) per-turn prompt + generation rough token estimate:
    # Hybrid retrieved context + instructions ~3,500-5,000 input tokens/turn; answer ~250-450 output tokens/turn.
    in_tok_low, in_tok_high = total_api_turns * 3500, total_api_turns * 5500
    out_tok_low, out_tok_high = total_api_turns * 250, total_api_turns * 450
    # Approx Flash-Lite pricing reference ($0.075-$0.10/1M input, $0.30-$0.40/1M output)
    chat_cost_low = round((in_tok_low / 1_000_000.0) * 0.075 + (out_tok_low / 1_000_000.0) * 0.30, 4)
    chat_cost_high = round((in_tok_high / 1_000_000.0) * 0.10 + (out_tok_high / 1_000_000.0) * 0.40, 4)

    backend_meta = _read_safe_backend_model_metadata(eval_root)
    return {
        "total_scenarios": total_scenarios,
        "total_api_turns": total_api_turns,
        "execution_order": ["smoke (50 turns)", "development (150 turns)", "held_out (300 scenarios / 380 turns)"],
        "concurrency": int(api_cfg.get("max_concurrency", 1)),
        "requests_per_second": rps,
        "timeout_seconds": float(api_cfg.get("timeout_seconds", 120.0)),
        "max_retries": int(api_cfg.get("max_retries", 1)),
        "expected_runtime_minutes": {
            "optimistic_4s_per_turn": round(est_min_s / 60.0, 1),
            "typical_5s_per_turn": round(est_typ_s / 60.0, 1),
            "conservative_with_retries_7_5s_per_turn": round(est_max_s / 60.0, 1),
        },
        "evaluator_llm_calls": 0,
        "evaluator_llm_cost_usd": 0.0,
        "chatbot_generation_model": backend_meta.get("LLM_MODEL", "gemini/gemini-3.1-flash-lite (unverified)"),
        "embedding_model": backend_meta.get("EMBEDDING_MODEL", "FrontiersMind/EmbeddingNandi-450M"),
        "opensearch_index": backend_meta.get("OPENSEARCH_INDEX_NAME", "website-documents"),
        "estimated_chatbot_input_tokens_range": [in_tok_low, in_tok_high],
        "estimated_chatbot_output_tokens_range": [out_tok_low, out_tok_high],
        "estimated_chatbot_generation_cost_usd_range": [chat_cost_low, chat_cost_high],
    }


def _load_human_reviews_csv(path: Path | None) -> dict[str, dict[str, Any]]:
    if path is None or not path.exists():
        return {}
    out: dict[str, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            qid = str(row.get("question_id") or "").strip()
            if qid:
                out[qid] = dict(row)
    return out


def _read_dataset_version(eval_root: Path, cfg: dict[str, Any]) -> str:
    manifest_rel = str((cfg.get("paths") or {}).get("dataset_manifest_json", "results/dataset_manifest.json"))
    m_path = eval_root / manifest_rel
    if not m_path.exists():
        return "unknown"
    data = json.loads(m_path.read_text(encoding="utf-8"))
    return str(data.get("dataset_version") or "unknown")


def run_readiness(eval_root: Path, cfg: dict[str, Any]) -> dict[str, Any]:
    """Run Stage 1 readiness validation with 0 /api/chat calls and 0 evaluator LLM calls."""
    hashes_before = snapshot_hashes(eval_root, PRESERVED_REL_PATHS)
    _, meta = load_500_scenarios_by_split(eval_root, cfg)
    health = _check_backend_health_sync(cfg)
    estimate = _compute_execution_estimate(eval_root, cfg, meta)
    dataset_version = _read_dataset_version(eval_root, cfg)

    out_dir = eval_root / str((cfg.get("paths") or {}).get("output_dir", "results/phase7_no_llm_judge"))
    out_dir.mkdir(parents=True, exist_ok=True)
    hashes_after = snapshot_hashes(eval_root, PRESERVED_REL_PATHS)

    readiness = {
        "generated_at": utc_now_iso(),
        "evaluation_version": cfg.get("evaluation_version", "phase7-no-llm-judge-v1.0"),
        "dataset_version": dataset_version,
        "no_evaluator_llm": bool(cfg.get("no_evaluator_llm", True)),
        "evaluator_llm_calls": 0,
        "evaluator_llm_cost_usd": 0.0,
        "stage_1_dataset_summary": meta,
        "backend_health": health,
        "execution_estimate": estimate,
        "metric_readiness_matrix": METRIC_READINESS_MATRIX,
        "preserved_previous_artifacts": hashes_before == hashes_after,
        "preserved_hashes": hashes_after,
    }
    (out_dir / "readiness_summary.json").write_text(
        json.dumps(readiness, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return readiness


def main() -> int:
    parser = argparse.ArgumentParser(description="AUreka Phase 7 — Complete 500-Case Evaluation CLI (No Evaluator LLM)")
    parser.add_argument(
        "--config",
        type=str,
        default=str(EVAL_ROOT / "config" / "phase7_evaluation.yaml"),
        help="Path to phase7_evaluation.yaml configuration.",
    )
    parser.add_argument(
        "--stage",
        choices=["readiness", "run-all", "evaluate-saved"],
        default="readiness",
        help="readiness: verify splits/health/estimates (0 chat calls); run-all: live collect + score; evaluate-saved: offline score collected responses.",
    )
    parser.add_argument(
        "--split",
        choices=["all", "smoke", "development", "held_out"],
        default="all",
        help="Split subset for live collection when --stage run-all.",
    )
    parser.add_argument(
        "--resume",
        dest="resume",
        action="store_true",
        default=True,
        help="Resume from split JSONL checkpoints (default: enabled).",
    )
    parser.add_argument(
        "--no-resume",
        dest="resume",
        action="store_false",
        help="Ignore existing split checkpoints and execute fresh calls.",
    )
    parser.add_argument("--run-id", type=str, default=None, help="Explicit evaluation run identifier.")
    parser.add_argument("--human-reviews-csv", type=str, default=None, help="Optional completed human review CSV.")
    parser.add_argument(
        "--estimate-only",
        action="store_true",
        help="Print workload, runtime, chatbot cost & $0.00 evaluator LLM estimate and exit.",
    )
    args = parser.parse_args()

    cfg_path = Path(args.config)
    if not cfg_path.is_absolute():
        cfg_path = EVAL_ROOT / cfg_path
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))

    if not cfg.get("no_evaluator_llm", True):
        raise ValueError("Phase 7 forbids enabling evaluator LLMs (`no_evaluator_llm` must remain true).")

    _setup_logging(EVAL_ROOT, cfg)

    if args.estimate_only:
        _, meta = load_500_scenarios_by_split(EVAL_ROOT, cfg)
        print(json.dumps(_compute_execution_estimate(EVAL_ROOT, cfg, meta), indent=2))
        return 0

    if args.stage == "readiness":
        readiness = run_readiness(EVAL_ROOT, cfg)
        print(json.dumps(readiness, indent=2, ensure_ascii=False))
        return 0

    hashes_before = snapshot_hashes(EVAL_ROOT, PRESERVED_REL_PATHS)
    split_records, meta = load_500_scenarios_by_split(EVAL_ROOT, cfg)
    dataset_version = _read_dataset_version(EVAL_ROOT, cfg)
    run_id = args.run_id or f"phase7_{utc_now_iso().replace(':', '').replace('-', '')}"
    human_csv = Path(args.human_reviews_csv) if args.human_reviews_csv else None
    human_reviews = _load_human_reviews_csv(human_csv)

    out_dir = eval_root_out = EVAL_ROOT / str((cfg.get("paths") or {}).get("output_dir", "results/phase7_no_llm_judge"))
    split_files = {
        "smoke": out_dir / "smoke_50_responses.jsonl",
        "development": out_dir / "development_150_responses.jsonl",
        "held_out": out_dir / "heldout_300_responses.jsonl",
    }

    if args.stage == "run-all":
        splits_to_run = SPLIT_ORDER if args.split == "all" else (args.split,)
        collection_meta = asyncio.run(
            collect_phase7_live_responses(
                eval_root=EVAL_ROOT,
                cfg=cfg,
                split_records=split_records,
                dataset_version=dataset_version,
                run_id=run_id,
                splits_to_run=splits_to_run,
                resume=bool(args.resume),
            )
        )
    else:
        collection_meta = {
            "collected_at": utc_now_iso(),
            "run_id": run_id,
            "dataset_version": dataset_version,
            "mode": "evaluate-saved",
            "split_files": {k: str(v) for k, v in split_files.items()},
        }

    responses_by_qid: dict[str, dict[str, Any]] = {}
    for sp in SPLIT_ORDER:
        sp_path = split_files[sp]
        if not sp_path.exists():
            raise FileNotFoundError(
                f"Missing response checkpoint '{sp_path}'. Run '--stage run-all --split all' before full scoring."
            )
        responses_by_qid.update(_load_existing_by_qid(sp_path))

    missing_qids = [
        str(c["question_id"])
        for sp in SPLIT_ORDER
        for c in split_records[sp]
        if str(c["question_id"]) not in responses_by_qid
    ]
    if missing_qids:
        raise ValueError(
            f"Cannot score incomplete dataset: {len(missing_qids)}/500 responses missing (first: {missing_qids[:5]})."
        )

    snapshot_by_url = _load_source_snapshots(EVAL_ROOT, cfg)
    eval_results = run_phase7_deterministic_evaluation(
        split_records=split_records,
        responses_by_qid=responses_by_qid,
        snapshot_by_url=snapshot_by_url,
        cfg=cfg,
        human_reviews_by_qid=human_reviews,
    )
    hashes_after = snapshot_hashes(EVAL_ROOT, PRESERVED_REL_PATHS)
    summary = write_phase7_artifacts(
        eval_root=EVAL_ROOT,
        cfg=cfg,
        readiness_meta=meta,
        collection_meta=collection_meta,
        eval_results=eval_results,
        preserved_hashes_before=hashes_before,
        preserved_hashes_after=hashes_after,
    )
    print(f"Phase 7 completed -> {eval_root_out}")
    print(f"Evaluator LLM calls : {summary['evaluator_llm_guard']['evaluator_llm_calls']}")
    print(f"Preserved intact    : {summary['preserved_previous_artifacts']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
