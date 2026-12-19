"""Step 4 — Document-Level & Chunk-Level Graded Relevance Judgments (Zero LLM Judge)."""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

from metrics.citation_accuracy import canonicalize_url
from metrics.deterministic_checker import extract_canonical_numbers
from verification.fact_checker import BENIGN_SMALL_INTEGERS, DEVANAGARI_DIGITS, STOPWORDS

_UNICODE_TOKEN_RE = re.compile(r"[0-9A-Za-z\u0900-\u097F.%]+")


def _tokens(text: str) -> set[str]:
    norm = (text or "").translate(DEVANAGARI_DIGITS).lower()
    return {t for t in _UNICODE_TOKEN_RE.findall(norm) if len(t) >= 3 and t not in STOPWORDS}


def _url_slug_tokens(url: str) -> set[str]:
    parts = re.findall(r"[a-z]{3,}", (url or "").lower())
    ignore = {"https", "http", "www", "bank", "personal", "banking", "blogs", "pdf", "pdfs", "html"}
    return {p for p in parts if p not in ignore}


def _judge_text_against_query(
    *,
    text: str,
    canon_url: str,
    query_record: dict[str, Any],
) -> tuple[int, str, bool]:
    """
    Deterministically evaluate whether a candidate text snippet answers a query:
      Returns (relevance_grade in {-1, 0, 1, 2, 3}, status, review_required).
        3: Direct complete evidence
        2: Substantial relevant evidence
        1: Limited related topical information
        0: Verified irrelevant
       -1: UNJUDGED (ambiguous, queued for manual review; never treated as 0)
    """
    if not text.strip():
        return -1, "UNJUDGED_EMPTY_TEXT", True

    text_low = re.sub(r"\s+", " ", text.translate(DEVANAGARI_DIGITS).lower())
    text_nums = set(extract_canonical_numbers(text))

    # Compare against supporting_evidence excerpts and required_answer_points
    ev_texts = " ".join(str(e.get("evidence_text") or "") for e in (query_record.get("supporting_evidence") or []))
    req_points = [str(p).strip() for p in (query_record.get("required_answer_points") or []) if str(p).strip()]
    exp_answer = str(query_record.get("expected_answer") or "")

    # Exact substring evidence check (first 60 chars of normalized supporting evidence)
    ev_exact_hit = False
    for ev in (query_record.get("supporting_evidence") or []):
        frag = re.sub(r"\s+", " ", str(ev.get("evidence_text") or "").translate(DEVANAGARI_DIGITS).lower()).strip()
        if len(frag) >= 20 and frag[:50] in text_low:
            ev_exact_hit = True
            break

    pts_hit = 0
    for pt in req_points:
        pt_nums = [n for n in extract_canonical_numbers(pt) if n not in BENIGN_SMALL_INTEGERS]
        pt_toks = _tokens(pt)
        num_ok = (not pt_nums) or all(n in text_nums for n in pt_nums)
        tok_ratio = (sum(1 for t in pt_toks if t in text_low) / len(pt_toks)) if pt_toks else 0.0
        if num_ok and tok_ratio >= 0.65:
            pts_hit += 1

    pt_cov = (pts_hit / len(req_points)) if req_points else 0.0

    ev_toks = _tokens(ev_texts or exp_answer)
    ev_ratio = (sum(1 for t in ev_toks if t in text_low) / len(ev_toks)) if ev_toks else 0.0

    q_toks = _tokens(str(query_record.get("original_query") or ""))
    q_ratio = (sum(1 for t in q_toks if t in text_low) / len(q_toks)) if q_toks else 0.0

    exp_slugs: set[str] = set()
    for u in (query_record.get("expected_source_urls") or []):
        exp_slugs.update(_url_slug_tokens(str(u)))
    cand_slugs = _url_slug_tokens(canon_url)
    slug_overlap = bool(exp_slugs & cand_slugs)

    # Guard against promoting competing product tiers or adjacent products (e.g., home-loan vs loan-against-property) to grade >= 2
    distinctive_groups = (
        {"platinum", "value", "royale", "aarambh", "bsbda", "swadesh", "abhi", "ivoi"},
        {"fd", "fixed", "deposit", "deposits", "loan", "car", "home", "tractor", "property", "credit", "debit", "savings", "current", "salary", "nri", "nre", "nro", "fcnr"},
        {"lit", "zenith", "rupay", "altura", "vetta"},
    )
    competing_product = False
    for grp in distinctive_groups:
        exp_g = exp_slugs & grp
        cand_g = cand_slugs & grp
        if exp_g and cand_g and not (exp_g & cand_g):
            competing_product = True
            break

    if competing_product:
        if ev_ratio >= 0.25 or q_ratio >= 0.25:
            return 1, "RELATED_COMPETING_PRODUCT_PAGE", True
        return 0, "VERIFIED_IRRELEVANT_DETERMINISTIC", False

    if ev_exact_hit or (req_points and pt_cov >= 0.90 and (q_ratio >= 0.40 or ev_ratio >= 0.50 or slug_overlap)):
        return 3, "DETERMINISTIC_DIRECT_EVIDENCE", False
    if (req_points and pt_cov >= 0.70 and (q_ratio >= 0.35 or ev_ratio >= 0.45 or slug_overlap)) or (ev_ratio >= 0.65 and q_ratio >= 0.40):
        return 2, "DETERMINISTIC_SUBSTANTIAL_EVIDENCE", True
    if (slug_overlap and q_ratio >= 0.25) or ev_ratio >= 0.25:
        return 1, "RELATED_PARTIAL_NEEDS_REVIEW", True
    if not slug_overlap and q_ratio < 0.12 and ev_ratio < 0.12 and pts_hit == 0:
        return 0, "VERIFIED_IRRELEVANT_DETERMINISTIC", False
    return -1, "UNJUDGED_QUEUED_FOR_REVIEW", True


def build_initial_qrels(
    *,
    queries: list[dict[str, Any]],
    snapshots_by_url: dict[str, dict[str, Any]],
    in_index_expected_urls: set[str],
) -> tuple[dict[str, dict[str, dict[str, Any]]], dict[str, dict[str, int]], list[dict[str, Any]]]:
    """
    Create baseline document-level qrels from verified benchmark expected_source_urls.
    Marks index presence explicitly without assuming unverified non-expected URLs are irrelevant.
    """
    doc_qrels_by_qid: dict[str, dict[str, dict[str, Any]]] = {}
    chunk_qrels_by_qid: dict[str, dict[str, int]] = {}
    qrels_rows: list[dict[str, Any]] = []

    for q in queries:
        qid = str(q["query_id"])
        doc_map: dict[str, dict[str, Any]] = {}
        chunk_qrels_by_qid[qid] = {}
        for url in (q.get("expected_source_urls") or []):
            cu = canonicalize_url(str(url))
            if not cu:
                continue
            in_idx = cu in in_index_expected_urls
            entry = {
                "query_id": qid,
                "question_id": q["question_id"],
                "turn_id": q["turn_id"],
                "canonical_url": cu,
                "chunk_id": "",
                "level": "document",
                "relevance_grade": 3,
                "judgment_status": "GROUND_TRUTH_EXPECTED_URL",
                "expected_url_in_index": in_idx,
                "has_snapshot_text": cu in snapshots_by_url,
                "human_verified": False,
                "review_required": False,
            }
            doc_map[cu] = entry
            qrels_rows.append(entry)
        doc_qrels_by_qid[qid] = doc_map

    return doc_qrels_by_qid, chunk_qrels_by_qid, qrels_rows


def pool_and_update_qrels(
    *,
    queries: list[dict[str, Any]],
    experiment_results_list: list[dict[str, dict[str, Any]]],
    doc_qrels_by_qid: dict[str, dict[str, dict[str, Any]]],
    chunk_qrels_by_qid: dict[str, dict[str, int]],
    in_index_expected_urls: set[str],
    snapshots_by_url: dict[str, dict[str, Any]],
) -> tuple[dict[str, dict[str, dict[str, Any]]], dict[str, dict[str, int]], list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Pool top-25 candidates across all executed experiments, evaluate chunk-level relevance separately
    from document-level relevance (never marking every chunk of a relevant URL as grade 3 automatically),
    record document-level pooled judgments cleanly, and queue ambiguous pairs in retrieval_relevance_review_queue.csv.
    """
    all_qrel_rows: list[dict[str, Any]] = []
    review_queue_rows: list[dict[str, Any]] = []

    for q in queries:
        qid = str(q["query_id"])
        doc_map = doc_qrels_by_qid.setdefault(qid, {})
        chunk_map = chunk_qrels_by_qid.setdefault(qid, {})

        # Preserve initial expected URL document entries first
        for cu, existing in doc_map.items():
            all_qrel_rows.append(existing)

        # Aggregate pooled chunks across experiments keyed by (chunk_id, canonical_url)
        pooled_chunks_by_id: dict[str, dict[str, Any]] = {}
        chunks_by_url: dict[str, list[dict[str, Any]]] = {}

        for exp_res in experiment_results_list:
            q_res = exp_res.get(qid) or {}
            for ch in (q_res.get("chunks") or [])[:25]:
                cid = str(ch.get("chunk_id") or "")
                cu = canonicalize_url(str(ch.get("canonical_url") or ch.get("source_url") or ""))
                if not cid or not cu:
                    continue
                if cid not in pooled_chunks_by_id:
                    pooled_chunks_by_id[cid] = {**ch, "canonical_url": cu}
                chunks_by_url.setdefault(cu, []).append(pooled_chunks_by_id[cid])

        # 1. Chunk-level independent judgments (prevents automatically setting every chunk from valid URL to relevant!)
        for cid, ch in pooled_chunks_by_id.items():
            cu = ch["canonical_url"]
            grade, status, rev_req = _judge_text_against_query(
                text=str(ch.get("retrieved_text") or ""),
                canon_url=cu,
                query_record=q,
            )
            # Track effective grade (-1 stays unjudged, NEVER coerced into 0!)
            if grade >= 0:
                chunk_map[cid] = max(chunk_map.get(cid, -1), grade)
            all_qrel_rows.append(
                {
                    "query_id": qid,
                    "question_id": q["question_id"],
                    "turn_id": q["turn_id"],
                    "canonical_url": cu,
                    "chunk_id": cid,
                    "level": "chunk",
                    "relevance_grade": grade,
                    "judgment_status": status,
                    "expected_url_in_index": cu in doc_map and doc_map[cu]["expected_url_in_index"],
                    "has_snapshot_text": bool(ch.get("retrieved_text")),
                    "human_verified": False,
                    "review_required": rev_req,
                }
            )

        # 2. Pooled Document-level judgments for URLs NOT in initial benchmark expected_source_urls
        for cu, ch_list in chunks_by_url.items():
            if cu in doc_map:
                continue
            combined_url_text = "\n\n".join(str(c.get("retrieved_text") or "") for c in ch_list)
            if cu in snapshots_by_url and str(snapshots_by_url[cu].get("text") or "").strip():
                combined_url_text = str(snapshots_by_url[cu]["text"]) + "\n\n" + combined_url_text

            grade, status, rev_req = _judge_text_against_query(
                text=combined_url_text,
                canon_url=cu,
                query_record=q,
            )
            doc_entry = {
                "query_id": qid,
                "question_id": q["question_id"],
                "turn_id": q["turn_id"],
                "canonical_url": cu,
                "chunk_id": "",
                "level": "document",
                "relevance_grade": grade,
                "judgment_status": status,
                "expected_url_in_index": cu in in_index_expected_urls,
                "has_snapshot_text": bool(combined_url_text.strip()),
                "human_verified": False,
                "review_required": rev_req,
            }
            doc_map[cu] = doc_entry
            all_qrel_rows.append(doc_entry)

            if rev_req:
                review_queue_rows.append(
                    {
                        "query_id": qid,
                        "question_id": q["question_id"],
                        "final_category": q["final_category"],
                        "original_query": q["original_query"],
                        "expected_source_urls": " | ".join(q.get("expected_source_urls") or []),
                        "pooled_candidate_url": cu,
                        "candidate_title": ch_list[0].get("title", "") if ch_list else "",
                        "provisional_grade": grade,
                        "judgment_status": status,
                        "sample_chunk_excerpt": str(ch_list[0].get("retrieved_text") or "")[:300] if ch_list else "",
                        "reviewer_grade_0_to_3": "",
                        "reviewer_identity": "",
                    }
                )

    return doc_qrels_by_qid, chunk_qrels_by_qid, all_qrel_rows, review_queue_rows


def export_qrels_and_review_queue(
    *,
    qrels_path: Path,
    review_queue_path: Path,
    qrel_rows: list[dict[str, Any]],
    review_queue_rows: list[dict[str, Any]],
) -> None:
    import json

    qrels_path.parent.mkdir(parents=True, exist_ok=True)
    with qrels_path.open("w", encoding="utf-8") as fh:
        for row in qrel_rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    cols = [
        "query_id",
        "question_id",
        "final_category",
        "original_query",
        "expected_source_urls",
        "pooled_candidate_url",
        "candidate_title",
        "provisional_grade",
        "judgment_status",
        "sample_chunk_excerpt",
        "reviewer_grade_0_to_3",
        "reviewer_identity",
    ]
    review_queue_path.parent.mkdir(parents=True, exist_ok=True)
    with review_queue_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=cols)
        writer.writeheader()
        for r in review_queue_rows:
            writer.writerow({k: r.get(k, "") for k in cols})
