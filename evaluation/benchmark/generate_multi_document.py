"""Phase 3 - Step 10: Multi-document synthesis test case generation."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from benchmark.evidence_builder import (
    SourceCorpusIndex,
    build_multi_document_pairs,
    format_source_for_prompt,
    hydrate_evidence_list,
)
from benchmark.gemini_client import GeminiBenchmarkClient
from benchmark.schemas import MultiDocBatchResponse, normalize_category_slug
from ingestion.discover_urls import utc_now_iso


logger = logging.getLogger(__name__)


def generate_multi_document_questions(
    client: GeminiBenchmarkClient,
    index: SourceCorpusIndex,
    benchmark_cfg: dict[str, Any],
    prompt_dir: Path,
    target_total: int,
    checkpoint_items: list[dict[str, Any]] | None = None,
    checkpoint_writer: Any = None,
) -> list[dict[str, Any]]:
    """Generate test cases that strictly require evidence from >= 2 distinct AU Bank sources."""
    if target_total <= 0:
        return []

    sys_prompt = (prompt_dir / "multi_document_generation.txt").read_text(encoding="utf-8")
    pairs = build_multi_document_pairs(index, max_pairs=max(target_total, 40))
    if not pairs:
        logger.warning("No eligible multi-document pairs found in approved sources.")
        return []

    results: list[dict[str, Any]] = list(checkpoint_items or [])
    idx = 0
    attempts = 0

    while len(results) < target_total and attempts < len(pairs) * 3:
        attempts += 1
        remaining = target_total - len(results)
        batch_n = min(4, remaining)
        src_a, src_b, rel_note = pairs[idx % len(pairs)]
        idx += 1

        ev_a = format_source_for_prompt(src_a, max_chars=7500, max_sections=8, max_tables=3)
        ev_b = format_source_for_prompt(src_b, max_chars=7500, max_sections=8, max_tables=3)
        prompt = (
            f"Generate {batch_n} multi-document evaluation question(s) that CANNOT be fully answered "
            f"without synthesizing BOTH Document A ({src_a['url_id']}) and Document B ({src_b['url_id']}).\n"
            f"Relationship context: {rel_note}.\n"
            f"Include verbatim evidence_text items from BOTH url_id={src_a['url_id']} AND url_id={src_b['url_id']}.\n\n"
            f"{ev_a}\n\n{ev_b}"
        )
        resp = client.generate_structured(
            prompt=prompt,
            system_instruction=sys_prompt,
            response_schema=MultiDocBatchResponse,
            task_label="generate_multi_document",
        )
        for draft in resp.items[:batch_n]:
            ev_list, src_urls = hydrate_evidence_list(
                draft.supporting_evidence, index, fallback_sources=[src_a, src_b]
            )
            distinct_url_ids = {e["url_id"] for e in ev_list}
            if len(distinct_url_ids) < 2:
                logger.info("Skipping single-source multi_doc draft: only %d url_id cited", len(distinct_url_ids))
                continue

            cat_slug = normalize_category_slug(draft.primary_category)
            if cat_slug not in {str(src_a.get("primary_category_slug")), str(src_b.get("primary_category_slug"))}:
                cat_slug = str(src_a.get("primary_category_slug"))

            sec_cats = sorted(
                {
                    str(src_a.get("primary_category_slug")),
                    str(src_b.get("primary_category_slug")),
                }
                - {cat_slug}
            )
            record = {
                "question": draft.question.strip(),
                "expected_answer": draft.expected_answer.strip(),
                "expected_behavior": draft.expected_behavior,
                "primary_category": cat_slug,
                "secondary_categories": sec_cats,
                "question_type": "multi_document_retrieval",
                "evaluation_tags": sorted(
                    set(["multi_document_retrieval", "retrieval_relevance", "citation_accuracy"] + list(draft.evaluation_tags))
                ),
                "difficulty": draft.difficulty,
                "language": "en",
                "expected_source_urls": src_urls,
                "supporting_evidence": ev_list,
                "required_answer_points": list(draft.required_answer_points),
                "conversation_turns": [],
                "parent_question_id": None,
                "requires_multi_document": True,
                "source_snapshot_date": src_a.get("source_snapshot_date"),
                "effective_date": draft.effective_date,
                "generation_model": client.active_model,
                "generated_at": utc_now_iso(),
                "verification_status": "pending",
                "verification_notes": [
                    f"Single-source insufficiency: {draft.single_source_insufficiency_reason}"
                ],
                "risk_flags": ["multi_document_synthesis"],
            }
            results.append(record)
            if checkpoint_writer is not None:
                checkpoint_writer(record)

    return results
