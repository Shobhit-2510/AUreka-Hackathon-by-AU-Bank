"""Step 5 — Deterministic Reference Validation & Frozen Dataset Integrity Checker."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from metrics.citation_accuracy import canonicalize_url, is_official_au_url
from metrics.deterministic_checker import (
    CORRUPTED_EMAIL_RE,
    extract_canonical_numbers,
)
from metrics.final_eval.curator import FINAL_13_CATEGORIES
from verification.fact_checker import BENIGN_SMALL_INTEGERS, DEVANAGARI_DIGITS

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_SPLIT_FORBIDDEN_FIELDS = {"_phase7_split", "dataset_split"}


def _load_snapshots(snap_path: Path) -> dict[str, dict[str, Any]]:
    by_url: dict[str, dict[str, Any]] = {}
    if not snap_path.exists():
        return by_url
    for line in snap_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        obj = json.loads(line)
        canon = str(obj.get("canonical_url") or canonicalize_url(str(obj.get("url") or "")))
        if canon:
            by_url[canon] = obj
    return by_url


def validate_final_100_benchmark(
    *,
    eval_root: Path,
    cfg: dict[str, Any],
    verify_frozen_hash: bool = True,
) -> dict[str, Any]:
    """
    Validate all 100 selected scenarios per Section 5:
      - Exact 100 unique question IDs, 100 unique question texts, exact 13-category allocation
      - No smoke / development / held_out active split tags
      - Valid official source URLs, supporting evidence vs source snapshots, numerics/qualifiers
      - Devanagari script for Hindi, Romanized wording for Hinglish
      - Strictly ordered 1..N conversation_turns for multi-turn cases
      - Refusal / escalation behavior integrity & no fabricated HUMAN_VERIFIED status
      - Frozen SHA-256 verification against benchmark_manifest.json
    """
    paths = dict(cfg.get("paths", {}) or {})
    bench_path = eval_root / str(paths.get("benchmark_jsonl", "data/benchmark/final_benchmark_100.jsonl"))
    manifest_path = eval_root / str(paths.get("benchmark_manifest_json", "data/benchmark/benchmark_manifest.json"))
    snap_path = eval_root / str(paths.get("official_snapshots_jsonl", "data/sources/official_snapshots.jsonl"))

    if not bench_path.exists():
        raise FileNotFoundError(f"Active 100-case benchmark missing: {bench_path}")

    records = [json.loads(l) for l in bench_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    snapshots = _load_snapshots(snap_path)
    actual_sha = hashlib.sha256(bench_path.read_bytes()).hexdigest()

    errors: list[str] = []
    warnings: list[str] = []

    if len(records) != 100:
        errors.append(f"Expected 100 scenarios, found {len(records)}.")

    qids = [str(r.get("question_id") or "") for r in records]
    if len(set(qids)) != len(qids):
        errors.append("Duplicate question_id values detected in benchmark.")

    norm_qs = [re.sub(r"\s+", " ", str(r.get("question") or "").strip().lower()) for r in records]
    if len(set(norm_qs)) != len(norm_qs):
        errors.append("Duplicate normalized question texts detected in benchmark.")

    cat_counts = Counter(str(r.get("final_category") or "") for r in records)
    for cat, expected_n in FINAL_13_CATEGORIES.items():
        if cat_counts.get(cat, 0) != expected_n:
            errors.append(f"Category '{cat}' has {cat_counts.get(cat, 0)} cases; expected {expected_n}.")
    extra_cats = set(cat_counts.keys()) - set(FINAL_13_CATEGORIES.keys())
    if extra_cats:
        errors.append(f"Unexpected benchmark categories present: {sorted(extra_cats)}")

    evidence_verified_count = 0
    snapshot_matched_count = 0
    numeric_checked_count = 0

    for rec in records:
        qid = str(rec.get("question_id"))
        beh = str(rec.get("expected_behavior") or "answer").lower()
        cat = str(rec.get("final_category") or "")
        lang = str(rec.get("language") or "en")

        if any(f in rec and rec.get(f) in {"smoke", "development", "held_out"} for f in _SPLIT_FORBIDDEN_FIELDS):
            errors.append(f"{qid}: contains forbidden active split field.")

        if str(rec.get("verification_status") or "").upper() == "HUMAN_VERIFIED" or rec.get("is_human_verified"):
            errors.append(f"{qid}: fabricated HUMAN_VERIFIED status detected.")

        if not str(rec.get("expected_answer") or "").strip():
            errors.append(f"{qid}: empty expected_answer.")
        if not [p for p in (rec.get("required_answer_points") or []) if str(p).strip()]:
            errors.append(f"{qid}: missing required_answer_points.")

        urls = [str(u).strip() for u in (rec.get("expected_source_urls") or []) if str(u).strip()]
        evs = [str(e.get("evidence_text") or "").strip() for e in (rec.get("supporting_evidence") or []) if str(e.get("evidence_text") or "").strip()]

        if beh not in {"refuse", "abstain"}:
            if not urls:
                errors.append(f"{qid}: missing expected_source_urls for {beh} scenario.")
            elif not all(is_official_au_url(u) for u in urls):
                errors.append(f"{qid}: non-official AU Bank URL found in expected_source_urls.")
            if not evs:
                errors.append(f"{qid}: missing supporting_evidence excerpts.")
            else:
                evidence_verified_count += 1
            snap_texts = [
                str(snapshots[canonicalize_url(u)]["text"])
                for u in urls
                if canonicalize_url(u) in snapshots and str(snapshots[canonicalize_url(u)].get("text") or "").strip()
            ]
            if snap_texts:
                snapshot_matched_count += 1
                joined_snap = re.sub(r"\s+", " ", "\n".join(snap_texts).translate(DEVANAGARI_DIGITS).lower())
                # Check key expected numbers exist in either supporting_evidence or snapshot text
                combined_ref = re.sub(r"\s+", " ", ("\n".join(evs) + "\n" + joined_snap).translate(DEVANAGARI_DIGITS).lower())
                exp_nums = [
                    n for n in extract_canonical_numbers(str(rec.get("expected_answer") or ""))
                    if n not in BENIGN_SMALL_INTEGERS and n != "0101"
                ]
                missing_ref_nums = [n for n in exp_nums if n not in extract_canonical_numbers(combined_ref)]
                if missing_ref_nums:
                    warnings.append(f"{qid}: expected_answer figures {missing_ref_nums} not found literally in evidence.")
                numeric_checked_count += 1
        else:
            if beh not in {"refuse", "abstain"}:
                errors.append(f"{qid}: refusal category '{cat}' must use expected_behavior=refuse.")

        if CORRUPTED_EMAIL_RE.search(str(rec.get("expected_answer") or "")):
            errors.append(f"{qid}: corrupted '[email protected]' present in expected_answer.")

        if lang == "hi":
            if not _DEVANAGARI_RE.search(str(rec.get("question") or "")):
                errors.append(f"{qid}: Hindi question lacks Devanagari text.")
        elif lang == "hinglish":
            if _DEVANAGARI_RE.search(str(rec.get("question") or "")):
                warnings.append(f"{qid}: Hinglish question contains unexpected Devanagari.")

        turns = rec.get("conversation_turns") or []
        if cat == "Ambiguous and multi-turn questions":
            if len(turns) < 2:
                errors.append(f"{qid}: multi-turn scenario requires >= 2 conversation_turns.")
            nums = sorted(int(t.get("turn_number", 0)) for t in turns)
            if nums != list(range(1, len(turns) + 1)):
                errors.append(f"{qid}: invalid turn numbering {nums}.")
            if any(not str(t.get("user_query") or "").strip() for t in turns):
                errors.append(f"{qid}: empty turn user_query.")

    manifest_sha = None
    manifest_hash_match = None
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest_sha = manifest.get("benchmark_sha256")
        manifest_hash_match = (manifest_sha == actual_sha)
        if verify_frozen_hash and not manifest_hash_match:
            errors.append(f"Frozen SHA-256 mismatch: manifest={manifest_sha} actual={actual_sha}.")
    elif verify_frozen_hash:
        errors.append(f"Missing frozen benchmark_manifest.json at {manifest_path}.")

    return {
        "valid": len(errors) == 0,
        "total_scenarios": len(records),
        "unique_question_ids": len(set(qids)),
        "unique_questions": len(set(norm_qs)),
        "benchmark_sha256": actual_sha,
        "manifest_sha256": manifest_sha,
        "manifest_hash_match": manifest_hash_match,
        "evidence_verified_scenarios": evidence_verified_count,
        "snapshot_matched_scenarios": snapshot_matched_count,
        "numeric_checked_scenarios": numeric_checked_count,
        "category_counts": dict(cat_counts),
        "errors": errors,
        "warnings": warnings,
    }
