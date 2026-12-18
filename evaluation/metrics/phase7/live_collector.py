"""Phase 7 — Stage 2: Checkpointed Sequential Live Chatbot Collector for All 500 Scenarios."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

import httpx

from ingestion.discover_urls import utc_now_iso
from integration.api_client import AuraAsyncClient, BackendUnavailableError
from integration.response_collector import execute_single_or_multiturn_case
from integration.schemas import CollectedResponseRecord
from integration.session_manager import SessionManager
from metrics.phase7.dataset_loader import SPLIT_ORDER

logger = logging.getLogger(__name__)


def _load_existing_by_qid(path: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
            qid = str(obj.get("question_id") or "").strip()
            if qid:
                out[qid] = obj
        except json.JSONDecodeError:
            continue
    return out


def _append_record(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def _rewrite_ordered(path: Path, ordered_qids: list[str], by_qid: dict[str, dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for qid in ordered_qids:
            if qid in by_qid:
                fh.write(json.dumps(by_qid[qid], ensure_ascii=False) + "\n")


async def _verify_backend_ready(client: AuraAsyncClient, split_name: str) -> dict[str, Any]:
    probe = await client.check_connection()
    if not probe.reachable:
        raise BackendUnavailableError(
            f"Backend unavailable before '{split_name}' collection: {probe.blocker_reason}"
        )
    # Inspect GET /health JSON payload explicitly
    raw_cli = client._client_or_raise()
    resp = await raw_cli.get(client.health_endpoint)
    if resp.status_code != 200:
        raise BackendUnavailableError(f"GET /health failed before '{split_name}': HTTP {resp.status_code}")
    health_obj = resp.json()
    if health_obj.get("status") != "ok" or not health_obj.get("retriever_ready") or not health_obj.get("opensearch_reachable"):
        raise BackendUnavailableError(
            f"Backend not ready before '{split_name}': {health_obj}"
        )
    return dict(health_obj)


async def collect_phase7_live_responses(
    *,
    eval_root: Path,
    cfg: dict[str, Any],
    split_records: dict[str, list[dict[str, Any]]],
    dataset_version: str,
    run_id: str,
    splits_to_run: tuple[str, ...] = SPLIT_ORDER,
    resume: bool = True,
    base_url_override: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """
    Execute fresh POST /api/chat calls sequentially across Smoke (50) -> Development (150) -> Held-Out (300).
    Supports checkpointing/resume, freezes backend readiness across splits, isolates independent sessions,
    keeps session continuity inside multi-turn scenarios, and records retries & first-attempt failures separately.
    """
    paths = dict(cfg.get("paths", {}) or {})
    out_dir = eval_root / str(paths.get("output_dir", "results/phase7_no_llm_judge"))
    out_dir.mkdir(parents=True, exist_ok=True)

    split_files = {
        "smoke": out_dir / "smoke_50_responses.jsonl",
        "development": out_dir / "development_150_responses.jsonl",
        "held_out": out_dir / "heldout_300_responses.jsonl",
    }
    combined_file = out_dir / "all_500_responses.jsonl"

    api_cfg = dict(cfg.get("api", {}) or {})
    # Enforce sequential execution strictly for reliable rate-limited latency measurement
    sequential_cfg = {
        "api": {
            **api_cfg,
            "max_concurrency": 1,
        },
        "language_mapping": cfg.get("language_mapping", {"en": "English", "hi": "Hindi", "hinglish": "Hinglish"}),
    }

    session_manager = SessionManager(evaluation_run_id=run_id)
    health_snapshots: dict[str, dict[str, Any]] = {}
    all_collected_by_qid: dict[str, dict[str, Any]] = {}

    async with AuraAsyncClient.from_config(
        sequential_cfg,
        base_url_override=base_url_override,
        transport=transport,
    ) as client:
        for split_name in SPLIT_ORDER:
            split_path = split_files[split_name]
            cases = split_records[split_name]
            ordered_qids = [str(c["question_id"]) for c in cases]

            existing_by_qid = _load_existing_by_qid(split_path) if resume else {}
            if not resume and split_path.exists():
                split_path.unlink()

            if split_name not in splits_to_run:
                for qid in ordered_qids:
                    if qid in existing_by_qid:
                        all_collected_by_qid[qid] = existing_by_qid[qid]
                continue

            # Verify frozen backend readiness before starting this split
            health_obj = await _verify_backend_ready(client, split_name)
            health_snapshots[split_name] = health_obj

            for case in cases:
                qid = str(case["question_id"])
                if resume and qid in existing_by_qid:
                    all_collected_by_qid[qid] = existing_by_qid[qid]
                    continue

                rec: CollectedResponseRecord = await execute_single_or_multiturn_case(
                    case,
                    client=client,
                    session_manager=session_manager,
                    config=sequential_cfg,
                    dataset_split=split_name,
                    dataset_version=dataset_version,
                    evaluation_run_id=run_id,
                )
                rec_dict = rec.model_dump(mode="json")

                # Track actual API request attempts & first-attempt failures separately from scenario counts
                if rec.is_multi_turn:
                    turn_dicts = rec_dict.get("turn_responses") or []
                    first_attempt_failed_turns = sum(
                        1
                        for tr in turn_dicts
                        if int(tr.get("retry_count", 0) or 0) > 0 or not (200 <= int(tr.get("http_status_code") or 0) < 300)
                    )
                    total_attempts = sum(1 + int(tr.get("retry_count", 0) or 0) for tr in turn_dicts)
                    rec_dict["turn_count"] = len(turn_dicts)
                    rec_dict["api_attempts_count"] = total_attempts
                    rec_dict["first_attempt_failed"] = first_attempt_failed_turns > 0
                    rec_dict["first_attempt_failed_turns"] = first_attempt_failed_turns
                else:
                    retries = int(rec.retry_count or 0)
                    first_failed = retries > 0 or rec.response_status == "failed"
                    rec_dict["turn_count"] = 1
                    rec_dict["api_attempts_count"] = 1 + retries
                    rec_dict["first_attempt_failed"] = first_failed
                    rec_dict["first_attempt_failed_turns"] = 1 if first_failed else 0

                rec_dict["verification_status"] = case.get("verification_status")
                rec_dict["readiness_level"] = case.get("readiness_level")
                existing_by_qid[qid] = rec_dict
                all_collected_by_qid[qid] = rec_dict
                _append_record(split_path, rec_dict)

            _rewrite_ordered(split_path, ordered_qids, existing_by_qid)

    ordered_all = [
        str(c["question_id"])
        for split_name in SPLIT_ORDER
        for c in split_records[split_name]
    ]
    _rewrite_ordered(combined_file, ordered_all, all_collected_by_qid)

    return {
        "collected_at": utc_now_iso(),
        "run_id": run_id,
        "dataset_version": dataset_version,
        "health_snapshots": health_snapshots,
        "split_counts_collected": {
            split_name: sum(1 for c in split_records[split_name] if str(c["question_id"]) in all_collected_by_qid)
            for split_name in SPLIT_ORDER
        },
        "total_collected_scenarios": len(all_collected_by_qid),
        "split_files": {k: str(v) for k, v in split_files.items()},
        "combined_file": str(combined_file),
    }
