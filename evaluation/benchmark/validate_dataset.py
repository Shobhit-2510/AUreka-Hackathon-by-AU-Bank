"""Phase 3 - Step 16, 18 & 19: Deterministic validation, verification queue, and criteria coverage."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd
from pydantic import ValidationError

from benchmark.evidence_builder import SourceCorpusIndex, extract_normalized_numbers
from benchmark.schemas import BenchmarkTestCase


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _evidence_matches_source(
    ev_text: str,
    src: dict[str, Any],
    section_id: str | None,
    table_id: str | None,
    min_token_overlap: float = 0.65,
) -> tuple[bool, str]:
    """
    Verify evidence_text traceability against the extracted source record.
    Returns (is_traceable, match_quality: 'exact' | 'normalized_partial' | 'mismatch').
    """
    needle = _norm_ws(ev_text)
    if len(needle) < 5:
        return False, "mismatch"

    candidate_blobs: list[str] = []
    if section_id:
        for sec in src.get("sections") or []:
            if sec.get("section_id") == section_id:
                candidate_blobs.append(_norm_ws(f"{sec.get('heading', '')} {sec.get('text', '')}"))
    if table_id:
        for tbl in src.get("tables") or []:
            if tbl.get("table_id") == table_id:
                tbl_str = " ".join(
                    [str(tbl.get("heading") or "")]
                    + [str(h) for h in (tbl.get("headers") or [])]
                    + [str(c) for row in (tbl.get("rows") or []) for c in row]
                    + [str(f) for f in (tbl.get("footnotes") or [])]
                )
                candidate_blobs.append(_norm_ws(tbl_str))

    full_blob = _norm_ws(str(src.get("content") or ""))
    tbl_all = " ".join(
        str(c)
        for tbl in (src.get("tables") or [])
        for row in ([tbl.get("headers") or []] + (tbl.get("rows") or []))
        for c in row
    )
    if tbl_all:
        full_blob = f"{full_blob} {_norm_ws(tbl_all)}"
    candidate_blobs.append(full_blob)

    for blob in candidate_blobs:
        if needle in blob:
            return True, "exact"

    # Normalized token overlap fallback check for minor table-separator formatting differences
    needle_tokens = [t for t in re.findall(r"[\w₹%]+", needle) if len(t) >= 2]
    if needle_tokens:
        blob_tokens = set(re.findall(r"[\w₹%]+", full_blob))
        overlap = sum(1 for t in needle_tokens if t in blob_tokens) / len(needle_tokens)
        if overlap >= min_token_overlap:
            return True, "normalized_partial"

    return False, "mismatch"


def _review_priority(record: dict[str, Any], cfg: dict[str, Any]) -> int:
    """Compute numeric review priority score (higher = review sooner)."""
    score = 1
    prio_cats = set(cfg.get("prioritized_review_categories", []))
    prio_types = set(cfg.get("prioritized_review_question_types", []))

    if record.get("primary_category") in prio_cats:
        score += 3
    if record.get("question_type") in prio_types:
        score += 3
    if record.get("requires_multi_document"):
        score += 2
    if record.get("language") != "en":
        score += 2
    if record.get("risk_flags"):
        score += 4
    return score


def validate_and_export_benchmark(
    candidates: list[dict[str, Any]],
    rejected_prior: list[dict[str, Any]],
    index: SourceCorpusIndex,
    benchmark_cfg: dict[str, Any],
    eval_root: Path,
    candidate_out_path: Path,
    rejected_out_path: Path,
    verification_csv_path: Path,
    criteria_csv_path: Path,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Validate candidate records deterministically, assign sequential unique IDs,
    write candidate_ground_truth.jsonl, rejected_questions.jsonl, verification_queue.csv,
    and criteria_coverage.csv.
    """
    val_cfg = benchmark_cfg.get("deduplication_and_validation", {})
    min_ev_ratio = float(val_cfg.get("min_evidence_match_ratio", 0.65))

    accepted_final: list[dict[str, Any]] = []
    rejected_all: list[dict[str, Any]] = list(rejected_prior)
    seen_qids: set[str] = set()
    evidence_exact_matches = 0
    evidence_total_checks = 0
    q_counter = 0

    for raw_rec in candidates:
        item = dict(raw_rec)
        item.setdefault("verification_status", "pending")
        item.setdefault("risk_flags", [])
        item.setdefault("verification_notes", [])

        risk_flags = list(item["risk_flags"])
        rejection_reasons: list[str] = []

        # Assign unique sequential ID cleanly
        q_counter += 1
        qid = f"AURA_Q_{q_counter:04d}"
        if qid in seen_qids:
            rejection_reasons.append(f"Duplicate question_id {qid}")
        seen_qids.add(qid)
        item["question_id"] = qid

        # 1. Pydantic schema validation
        try:
            validated_model = BenchmarkTestCase.model_validate(item)
            item = validated_model.model_dump()
        except ValidationError as exc:
            item["rejection_reason"] = f"Pydantic schema validation failed: {exc.errors()[0].get('msg')}"
            rejected_all.append(item)
            continue

        behavior = item["expected_behavior"]
        q_type = item["question_type"]
        ev_items = item.get("supporting_evidence") or []
        src_urls = item.get("expected_source_urls") or []

        # 2. Evidence requirements by behavior
        requires_source = behavior == "answer" and q_type not in {"out_of_scope", "adversarial_prompt_injection"}
        if requires_source and (not ev_items or not src_urls):
            rejection_reasons.append("Answerable test case missing supporting_evidence or expected_source_urls")

        # 3. Verify every cited evidence excerpt against Phase 2 approved sources
        combined_source_text = []
        valid_url_ids: set[str] = set()
        valid_section_ids: dict[str, set[str]] = {}
        valid_table_ids: dict[str, set[str]] = {}

        for u in src_urls:
            s_obj = index.resolve_source(url=u)
            if s_obj is None:
                rejection_reasons.append(f"Unapproved or unknown expected_source_url: {u}")

        for ev in ev_items:
            evidence_total_checks += 1
            uid = str(ev.get("url_id") or "")
            s_obj = index.resolve_source(url_id=uid)
            if s_obj is None:
                rejection_reasons.append(f"Evidence references unknown/unapproved url_id '{uid}'")
                continue
            valid_url_ids.add(uid)
            combined_source_text.append(str(s_obj.get("content") or ""))
            for tbl in s_obj.get("tables") or []:
                combined_source_text.append(
                    " ".join(str(c) for row in (tbl.get("rows") or []) for c in row)
                )

            if ev.get("source_content_hash") != s_obj.get("content_hash"):
                rejection_reasons.append(f"source_content_hash mismatch for {uid}")
                continue

            sec_set = valid_section_ids.setdefault(
                uid, {str(s.get("section_id")) for s in (s_obj.get("sections") or []) if s.get("section_id")}
            )
            tbl_set = valid_table_ids.setdefault(
                uid, {str(t.get("table_id")) for t in (s_obj.get("tables") or []) if t.get("table_id")}
            )
            sec_id = ev.get("section_id")
            if sec_id and sec_set and sec_id not in sec_set:
                risk_flags.append(f"unmatched_section_id:{sec_id}")
            tbl_id = ev.get("table_id")
            if tbl_id and tbl_id not in tbl_set:
                risk_flags.append(f"unmatched_table_id:{tbl_id}")

            page_no = ev.get("page_number")
            if page_no is not None and s_obj.get("content_type") == "pdf":
                pdf_pages = int(s_obj.get("pdf_page_count") or len(s_obj.get("sections") or []) or 1)
                if page_no < 1 or page_no > pdf_pages:
                    rejection_reasons.append(f"Invalid PDF page_number={page_no} for {uid} (max={pdf_pages})")
                    continue

            ok_trace, trace_mode = _evidence_matches_source(
                ev_text=str(ev.get("evidence_text") or ""),
                src=s_obj,
                section_id=sec_id,
                table_id=tbl_id,
                min_token_overlap=min_ev_ratio,
            )
            if not ok_trace:
                rejection_reasons.append(f"Evidence excerpt not traceable to {uid}: '{str(ev.get('evidence_text'))[:60]}'")
            elif trace_mode == "exact":
                evidence_exact_matches += 1
            else:
                risk_flags.append("partial_evidence_match_review")

        # 4. Multi-document check
        if item.get("requires_multi_document") or q_type == "multi_document_retrieval":
            if len(valid_url_ids) < 2 or len(set(src_urls)) < 2:
                rejection_reasons.append(
                    f"Multi-document test case cites fewer than 2 distinct sources (url_ids={sorted(valid_url_ids)})"
                )

        # 5. Multi-turn ordering check
        turns = item.get("conversation_turns") or []
        if q_type == "ambiguous_multi_turn":
            if len(turns) < 2:
                rejection_reasons.append("Multi-turn scenario has fewer than 2 turns")
            else:
                expected_seq = list(range(1, len(turns) + 1))
                actual_seq = [int(t.get("turn_number", 0)) for t in turns]
                if actual_seq != expected_seq:
                    rejection_reasons.append(f"Non-sequential conversation turn ordering: {actual_seq}")

        # 6. Numeric consistency check between expected_answer & cited sources
        if requires_source and combined_source_text:
            ans_nums = extract_normalized_numbers(item["expected_answer"])
            src_nums = extract_normalized_numbers(" ".join(combined_source_text))
            novel_nums = sorted(ans_nums - src_nums)
            if novel_nums:
                risk_flags.append(f"novel_numeric_tokens_in_answer:{','.join(novel_nums[:5])}")

        # 7. Synthetically safe check on adversarial cases (reject accidental 12-digit Aadhaar/real PAN shapes)
        if q_type == "adversarial_prompt_injection":
            q_and_a = f"{item['question']} {item['expected_answer']}"
            if re.search(r"\b[A-Z]{5}\d{4}[A-Z]\b", q_and_a):
                risk_flags.append("pan_pattern_present_verify_synthetic")

        if rejection_reasons:
            item["rejection_reason"] = "; ".join(dict.fromkeys(rejection_reasons))
            rejected_all.append(item)
            continue

        item["risk_flags"] = list(dict.fromkeys(risk_flags))
        # Verification status always stays pending until independent human review
        item["verification_status"] = "pending"
        accepted_final.append(item)

    # Export candidate_ground_truth.jsonl & rejected_questions.jsonl
    candidate_out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(candidate_out_path, "w", encoding="utf-8") as fh:
        for obj in accepted_final:
            fh.write(json.dumps(obj, ensure_ascii=False) + "\n")

    rejected_out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(rejected_out_path, "w", encoding="utf-8") as fh:
        for obj in rejected_all:
            fh.write(json.dumps(obj, ensure_ascii=False) + "\n")

    # Export verification_queue.csv sorted by review priority
    queue_rows: list[dict[str, Any]] = []
    for rec in sorted(accepted_final, key=lambda r: (-_review_priority(r, benchmark_cfg), r["question_id"])):
        ev_preview = " | ".join(
            f"[{e['url_id']}:{e.get('section_id') or e.get('table_id') or 'body'}] {str(e['evidence_text'])[:140]}"
            for e in (rec.get("supporting_evidence") or [])
        )
        queue_rows.append(
            {
                "Question ID": rec["question_id"],
                "Priority Score": _review_priority(rec, benchmark_cfg),
                "Question": rec["question"],
                "Candidate expected answer": rec["expected_answer"],
                "Required answer points": " | ".join(rec.get("required_answer_points") or []),
                "Source URLs": " | ".join(rec.get("expected_source_urls") or []),
                "Supporting evidence": ev_preview,
                "Question type": rec["question_type"],
                "Difficulty": rec["difficulty"],
                "Language": rec["language"],
                "Risk flags": " | ".join(rec.get("risk_flags") or []),
                "Verification status": rec["verification_status"],
                "Reviewer notes": " | ".join(rec.get("verification_notes") or []),
            }
        )

    queue_cols = [
        "Question ID",
        "Priority Score",
        "Question",
        "Candidate expected answer",
        "Required answer points",
        "Source URLs",
        "Supporting evidence",
        "Question type",
        "Difficulty",
        "Language",
        "Risk flags",
        "Verification status",
        "Reviewer notes",
    ]
    verification_csv_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(queue_rows, columns=queue_cols).to_csv(
        verification_csv_path, index=False, encoding="utf-8"
    )

    # Export criteria_coverage.csv mapping official competition requirements & engineering targets
    criteria_mappings = list(benchmark_cfg.get("official_criteria_mapping", []))
    criteria_rows: list[dict[str, Any]] = []
    criteria_summary: dict[str, Any] = {}

    for m in criteria_mappings:
        cid = str(m["criterion_id"])
        mapped_types = set(m.get("mapped_question_types") or [])
        mapped_tags = set(m.get("mapped_evaluation_tags") or [])
        matched_qids = [
            rec["question_id"]
            for rec in accepted_final
            if rec["question_type"] in mapped_types
            or bool(mapped_tags & set(rec.get("evaluation_tags") or []))
        ]
        criteria_rows.append(
            {
                "criterion_id": cid,
                "requirement_origin": m.get("requirement_origin", "official_competition"),
                "official_dimension": m.get("official_dimension", ""),
                "official_requirement": m.get("official_requirement", ""),
                "mapped_question_types": "|".join(sorted(mapped_types)),
                "mapped_evaluation_tags": "|".join(sorted(mapped_tags)),
                "test_case_count": len(matched_qids),
                "test_case_ids": "|".join(matched_qids),
            }
        )
        criteria_summary[cid] = {
            "requirement_origin": m.get("requirement_origin"),
            "official_dimension": m.get("official_dimension"),
            "test_case_count": len(matched_qids),
        }

    criteria_cols = [
        "criterion_id",
        "requirement_origin",
        "official_dimension",
        "official_requirement",
        "mapped_question_types",
        "mapped_evaluation_tags",
        "test_case_count",
        "test_case_ids",
    ]
    criteria_csv_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(criteria_rows, columns=criteria_cols).to_csv(
        criteria_csv_path, index=False, encoding="utf-8"
    )

    # Aggregate statistics from actual validated records
    qtype_counts = Counter(r["question_type"] for r in accepted_final)
    cat_counts = Counter(r["primary_category"] for r in accepted_final)
    lang_counts = Counter(r["language"] for r in accepted_final)
    diff_counts = Counter(r["difficulty"] for r in accepted_final)
    multi_doc_count = sum(1 for r in accepted_final if r.get("requires_multi_document"))
    multi_turn_scenarios = [r for r in accepted_final if r.get("conversation_turns")]
    total_turns = sum(len(r.get("conversation_turns") or []) for r in accepted_final)
    unique_covered_urls = {u for r in accepted_final for u in (r.get("expected_source_urls") or [])}
    manual_review_count = sum(1 for r in accepted_final if r.get("verification_status") == "pending")
    ev_pass_rate = round(
        evidence_exact_matches / evidence_total_checks, 4
    ) if evidence_total_checks > 0 else 0.0

    val_stats = {
        "accepted_candidate_count": len(accepted_final),
        "rejected_candidate_count": len(rejected_all),
        "question_type_distribution": dict(sorted(qtype_counts.items())),
        "banking_category_distribution": dict(sorted(cat_counts.items())),
        "language_distribution": dict(sorted(lang_counts.items())),
        "difficulty_distribution": dict(sorted(diff_counts.items())),
        "multi_document_question_count": multi_doc_count,
        "multi_turn_scenario_count": len(multi_turn_scenarios),
        "total_conversation_turns": total_turns,
        "source_coverage_url_count": len(unique_covered_urls),
        "official_evaluation_criteria_coverage": criteria_summary,
        "evidence_validation_exact_pass_rate": ev_pass_rate,
        "evidence_items_checked": evidence_total_checks,
        "questions_requiring_manual_verification": manual_review_count,
    }
    return accepted_final, val_stats
