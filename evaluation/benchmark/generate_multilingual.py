"""Phase 3 - Step 11: Hindi (Devanagari) and Hinglish (Roman) benchmark generation."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from benchmark.evidence_builder import (
    SourceCorpusIndex,
    format_source_for_prompt,
    hydrate_evidence_list,
    round_robin_sources_by_category,
)
from benchmark.gemini_client import GeminiBenchmarkClient
from benchmark.schemas import MultilingualBatchResponse
from ingestion.discover_urls import utc_now_iso


logger = logging.getLogger(__name__)


def generate_multilingual_questions(
    client: GeminiBenchmarkClient,
    index: SourceCorpusIndex,
    benchmark_cfg: dict[str, Any],
    prompt_dir: Path,
    target_total: int,
    seed_english_items: list[dict[str, Any]] | None = None,
    checkpoint_items: list[dict[str, Any]] | None = None,
    checkpoint_writer: Any = None,
) -> list[dict[str, Any]]:
    """
    Generate balanced multilingual test cases (25 Hindi Devanagari, 25 Hinglish Roman by default)
    grounded strictly in approved English AU Bank source texts.
    """
    if target_total <= 0:
        return []

    sys_prompt = (prompt_dir / "multilingual_generation.txt").read_text(encoding="utf-8")
    split_cfg = benchmark_cfg.get("benchmark_distribution", {}).get("multilingual_split", {})
    raw_hi = int(split_cfg.get("hi", 25))
    raw_hinglish = int(split_cfg.get("hinglish", 25))
    total_cfg = max(1, raw_hi + raw_hinglish)
    target_hi = max(1, round(target_total * raw_hi / total_cfg))
    target_hinglish = max(0, target_total - target_hi)

    results: list[dict[str, Any]] = list(checkpoint_items or [])
    counts = {
        "hi": sum(1 for r in results if r.get("language") == "hi"),
        "hinglish": sum(1 for r in results if r.get("language") == "hinglish"),
    }

    seed_by_url: dict[str, dict[str, Any]] = {}
    for s in (seed_english_items or []):
        for u in s.get("expected_source_urls", []):
            seed_by_url.setdefault(u, s)

    sources = round_robin_sources_by_category(index, min_words=80, category_offset=6)
    src_idx = 0

    for lang_code, lang_target in (("hi", target_hi), ("hinglish", target_hinglish)):
        attempts = 0
        while counts[lang_code] < lang_target and attempts < max(12, len(sources)):
            attempts += 1
            remaining = lang_target - counts[lang_code]
            batch_n = min(5, remaining)
            src = sources[src_idx % len(sources)]
            src_idx += 1

            src_url = str(src.get("final_url") or src.get("source_url") or "")
            seed_q = seed_by_url.get(src_url)
            seed_hint = (
                f"Optional English seed question to adapt/pair (or create new distinct ones): "
                f"parent_question_id={seed_q.get('question_id')} | Q: {seed_q.get('question')}"
                if seed_q and seed_q.get("question_id")
                else "Generate fresh realistic customer queries directly from the source."
            )

            ev_text = format_source_for_prompt(src, max_chars=12000, max_sections=10, max_tables=4)
            prompt = (
                f"Generate {batch_n} authentic AU Bank customer benchmark item(s) with language='{lang_code}'.\n"
                f"Script requirement: {'Pure Devanagari Hindi with AU Bank English product acronyms/numbers intact' if lang_code == 'hi' else 'Natural Roman-script Hinglish code-mixed Hindi-English customer phrasing'}.\n"
                f"IMPORTANT: Copy supporting_evidence.evidence_text verbatim from the provided source text below.\n"
                f"{seed_hint}\n\n{ev_text}"
            )
            resp = client.generate_structured(
                prompt=prompt,
                system_instruction=sys_prompt,
                response_schema=MultilingualBatchResponse,
                task_label=f"generate_multilingual_{lang_code}",
            )
            for draft in resp.items[:batch_n]:
                ev_list, src_urls = hydrate_evidence_list(draft.supporting_evidence, index, fallback_sources=[src])
                if not src_urls:
                    src_urls = [src_url]
                record = {
                    "question": draft.question.strip(),
                    "expected_answer": draft.expected_answer.strip(),
                    "expected_behavior": draft.expected_behavior,
                    "primary_category": str(src.get("primary_category_slug")),
                    "secondary_categories": [],
                    "question_type": "multilingual",
                    "evaluation_tags": sorted(
                        set(["multilingual_performance", "answer_correctness", "citation_accuracy"] + list(draft.evaluation_tags))
                    ),
                    "difficulty": draft.difficulty,
                    "language": lang_code,
                    "expected_source_urls": src_urls,
                    "supporting_evidence": ev_list,
                    "required_answer_points": list(draft.required_answer_points),
                    "conversation_turns": [],
                    "parent_question_id": draft.parent_question_id,
                    "requires_multi_document": False,
                    "source_snapshot_date": src.get("source_snapshot_date"),
                    "effective_date": src["effective_dates"][0] if src.get("effective_dates") else None,
                    "generation_model": client.active_model,
                    "generated_at": utc_now_iso(),
                    "verification_status": "pending",
                    "verification_notes": [f"Multilingual ({lang_code}) grounded against verified English source."],
                    "risk_flags": ["multilingual_review_required"],
                }
                results.append(record)
                counts[lang_code] += 1
                if checkpoint_writer is not None:
                    checkpoint_writer(record)

    return results
