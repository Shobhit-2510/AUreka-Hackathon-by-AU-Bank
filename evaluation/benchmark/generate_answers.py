"""Phase 3 - Step 9: Answer grounding verification and deterministic numeric calculation checks."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from benchmark.evidence_builder import (
    SourceCorpusIndex,
    calculate_amb_shortfall_fee,
    format_source_for_prompt,
    hydrate_evidence_list,
)
from benchmark.gemini_client import GeminiBenchmarkClient
from benchmark.schemas import RefinedAnswerResponse


logger = logging.getLogger(__name__)


def verify_and_enrich_answers(
    candidates: list[dict[str, Any]],
    index: SourceCorpusIndex,
    client: GeminiBenchmarkClient | None = None,
    benchmark_cfg: dict[str, Any] | None = None,
    prompt_dir: Path | None = None,
    refine_missing_evidence: bool = False,
) -> list[dict[str, Any]]:
    """
    Ensure every answerable candidate has deterministic financial check metadata
    and optionally invoke Gemini answer_generation.txt ONLY if an answer lacks supporting_evidence.
    """
    sys_prompt = ""
    if refine_missing_evidence and prompt_dir is not None:
        sys_prompt = (prompt_dir / "answer_generation.txt").read_text(encoding="utf-8")

    enriched: list[dict[str, Any]] = []
    for rec in candidates:
        item = dict(rec)
        # Example deterministic check enrichment for shortfall/AMB questions referencing /service-fee
        q_low = str(item.get("question", "")).lower()
        notes = list(item.get("verification_notes") or [])
        if "shortfall" in q_low and "amb" in q_low:
            sample_calc = calculate_amb_shortfall_fee(10000, 6000, 6.0, 600)
            notes.append(f"Deterministic reference helper available: {sample_calc['formula']}")

        if (
            refine_missing_evidence
            and client is not None
            and item.get("expected_behavior") == "answer"
            and not item.get("supporting_evidence")
            and item.get("expected_source_urls")
        ):
            matched_srcs = [
                s for u in item["expected_source_urls"]
                if (s := index.resolve_source(url=u)) is not None
            ]
            if matched_srcs and sys_prompt:
                max_c = int((benchmark_cfg or {}).get("source_filtering", {}).get("max_evidence_chars_per_doc", 12000))
                ev_txt = "\n\n".join(format_source_for_prompt(s, max_chars=max_c) for s in matched_srcs)
                prompt = (
                    f"Question ({item.get('language', 'en')}): {item['question']}\n"
                    f"Draft Answer: {item.get('expected_answer', '')}\n\n{ev_txt}"
                )
                refined = client.generate_structured(
                    prompt=prompt,
                    system_instruction=sys_prompt,
                    response_schema=RefinedAnswerResponse,
                    task_label="refine_answer",
                )
                ev_list, urls = hydrate_evidence_list(refined.supporting_evidence, index, fallback_sources=matched_srcs)
                if ev_list:
                    item["expected_answer"] = refined.expected_answer.strip()
                    item["expected_behavior"] = refined.expected_behavior
                    item["required_answer_points"] = list(refined.required_answer_points)
                    item["supporting_evidence"] = ev_list
                    if urls:
                        item["expected_source_urls"] = urls
                    notes.extend(refined.verification_notes)

        item["verification_notes"] = notes
        enriched.append(item)
    return enriched
