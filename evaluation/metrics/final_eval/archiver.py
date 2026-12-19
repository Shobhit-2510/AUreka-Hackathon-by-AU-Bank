"""Step 3 — Safely Archive Historical 500-Case Benchmarks, Results & Legacy Runners Outside evaluation/."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from ingestion.discover_urls import utc_now_iso


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _copy_with_hash(src: Path, dst: Path) -> dict[str, Any]:
    dst.parent.mkdir(parents=True, exist_ok=True)
    src_hash = _sha256(src)
    shutil.copy2(src, dst)
    dst_hash = _sha256(dst)
    if src_hash != dst_hash:
        raise IOError(f"Archive verification mismatch for {src} -> {dst}: {src_hash} != {dst_hash}")
    return {
        "source": str(src),
        "archive_dest": str(dst),
        "sha256": dst_hash,
        "size_bytes": dst.stat().st_size,
    }


def archive_historical_evaluation(
    *,
    eval_root: Path,
    archive_root: Path,
    remove_obsolete_active: bool = True,
) -> dict[str, Any]:
    """
    Preserve historical 500-case datasets, splits, raw/processed artifacts, results, reports,
    and legacy split-coupled scripts in an external archive directory with SHA-256 verification.
    Never removes `.env`, active 100-case benchmark/manifest/audit, consolidated snapshots,
    active `final_evaluation` results, or active `final_*` files.
    """
    archive_root.mkdir(parents=True, exist_ok=True)
    snap_dir = archive_root / "historical_500_case_snapshot"
    archived_entries: list[dict[str, Any]] = []

    active_keep_bench = {
        "final_benchmark_100.jsonl",
        "benchmark_manifest.json",
        "benchmark_selection_audit.csv",
    }
    active_keep_responses = {"final_100_responses.jsonl"}
    active_keep_configs = {"final_evaluation.yaml"}
    active_keep_reports = {"final_evaluation_report.md", "final_evaluation_report.pdf"}
    active_keep_tests = {"test_final_evaluation.py", "__pycache__"}
    active_keep_root_files = {
        "run_final_evaluation.py",
        "README.md",
        "requirements.txt",
        ".gitignore",
        ".env",
        ".env.example",
    }

    # 1. Collect paths to archive
    targets: list[Path] = []

    # Data subdirectories (preserve benchmark 100-case files, sources snapshots, and final_100_responses)
    data_dir = eval_root / "data"
    if data_dir.exists():
        for sub in sorted(data_dir.iterdir()):
            if sub.name == "sources":
                continue
            if sub.name == "benchmark":
                for p in sorted(sub.rglob("*")):
                    if p.is_file() and (p.parent != sub or p.name not in active_keep_bench):
                        targets.append(p)
            elif sub.name == "responses":
                for p in sorted(sub.rglob("*")):
                    if p.is_file() and (p.parent != sub or p.name not in active_keep_responses):
                        targets.append(p)
            else:
                for p in sorted(sub.rglob("*")):
                    if p.is_file():
                        targets.append(p)

    # Results (preserve final_evaluation/)
    results_dir = eval_root / "results"
    if results_dir.exists():
        for sub in sorted(results_dir.iterdir()):
            if sub.name == "final_evaluation":
                continue
            if sub.is_file():
                targets.append(sub)
            elif sub.is_dir():
                targets.extend(sorted(p for p in sub.rglob("*") if p.is_file()))

    # Reports (preserve active final_evaluation_report.*)
    reports_dir = eval_root / "reports"
    if reports_dir.exists():
        for p in sorted(reports_dir.rglob("*")):
            if p.is_file() and not (p.parent == reports_dir and p.name in active_keep_reports):
                targets.append(p)

    # Legacy configs (preserve final_evaluation.yaml)
    config_dir = eval_root / "config"
    if config_dir.exists():
        for p in sorted(config_dir.rglob("*")):
            if p.is_file() and not (p.parent == config_dir and p.name in active_keep_configs):
                targets.append(p)

    # Prompts & old README snapshot
    prompts_dir = eval_root / "prompts"
    if prompts_dir.exists():
        targets.extend(sorted(p for p in prompts_dir.rglob("*") if p.is_file()))

    # Legacy root runner scripts
    for p in sorted(eval_root.iterdir()):
        if p.is_file() and p.name not in active_keep_root_files and p.suffix == ".py":
            targets.append(p)

    # Legacy split-coupled tests
    tests_dir = eval_root / "tests"
    if tests_dir.exists():
        for p in sorted(tests_dir.iterdir()):
            if p.is_file() and p.name not in active_keep_tests:
                targets.append(p)

    # Copy & verify SHA-256 checksums for every file
    for src in targets:
        rel = src.relative_to(eval_root)
        dst = snap_dir / rel
        entry = _copy_with_hash(src, dst)
        entry["relative_path"] = str(rel).replace("\\", "/")
        archived_entries.append(entry)

    manifest = {
        "generated_at": utc_now_iso(),
        "source_eval_root": str(eval_root),
        "archive_root": str(snap_dir),
        "total_files_archived": len(archived_entries),
        "all_checksums_verified": True,
        "entries": archived_entries,
    }
    manifest_path = archive_root / "archive_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    # Remove obsolete active copies ONLY after archive verification succeeded completely
    removed_files = 0
    if remove_obsolete_active and len(archived_entries) == len(targets):
        for entry in archived_entries:
            src = Path(entry["source"])
            if not Path(entry["archive_dest"]).exists():
                raise IOError(f"Missing archived destination before delete: {entry['archive_dest']}")
            if src.exists():
                src.unlink()
                removed_files += 1

        # Clean empty obsolete directories inside data/, results/, config/, prompts/
        for clean_base in (
            eval_root / "data" / "benchmark" / "splits",
            eval_root / "data" / "benchmark" / "checkpoints",
            eval_root / "data" / "benchmark" / "sample",
            eval_root / "data" / "urls",
            eval_root / "data" / "raw",
            eval_root / "data" / "processed",
            eval_root / "data" / "evaluation",
            eval_root / "results" / "baselines",
            eval_root / "results" / "phase6b",
            eval_root / "results" / "phase7_no_llm_judge",
            eval_root / "config" / "prompts",
            eval_root / "prompts",
        ):
            if clean_base.exists():
                shutil.rmtree(clean_base, ignore_errors=False)

    return {
        "archive_manifest": str(manifest_path),
        "total_files_archived": len(archived_entries),
        "removed_from_active_evaluation": removed_files,
        "all_checksums_verified": True,
    }
