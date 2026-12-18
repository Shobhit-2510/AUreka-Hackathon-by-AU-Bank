"""Phase 3 - Step 8 & 14: Single-document, comparison, and freshness/conflict question generation."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from benchmark.evidence_builder import (
    SourceCorpusIndex,
    build_comparison_pairs,
    format_source_for_prompt,
    hydrate_evidence_list,
)
from benchmark.gemini_client import GeminiBenchmarkClient
from benchmark.schemas import QuestionBatchResponse
from ingestion.discover_urls import utc_now_iso


logger = logging.getLogger(__name__)


SINGLE_DOC_QUESTION_TYPES = (
    "simple_factual",
    "complex_banking",
    "product_comparison",
    "eligibility_documentation",
    "interest_rates_charges",
    "freshness_conflict",
)


def _select_sources_for_type(
    q_type: str,
    index: SourceCorpusIndex,
) -> list[tuple[list[dict[str, Any]], str]]:
    """Select relevant approved source groups for a given single-doc/comparison/freshness type."""
    if q_type == "product_comparison":
        return [([a, b], note) for a, b, note in build_comparison_pairs(index, max_pairs=35)]

    if q_type == "interest_rates_charges":
        preferred = (
            index.by_category.get("interest_rates", [])
            + index.by_category.get("fees_and_schedule_of_charges", [])
            + index.by_category.get("fixed_and_recurring_deposits", [])
            + index.by_category.get("savings_accounts", [])
            + index.by_category.get("credit_cards", [])
        )
        return [([s], f"rates_charges:{s['primary_category_slug']}") for s in preferred]

    if q_type == "eligibility_documentation":
        preferred = (
            index.by_category.get("eligibility_and_documentation", [])
            + index.by_category.get("loans", [])
            + index.by_category.get("credit_cards", [])
            + index.by_category.get("savings_accounts", [])
            + index.by_category.get("nri_banking", [])
        )
        return [([s], f"eligibility:{s['primary_category_slug']}") for s in preferred]

    if q_type == "freshness_conflict":
        dated_docs = [s for s in index.sources if s.get("effective_dates")]
        dated_docs.extend(
            s for s in index.by_category.get("interest_rates", [])
            + index.by_category.get("policies_and_regulatory_disclosures", [])
            + index.by_category.get("fees_and_schedule_of_charges", [])
            if s not in dated_docs
        )
        return [([s], f"freshness:{s.get('effective_dates') or s['primary_category_slug']}") for s in dated_docs]

    # simple_factual / complex_banking: round-robin across all categories for complete coverage
    ordered: list[dict[str, Any]] = []
    cats = sorted(index.by_category.keys())
    max_len = max((len(v) for v in index.by_category.values()), default=0)
    for round_idx in range(max_len):
        for c in cats:
            docs = index.by_category[c]
            if round_idx < len(docs):
                ordered.append(docs[round_idx])
    return [([s], f"general:{s['primary_category_slug']}") for s in ordered]


def generate_single_and_comparison_questions(
    client: GeminiBenchmarkClient,
    index: SourceCorpusIndex,
    benchmark_cfg: dict[str, Any],
    prompt_dir: Path,
    type_quotas: dict[str, int],
    checkpoint_items: list[dict[str, Any]] | None = None,
    checkpoint_writer: Any = None,
    deficit_only: dict[str, int] | None = None,
    existing_questions_by_url: dict[str, list[str]] | None = None,
) -> list[dict[str, Any]]:
    """
    Generate candidate test cases for simple_factual, complex_banking, product_comparison,
    eligibility_documentation, interest_rates_charges, and freshness_conflict.
    """
    sys_prompt = (prompt_dir / "question_generation.txt").read_text(encoding="utf-8")
    filter_cfg = benchmark_cfg.get("source_filtering", {})
    max_chars = int(filter_cfg.get("max_evidence_chars_per_doc", 14000))
    max_sec = int(filter_cfg.get("max_sections_per_prompt", 12))
    max_tbl = int(filter_cfg.get("max_tables_per_prompt", 6))

    results: list[dict[str, Any]] = list(checkpoint_items or [])
    is_topup = deficit_only is not None
    counts_by_type: dict[str, int] = {}
    if not is_topup:
        for item in results:
            qt = str(item.get("question_type", ""))
            counts_by_type[qt] = counts_by_type.get(qt, 0) + 1

    url_q_map: dict[str, list[str]] = {
        k: list(v) for k, v in (existing_questions_by_url or {}).items()
    }
    if not url_q_map:
        for item in results:
            for u in item.get("expected_source_urls") or []:
                url_q_map.setdefault(str(u), []).append(str(item.get("question") or ""))

    for q_type in SINGLE_DOC_QUESTION_TYPES:
        target = int((deficit_only if is_topup and deficit_only is not None else type_quotas).get(q_type, 0))
        if target <= 0:
            continue
        source_groups = _select_sources_for_type(q_type, index)
        if not source_groups:
            logger.warning("No approved sources found for question_type=%s", q_type)
            continue

        # Sort source groups by fewest existing questions to maximize corpus coverage & minimize duplicates
        source_groups = sorted(
            source_groups,
            key=lambda g: sum(
                len(url_q_map.get(str(s.get("final_url") or s.get("source_url")), []))
                for s in g[0]
            ),
        )

        group_idx = 0
        attempts = 0
        while counts_by_type.get(q_type, 0) < target and attempts < len(source_groups) * 3:
            attempts += 1
            remaining = target - counts_by_type.get(q_type, 0)
            batch_n = min(6, remaining)
            srcs, context_note = source_groups[group_idx % len(source_groups)]
            group_idx += 1

            prior_qs: list[str] = []
            for s in srcs:
                u = str(s.get("final_url") or s.get("source_url"))
                prior_qs.extend(url_q_map.get(u, []))
            avoid_hint = ""
            if prior_qs:
                sample_avoid = "\n".join(f"- {q[:120]}" for q in prior_qs[-8:])
                avoid_hint = (
                    "\nDo NOT duplicate or paraphrase any of these already-generated questions:\n"
                    f"{sample_avoid}\n"
                )

            per_doc_budget = max_chars // max(1, len(srcs))
            evidence_blocks = "\n\n".join(
                format_source_for_prompt(
                    s,
                    max_chars=per_doc_budget,
                    max_sections=max_sec,
                    max_tables=max_tbl,
                )
                for s in srcs
            )

            extra_guidance = ""
            if q_type == "product_comparison":
                extra_guidance = (
                    "Compare two AU Bank products/plans/policies accurately using side-by-side "
                    "features, eligibility, balances, or rates strictly from the provided sources."
                )
            elif q_type == "freshness_conflict":
                extra_guidance = (
                    "Focus on effective dates, revised interest rates/versions, applicability periods, "
                    "or distinguishing when a rate/policy applies; record effective_date cleanly."
                )
            elif q_type == "interest_rates_charges":
                extra_guidance = (
                    "Target exact interest slabs, fees, penalty caps, minimum balances, or charges, "
                    "citing exact table_id and table_row_reference when tables appear."
                )

            prompt = (
                f"Generate {batch_n} distinct, realistic AU Bank customer evaluation test case(s) "
                f"with question_type='{q_type}'. Context focus: {context_note}.\n"
                f"{extra_guidance}{avoid_hint}\n\n"
                f"Return items matching QuestionBatchResponse JSON schema.\n\n"
                f"{evidence_blocks}"
            )
            resp = client.generate_structured(
                prompt=prompt,
                system_instruction=sys_prompt,
                response_schema=QuestionBatchResponse,
                task_label=f"generate_{q_type}",
            )

            for draft in resp.items[:batch_n]:
                ev_list, src_urls = hydrate_evidence_list(draft.supporting_evidence, index, fallback_sources=srcs)
                primary_src = srcs[0]
                if not src_urls:
                    src_urls = [str(s.get("final_url") or s.get("source_url")) for s in srcs]
                record = {
                    "question": draft.question.strip(),
                    "expected_answer": draft.expected_answer.strip(),
                    "expected_behavior": draft.expected_behavior,
                    "primary_category": str(primary_src.get("primary_category_slug")),
                    "secondary_categories": sorted(
                        {
                            str(s.get("primary_category_slug"))
                            for s in srcs[1:]
                            if str(s.get("primary_category_slug")) != str(primary_src.get("primary_category_slug"))
                        }
                    ),
                    "question_type": q_type,
                    "evaluation_tags": sorted(
                        set(["answer_correctness", "citation_accuracy", "faithfulness"] + list(draft.evaluation_tags))
                    ),
                    "difficulty": draft.difficulty,
                    "language": "en",
                    "expected_source_urls": src_urls,
                    "supporting_evidence": ev_list,
                    "required_answer_points": list(draft.required_answer_points),
                    "conversation_turns": [],
                    "parent_question_id": None,
                    "requires_multi_document": len(src_urls) >= 2 and q_type == "product_comparison",
                    "source_snapshot_date": primary_src.get("source_snapshot_date"),
                    "effective_date": draft.effective_date or (
                        primary_src["effective_dates"][0] if primary_src.get("effective_dates") else None
                    ),
                    "generation_model": client.active_model,
                    "generated_at": utc_now_iso(),
                    "verification_status": "pending",
                    "verification_notes": [draft.notes] if draft.notes else [],
                    "risk_flags": [],
                }
                results.append(record)
                counts_by_type[q_type] = counts_by_type.get(q_type, 0) + 1
                for u in src_urls:
                    url_q_map.setdefault(u, []).append(record["question"])
                if checkpoint_writer is not None:
                    checkpoint_writer(record)

    return results
