"""Phase 5 - Dataset Hash Guard, Held-Out Isolation, Checkpointing, Duplicate Prevention, and Pilot Reuse."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from integration.schemas import CollectedResponseRecord, FailedRequestRecord
from verification.verify_benchmark import load_jsonl


RUNNABLE_SPLITS = {
    "smoke": ("provisional_smoke_test_jsonl", "data/benchmark/splits/provisional_smoke_test.jsonl"),
    "development": ("provisional_development_test_jsonl", "data/benchmark/splits/provisional_development_test.jsonl"),
}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_dataset_manifest(eval_root: Path, config: dict[str, Any]) -> dict[str, Any]:
    """Verify SHA-256 checksums of Phase 4C input files against results/dataset_manifest.json."""
    paths_cfg = config.get("paths", {})
    manifest_rel = paths_cfg.get("dataset_manifest_json", "results/dataset_manifest.json")
    manifest_path = eval_root / manifest_rel
    if not manifest_path.exists():
        raise FileNotFoundError(f"Missing Phase 4C dataset manifest: {manifest_path}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    recorded_hashes: dict[str, str] = manifest.get("file_sha256", {})

    required_rel_files = [
        paths_cfg.get("provisional_ground_truth_jsonl", "data/benchmark/provisional_ground_truth.jsonl"),
        paths_cfg.get("provisional_smoke_test_jsonl", "data/benchmark/splits/provisional_smoke_test.jsonl"),
        paths_cfg.get("provisional_development_test_jsonl", "data/benchmark/splits/provisional_development_test.jsonl"),
        paths_cfg.get("heldout_split_plan_json", "data/benchmark/splits/heldout_split_plan.json"),
        paths_cfg.get("evaluation_readiness_summary_json", "results/evaluation_readiness_summary.json"),
    ]

    mismatches: list[str] = []
    for rel_path in required_rel_files:
        full_path = eval_root / rel_path
        if not full_path.exists():
            mismatches.append(f"Missing required Phase 4C artifact: {rel_path}")
            continue
        expected = recorded_hashes.get(rel_path)
        if not expected:
            mismatches.append(f"Manifest missing checksum entry for: {rel_path}")
            continue
        actual = sha256_file(full_path)
        if actual != expected:
            mismatches.append(
                f"SHA-256 mismatch for {rel_path}: expected {expected}, actual {actual}"
            )

    if mismatches:
        raise RuntimeError("Dataset integrity check failed:\n" + "\n".join(mismatches))

    return manifest


def load_blocked_question_ids(eval_root: Path, config: dict[str, Any]) -> dict[str, set[str]]:
    """Load held-out remainder IDs and unresolved IDs that MUST NEVER run in Phase 5."""
    paths_cfg = config.get("paths", {})
    heldout_path = eval_root / paths_cfg.get(
        "heldout_split_plan_json", "data/benchmark/splits/heldout_split_plan.json"
    )
    unresolved_path = eval_root / paths_cfg.get(
        "unresolved_cases_jsonl", "data/benchmark/unresolved_cases.jsonl"
    )

    heldout_ids: set[str] = set()
    if heldout_path.exists():
        heldout_obj = json.loads(heldout_path.read_text(encoding="utf-8"))
        heldout_ids.update(str(qid) for qid in heldout_obj.get("level_b_remainder_question_ids", []))

    unresolved_ids: set[str] = {
        str(rec["question_id"])
        for rec in load_jsonl(unresolved_path)
        if rec.get("question_id")
    }
    return {
        "heldout": heldout_ids,
        "unresolved": unresolved_ids,
    }


def load_verified_benchmark_cases(
    eval_root: Path,
    config: dict[str, Any],
    dataset_name: str,
    *,
    sample: int | None = None,
    limit: int | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Validate manifest SHA-256 hashes, block held-out/unresolved IDs, and return ordered split records.
    """
    normalized = dataset_name.strip().lower()
    if normalized not in RUNNABLE_SPLITS:
        raise ValueError(
            f"Dataset {dataset_name!r} is forbidden or unsupported in Phase 5. "
            f"Only provisional splits {sorted(RUNNABLE_SPLITS)} may be executed."
        )

    manifest = verify_dataset_manifest(eval_root, config)
    blocked = load_blocked_question_ids(eval_root, config)
    paths_cfg = config.get("paths", {})
    cfg_key, default_rel = RUNNABLE_SPLITS[normalized]
    split_path = eval_root / paths_cfg.get(cfg_key, default_rel)

    all_records = load_jsonl(split_path)
    seen_qids: set[str] = set()
    for rec in all_records:
        qid = str(rec.get("question_id") or "")
        if not qid:
            raise ValueError(f"Record missing question_id in {split_path}")
        if qid in seen_qids:
            raise ValueError(f"Duplicate question_id {qid} detected in {split_path}")
        seen_qids.add(qid)
        if qid in blocked["heldout"]:
            raise PermissionError(f"Security violation: held-out question_id {qid} found in runnable split!")
        if qid in blocked["unresolved"]:
            raise PermissionError(f"Governance violation: unresolved question_id {qid} found in runnable split!")
        if rec.get("readiness_level") == "UNRESOLVED_NEEDS_REVIEW":
            raise PermissionError(f"Governance violation: unresolved record {qid} cannot be scored.")

    selected = all_records
    count_cap = sample if sample is not None else limit
    if count_cap is not None:
        if count_cap < 1:
            raise ValueError("sample/limit must be >= 1")
        selected = all_records[:count_cap]

    return selected, manifest


def load_existing_responses(jsonl_path: Path) -> dict[str, CollectedResponseRecord]:
    """Load valid collected records keyed by question_id, preserving insertion order without duplicates."""
    records_by_qid: dict[str, CollectedResponseRecord] = {}
    if not jsonl_path.exists():
        return records_by_qid
    for raw_line in jsonl_path.read_text(encoding="utf-8").splitlines():
        raw = raw_line.strip()
        if not raw:
            continue
        obj = json.loads(raw)
        rec = CollectedResponseRecord.model_validate(obj)
        records_by_qid[rec.question_id] = rec
    return records_by_qid


def append_jsonl_record(jsonl_path: Path, model_obj: CollectedResponseRecord | FailedRequestRecord) -> None:
    """Append a single validated Pydantic JSONL record atomically flushed to disk."""
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    with jsonl_path.open("a", encoding="utf-8") as fh:
        fh.write(model_obj.model_dump_json() + "\n")
        fh.flush()


def rewrite_jsonl_records(jsonl_path: Path, records: list[CollectedResponseRecord]) -> None:
    """Write a clean deduplicated list of CollectedResponseRecord objects to JSONL."""
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    with jsonl_path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(rec.model_dump_json() + "\n")
