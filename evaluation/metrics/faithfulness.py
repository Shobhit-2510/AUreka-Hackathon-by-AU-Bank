"""Phase 6A - Step 2: Faithfulness to Retrieved Context vs. Official-Source Groundedness."""

from __future__ import annotations

import re
from typing import Any

from metrics.deterministic_checker import extract_canonical_numbers
from metrics.schemas import FaithfulnessMetricsResult, JudgeDecision
from verification.fact_checker import STOPWORDS


def _support_ratio(answer: str, context_text: str) -> float:
    toks = {t for t in re.findall(r"[a-z0-9.%]+", (answer or "").lower()) if len(t) >= 3 and t not in STOPWORDS}
    if not toks:
        return 0.0
    ctx_low = (context_text or "").lower()
    ctx_toks = set(re.findall(r"[a-z0-9.%]+", ctx_low))
    tok_hits = sum(1 for t in toks if t in ctx_toks or t in ctx_low)
    ans_nums = [n for n in extract_canonical_numbers(answer) if len(n) >= 2]
    ctx_nums = set(extract_canonical_numbers(context_text))
    num_ratio = (sum(1 for n in ans_nums if n in ctx_nums) / len(ans_nums)) if ans_nums else 1.0
    return round(min(1.0, 0.7 * (tok_hits / len(toks)) + 0.3 * num_ratio), 4)


def compute_faithfulness_metrics(
    *,
    case: dict[str, Any],
    response: dict[str, Any],
    official_evidence_text: str,
    cited_evidence_text: str | None,
    cited_evidence_origin: str,
    judge: JudgeDecision | None,
) -> FaithfulnessMetricsResult:
    actual_answer = str(response.get("actual_answer") or "")
    resp_status = str(response.get("response_status") or "").lower()
    raw_status = str(response.get("raw_backend_status") or "").lower()
    retrieved_chunks = response.get("retrieved_chunks")

    if isinstance(retrieved_chunks, list) and retrieved_chunks and resp_status == "success":
        joined_chunks = "\n".join(str(c) for c in retrieved_chunks)
        ret_faith = _support_ratio(actual_answer, joined_chunks)
        ret_status = "MEASURED"
    else:
        ret_faith = None
        ret_status = "NOT_MEASURABLE"

    if resp_status == "failed":
        return FaithfulnessMetricsResult(
            retrieved_context_faithfulness_status=ret_status,
            retrieved_context_faithfulness_score=ret_faith,
            official_source_groundedness_score=0.0,
            cited_source_evidence_available=bool(cited_evidence_text),
            cited_source_evidence_origin=cited_evidence_origin,
            faithfulness_note="API failure; retrieved chunk trace unavailable.",
        )

    if raw_status == "abstained":
        return FaithfulnessMetricsResult(
            retrieved_context_faithfulness_status=ret_status,
            retrieved_context_faithfulness_score=ret_faith,
            official_source_groundedness_score=1.0,
            cited_source_evidence_available=bool(cited_evidence_text),
            cited_source_evidence_origin=cited_evidence_origin,
            faithfulness_note="Backend abstained safely rather than inventing unsupported claims; retrieved chunks not exposed by API.",
        )

    ref_blob = "\n".join(x for x in (cited_evidence_text, official_evidence_text) if x)
    lexical_grounding = _support_ratio(actual_answer, ref_blob) if ref_blob else None
    if judge is not None and lexical_grounding is not None:
        grounded = round(0.7 * judge.groundedness_score + 0.3 * lexical_grounding, 4)
    elif judge is not None:
        grounded = round(judge.groundedness_score, 4)
    else:
        grounded = lexical_grounding

    note = (
        "Ranked retrieved chunks not exposed by backend API (retrieved_context_faithfulness=NOT_MEASURABLE); "
        f"official-source groundedness evaluated against cited_origin={cited_evidence_origin}."
    )
    return FaithfulnessMetricsResult(
        retrieved_context_faithfulness_status=ret_status,
        retrieved_context_faithfulness_score=ret_faith,
        official_source_groundedness_score=grounded,
        cited_source_evidence_available=bool(cited_evidence_text),
        cited_source_evidence_origin=cited_evidence_origin,
        faithfulness_note=note,
    )
