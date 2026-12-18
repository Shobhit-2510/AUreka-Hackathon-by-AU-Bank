"""Phase 4B - Strict Human-Approval Finalization Gate & Leakage-Free Stratified Split Generator."""

from __future__ import annotations

import hashlib
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from ingestion.discover_urls import utc_now_iso
from review.review_store import (
    compute_case_content_hash,
    sync_review_store,
    validate_reviewer_name,
)
from verification.fact_checker import analyze_semantic_duplicates_and_difficulty
from verification.verify_benchmark import write_jsonl


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _stratified_leakage_free_split(
    approved_records: list[dict[str, Any]],
    targets: dict[str, int] | None = None,
    seed: int = 42,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """
    Split HUMAN_VERIFIED records into smoke (50), development (150), held_out (300)
    keeping semantic clusters, parent_question_id links, and multi-turn scenarios intact.
    """
    req_targets = targets or {"smoke": 50, "development": 150, "held_out": 300}
    split_names = ("smoke", "development", "held_out")
    total_target = sum(req_targets.values())

    sem_info, _ = analyze_semantic_duplicates_and_difficulty(
        approved_records, leakage_threshold=0.74, reject_threshold=0.92
    )
    clusters_by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in approved_records:
        qid = str(rec["question_id"])
        cid = sem_info[qid]["semantic_cluster_id"]
        clusters_by_id[cid].append(rec)

    clusters: list[dict[str, Any]] = []
    for cid, members in sorted(clusters_by_id.items()):
        q_type = Counter(str(m.get("question_type") or "") for m in members).most_common(1)[0][0]
        lang = Counter(str(m.get("language") or "en") for m in members).most_common(1)[0][0]
        clusters.append(
            {
                "cluster_id": cid,
                "members": sorted(members, key=lambda x: str(x["question_id"])),
                "size": len(members),
                "question_type": q_type,
                "language": lang,
            }
        )

    rng = random.Random(seed)
    by_stratum: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for cl in clusters:
        by_stratum[f"{cl['question_type']}::{cl['language']}"].append(cl)
    for key in sorted(by_stratum):
        rng.shuffle(by_stratum[key])
        by_stratum[key].sort(key=lambda c: (-c["size"], c["cluster_id"]))

    ordered_clusters: list[dict[str, Any]] = []
    for key in sorted(by_stratum):
        ordered_clusters.extend(by_stratum[key])

    n_avail = len(approved_records)
    scaled_targets = {
        sp: max(1, round(req_targets[sp] * n_avail / max(1, total_target))) if n_avail >= 3 else 0
        for sp in split_names
    }
    if n_avail >= 3:
        drift = n_avail - sum(scaled_targets.values())
        scaled_targets["held_out"] += drift
    else:
        scaled_targets = {"smoke": n_avail, "development": 0, "held_out": 0}

    buckets: dict[str, list[dict[str, Any]]] = {sp: [] for sp in split_names}
    counts: dict[str, int] = {sp: 0 for sp in split_names}
    type_counts: dict[str, Counter[str]] = {sp: Counter() for sp in split_names}

    for cl in ordered_clusters:
        sz = cl["size"]
        qt = cl["question_type"]
        eligible_splits = [sp for sp in split_names if scaled_targets[sp] > 0] or ["smoke"]
        best_sp = min(
            eligible_splits,
            key=lambda sp: (
                counts[sp] / max(1, scaled_targets[sp]),
                type_counts[sp][qt] / max(1, scaled_targets[sp]),
                abs((counts[sp] + sz) - scaled_targets[sp]),
                sp,
            ),
        )
        buckets[best_sp].extend(cl["members"])
        counts[best_sp] += sz
        for m in cl["members"]:
            type_counts[best_sp][str(m.get("question_type") or "")] += 1

    # Verify zero semantic or parent-translation leakage across splits
    qid_to_split = {str(m["question_id"]): sp for sp, members in buckets.items() for m in members}
    cluster_splits: dict[str, set[str]] = defaultdict(set)
    parent_leaks = 0
    for rec in approved_records:
        qid = str(rec["question_id"])
        cid = sem_info[qid]["semantic_cluster_id"]
        cluster_splits[cid].add(qid_to_split[qid])
        p_qid = rec.get("parent_question_id")
        if p_qid and str(p_qid) in qid_to_split and qid_to_split[str(p_qid)] != qid_to_split[qid]:
            parent_leaks += 1

    cluster_leaks = sum(1 for sps in cluster_splits.values() if len(sps) > 1)
    leakage_report = {
        "total_clusters": len(clusters),
        "cross_split_semantic_clusters": cluster_leaks,
        "cross_split_parent_question_links": parent_leaks,
        "leakage_free": (cluster_leaks == 0 and parent_leaks == 0),
        "shortfalls": {sp: max(0, req_targets[sp] - len(buckets[sp])) for sp in split_names},
    }
    return buckets, leakage_report


def finalize_verified_ground_truth(
    eval_root: Path,
    allow_partial_release: bool = False,
    targets: dict[str, int] | None = None,
    seed: int = 42,
) -> dict[str, Any]:
    """
    Create ground_truth.jsonl and final stratified splits ONLY after independent
    human approvals have been recorded cleanly in reviewer_decisions.csv.
    Refuses to fabricate approvals or include unverified records.
    """
    req_targets = targets or {"smoke": 50, "development": 150, "held_out": 300}
    target_total = sum(req_targets.values())

    records, dec_df, progress = sync_review_store(eval_root)
    dec_by_qid = {str(r["question_id"]): r.to_dict() for _, r in dec_df.iterrows()} if not dec_df.empty else {}

    verified: list[dict[str, Any]] = []
    rejected_count = 0
    invalidated_count = 0

    for rec in records:
        qid = str(rec["question_id"])
        row = dec_by_qid.get(qid, {})
        hdec = str(row.get("human_decision") or "")
        hstat = str(row.get("human_verification_status") or "pending")
        reviewer = str(row.get("reviewer_name") or "").strip()
        app_hash = str(row.get("approved_content_hash") or "")
        curr_hash = compute_case_content_hash(rec)

        if hstat == "REJECTED":
            rejected_count += 1
            continue
        if hstat == "INVALIDATED_NEEDS_RE_REVIEW":
            invalidated_count += 1
            continue
        if hdec == "HUMAN_VERIFIED" and hstat == "HUMAN_VERIFIED" and app_hash == curr_hash and reviewer:
            try:
                clean_rev = validate_reviewer_name(reviewer)
            except ValueError:
                continue
            item = dict(rec)
            item["human_verification_status"] = "HUMAN_VERIFIED"
            item["verification_status"] = "HUMAN_VERIFIED"
            item["human_review_signoff"] = {
                "reviewer_name": clean_rev,
                "reviewed_at": row.get("reviewed_at", ""),
                "reviewer_notes": row.get("reviewer_notes", ""),
                "approved_content_hash": app_hash,
            }
            verified.append(item)

    n_verified = len(verified)
    shortfall_total = max(0, target_total - n_verified)

    if n_verified == 0:
        return {
            "finalized": False,
            "status": "BLOCKED_NO_HUMAN_APPROVALS",
            "message": (
                f"Cannot emit ground_truth.jsonl: 0/{target_total} records have valid HUMAN_VERIFIED status "
                f"(pending={progress['pending_cases']}, invalidated={invalidated_count}, rejected={rejected_count})."
            ),
            "human_verified_count": 0,
            "requested_total": target_total,
            "shortfall_total": target_total,
            "shortfalls_by_split": dict(req_targets),
            "files_written": [],
        }

    if n_verified < target_total and not allow_partial_release:
        return {
            "finalized": False,
            "status": "BLOCKED_BELOW_500_TARGET",
            "message": (
                f"Only {n_verified}/{target_total} cases are HUMAN_VERIFIED (shortfall={shortfall_total}). "
                "Approve remaining cases in the review dashboard or pass allow_partial_release=True to emit verified-only subset."
            ),
            "human_verified_count": n_verified,
            "requested_total": target_total,
            "shortfall_total": shortfall_total,
            "shortfalls_by_split": {
                sp: max(0, req_targets[sp] - round(req_targets[sp] * n_verified / target_total))
                for sp in ("smoke", "development", "held_out")
            },
            "files_written": [],
        }

    buckets, leakage_report = _stratified_leakage_free_split(verified, targets=req_targets, seed=seed)
    if not leakage_report["leakage_free"]:
        raise RuntimeError(f"Cross-split semantic/conversation leakage detected: {leakage_report}")

    bench_dir = eval_root / "data/benchmark"
    gt_path = bench_dir / "ground_truth.jsonl"
    smoke_path = bench_dir / "ground_truth_smoke.jsonl"
    dev_path = bench_dir / "ground_truth_development.jsonl"
    held_path = bench_dir / "ground_truth_held_out.jsonl"

    write_jsonl(gt_path, verified)
    write_jsonl(smoke_path, buckets["smoke"])
    write_jsonl(dev_path, buckets["development"])
    write_jsonl(held_path, buckets["held_out"])

    file_hashes = {
        "ground_truth.jsonl": _sha256_file(gt_path),
        "ground_truth_smoke.jsonl": _sha256_file(smoke_path),
        "ground_truth_development.jsonl": _sha256_file(dev_path),
        "ground_truth_held_out.jsonl": _sha256_file(held_path),
    }
    ts = utc_now_iso()
    version_tag = f"v1.0-{ts[:10]}-{file_hashes['ground_truth.jsonl'][:10]}"

    manifest = {
        "dataset_version": version_tag,
        "finalized_at": ts,
        "human_verified_count": n_verified,
        "requested_total": target_total,
        "shortfall_total": shortfall_total,
        "split_counts": {k: len(v) for k, v in buckets.items()},
        "shortfalls_by_split": leakage_report["shortfalls"],
        "leakage_checks": leakage_report,
        "file_sha256": file_hashes,
        "partial_release": n_verified < target_total,
    }
    manifest_path = eval_root / "results/ground_truth_release_manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "finalized": True,
        "status": "FINALIZED_FULL_500" if n_verified >= target_total else "FINALIZED_VERIFIED_SUBSET_WITH_SHORTFALL",
        "message": (
            f"Emitted {n_verified} HUMAN_VERIFIED records (shortfall={shortfall_total}) -> {gt_path} "
            f"[smoke={len(buckets['smoke'])}, development={len(buckets['development'])}, held_out={len(buckets['held_out'])}]."
        ),
        "dataset_version": version_tag,
        "human_verified_count": n_verified,
        "requested_total": target_total,
        "shortfall_total": shortfall_total,
        "split_counts": {k: len(v) for k, v in buckets.items()},
        "shortfalls_by_split": leakage_report["shortfalls"],
        "leakage_checks": leakage_report,
        "file_sha256": file_hashes,
        "files_written": [str(gt_path), str(smoke_path), str(dev_path), str(held_path), str(manifest_path)],
    }
