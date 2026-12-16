import argparse
from dataclasses import replace
from pathlib import Path
import sys

INGESTION_DIR = Path(__file__).resolve().parent
if str(INGESTION_DIR) not in sys.path:
    sys.path.insert(0, str(INGESTION_DIR))

from pipeline import IngestRunSummary, run_ingestion  # noqa: E402
from settings.loader import load_ingest_config  # noqa: E402


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run AUra public webpage ingestion.")
    for flag in ("--refresh-sitemaps", "--delta-refresh", "--force-reindex", "--reset-index"):
        parser.add_argument(flag, action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--max-urls", type=int, default=None)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> IngestRunSummary:
    """CLI entry point for the public au.bank.in ingestion and delta-refresh pipeline."""
    args = _parse_args(argv)
    cfg = load_ingest_config()
    overrides = {
        k: v
        for k, v in (
            ("max_urls", args.max_urls),
            ("force_reindex", args.force_reindex),
            ("reset_index", args.reset_index),
        )
        if v is not None
    }
    if overrides:
        cfg = replace(cfg, **overrides)
    return run_ingestion(
        cfg, refresh_sitemaps=args.refresh_sitemaps, delta_refresh=args.delta_refresh
    )


if __name__ == "__main__":
    main()
