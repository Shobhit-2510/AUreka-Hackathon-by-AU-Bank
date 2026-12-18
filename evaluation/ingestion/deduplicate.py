"""Phase 2 - Step 9: Exact SHA-256 and financial-aware near-duplicate detection."""

from __future__ import annotations

import hashlib
import re
import zlib
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd

from ingestion.clean_data import extract_financial_tokens, normalize_unicode_text


TOKEN_RE = re.compile(r"[\w₹%]+", re.UNICODE)


def compute_content_hash(content: str) -> str:
    """Compute canonical SHA-256 digest of normalized extracted content."""
    norm = re.sub(r"\s+", " ", normalize_unicode_text(content or "")).strip()
    if not norm:
        return ""
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def _shingle_hashes(tokens: list[str], k: int) -> set[int]:
    if len(tokens) < k:
        return set()
    shingles: set[int] = set()
    for idx in range(len(tokens) - k + 1):
        gram = " ".join(tokens[idx : idx + k]).encode("utf-8")
        shingles.add(zlib.crc32(gram))
    return shingles


def _collect_record_financial_signature(rec: dict[str, Any]) -> set[str]:
    """Collect normalized financial tokens across content prose and extracted tables."""
    tokens = set(extract_financial_tokens(rec.get("content", "")))
    for tbl in rec.get("tables", []):
        row_text = " ".join(
            [str(h) for h in tbl.get("headers", [])]
            + [str(c) for row in tbl.get("rows", []) for c in row]
            + [str(f) for f in tbl.get("footnotes", [])]
        )
        tokens.update(extract_financial_tokens(row_text))
    return tokens


def detect_corpus_boilerplate_lines(
    records: list[dict[str, Any]],
    min_doc_ratio: float = 0.35,
) -> list[dict[str, Any]]:
    """Identify short non-financial lines repeated across a high fraction of documents."""
    success_recs = [r for r in records if r.get("extraction_status") == "success" and r.get("content")]
    if len(success_recs) < 5:
        return []

    doc_freq: Counter[str] = Counter()
    sample_cased: dict[str, str] = {}
    for rec in success_recs:
        seen_in_doc: set[str] = set()
        for raw_ln in str(rec.get("content", "")).splitlines():
            ln = raw_ln.strip()
            if len(ln) < 10 or len(ln) > 120 or ln.startswith("## ") or ln.startswith("[Page "):
                continue
            low = ln.lower()
            if low not in seen_in_doc:
                seen_in_doc.add(low)
                sample_cased.setdefault(low, ln)
        doc_freq.update(seen_in_doc)

    threshold = max(3, int(len(success_recs) * min_doc_ratio))
    repeated = []
    for low_ln, count in doc_freq.most_common():
        if count >= threshold:
            repeated.append(
                {
                    "line": sample_cased.get(low_ln, low_ln),
                    "document_count": count,
                    "document_ratio": round(count / len(success_recs), 4),
                }
            )
    return repeated


def analyze_duplicates(
    records: list[dict[str, Any]],
    extraction_cfg: dict[str, Any],
    duplicate_csv_path: Path,
) -> dict[str, Any]:
    """
    Detect exact SHA-256 duplicates and near-duplicates across extracted records.
    Preserves all documents and citation links, explicitly flagging cases where
    rates, charges, or effective dates differ.
    """
    dedup_cfg = extraction_cfg.get("deduplication", {})
    shingle_k = max(3, int(dedup_cfg.get("near_duplicate_shingle_size", 5)))
    jaccard_threshold = float(dedup_cfg.get("near_duplicate_jaccard_threshold", 0.82))
    min_tokens = int(dedup_cfg.get("min_tokens_for_near_dup", 40))
    boilerplate_ratio = float(dedup_cfg.get("boilerplate_line_min_doc_ratio", 0.35))

    # 1. Assign content_hash to every record
    for rec in records:
        rec["content_hash"] = compute_content_hash(rec.get("content", ""))

    # 2. Exact hash grouping
    hash_groups: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        ch = rec.get("content_hash", "")
        if rec.get("extraction_status") == "success" and ch:
            hash_groups.setdefault(ch, []).append(rec)

    duplicate_rows: list[dict[str, Any]] = []
    exact_duplicate_url_ids: set[str] = set()
    exact_pair_keys: set[tuple[str, str]] = set()

    for ch, group in hash_groups.items():
        if len(group) <= 1:
            continue
        canonical = group[0]
        for dup in group[1:]:
            uid_a = str(canonical["url_id"])
            uid_b = str(dup["url_id"])
            exact_duplicate_url_ids.add(uid_b)
            pair_key = (min(uid_a, uid_b), max(uid_a, uid_b))
            exact_pair_keys.add(pair_key)

            dup_flags = dup.setdefault("quality_flags", [])
            if "exact_duplicate_content" not in dup_flags:
                dup_flags.append("exact_duplicate_content")

            duplicate_rows.append(
                {
                    "url_id_a": uid_a,
                    "url_id_b": uid_b,
                    "url_a": canonical.get("final_url", ""),
                    "url_b": dup.get("final_url", ""),
                    "relationship_type": "exact_duplicate",
                    "similarity_score": 1.0,
                    "content_hash_a": ch,
                    "content_hash_b": ch,
                    "financial_values_differ": False,
                    "effective_dates_differ": False,
                    "notes": (
                        f"Identical extracted content_hash to canonical record {uid_a}; "
                        "both URL mappings preserved for citation traceability."
                    ),
                }
            )

    # 3. Near-duplicate shingle analysis across unique successful documents
    shingle_cache: dict[str, set[int]] = {}
    fin_cache: dict[str, set[str]] = {}
    date_cache: dict[str, set[str]] = {}
    eligible_recs: list[dict[str, Any]] = []

    for rec in records:
        if rec.get("extraction_status") != "success" or not rec.get("content_hash"):
            continue
        uid = str(rec["url_id"])
        toks = TOKEN_RE.findall(str(rec.get("content", "")).lower())
        if len(toks) < min_tokens:
            continue
        shingles = _shingle_hashes(toks, shingle_k)
        if not shingles:
            continue
        shingle_cache[uid] = shingles
        fin_cache[uid] = _collect_record_financial_signature(rec)
        date_cache[uid] = {d.lower() for d in rec.get("effective_dates", [])}
        eligible_recs.append(rec)

    near_dup_pairs = 0
    near_dup_url_ids: set[str] = set()
    near_dup_diff_fin_pairs = 0

    for i in range(len(eligible_recs)):
        rec_a = eligible_recs[i]
        uid_a = str(rec_a["url_id"])
        sh_a = shingle_cache[uid_a]
        for j in range(i + 1, len(eligible_recs)):
            rec_b = eligible_recs[j]
            uid_b = str(rec_b["url_id"])
            pair_key = (min(uid_a, uid_b), max(uid_a, uid_b))
            if pair_key in exact_pair_keys:
                continue

            sh_b = shingle_cache[uid_b]
            # Fast upper-bound prune using set lengths
            min_len = min(len(sh_a), len(sh_b))
            max_len = max(len(sh_a), len(sh_b))
            if max_len == 0 or (min_len / max_len) < jaccard_threshold:
                continue

            inter = len(sh_a & sh_b)
            union = len(sh_a) + len(sh_b) - inter
            jaccard = inter / union if union > 0 else 0.0

            if jaccard >= jaccard_threshold:
                fin_a = fin_cache[uid_a]
                fin_b = fin_cache[uid_b]
                dates_a = date_cache[uid_a]
                dates_b = date_cache[uid_b]
                fin_diff = fin_a != fin_b
                date_diff = dates_a != dates_b

                rel_type = (
                    "near_duplicate_different_financials"
                    if (fin_diff or date_diff)
                    else "near_duplicate_same_financials"
                )
                near_dup_pairs += 1
                near_dup_url_ids.update({uid_a, uid_b})
                if fin_diff or date_diff:
                    near_dup_diff_fin_pairs += 1

                for r_item in (rec_a, rec_b):
                    qflags = r_item.setdefault("quality_flags", [])
                    if rel_type not in qflags:
                        qflags.append(rel_type)

                only_a = sorted(fin_a - fin_b)[:6]
                only_b = sorted(fin_b - fin_a)[:6]
                diff_note = (
                    f"Financial/date differences detected (retained separately); A-only={only_a}, B-only={only_b}."
                    if (fin_diff or date_diff)
                    else "High text overlap without detected financial token differences."
                )

                duplicate_rows.append(
                    {
                        "url_id_a": uid_a,
                        "url_id_b": uid_b,
                        "url_a": rec_a.get("final_url", ""),
                        "url_b": rec_b.get("final_url", ""),
                        "relationship_type": rel_type,
                        "similarity_score": round(jaccard, 4),
                        "content_hash_a": rec_a.get("content_hash", ""),
                        "content_hash_b": rec_b.get("content_hash", ""),
                        "financial_values_differ": fin_diff,
                        "effective_dates_differ": date_diff,
                        "notes": diff_note,
                    }
                )

    duplicate_csv_path.parent.mkdir(parents=True, exist_ok=True)
    cols = [
        "url_id_a",
        "url_id_b",
        "url_a",
        "url_b",
        "relationship_type",
        "similarity_score",
        "content_hash_a",
        "content_hash_b",
        "financial_values_differ",
        "effective_dates_differ",
        "notes",
    ]
    pd.DataFrame(duplicate_rows, columns=cols).to_csv(duplicate_csv_path, index=False, encoding="utf-8")

    repeated_boilerplate = detect_corpus_boilerplate_lines(records, min_doc_ratio=boilerplate_ratio)
    unique_content_hashes = {
        rec["content_hash"]
        for rec in records
        if rec.get("extraction_status") == "success" and rec.get("content_hash")
    }

    return {
        "total_unique_content_records": len(unique_content_hashes),
        "exact_duplicate_count": len(exact_duplicate_url_ids),
        "near_duplicate_pair_count": near_dup_pairs,
        "near_duplicate_url_count": len(near_dup_url_ids),
        "near_duplicate_financial_diff_pairs": near_dup_diff_fin_pairs,
        "repeated_boilerplate_line_count": len(repeated_boilerplate),
        "repeated_boilerplate_sample": repeated_boilerplate[:15],
    }
