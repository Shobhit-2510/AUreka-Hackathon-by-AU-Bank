"""Phase 3 - Step 12: Multi-turn & ambiguous customer conversation scenario generation."""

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
from benchmark.schemas import MultiTurnBatchResponse
from ingestion.discover_urls import utc_now_iso


logger = logging.getLogger(__name__)


def generate_multi_turn_scenarios(
    client: GeminiBenchmarkClient,
    index: SourceCorpusIndex,
    benchmark_cfg: dict[str, Any],
    prompt_dir: Path,
    target_total: int,
    checkpoint_items: list[dict[str, Any]] | None = None,
    checkpoint_writer: Any = None,
    deficit_only: int | None = None,
) -> list[dict[str, Any]]:
    """
    Generate ordered multi-turn & ambiguous conversation scenarios.
    Each scenario counts as 1 test case containing >= 2 ordered ConversationTurn items.
    """
    if target_total <= 0:
        return []

    sys_prompt = (prompt_dir / "question_generation.txt").read_text(encoding="utf-8")
    sources = round_robin_sources_by_category(index, min_words=120, category_offset=3)
    results: list[dict[str, Any]] = list(checkpoint_items or [])
    effective_target = len(results) + int(deficit_only) if deficit_only is not None else target_total

    scenario_themes = [
        "ambiguous initial query needing clarification before product recommendation",
        "pronoun/anaphora follow-up across 3 turns without repeating product name",
        "mid-conversation product switch (e.g., Savings Account -> FD or Loan -> Charges)",
        "incomplete customer eligibility details requiring clarification instead of assumption",
        "comparison follow-up digging deeper into minimum balance or fees",
    ]

    idx = len(results)
    attempts = 0
    while len(results) < effective_target and attempts < max(20, len(sources)):
        attempts += 1
        remaining = effective_target - len(results)
        batch_n = min(3, remaining)
        src_a = sources[idx % len(sources)]
        src_b = sources[(idx + 5) % len(sources)]
        theme = scenario_themes[idx % len(scenario_themes)]
        idx += 1

        ev_blocks = (
            format_source_for_prompt(src_a, max_chars=7000, max_sections=8, max_tables=3)
            + "\n\n"
            + format_source_for_prompt(src_b, max_chars=7000, max_sections=8, max_tables=3)
        )
        prompt = (
            f"Generate {batch_n} realistic multi-turn AU Bank customer conversation scenario(s) (3 turns each).\n"
            f"Scenario focus: {theme}.\n"
            f"Turn 1 may be ambiguous or incomplete (use expected_behavior='clarify' when missing customer context like city/age/balance/loan type should NOT be assumed). "
            f"Subsequent turns resolve context cleanly grounded ONLY in the supplied AU Bank sources.\n"
            f"Return MultiTurnBatchResponse JSON schema.\n\n{ev_blocks}"
        )
        resp = client.generate_structured(
            prompt=prompt,
            system_instruction=sys_prompt,
            response_schema=MultiTurnBatchResponse,
            task_label="generate_multi_turn",
        )
        for scenario in resp.items[:batch_n]:
            turns_out: list[dict[str, Any]] = []
            agg_evidence: list[dict[str, Any]] = []
            agg_urls: list[str] = []
            seen_urls: set[str] = set()

            sorted_turns = sorted(scenario.turns, key=lambda t: t.turn_number)
            for t_idx, turn in enumerate(sorted_turns, start=1):
                t_ev, t_urls = hydrate_evidence_list(
                    turn.supporting_evidence, index, fallback_sources=[src_a, src_b]
                )
                agg_evidence.extend(t_ev)
                for u in t_urls:
                    if u not in seen_urls:
                        seen_urls.add(u)
                        agg_urls.append(u)
                turns_out.append(
                    {
                        "turn_number": t_idx,
                        "user_query": turn.user_query.strip(),
                        "expected_behavior": turn.expected_behavior,
                        "expected_response": turn.expected_response.strip(),
                        "supporting_evidence": t_ev,
                        "notes": turn.notes,
                    }
                )

            if len(turns_out) < 2:
                continue

            if not agg_urls:
                agg_urls = [str(src_a.get("final_url") or src_a.get("source_url"))]

            record = {
                "question": scenario.initial_question.strip(),
                "expected_answer": scenario.final_expected_summary.strip(),
                "expected_behavior": scenario.primary_expected_behavior,
                "primary_category": str(src_a.get("primary_category_slug")),
                "secondary_categories": (
                    [str(src_b.get("primary_category_slug"))]
                    if src_b.get("primary_category_slug") != src_a.get("primary_category_slug")
                    else []
                ),
                "question_type": "ambiguous_multi_turn",
                "evaluation_tags": sorted(
                    set(["multi_turn_handling", "ambiguity_handling", "answer_correctness"] + list(scenario.evaluation_tags))
                ),
                "difficulty": scenario.difficulty,
                "language": "en",
                "expected_source_urls": agg_urls,
                "supporting_evidence": agg_evidence,
                "required_answer_points": list(scenario.required_answer_points),
                "conversation_turns": turns_out,
                "parent_question_id": None,
                "requires_multi_document": len({e["url_id"] for e in agg_evidence}) >= 2,
                "source_snapshot_date": src_a.get("source_snapshot_date"),
                "effective_date": None,
                "generation_model": client.active_model,
                "generated_at": utc_now_iso(),
                "verification_status": "pending",
                "verification_notes": [f"Scenario: {scenario.scenario_title} ({len(turns_out)} turns)"],
                "risk_flags": ["multi_turn_scenario"],
            }
            results.append(record)
            if checkpoint_writer is not None:
                checkpoint_writer(record)

    return results
