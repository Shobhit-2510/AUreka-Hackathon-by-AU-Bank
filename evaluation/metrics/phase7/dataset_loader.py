"""Phase 7 — Stage 1: 500-Scenario Benchmark Loader, Split Verifier, and Readiness Checks."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from ingestion.discover_urls import utc_now_iso
from verification.verify_benchmark import load_jsonl

SPLIT_ORDER: tuple[str, ...] = ("smoke", "development", "held_out")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot_hashes(eval_root: Path, rel_paths: list[str]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for rel in rel_paths:
        p = eval_root / rel
        if p.exists():
            out[rel] = {"exists": True, "sha256": sha256_file(p), "size_bytes": p.stat().st_size}
        else:
            out[rel] = {"exists": False, "sha256": None, "size_bytes": 0}
    return out


def load_500_scenarios_by_split(
    eval_root: Path,
    cfg: dict[str, Any],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """
    Load the authoritative 500-scenario benchmark using existing Phase 4C physical split assignments:
      - smoke (50): data/benchmark/splits/provisional_smoke_test.jsonl
      - development (150): data/benchmark/splits/provisional_development_test.jsonl
      - held_out (300): heldout_split_plan.json (48 Level B remainder + 252 NEEDS_REVIEW unresolved)
    Never overwrites existing questions, expected answers, or verification statuses.
    """
    paths = dict(cfg.get("paths", {}) or {})
    all_path = eval_root / str(paths.get("all_candidates_jsonl", "data/benchmark/risk_classified_candidates.jsonl"))
    smoke_path = eval_root / str(paths.get("smoke_split_jsonl", "data/benchmark/splits/provisional_smoke_test.jsonl"))
    dev_path = eval_root / str(paths.get("development_split_jsonl", "data/benchmark/splits/provisional_development_test.jsonl"))
    heldout_plan_path = eval_root / str(paths.get("heldout_split_plan_json", "data/benchmark/splits/heldout_split_plan.json"))
    unresolved_path = eval_root / str(paths.get("unresolved_cases_jsonl", "data/benchmark/unresolved_cases.jsonl"))

    all_recs = load_jsonl(all_path)
    smoke_recs = load_jsonl(smoke_path)
    dev_recs = load_jsonl(dev_path)
    heldout_plan = json.loads(heldout_plan_path.read_text(encoding="utf-8"))
    unresolved_recs = load_jsonl(unresolved_path)

    by_qid: dict[str, dict[str, Any]] = {}
    for rec in all_recs:
        qid = str(rec.get("question_id") or "").strip()
        if qid in by_qid:
            raise ValueError(f"Duplicate question_id '{qid}' in authoritative 500-case dataset.")
        by_qid[qid] = rec

    if len(by_qid) != 500:
        raise ValueError(f"Expected 500 unique scenarios in {all_path}, found {len(by_qid)}.")

    smoke_qids = [str(r["question_id"]) for r in smoke_recs]
    dev_qids = [str(r["question_id"]) for r in dev_recs]
    rem_qids = [str(q) for q in heldout_plan.get("level_b_remainder_question_ids", [])]
    unr_qids = [str(q) for q in heldout_plan.get("unresolved_question_ids", [])]
    heldout_qids = rem_qids + unr_qids

    # Verify exact 50 / 150 / 300 sizes & 0 pairwise overlaps
    s_set, d_set, h_set = set(smoke_qids), set(dev_qids), set(heldout_qids)
    if len(smoke_qids) != 50 or len(s_set) != 50:
        raise ValueError(f"Smoke split must contain 50 unique scenarios; got {len(smoke_qids)}/{len(s_set)}.")
    if len(dev_qids) != 150 or len(d_set) != 150:
        raise ValueError(f"Development split must contain 150 unique scenarios; got {len(dev_qids)}/{len(d_set)}.")
    if len(heldout_qids) != 300 or len(h_set) != 300:
        raise ValueError(f"Held-out split must contain 300 unique scenarios; got {len(heldout_qids)}/{len(h_set)}.")
    if (s_set & d_set) or (s_set & h_set) or (d_set & h_set):
        raise ValueError("Cross-split overlap detected among smoke/development/held_out splits.")
    if (s_set | d_set | h_set) != set(by_qid.keys()):
        raise ValueError("Union of smoke + development + held_out splits does not equal all 500 scenarios.")

    unr_file_ids = {str(r["question_id"]) for r in unresolved_recs}
    if set(unr_qids) != unr_file_ids:
        raise ValueError("heldout_split_plan unresolved_question_ids mismatch unresolved_cases.jsonl.")

    split_records: dict[str, list[dict[str, Any]]] = {
        "smoke": [],
        "development": [],
        "held_out": [],
    }
    for split_name, qid_list in (("smoke", smoke_qids), ("development", dev_qids), ("held_out", heldout_qids)):
        for qid in qid_list:
            # Copy shallow dict preserving original fields & verification status cleanly
            rec = dict(by_qid[qid])
            rec["_phase7_split"] = split_name
            split_records[split_name].append(rec)

    # Validate turns cleanly across all multi-turn scenarios
    split_stats: dict[str, dict[str, Any]] = {}
    total_turns_all = 0
    for split_name in SPLIT_ORDER:
        recs = split_records[split_name]
        mt_count = 0
        split_turns = 0
        for rec in recs:
            turns = rec.get("conversation_turns") or []
            if turns:
                mt_count += 1
                nums = sorted(int(t.get("turn_number", 0)) for t in turns)
                if nums != list(range(1, len(turns) + 1)):
                    raise ValueError(f"Invalid conversation_turns numbering in {rec['question_id']}: {nums}")
                for t in turns:
                    if not str(t.get("user_query") or "").strip():
                        raise ValueError(f"Blank user_query in multi-turn {rec['question_id']}")
                split_turns += len(turns)
            else:
                if not str(rec.get("question") or "").strip():
                    raise ValueError(f"Blank question in {rec['question_id']}")
                split_turns += 1
        total_turns_all += split_turns
        split_stats[split_name] = {
            "scenario_count": len(recs),
            "expected_api_requests": split_turns,
            "multi_turn_scenarios": mt_count,
            "verification_status_counts": dict(sorted(Counter(str(r.get("verification_status")) for r in recs).items())),
            "language_counts": dict(sorted(Counter(str(r.get("language")) for r in recs).items())),
            "question_type_counts": dict(sorted(Counter(str(r.get("question_type")) for r in recs).items())),
            "expected_behavior_counts": dict(sorted(Counter(str(r.get("expected_behavior") or "answer") for r in recs).items())),
            "difficulty_counts": dict(sorted(Counter(str(r.get("difficulty") or "medium") for r in recs).items())),
        }

    meta = {
        "generated_at": utc_now_iso(),
        "authoritative_source": str(all_path.relative_to(eval_root)).replace("\\", "/"),
        "split_definition_note": (
            "Uses existing Phase 4C physical splits: provisional_smoke_test.jsonl (50 AUTO_PASS), "
            "provisional_development_test.jsonl (150 AUTO_PASS), and held-out remainder from "
            "heldout_split_plan.json (48 AUTO_PASS + 252 NEEDS_REVIEW unresolved_cases.jsonl = 300)."
        ),
        "total_unique_scenarios": 500,
        "total_api_requests_across_all_turns": total_turns_all,
        "cross_split_overlap_count": 0,
        "auto_pass_total": sum(1 for r in by_qid.values() if r.get("verification_status") == "AUTO_PASS"),
        "needs_review_total": sum(1 for r in by_qid.values() if r.get("verification_status") == "NEEDS_REVIEW"),
        "human_verified_total": 0,
        "splits": split_stats,
        "overall_languages": dict(sorted(Counter(str(r.get("language")) for r in by_qid.values()).items())),
        "overall_question_types": dict(sorted(Counter(str(r.get("question_type")) for r in by_qid.values()).items())),
        "overall_expected_behaviors": dict(sorted(Counter(str(r.get("expected_behavior") or "answer") for r in by_qid.values()).items())),
    }
    return split_records, meta
