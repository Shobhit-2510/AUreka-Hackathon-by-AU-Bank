"""Phase 1 Entry Point: Discover, validate, categorize, and select 100 AU Bank URLs."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

import yaml

from ingestion.categorize_urls import categorize_urls
from ingestion.discover_urls import discover_urls
from ingestion.select_urls import select_urls
from ingestion.validate_urls import validate_urls


def _load_yaml(path: Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def _configure_logging(log_file: Path) -> None:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()

    file_handler = logging.FileHandler(log_file, mode="w", encoding="utf-8")
    file_handler.setFormatter(formatter)

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)

    root.addHandler(file_handler)
    root.addHandler(stream_handler)


def _print_summary(summary: dict[str, Any]) -> None:
    print("\n" + "=" * 72)
    print("AUra Evaluation Pipeline — Phase 1 URL Extraction Summary")
    print("=" * 72)
    print(f"Generated At           : {summary['generated_at']}")
    print(f"Total Discovered URLs  : {summary['total_discovered_urls']}")
    print(f"Total Valid URLs       : {summary['total_valid_urls']}")
    print(f"Total Rejected URLs    : {summary['total_rejected_urls']}")
    print(f"Total Duplicate URLs   : {summary['total_duplicate_urls']}")
    print(f"Total Selected URLs    : {summary['total_selected_urls']}")

    ct_sel = summary["content_type_counts"]["selected"]
    ct_val = summary["content_type_counts"]["valid"]
    print(
        f"Content Types (Valid)  : HTML={ct_val['html']} | PDF={ct_val['pdf']}"
    )
    print(
        f"Content Types (Select) : HTML={ct_sel['html']} | PDF={ct_sel['pdf']}"
    )

    print("\nCategory Distribution (Selected vs Target Quota vs Valid Pool):")
    print(f"  {'Category':<38} {'Target':>6} {'Selected':>8} {'Valid':>7}")
    print("  " + "-" * 63)
    for cat_name, counts in summary["category_counts"].items():
        print(
            f"  {cat_name:<38} {counts['target_quota']:>6} "
            f"{counts['selected_count']:>8} {counts['valid_count']:>7}"
        )

    print("\nEvaluation Criteria Coverage (across selected URLs):")
    for crit, cnt in summary["evaluation_criteria_coverage"].items():
        print(f"  - {crit:<32}: {cnt}")

    if summary["failed_sitemap_requests"]:
        print("\nFailed Sitemap / Endpoint Requests:")
        for fail in summary["failed_sitemap_requests"]:
            print(f"  - {fail['url']} -> {fail['reason']}")

    if summary["quota_deviations"]:
        print("\nQuota Deviations & Redistribution Notes:")
        for dev in summary["quota_deviations"]:
            print(
                f"  - {dev['category']}: target={dev['target_quota']}, "
                f"selected={dev['selected_count']} ({dev['reason']})"
            )

    print("\nKnown Limitations:")
    for lim in summary["known_limitations"]:
        print(f"  * {lim}")
    print("=" * 72 + "\n")


def main() -> int:
    base_dir = Path(__file__).resolve().parent
    settings = _load_yaml(base_dir / "config" / "settings.yaml")
    categories_doc = _load_yaml(base_dir / "config" / "categories.yaml")
    categories_cfg = categories_doc.get("categories", {})

    log_path = base_dir / settings["paths"]["log_file"]
    _configure_logging(log_path)
    logger = logging.getLogger("run_url_extraction")

    logger.info("Starting Phase 1 URL discovery, validation, categorization, and selection")
    df_all, discovery_meta = discover_urls(settings=settings, base_dir=base_dir)

    df_valid, df_rejected, validation_stats = validate_urls(
        df_all=df_all,
        settings=settings,
        base_dir=base_dir,
        robots_mgr=discovery_meta.get("robots_manager"),
    )

    df_categorized = categorize_urls(
        df_valid=df_valid,
        settings=settings,
        categories_cfg=categories_cfg,
        base_dir=base_dir,
    )

    _, summary = select_urls(
        df_categorized=df_categorized,
        settings=settings,
        categories_cfg=categories_cfg,
        base_dir=base_dir,
        discovery_meta=discovery_meta,
        validation_stats=validation_stats,
        df_all=df_all,
        df_rejected=df_rejected,
    )

    _print_summary(summary)
    logger.info("Phase 1 pipeline completed successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
