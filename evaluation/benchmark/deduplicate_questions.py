"""Phase 3 - Step 17: Deterministic question deduplication and source-diversity filtering."""

from __future__ import annotations

import difflib
import hashlib
import re
from collections import Counter
from typing import Any


PUNCT_STRIP_RE = re.compile(r"[^\w\s₹%]", re.UNICODE)


def _normalize_question_for_dedup(text: str) -> str:
    lowered = (text or "").lower().strip()
    no_punct = PUNCT_STRIP_RE.sub(" ", lowered)
    return re.sub(r"\s+", " ", no_punct).strip()


def _question_hash(norm_q: str, lang: str) -> str:
    return hashlib.sha256(f"{lang}::{norm_q}".encode("utf-8")).hexdigest()


def _qa_pair_hash(norm_q: str, expected_answer: str, lang: str) -> str:
    norm_a = _normalize_question_for_dedup(expected_answer)
    return hashlib.sha256(f"{lang}::{norm_q}::{norm_a}".encode("utf-8")).hexdigest()


def _token_jaccard(a: str, b: str) -> float:
    ta = set(a.split())
    tb = set(b.split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def deduplicate_candidates(
    candidates: list[dict[str, Any]],
    benchmark_cfg: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """
    Remove exact duplicates, near-duplicate paraphrases, repeated Q+A pairs,
    and excess single-source generations while preserving intentional multilingual
    variants and ordered conversation scenarios.
    """
    cfg = benchmark_cfg.get("deduplication_and_validation", {})
    sim_threshold = float(cfg.get("near_duplicate_similarity_threshold", 0.85))
    jaccard_threshold = float(cfg.get("near_duplicate_token_jaccard_threshold", 0.78))
    max_per_source = int(cfg.get("max_questions_per_source_url", 14))
    preserve_multilingual = bool(cfg.get("preserve_multilingual_variants", True))

    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []

    seen_q_hashes: dict[str, str] = {}
    seen_qa_hashes: dict[str, str] = {}
    accepted_norms_by_lang: dict[str, list[tuple[str, str]]] = {}
    source_url_counts: Counter[str] = Counter()

    exact_dups = 0
    near_dups = 0
    source_cap_rejected = 0

    for idx, rec in enumerate(candidates, start=1):
        item = dict(rec)
        lang = str(item.get("language") or "en")
        q_text = str(item.get("question") or "")
        ans_text = str(item.get("expected_answer") or "")
        q_type = str(item.get("question_type") or "")

        norm_q = _normalize_question_for_dedup(q_text)
        if not norm_q:
            item["rejection_reason"] = "Empty question after normalization"
            rejected.append(item)
            continue

        # Comparison bucket: keep hi/hinglish compared within own script when preserve_multilingual is True
        bucket_lang = lang if preserve_multilingual else "all"
        qh = _question_hash(norm_q, bucket_lang)
        qah = _qa_pair_hash(norm_q, ans_text, bucket_lang)

        if qh in seen_q_hashes:
            exact_dups += 1
            item["rejection_reason"] = f"Exact duplicate normalized question (matches {seen_q_hashes[qh]})"
            rejected.append(item)
            continue

        if qah in seen_qa_hashes:
            exact_dups += 1
            item["rejection_reason"] = f"Repeated question-answer pair (matches {seen_qa_hashes[qah]})"
            rejected.append(item)
            continue

        # Lexical similarity check against accepted questions in same language bucket
        dup_match_ref = ""
        best_score = 0.0
        for prev_ref, prev_norm in accepted_norms_by_lang.get(bucket_lang, []):
            # Quick length-ratio prune before SequenceMatcher
            len_a, len_b = len(norm_q), len(prev_norm)
            if max(len_a, len_b) > 0 and min(len_a, len_b) / max(len_a, len_b) < 0.65:
                continue
            jac = _token_jaccard(norm_q, prev_norm)
            if jac < 0.45:
                continue
            seq_ratio = difflib.SequenceMatcher(None, norm_q, prev_norm).ratio()
            if seq_ratio >= sim_threshold or jac >= jaccard_threshold:
                best_score = max(seq_ratio, jac)
                dup_match_ref = prev_ref
                break

        if dup_match_ref:
            near_dups += 1
            item["rejection_reason"] = (
                f"Near-duplicate paraphrase (similarity={best_score:.2f} with {dup_match_ref})"
            )
            rejected.append(item)
            continue

        # Guard against excessive over-generation from a single URL for single-doc types
        src_urls = [u for u in (item.get("expected_source_urls") or []) if u]
        if (
            len(src_urls) == 1
            and q_type
            not in {
                "multilingual",
                "ambiguous_multi_turn",
                "customer_support_escalation",
                "out_of_scope",
                "adversarial_prompt_injection",
            }
        ):
            primary_u = src_urls[0]
            if source_url_counts[primary_u] >= max_per_source:
                source_cap_rejected += 1
                item["rejection_reason"] = (
                    f"Exceeded max_questions_per_source_url ({max_per_source}) for {primary_u}"
                )
                rejected.append(item)
                continue
            source_url_counts[primary_u] += 1

        temp_ref = str(item.get("question_id") or f"CAND_{idx:04d}")
        seen_q_hashes[qh] = temp_ref
        seen_qa_hashes[qah] = temp_ref
        accepted_norms_by_lang.setdefault(bucket_lang, []).append((temp_ref, norm_q))
        accepted.append(item)

    stats = {
        "input_candidate_count": len(candidates),
        "accepted_after_dedup_count": len(accepted),
        "rejected_in_dedup_count": len(rejected),
        "exact_duplicate_question_count": exact_dups,
        "near_duplicate_question_count": near_dups,
        "source_cap_rejected_count": source_cap_rejected,
    }
    return accepted, rejected, stats
