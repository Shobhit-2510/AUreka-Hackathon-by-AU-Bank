"""CLI Entry Point for Phase 5 — Existing RAG Pipeline Integration and Provisional Response Collection."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

EVAL_ROOT = Path(__file__).resolve().parent
if str(EVAL_ROOT) not in sys.path:
    sys.path.insert(0, str(EVAL_ROOT))

from integration.api_client import BackendUnavailableError
from integration.response_collector import Phase5IntegrationPipeline


def _configure_logging(log_file: Path) -> None:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
        force=True,
    )


def load_integration_config(config_path: Path) -> dict[str, Any]:
    with config_path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="AUreka Phase 5 — RAG Backend Integration & Provisional Response Collection"
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=EVAL_ROOT / "config" / "integration.yaml",
        help="Path to Phase 5 integration YAML configuration.",
    )
    parser.add_argument(
        "--discover",
        action="store_true",
        help="Inspect backend/, frontend/, and eval/ to generate api_discovery_summary.json & retrieval_observability.json.",
    )
    parser.add_argument(
        "--check-connection",
        action="store_true",
        help="Verify target backend connectivity without running benchmark questions.",
    )
    parser.add_argument(
        "--dataset",
        type=str,
        choices=["smoke", "development"],
        help="Provisional dataset split to execute (smoke or development). Held-out & unresolved are strictly blocked.",
    )
    parser.add_argument(
        "--sample",
        type=int,
        default=None,
        help="Pilot sample size (e.g., --dataset smoke --sample 5).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum cases to collect (e.g., --dataset smoke --limit 50).",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Resume an interrupted run, skipping already succeeded question_ids without duplicates.",
    )
    parser.add_argument(
        "--no-reuse-pilot",
        action="store_true",
        help="Disable reusing successful pilot responses during full smoke collection.",
    )
    parser.add_argument(
        "--base-url",
        type=str,
        default=None,
        help="Optional override for AURA_API_BASE_URL (must be local or explicitly authorized staging).",
    )
    parser.add_argument(
        "--revalidated",
        action="store_true",
        help="Write pilot responses cleanly to smoke_pilot_revalidated_responses.jsonl without overwriting existing Phase 5D pilot artifacts.",
    )
    return parser.parse_args()


def main() -> int:
    # Load evaluation/.env securely if present without modifying or printing any secret values
    env_path = EVAL_ROOT / ".env"
    if env_path.exists():
        load_dotenv(env_path, override=False)

    args = parse_args()
    config = load_integration_config(args.config)
    log_rel = config.get("paths", {}).get("log_file", "logs/integration.log")
    _configure_logging(EVAL_ROOT / log_rel)

    if not (args.discover or args.check_connection or args.dataset):
        print("Specify one action: --discover, --check-connection, or --dataset {smoke|development}.")
        return 2

    pipeline = Phase5IntegrationPipeline(
        EVAL_ROOT,
        config,
        base_url_override=args.base_url,
    )

    if args.discover:
        discovery, obs = pipeline.run_discovery()
        print("=== Phase 5 API & RAG Discovery Summary ===")
        print(
            json.dumps(
                {
                    "backend_dir_status": discovery["backend_dir_status"],
                    "eval_dir_status": discovery["eval_dir_status"],
                    "api_base_url": discovery["api_base_url"],
                    "chat_endpoint": discovery["chat_endpoint"],
                    "tcp_port_open": discovery["tcp_port_open"],
                    "blockers": discovery["blockers"],
                    "observability_status": obs["observability_status"],
                },
                indent=2,
            )
        )
        if not (args.check_connection or args.dataset):
            return 0

    if args.check_connection:
        conn = asyncio.run(pipeline.check_connection())
        print("=== Phase 5 Backend Connectivity Check ===")
        print(json.dumps(conn.model_dump(mode="json"), indent=2))
        if not conn.reachable:
            print(f"\nBLOCKER: {conn.blocker_reason}")
            return 1
        if not args.dataset:
            return 0

    if args.dataset:
        default_limit = (
            config.get("datasets", {}).get("default_smoke_limit", 50)
            if args.dataset == "smoke" and args.sample is None and args.limit is None
            else (
                config.get("datasets", {}).get("default_development_limit", 150)
                if args.dataset == "development" and args.sample is None and args.limit is None
                else args.limit
            )
        )
        try:
            summary = asyncio.run(
                pipeline.collect_dataset(
                    args.dataset,
                    sample=args.sample,
                    limit=default_limit,
                    resume=args.resume,
                    reuse_pilot=not args.no_reuse_pilot,
                    revalidated_pilot=args.revalidated,
                )
            )
        except BackendUnavailableError as exc:
            print(f"\nBLOCKED: {exc}")
            return 1
        print("=== Phase 5 Collection Summary ===")
        print(json.dumps(summary, indent=2))
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
