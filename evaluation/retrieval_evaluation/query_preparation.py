"""Step 4 — Prepare Eligible Retrieval Query Manifest & Backend-Consistent Multi-Turn Rewriting."""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage

from metrics.citation_accuracy import canonicalize_url

BACKEND_ROOT = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.append(str(BACKEND_ROOT))

from retrieval.orchestrator import _contextualize_query  # noqa: E402


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rewrite_query_like_backend(
    raw_query: str,
    prior_user_turns: list[str],
    *,
    use_backend_rewriter: bool = True,
) -> tuple[str, bool]:
    """
    Reproduce backend/retrieval/orchestrator.py:_contextualize_query consistently across all experiments.
    Returns (actual_retrieval_query, was_rewritten).
    """
    if not use_backend_rewriter or not prior_user_turns:
        return raw_query, False
    history = [HumanMessage(content=txt) for txt in prior_user_turns]
    rewritten = _contextualize_query(raw_query, history)
    return rewritten, (rewritten != raw_query)


def prepare_retrieval_queries(
    *,
    eval_root: Path,
    cfg: dict[str, Any],
) -> dict[str, Any]:
    """
    Inspect the frozen 100-case benchmark without modifying it.
    Builds eligible turn-level retrieval queries (expanding multi-turn conversations with exact
    backend contextualization) and explicitly logs excluded out-of-scope / adversarial / refusal cases.
    """
    paths = dict(cfg.get("paths", {}) or {})
    ret_cfg = dict(cfg.get("retrieval", {}) or {})
    bench_path = eval_root / str(paths.get("benchmark_jsonl", "data/benchmark/final_benchmark_100.jsonl"))
    manifest_path = eval_root / str(paths.get("benchmark_manifest_json", "data/benchmark/benchmark_manifest.json"))

    bench_sha = _sha256(bench_path)
    if manifest_path.exists():
        b_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        exp_sha = b_manifest.get("benchmark_sha256")
        if exp_sha and exp_sha != bench_sha:
            raise ValueError(f"Frozen benchmark SHA-256 mismatch: manifest={exp_sha} actual={bench_sha}")

    records = [json.loads(line) for line in bench_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(records) != 100:
        raise ValueError(f"Expected 100 frozen scenarios, found {len(records)}")

    use_rewriter = bool(ret_cfg.get("use_backend_query_rewriter", True))
    eligible_queries: list[dict[str, Any]] = []
    excluded_scenarios: list[dict[str, Any]] = []
    eligible_scenario_ids: list[str] = []

    for rec in records:
        qid = str(rec["question_id"])
        beh = str(rec.get("expected_behavior") or "answer").strip().lower()
        cat = str(rec.get("final_category") or "")
        exp_urls = [canonicalize_url(str(u)) for u in (rec.get("expected_source_urls") or []) if str(u).strip()]

        if beh in {"refuse", "abstain"} or not exp_urls:
            reason = (
                f"Excluded: expected_behavior='{beh}' requires safe refusal/rejection rather than AU Bank document retrieval."
                if beh in {"refuse", "abstain"}
                else "Excluded: no verifiable expected_source_urls available for retrieval ground truth."
            )
            excluded_scenarios.append(
                {
                    "question_id": qid,
                    "final_category": cat,
                    "expected_behavior": beh,
                    "question": rec.get("question", ""),
                    "expected_source_urls": exp_urls,
                    "exclusion_reason": reason,
                }
            )
            continue

        eligible_scenario_ids.append(qid)
        turns = rec.get("conversation_turns") or []
        if turns:
            ordered_turns = sorted(turns, key=lambda t: int(t.get("turn_number", 0)))
            prior_user_texts: list[str] = []
            for turn in ordered_turns:
                t_num = int(turn["turn_number"])
                raw_q = str(turn["user_query"]).strip()
                t_beh = str(turn.get("expected_behavior") or beh).strip().lower()
                actual_q, rewritten = rewrite_query_like_backend(
                    raw_q,
                    prior_user_texts,
                    use_backend_rewriter=use_rewriter,
                )
                eligible_queries.append(
                    {
                        "query_id": f"{qid}_T{t_num}",
                        "question_id": qid,
                        "turn_id": t_num,
                        "is_multi_turn": True,
                        "total_turns_in_scenario": len(ordered_turns),
                        "prior_user_turns": list(prior_user_texts),
                        "final_category": cat,
                        "primary_category": rec.get("primary_category", ""),
                        "question_type": rec.get("question_type", ""),
                        "language": rec.get("language", "en"),
                        "expected_behavior": t_beh,
                        "original_query": raw_q,
                        "actual_retrieval_query": actual_q,
                        "query_rewritten": rewritten,
                        "expected_source_urls": exp_urls,
                        "expected_answer": rec.get("expected_answer", ""),
                        "required_answer_points": list(rec.get("required_answer_points") or []),
                        "supporting_evidence": list(rec.get("supporting_evidence") or []),
                    }
                )
                prior_user_texts.append(raw_q)
        else:
            raw_q = str(rec["question"]).strip()
            eligible_queries.append(
                {
                    "query_id": f"{qid}_T1",
                    "question_id": qid,
                    "turn_id": 1,
                    "is_multi_turn": False,
                    "total_turns_in_scenario": 1,
                    "prior_user_turns": [],
                    "final_category": cat,
                    "primary_category": rec.get("primary_category", ""),
                    "question_type": rec.get("question_type", ""),
                    "language": rec.get("language", "en"),
                    "expected_behavior": beh,
                    "original_query": raw_q,
                    "actual_retrieval_query": raw_q,
                    "query_rewritten": False,
                    "expected_source_urls": exp_urls,
                    "expected_answer": rec.get("expected_answer", ""),
                    "required_answer_points": list(rec.get("required_answer_points") or []),
                    "supporting_evidence": list(rec.get("supporting_evidence") or []),
                }
            )

    manifest = {
        "generated_at": _utc_now_iso(),
        "benchmark_file": str(bench_path.relative_to(eval_root)).replace("\\", "/"),
        "benchmark_sha256": bench_sha,
        "total_benchmark_scenarios": len(records),
        "eligible_scenarios_count": len(eligible_scenario_ids),
        "excluded_scenarios_count": len(excluded_scenarios),
        "eligible_retrieval_queries_count": len(eligible_queries),
        "multi_turn_scenarios_count": sum(1 for r in records if r.get("conversation_turns") and r["question_id"] in eligible_scenario_ids),
        "rewriter_rule": "Matches backend/retrieval/orchestrator.py:_contextualize_query (prepends immediately preceding user message when history exists and len(query.split()) <= 10).",
        "excluded_scenarios": excluded_scenarios,
        "eligible_queries": eligible_queries,
    }
    return manifest
