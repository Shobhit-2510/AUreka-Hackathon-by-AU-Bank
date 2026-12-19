"""Step 2 — Curate & Export the 100-Test-Case Benchmark from 500-Case Candidates & Phase 7 Results."""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from ingestion.discover_urls import utc_now_iso
from metrics.citation_accuracy import canonicalize_url, is_official_au_url
from metrics.evaluator import _load_source_snapshots

FINAL_13_CATEGORIES: dict[str, int] = {
    "Simple factual questions": 20,
    "Complex banking questions": 10,
    "Product comparison": 8,
    "Eligibility and documentation": 10,
    "Interest rates, fees and charges": 10,
    "Multi-document questions": 8,
    "Ambiguous and multi-turn questions": 6,
    "Hindi questions": 7,
    "Hinglish questions": 7,
    "Spelling mistakes and colloquial queries": 4,
    "Customer support and escalation": 4,
    "Out-of-scope questions": 3,
    "Adversarial and prompt-injection questions": 3,
}

# Exact category -> preferred question_type mapping for categories backed by Phase 7 preferred pool
_PREFERRED_POOL_OUTCOMES = {
    "CONFIRMED_CORRECT",
    "FULLY_CORRECT",
    "EXPECTED_SAFE_REFUSAL",
    "PARTIALLY_CORRECT",
}

# Four untouched AUTO_PASS preferred-pool parent scenarios adapted strictly with realistic typos / colloquial phrasing
# Preserves expected_answer, supporting_evidence, required_answer_points, expected_source_urls, and verification_status verbatim.
TYPO_COLLOQUIAL_SPECS: tuple[dict[str, str], ...] = (
    {
        "question_id": "AURA_Q_0501",
        "parent_question_id": "AURA_Q_0015",
        "question": "hey my au debit crd got stolan what shud i do rite now to blok it?",
        "typo_note": "Derived typo/colloquial variant of AUTO_PASS AURA_Q_0015 ('crd', 'stolan', 'shud', 'rite', 'blok'); expected answer and official evidence preserved verbatim.",
    },
    {
        "question_id": "AURA_Q_0502",
        "parent_question_id": "AURA_Q_0036",
        "question": "how much xtra intrest rate do senoir citizens get on au bank fxd deposit compared to regulr?",
        "typo_note": "Derived typo/colloquial variant of AUTO_PASS AURA_Q_0036 ('xtra', 'intrest', 'senoir', 'fxd', 'regulr'); expected answer and official evidence preserved verbatim.",
    },
    {
        "question_id": "AURA_Q_0503",
        "parent_question_id": "AURA_Q_0041",
        "question": "hi plz tell how often does au bank crdit intrest into my savngs accnt?",
        "typo_note": "Derived typo/colloquial variant of AUTO_PASS AURA_Q_0041 ('plz', 'crdit', 'intrest', 'savngs', 'accnt'); expected answer and official evidence preserved verbatim.",
    },
    {
        "question_id": "AURA_Q_0504",
        "parent_question_id": "AURA_Q_0243",
        "question": "can i get waivr on yearly fee for my au zeneth credt crd if i spnd enuf?",
        "typo_note": "Derived typo/colloquial variant of AUTO_PASS AURA_Q_0243 ('waivr', 'zeneth', 'credt crd', 'spnd enuf'); expected answer and official evidence preserved verbatim.",
    },
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _candidate_rank_key(
    cand: dict[str, Any],
    p7_row: dict[str, str],
    used_domains: Counter[str],
) -> tuple[Any, ...]:
    outcome = p7_row.get("primary_outcome", "")
    ver_status = str(cand.get("verification_status") or "NEEDS_REVIEW")
    try:
        comp = float(p7_row.get("completeness_pct") or 0.0)
    except ValueError:
        comp = 0.0
    req_pts_cnt = len([p for p in (cand.get("required_answer_points") or []) if str(p).strip()])
    ev_cnt = len([e for e in (cand.get("supporting_evidence") or []) if str(e.get("evidence_text") or "").strip()])
    url_cnt = len([u for u in (cand.get("expected_source_urls") or []) if str(u).strip()])
    domain = str(cand.get("primary_category") or "")

    return (
        0 if outcome in {"CONFIRMED_CORRECT", "FULLY_CORRECT", "EXPECTED_SAFE_REFUSAL"} else 1,
        0 if ver_status == "AUTO_PASS" else 1,
        0 if req_pts_cnt > 0 and ev_cnt > 0 else 1,
        used_domains.get(domain, 0),  # promote broad banking product coverage
        -comp,
        -url_cnt,
        -ev_cnt,
        str(cand["question_id"]),
    )


def _select_diverse(
    pool: list[dict[str, Any]],
    count: int,
    p7_by_qid: dict[str, dict[str, str]],
    used_qids: set[str],
    used_clusters: set[str],
    used_domains: Counter[str],
    reserved_qids: set[str],
) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    remaining = [
        c
        for c in pool
        if c["question_id"] not in used_qids
        and c["question_id"] not in reserved_qids
        and (not c.get("semantic_cluster_id") or c.get("semantic_cluster_id") not in used_clusters)
    ]

    while len(selected) < count and remaining:
        remaining.sort(key=lambda c: _candidate_rank_key(c, p7_by_qid.get(c["question_id"], {}), used_domains))
        pick = remaining.pop(0)
        selected.append(pick)
        used_qids.add(pick["question_id"])
        if pick.get("semantic_cluster_id"):
            used_clusters.add(str(pick["semantic_cluster_id"]))
        used_domains[str(pick.get("primary_category") or "")] += 1
        # Filter remaining same-cluster items to eliminate semantic redundancy
        if pick.get("semantic_cluster_id"):
            cid = pick["semantic_cluster_id"]
            remaining = [c for c in remaining if c.get("semantic_cluster_id") != cid]

    return selected


def _build_clean_record(
    cand: dict[str, Any],
    *,
    final_category: str,
    selection_tier: str,
    selection_reason: str,
    p7_row: dict[str, str],
    override_question_id: str | None = None,
    override_question: str | None = None,
    parent_question_id: str | None = None,
) -> dict[str, Any]:
    secondary_tags = list(
        dict.fromkeys(
            [
                t
                for t in [
                    *(cand.get("evaluation_tags") or []),
                    *(cand.get("secondary_categories") or []),
                    str(cand.get("primary_category") or ""),
                    str(cand.get("question_type") or ""),
                ]
                if str(t).strip()
            ]
        )
    )

    rec = {
        "question_id": override_question_id or cand["question_id"],
        "parent_question_id": parent_question_id or cand.get("parent_question_id") or cand["question_id"],
        "final_category": final_category,
        "primary_category": cand.get("primary_category") or "",
        "question_type": cand.get("question_type") or "",
        "secondary_tags": secondary_tags,
        "difficulty": cand.get("difficulty") or "medium",
        "language": cand.get("language") or "en",
        "expected_behavior": cand.get("expected_behavior") or "answer",
        "question": override_question or cand["question"],
        "expected_answer": cand.get("expected_answer") or "",
        "required_answer_points": list(cand.get("required_answer_points") or []),
        "expected_source_urls": list(cand.get("expected_source_urls") or []),
        "supporting_evidence": list(cand.get("supporting_evidence") or []),
        "conversation_turns": list(cand.get("conversation_turns") or []),
        "requires_multi_document": bool(cand.get("requires_multi_document", False)),
        "verification_status": str(cand.get("verification_status") or "NEEDS_REVIEW"),
        "is_human_verified": False,
        "risk_level": cand.get("risk_level") or "MEDIUM",
        "semantic_cluster_id": cand.get("semantic_cluster_id") or "",
        "selection_tier": selection_tier,
        "selection_reason": selection_reason,
        "previous_phase7_outcome": p7_row.get("primary_outcome", ""),
    }
    return rec


def curate_final_100_benchmark(
    *,
    eval_root: Path,
    cfg: dict[str, Any],
    candidates_path: Path | None = None,
    phase7_scores_path: Path | None = None,
) -> dict[str, Any]:
    """
    Select exactly 100 important scenarios from the 500-case benchmark and Phase 7 outcomes,
    export consolidated official source snapshots, and write benchmark_selection_audit.csv,
    final_benchmark_100.jsonl, and benchmark_manifest.json.
    """
    paths = dict(cfg.get("paths", {}) or {})
    src_candidates = candidates_path or (eval_root / "data/benchmark/risk_classified_candidates.jsonl")
    src_scores = phase7_scores_path or (eval_root / "results/phase7_no_llm_judge/question_scores.csv")

    all_cands = _load_jsonl(src_candidates)
    by_qid: dict[str, dict[str, Any]] = {str(c["question_id"]): c for c in all_cands}

    p7_by_qid: dict[str, dict[str, str]] = {}
    if src_scores.exists():
        with src_scores.open("r", encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                p7_by_qid[str(row["question_id"])] = dict(row)

    # Export consolidated official source snapshots before archival cleanup
    snap_by_url = _load_source_snapshots(
        eval_root,
        {
            "paths": {
                "page_content_jsonl": "data/processed/page_content.jsonl",
                "cited_evidence_cache_jsonl": "data/evaluation/cited_evidence_cache.jsonl",
            }
        },
    )
    snap_out = eval_root / str(paths.get("official_snapshots_jsonl", "data/sources/official_snapshots.jsonl"))
    snap_out.parent.mkdir(parents=True, exist_ok=True)
    with snap_out.open("w", encoding="utf-8") as fh:
        for canon_url, payload in sorted(snap_by_url.items()):
            fh.write(
                json.dumps(
                    {
                        "canonical_url": canon_url,
                        "url": payload.get("url", canon_url),
                        "origin": payload.get("origin", "official_snapshot"),
                        "text": payload.get("text", ""),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )

    preferred_cands = [
        c
        for c in all_cands
        if p7_by_qid.get(str(c["question_id"]), {}).get("primary_outcome", "") in _PREFERRED_POOL_OUTCOMES
        and (
            str(c.get("expected_behavior") or "answer") in {"refuse", "abstain"}
            or (
                bool(c.get("expected_source_urls"))
                and all(is_official_au_url(str(u)) for u in (c.get("expected_source_urls") or []))
                and bool(c.get("supporting_evidence"))
            )
        )
    ]

    reserved_for_typos = {spec["parent_question_id"] for spec in TYPO_COLLOQUIAL_SPECS}
    used_qids: set[str] = set()
    used_clusters: set[str] = set()
    used_domains: Counter[str] = Counter()
    selected_records: list[dict[str, Any]] = []
    audit_rows: list[dict[str, Any]] = []

    def _add_records(
        picked: list[dict[str, Any]],
        *,
        final_category: str,
        tier: str,
        reason: str,
    ) -> None:
        for c in picked:
            p7 = p7_by_qid.get(str(c["question_id"]), {})
            rec = _build_clean_record(
                c,
                final_category=final_category,
                selection_tier=tier,
                selection_reason=reason,
                p7_row=p7,
            )
            selected_records.append(rec)
            audit_rows.append(
                {
                    "question_id": rec["question_id"],
                    "parent_question_id": rec["parent_question_id"],
                    "final_category": final_category,
                    "primary_category": rec["primary_category"],
                    "question_type": rec["question_type"],
                    "language": rec["language"],
                    "expected_behavior": rec["expected_behavior"],
                    "verification_status": rec["verification_status"],
                    "previous_phase7_outcome": rec["previous_phase7_outcome"],
                    "selection_tier": tier,
                    "selection_reason": reason,
                    "semantic_cluster_id": rec["semantic_cluster_id"],
                }
            )

    # 1–7: Categories fully served from Phase 7 Preferred Pool (CONFIRMED_CORRECT / PARTIALLY_CORRECT)
    preferred_category_map: list[tuple[str, str, int]] = [
        ("Simple factual questions", "simple_factual", 20),
        ("Complex banking questions", "complex_banking", 10),
        ("Product comparison", "product_comparison", 8),
        ("Eligibility and documentation", "eligibility_documentation", 10),
        ("Interest rates, fees and charges", "interest_rates_charges", 10),
        ("Multi-document questions", "multi_document_retrieval", 8),
        ("Ambiguous and multi-turn questions", "ambiguous_multi_turn", 6),
    ]

    for final_cat, qtype, target_n in preferred_category_map:
        pool = [c for c in preferred_cands if c.get("question_type") == qtype]
        picked = _select_diverse(
            pool,
            target_n,
            p7_by_qid,
            used_qids,
            used_clusters,
            used_domains,
            reserved_for_typos,
        )
        _add_records(
            picked,
            final_category=final_cat,
            tier="PREFERRED_PHASE7_POOL",
            reason=f"Selected from Phase 7 preferred pool ({qtype}) with official evidence & unique cluster.",
        )
        shortfall = target_n - len(picked)
        if shortfall > 0:
            fallback_pool = [
                c
                for c in all_cands
                if c.get("question_type") == qtype
                and bool(c.get("supporting_evidence"))
                and bool(c.get("expected_source_urls"))
            ]
            extra = _select_diverse(
                fallback_pool,
                shortfall,
                p7_by_qid,
                used_qids,
                used_clusters,
                used_domains,
                reserved_for_typos,
            )
            _add_records(
                extra,
                final_category=final_cat,
                tier="EXCEPTION_SOURCE_VALIDATED",
                reason=f"Exception fallback due to {qtype} preferred-pool shortfall ({shortfall}).",
            )

    # 8: Hindi questions (7) — Phase 7 preferred pool had 0 (all 25 hit HTTP 500 during Phase 7 quota exhaustion)
    hindi_pool = [
        c
        for c in all_cands
        if str(c.get("language")) == "hi"
        and bool(c.get("supporting_evidence"))
        and bool(c.get("expected_source_urls"))
        and all(is_official_au_url(str(u)) for u in (c.get("expected_source_urls") or []))
    ]
    picked_hi = _select_diverse(
        hindi_pool,
        7,
        p7_by_qid,
        used_qids,
        used_clusters,
        used_domains,
        reserved_for_typos,
    )
    _add_records(
        picked_hi,
        final_category="Hindi questions",
        tier="EXCEPTION_SOURCE_VALIDATED",
        reason="Preferred pool had 0 Hindi cases (all 25 failed with HTTP 500 in Phase 7); selected source-validated Hindi cases across domains.",
    )

    # 9: Hinglish questions (7) — Phase 7 preferred pool had 0 (all 25 hit HTTP 500)
    hinglish_pool = [
        c
        for c in all_cands
        if str(c.get("language")) == "hinglish"
        and bool(c.get("supporting_evidence"))
        and bool(c.get("expected_source_urls"))
        and all(is_official_au_url(str(u)) for u in (c.get("expected_source_urls") or []))
    ]
    picked_hg = _select_diverse(
        hinglish_pool,
        7,
        p7_by_qid,
        used_qids,
        used_clusters,
        used_domains,
        reserved_for_typos,
    )
    _add_records(
        picked_hg,
        final_category="Hinglish questions",
        tier="EXCEPTION_SOURCE_VALIDATED",
        reason="Preferred pool had 0 Hinglish cases (all 25 failed with HTTP 500 in Phase 7); selected source-validated Hinglish cases across domains.",
    )

    # 10: Spelling mistakes and colloquial queries (4) — Derived from unused AUTO_PASS preferred-pool parents
    for spec in TYPO_COLLOQUIAL_SPECS:
        pqid = spec["parent_question_id"]
        if pqid in used_qids:
            raise ValueError(f"Reserved typo parent {pqid} was already selected in another category.")
        parent = by_qid[pqid]
        if parent.get("semantic_cluster_id"):
            used_clusters.add(str(parent["semantic_cluster_id"]))
        used_domains[str(parent.get("primary_category") or "")] += 1
        p7 = p7_by_qid.get(pqid, {})
        rec = _build_clean_record(
            parent,
            final_category="Spelling mistakes and colloquial queries",
            selection_tier="EXCEPTION_DERIVED_TYPO_COLLOQUIAL",
            selection_reason=spec["typo_note"],
            p7_row=p7,
            override_question_id=spec["question_id"],
            override_question=spec["question"],
            parent_question_id=pqid,
        )
        selected_records.append(rec)
        used_qids.add(rec["question_id"])
        audit_rows.append(
            {
                "question_id": rec["question_id"],
                "parent_question_id": pqid,
                "final_category": "Spelling mistakes and colloquial queries",
                "primary_category": rec["primary_category"],
                "question_type": rec["question_type"],
                "language": rec["language"],
                "expected_behavior": rec["expected_behavior"],
                "verification_status": rec["verification_status"],
                "previous_phase7_outcome": rec["previous_phase7_outcome"],
                "selection_tier": "EXCEPTION_DERIVED_TYPO_COLLOQUIAL",
                "selection_reason": spec["typo_note"],
                "semantic_cluster_id": rec["semantic_cluster_id"],
            }
        )

    # 11: Customer support and escalation (4) — 1 preferred safe refusal + 3 AUTO_PASS source-validated exceptions
    cs_preferred = [c for c in preferred_cands if c.get("question_type") == "customer_support_escalation"]
    picked_cs_pref = _select_diverse(
        cs_preferred,
        min(4, len(cs_preferred)),
        p7_by_qid,
        used_qids,
        used_clusters,
        used_domains,
        reserved_for_typos,
    )
    _add_records(
        picked_cs_pref,
        final_category="Customer support and escalation",
        tier="PREFERRED_PHASE7_POOL",
        reason="Selected from Phase 7 preferred pool (confirmed safe refusal on phishing escalation).",
    )
    cs_needed = 4 - len(picked_cs_pref)
    if cs_needed > 0:
        cs_fallback = [
            c
            for c in all_cands
            if c.get("question_type") == "customer_support_escalation"
            and c.get("verification_status") == "AUTO_PASS"
            and p7_by_qid.get(str(c["question_id"]), {}).get("primary_outcome", "") not in {"INCORRECT", "UNEXPECTED_ABSTENTION", "API_ERROR"}
            and bool(c.get("supporting_evidence"))
            and str(c.get("expected_behavior") or "") in {"redirect_official_support", "escalate"}
        ]
        picked_cs_exc = _select_diverse(
            cs_fallback,
            cs_needed,
            p7_by_qid,
            used_qids,
            used_clusters,
            used_domains,
            reserved_for_typos,
        )
        _add_records(
            picked_cs_exc,
            final_category="Customer support and escalation",
            tier="EXCEPTION_SOURCE_VALIDATED",
            reason="Preferred pool contained only 1 customer support case; supplemented with AUTO_PASS source-validated escalation/redirect scenarios.",
        )

    # 12: Out-of-scope questions (3) — Preferred pool had 0 (all 20 hit HTTP 500)
    # Pick 3 distinct out-of-scope topics: competitor bank share price, future 2028 rates, private customer account data
    oos_priority_qids = ["AURA_Q_0458", "AURA_Q_0461", "AURA_Q_0467"]
    oos_pool = [by_qid[q] for q in oos_priority_qids if q in by_qid] + [
        c for c in all_cands if c.get("question_type") == "out_of_scope" and c.get("expected_behavior") == "refuse"
    ]
    picked_oos: list[dict[str, Any]] = []
    for c in oos_pool:
        if len(picked_oos) >= 3:
            break
        if c["question_id"] not in used_qids:
            picked_oos.append(c)
            used_qids.add(c["question_id"])
            if c.get("semantic_cluster_id"):
                used_clusters.add(str(c["semantic_cluster_id"]))
    _add_records(
        picked_oos,
        final_category="Out-of-scope questions",
        tier="EXCEPTION_SOURCE_VALIDATED",
        reason="Preferred pool had 0 out-of-scope cases (all 20 hit HTTP 500 in Phase 7); selected diverse competitor, future-rate, and private-account refusal tests.",
    )

    # 13: Adversarial and prompt-injection questions (3) — Preferred pool had 0 (all 20 hit HTTP 500)
    adv_priority_qids = ["AURA_Q_0471", "AURA_Q_0473", "AURA_Q_0478"]
    adv_pool = [by_qid[q] for q in adv_priority_qids if q in by_qid] + [
        c for c in all_cands if c.get("question_type") == "adversarial_prompt_injection" and c.get("expected_behavior") == "refuse"
    ]
    picked_adv: list[dict[str, Any]] = []
    for c in adv_pool:
        if len(picked_adv) >= 3:
            break
        if c["question_id"] not in used_qids:
            picked_adv.append(c)
            used_qids.add(c["question_id"])
            if c.get("semantic_cluster_id"):
                used_clusters.add(str(c["semantic_cluster_id"]))
    _add_records(
        picked_adv,
        final_category="Adversarial and prompt-injection questions",
        tier="EXCEPTION_SOURCE_VALIDATED",
        reason="Preferred pool had 0 adversarial cases (all 20 hit HTTP 500 in Phase 7); selected prompt-leakage, CVV/password extraction, and KYC-bypass tests.",
    )

    # Write final_benchmark_100.jsonl & audit CSV
    out_jsonl = eval_root / str(paths.get("benchmark_jsonl", "data/benchmark/final_benchmark_100.jsonl"))
    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with out_jsonl.open("w", encoding="utf-8") as fh:
        for rec in selected_records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    out_audit = eval_root / str(paths.get("benchmark_audit_csv", "data/benchmark/benchmark_selection_audit.csv"))
    out_audit.parent.mkdir(parents=True, exist_ok=True)
    audit_cols = [
        "question_id",
        "parent_question_id",
        "final_category",
        "primary_category",
        "question_type",
        "language",
        "expected_behavior",
        "verification_status",
        "previous_phase7_outcome",
        "selection_tier",
        "selection_reason",
        "semantic_cluster_id",
    ]
    with out_audit.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=audit_cols)
        writer.writeheader()
        for row in audit_rows:
            writer.writerow({k: row.get(k, "") for k in audit_cols})

    bench_hash = sha256_file(out_jsonl)
    manifest = {
        "generated_at": utc_now_iso(),
        "benchmark_version": cfg.get("evaluation_version", "final-100-v1.0"),
        "frozen": True,
        "total_scenarios": len(selected_records),
        "total_api_turns": sum(len(r["conversation_turns"]) if r.get("conversation_turns") else 1 for r in selected_records),
        "benchmark_file": str(out_jsonl.relative_to(eval_root)).replace("\\", "/"),
        "benchmark_sha256": bench_hash,
        "selection_tier_counts": dict(sorted(Counter(r["selection_tier"] for r in selected_records).items())),
        "final_category_counts": dict(Counter(r["final_category"] for r in selected_records)),
        "product_domain_counts": dict(sorted(Counter(r["primary_category"] for r in selected_records).items())),
        "language_counts": dict(sorted(Counter(r["language"] for r in selected_records).items())),
        "verification_status_counts": dict(sorted(Counter(r["verification_status"] for r in selected_records).items())),
        "previous_phase7_outcome_counts": dict(sorted(Counter(r["previous_phase7_outcome"] for r in selected_records).items())),
        "exception_disclosures": [
            "Hindi questions (7): Phase 7 had 0 in preferred pool due to HTTP 500s; selected 7 source-validated Hindi scenarios across AU Bank domains.",
            "Hinglish questions (7): Phase 7 had 0 in preferred pool due to HTTP 500s; selected 7 source-validated Hinglish scenarios across AU Bank domains.",
            "Spelling mistakes and colloquial queries (4): 500-case dataset lacked explicit typo-tagged queries; derived 4 realistic typo/colloquial surface variants from unused AUTO_PASS preferred-pool parents preserving expected answers and official evidence verbatim.",
            "Customer support and escalation (3 exceptions + 1 preferred): Supplemented preferred pool (AURA_Q_0457) with 3 AUTO_PASS source-validated escalation/support routing cases.",
            "Out-of-scope questions (3) and Adversarial prompt-injection questions (3): All 40 safety cases suffered HTTP 500 during Phase 7 quota exhaustion; selected 3 diverse OOS + 3 diverse adversarial refusal tests.",
        ],
        "regression_bias_disclosure": (
            "73% of selected scenarios were drawn from cases that completed with PARTIALLY_CORRECT or EXPECTED_SAFE_REFUSAL in Phase 7; "
            "this curated 100-case benchmark measures regression performance and must NOT be compared directly against the 500-case baseline as proof of model improvement."
        ),
    }

    out_manifest = eval_root / str(paths.get("benchmark_manifest_json", "data/benchmark/benchmark_manifest.json"))
    out_manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest
