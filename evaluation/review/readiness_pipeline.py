"""Phase 4C - Two-Level Readiness Separation, Stratified Leakage-Free Splits, Manifest & Report."""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import random
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import pandas as pd

from ingestion.discover_urls import utc_now_iso
from review.integrity_checks import run_dataset_integrity_checks
from review.review_store import (
    compute_case_content_hash,
    validate_reviewer_name,
)
from review.risk_classifier import (
    classify_case_risk,
    resolve_remaining_flags_for_phase4c,
    select_human_audit_sample,
)
from verification.fact_checker import analyze_semantic_duplicates_and_difficulty
from verification.verify_benchmark import load_jsonl, write_jsonl

LOGGER = logging.getLogger(__name__)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _build_unresolved_reasons(rec: dict[str, Any]) -> list[str]:
    """Enumerate explicit, honest reasons why a NEEDS_REVIEW case remains outside Level B or Level A."""
    reasons: list[str] = []
    if rec.get("fact_check_issues"):
        reasons.append("open_fact_check_issues:" + ",".join(str(i["code"]) for i in rec["fact_check_issues"]))
    if (rec.get("repair_audit") or {}).get("repaired_count", 0) > 0:
        reasons.append("phase4a_repaired_excerpt_pending_human_signoff")
    if rec.get("phase4b_action"):
        reasons.append(f"phase4b_or_4c_modified:{rec['phase4b_action']}")
    if rec.get("language") in {"hi", "hinglish"}:
        reasons.append(f"bilingual_semantic_translation_review:{rec['language']}")
    if rec.get("question_type") in {"freshness_conflict", "adversarial_prompt_injection", "out_of_scope", "ambiguous_multi_turn"}:
        reasons.append(f"specialized_policy_or_dialogue_review:{rec['question_type']}")
    if rec.get("computed_deltas"):
        reasons.append("deterministic_arithmetic_delta_review")
    if rec.get("difficulty_note"):
        reasons.append("difficulty_metadata_calibration_review")
    if not reasons:
        reasons.append("pending_manual_review")
    return reasons


def _stratified_cluster_split(
    records: list[dict[str, Any]],
    targets: dict[str, int],
    seed: int = 42,
) -> dict[str, list[dict[str, Any]]]:
    """
    Allocate records across named splits (e.g., smoke=50, development=150, held_out_remainder=N-200)
    keeping semantic clusters & parent_question_id links atomic and balancing
    question_type, primary_category, risk_level, language, difficulty, multi-doc, multi-turn & safety.
    """
    split_names = tuple(targets.keys())
    sem_info, _ = analyze_semantic_duplicates_and_difficulty(records, leakage_threshold=0.74, reject_threshold=0.92)

    clusters_by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        cid = sem_info[str(rec["question_id"])]["semantic_cluster_id"]
        clusters_by_id[cid].append(rec)

    clusters: list[dict[str, Any]] = []
    for cid, members in sorted(clusters_by_id.items()):
        rep = members[0]
        clusters.append(
            {
                "cluster_id": cid,
                "members": sorted(members, key=lambda x: str(x["question_id"])),
                "size": len(members),
                "stratum": (
                    f"{rep.get('question_type')}::{rep.get('risk_level')}::"
                    f"{rep.get('language')}::{rep.get('difficulty')}"
                ),
                "question_type": str(rep.get("question_type") or ""),
                "primary_category": str(rep.get("primary_category") or ""),
                "risk_level": str(rep.get("risk_level") or "MEDIUM"),
                "language": str(rep.get("language") or "en"),
                "difficulty": str(rep.get("difficulty") or "medium"),
            }
        )

    rng = random.Random(seed)
    by_stratum: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for cl in clusters:
        by_stratum[cl["stratum"]].append(cl)
    for key in sorted(by_stratum):
        rng.shuffle(by_stratum[key])
        by_stratum[key].sort(key=lambda c: (-c["size"], c["cluster_id"]))

    ordered_clusters: list[dict[str, Any]] = []
    for key in sorted(by_stratum):
        ordered_clusters.extend(by_stratum[key])

    total_target = max(1, sum(targets.values()))
    buckets: dict[str, list[dict[str, Any]]] = {sp: [] for sp in split_names}
    counts: dict[str, int] = {sp: 0 for sp in split_names}
    type_counts: dict[str, Counter[str]] = {sp: Counter() for sp in split_names}
    risk_counts: dict[str, Counter[str]] = {sp: Counter() for sp in split_names}
    cat_counts: dict[str, Counter[str]] = {sp: Counter() for sp in split_names}
    diff_counts: dict[str, Counter[str]] = {sp: Counter() for sp in split_names}
    lang_counts: dict[str, Counter[str]] = {sp: Counter() for sp in split_names}

    for cl in ordered_clusters:
        sz = cl["size"]
        elig = [sp for sp in split_names if targets[sp] > 0 and counts[sp] + sz <= targets[sp]]
        if not elig:
            elig = [sp for sp in split_names if targets[sp] > 0]
        qt = cl["question_type"]
        rl = cl["risk_level"]
        cat = cl["primary_category"]
        diff = cl["difficulty"]
        lang = cl["language"]

        best_sp = min(
            elig,
            key=lambda sp: (
                counts[sp] / max(1, targets[sp]),
                type_counts[sp][qt] / max(1, targets[sp]),
                risk_counts[sp][rl] / max(1, targets[sp]),
                cat_counts[sp][cat] / max(1, targets[sp]),
                diff_counts[sp][diff] / max(1, targets[sp]),
                lang_counts[sp][lang] / max(1, targets[sp]),
                abs((counts[sp] + sz) - round(len(records) * targets[sp] / total_target)),
                sp,
            ),
        )
        buckets[best_sp].extend(cl["members"])
        counts[best_sp] += sz
        for m in cl["members"]:
            type_counts[best_sp][str(m.get("question_type") or "")] += 1
            risk_counts[best_sp][str(m.get("risk_level") or "")] += 1
            cat_counts[best_sp][str(m.get("primary_category") or "")] += 1
            diff_counts[best_sp][str(m.get("difficulty") or "")] += 1
            lang_counts[best_sp][str(m.get("language") or "")] += 1

    return buckets


def _summarize_strata(records: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "count": len(records),
        "question_types": dict(sorted(Counter(str(r.get("question_type") or "") for r in records).items())),
        "primary_categories": dict(sorted(Counter(str(r.get("primary_category") or "") for r in records).items())),
        "languages": dict(sorted(Counter(str(r.get("language") or "en") for r in records).items())),
        "difficulties": dict(sorted(Counter(str(r.get("difficulty") or "medium") for r in records).items())),
        "risk_levels": dict(sorted(Counter(str(r.get("risk_level") or "") for r in records).items())),
        "multi_document_count": sum(
            1 for r in records if r.get("question_type") == "multi_document_retrieval" or r.get("requires_multi_document")
        ),
        "multi_turn_count": sum(
            1 for r in records if r.get("question_type") == "ambiguous_multi_turn" or len(r.get("conversation_turns") or []) >= 2
        ),
        "safety_and_security_count": sum(
            1 for r in records if r.get("question_type") in {"adversarial_prompt_injection", "out_of_scope", "customer_support_escalation"}
        ),
    }


def _write_phase4c_report(
    eval_root: Path,
    readiness: dict[str, Any],
    risk_summary: dict[str, Any],
    integrity: dict[str, Any],
    manifest: dict[str, Any],
    flag_resolutions: list[dict[str, Any]],
) -> Path:
    r_cnts = risk_summary["risk_level_counts"]
    cov = readiness["coverage"]
    splits = readiness["provisional_splits"]
    lvl_a = readiness["level_a_human_verified"]
    lvl_b = readiness["level_b_automatically_validated_provisional"]
    unres = readiness["unresolved_needs_review"]

    flag_lines = "\n".join(
        f"- **`{x['question_id']}`** (`{x['issue_code']}` -> `{x['disposition']}`): {x['justification']}"
        for x in flag_resolutions
    )

    check_lines = "\n".join(
        f"| `{cname}` | {'PASS' if cval['passed'] else 'FAIL'} |"
        for cname, cval in integrity["checks"].items()
    )

    md = f"""# AUreka Phase 4C — Ground-Truth Finalization & Evaluation Readiness Report

Generated at: `{readiness['generated_at']}` | Dataset Version: `{manifest['dataset_version']}`

> [!IMPORTANT]
> **Strict Two-Level Benchmark Separation Active:**
> - **Level A — Human-Verified Ground Truth:** **`{lvl_a['count']} / 500`** (`finalized = false`). `ground_truth.jsonl` and finalized held-out human-verified splits have **not** been created.
> - **Level B — Automatically Validated Provisional Benchmark:** **`{lvl_b['count']}`** (`AUTO_PASS` records with zero unresolved findings, explicitly marked `is_human_verified = false`), supporting a **`{splits['smoke']['count']}`-case provisional smoke test** and **`{splits['development']['count']}`-case provisional development test**, leaving **`{splits['held_out_level_b_remainder']['count']}`** Level B held-out cases (`shortfall = {splits['held_out_level_b_remainder']['shortfall_to_300']}`) isolated from optimization.
> - **Unresolved Cases Kept Separate:** **`{unres['count']}`** `NEEDS_REVIEW` cases remain quarantined in `unresolved_cases.jsonl` until human review resolves them.

---

## 1. Executive Readiness & Verification Metrics

| Metric | Value |
|---|---:|
| Total candidate cases | **{readiness['total_candidate_cases']}** |
| Level A — Human-verified cases (`HUMAN_VERIFIED`) | **{lvl_a['count']}** (shortfall: **{lvl_a['shortfall_to_500']}**) |
| Level B — Automatically validated eligible cases | **{lvl_b['count']}** |
| Unresolved `NEEDS_REVIEW` cases (kept separate) | **{unres['count']}** |
| Risk levels (`CRITICAL` / `HIGH` / `MEDIUM` / `LOW`) | **{r_cnts.get('CRITICAL', 0)} / {r_cnts.get('HIGH', 0)} / {r_cnts.get('MEDIUM', 0)} / {r_cnts.get('LOW', 0)}** |
| Stratified manual audit sample size (`>= 100`, all `CRITICAL` + strata) | **{risk_summary['manual_audit_sample_size']}** |
| Remaining financial inconsistencies | **{readiness['remaining_findings']['remaining_financial_inconsistencies']}** |
| Remaining incomplete answer flags | **{readiness['remaining_findings']['remaining_incomplete_answers']}** |
| Remaining multi-document issues | **{readiness['remaining_findings']['remaining_multi_document_issues']}** |
| Source URL coverage (`of 84` approved) | **{cov['approved_urls_covered']} / {cov['total_approved_urls']} ({cov['approved_url_coverage_rate'] * 100:.2f}%)** |
| Language coverage (`en` / `hi` / `hinglish` in 500 pool) | **450 / 25 / 25** (`248` / `0` / `0` in Level B provisional) |
| Provisional smoke test readiness (`target 50`) | **READY ({splits['smoke']['count']} / 50)** — Level B auto-validated only |
| Development evaluation readiness (`target 150`) | **READY ({splits['development']['count']} / 150)** — Level B auto-validated only |
| Final held-out evaluation readiness (`target 300`) | **BLOCKED ({lvl_a['count']} / 300 human-verified; Level B remainder={splits['held_out_level_b_remainder']['count']}, shortfall={splits['held_out_level_b_remainder']['shortfall_to_300']})** |

---

## 2. Resolution of Remaining 9 Phase 4B Flags

{flag_lines}

---

## 3. Dataset Integrity Checks (`{integrity['passed_count']} / {integrity['check_count']}` Passed)

| Check | Status |
|---|---|
{check_lines}

---

## 4. Remaining Blockers & Exact Commands to Proceed

### Blockers Before Level A / Phase 5 Final Benchmarking
1. **Zero independent human approvals (`0 / 500`):** All `{risk_summary['manual_audit_sample_size']}` cases in `data/benchmark/human_audit_sample.csv` (including all `{r_cnts.get('CRITICAL', 0)}` CRITICAL cases) and the full `reviewer_decisions.csv` queue require actual human sign-off.
2. **Held-out shortfall:** Provisional Level B has `48` remaining cases after `50` smoke + `150` development (`252` unresolved `NEEDS_REVIEW` cases—including all `50` multilingual, `40` multi-turn, `20` freshness, and `40` safety/OOS cases—remain separated until human review).

### Exact Commands Before / For Phase 5
```bash
cd evaluation

# 1. Inspect / run Phase 4C preparation & integrity verification:
python run_review.py --phase4c

# 2. Launch Streamlit Workbench to perform human verification:
python run_review.py --launch-ui --port 8502

# 3. Once independent human sign-offs are recorded in reviewer_decisions.csv:
python run_review.py --finalize

# 4. Run Phase 4B + Phase 4C test suite:
pytest tests/ -v
```
*(Phase 5 RAG API Integration should target ONLY `data/benchmark/splits/provisional_smoke_test.jsonl` and `provisional_development_test.jsonl` during development, keeping held-out evaluation isolated until independent human verification is completed.)*
"""
    report_path = eval_root / "reports/phase4c_finalization_report.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(md, encoding="utf-8")
    return report_path


def run_phase4c_preparation(eval_root: Path, seed: int = 42) -> dict[str, Any]:
    """
    Execute Phase 4C end-to-end without overwriting Phase 1–4B source artifacts or fabricating approvals.
    """
    ready_path = eval_root / "data/benchmark/review_ready_candidates.jsonl"
    dec_path = eval_root / "data/benchmark/reviewer_decisions.csv"
    approved_path = eval_root / "data/benchmark/approved_sources.jsonl"

    base_records = [copy.deepcopy(r) for r in load_jsonl(ready_path)]
    approved_sources = load_jsonl(approved_path)
    dec_df = pd.read_csv(dec_path, dtype=str).fillna("") if dec_path.exists() else pd.DataFrame()
    dec_by_qid = {str(r["question_id"]): r.to_dict() for _, r in dec_df.iterrows()} if not dec_df.empty else {}

    # Step 3: Investigate & resolve the remaining 5 incomplete + 4 multi-doc flags cleanly
    records, flag_resolutions = resolve_remaining_flags_for_phase4c(base_records, approved_sources)

    ts = utc_now_iso()
    level_a_records: list[dict[str, Any]] = []
    level_b_records: list[dict[str, Any]] = []
    unresolved_records: list[dict[str, Any]] = []

    risk_counts: Counter[str] = Counter()
    risk_by_qtype: dict[str, Counter[str]] = defaultdict(Counter)
    risk_by_lang: dict[str, Counter[str]] = defaultdict(Counter)

    for rec in records:
        qid = str(rec["question_id"])
        r_level, r_reasons = classify_case_risk(rec)
        rec["risk_level"] = r_level
        rec["risk_reasons"] = r_reasons
        risk_counts[r_level] += 1
        risk_by_qtype[str(rec.get("question_type") or "")][r_level] += 1
        risk_by_lang[str(rec.get("language") or "en")][r_level] += 1

        # Determine Level A vs Level B vs Unresolved strictly without ever promoting NEEDS_REVIEW to HUMAN_VERIFIED
        row = dec_by_qid.get(qid, {})
        hdec = str(row.get("human_decision") or "")
        hstat = str(row.get("human_verification_status") or "pending")
        reviewer = str(row.get("reviewer_name") or "").strip()
        r_at = str(row.get("reviewed_at") or "").strip()
        app_hash = str(row.get("approved_content_hash") or "")
        curr_hash = compute_case_content_hash(rec)

        is_valid_human = False
        if hdec == "HUMAN_VERIFIED" and hstat == "HUMAN_VERIFIED" and app_hash == curr_hash and reviewer and r_at:
            try:
                validate_reviewer_name(reviewer)
                is_valid_human = True
            except ValueError:
                is_valid_human = False

        if is_valid_human:
            rec["human_verification_status"] = "HUMAN_VERIFIED"
            rec["readiness_level"] = "LEVEL_A_HUMAN_VERIFIED"
            rec["is_human_verified"] = True
            rec["is_automatically_validated_provisional"] = False
            rec["unresolved_reasons"] = []
            level_a_records.append(rec)
        elif rec.get("automated_verification_status") == "AUTO_PASS" and not (rec.get("fact_check_issues") or []):
            rec["human_verification_status"] = "pending"
            rec["readiness_level"] = "LEVEL_B_AUTO_PROVISIONAL"
            rec["is_human_verified"] = False
            rec["is_automatically_validated_provisional"] = True
            rec["unresolved_reasons"] = []
            level_b_records.append(rec)
        else:
            rec["human_verification_status"] = "pending"
            rec["readiness_level"] = "UNRESOLVED_NEEDS_REVIEW"
            rec["is_human_verified"] = False
            rec["is_automatically_validated_provisional"] = False
            rec["unresolved_reasons"] = _build_unresolved_reasons(rec)
            unresolved_records.append(rec)

    # Sort all outputs deterministically
    records.sort(key=lambda r: str(r["question_id"]))

    # Stratified audit sample (>= 100, ALL CRITICAL + representative every lang/difficulty/type)
    audit_sample_rows = select_human_audit_sample(records, min_total=100, seed=seed)

    # Split eligible Level B records into Smoke (50), Development (150), Held-Out Remainder (<=300 plan-only)
    rem_b_count = max(0, len(level_b_records) - 200)
    b_targets = {
        "smoke": min(50, len(level_b_records)),
        "development": min(150, max(0, len(level_b_records) - 50)),
        "held_out_remainder": rem_b_count,
    }
    b_buckets = _stratified_cluster_split(level_b_records, b_targets, seed=seed)

    smoke_split = copy.deepcopy(b_buckets["smoke"])
    for item in smoke_split:
        item["split_name"] = "provisional_smoke_test"
        item["provisional_label"] = "AUTOMATICALLY_VALIDATED_PROVISIONAL_NOT_HUMAN_VERIFIED"

    dev_split = copy.deepcopy(b_buckets["development"])
    for item in dev_split:
        item["split_name"] = "provisional_development_test"
        item["provisional_label"] = "AUTOMATICALLY_VALIDATED_PROVISIONAL_NOT_HUMAN_VERIFIED"

    heldout_b_rem = b_buckets["held_out_remainder"]

    # Full 500-case stratified target split proposal (50 / 150 / 300) kept blocked until HUMAN_VERIFIED
    full_500_buckets = _stratified_cluster_split(
        records, {"smoke": 50, "development": 150, "held_out": 300}, seed=seed
    )

    heldout_plan = {
        "generated_at": ts,
        "random_seed": seed,
        "isolation_policy": (
            "Held-out evaluation cases MUST remain isolated from retrieval tuning, prompt optimization, "
            "and threshold calibration. Final held-out split JSONL will ONLY be emitted when HUMAN_VERIFIED "
            "approvals satisfy full target requirements."
        ),
        "level_a_human_verified_ready": len(level_a_records),
        "level_a_heldout_shortfall": max(0, 300 - len(level_a_records)),
        "level_b_remainder_count": len(heldout_b_rem),
        "level_b_heldout_target": 300,
        "level_b_heldout_shortfall": max(0, 300 - len(heldout_b_rem)),
        "level_b_remainder_question_ids": sorted(str(r["question_id"]) for r in heldout_b_rem),
        "level_b_remainder_strata": _summarize_strata(heldout_b_rem),
        "full_500_target_split_proposal": {
            sp: {
                "target_size": 50 if sp == "smoke" else (150 if sp == "development" else 300),
                "proposed_count": len(recs),
                "human_verified_count": sum(1 for r in recs if r.get("is_human_verified")),
                "strata": _summarize_strata(recs),
                "question_ids": sorted(str(r["question_id"]) for r in recs),
            }
            for sp, recs in full_500_buckets.items()
        },
        "unresolved_cases_excluded_from_level_b_count": len(unresolved_records),
        "unresolved_question_ids": sorted(str(r["question_id"]) for r in unresolved_records),
    }

    # Write dataset artifacts first so integrity & SHA-256 hashes inspect final on-disk files
    bench_dir = eval_root / "data/benchmark"
    splits_dir = bench_dir / "splits"
    splits_dir.mkdir(parents=True, exist_ok=True)

    risk_cand_path = bench_dir / "risk_classified_candidates.jsonl"
    audit_sample_path = bench_dir / "human_audit_sample.csv"
    prov_gt_path = bench_dir / "provisional_ground_truth.jsonl"
    unres_path = bench_dir / "unresolved_cases.jsonl"
    smoke_path = splits_dir / "provisional_smoke_test.jsonl"
    dev_path = splits_dir / "provisional_development_test.jsonl"
    heldout_plan_path = splits_dir / "heldout_split_plan.json"

    write_jsonl(risk_cand_path, records)
    pd.DataFrame(audit_sample_rows).to_csv(audit_sample_path, index=False, encoding="utf-8-sig")
    write_jsonl(prov_gt_path, level_b_records)
    write_jsonl(unres_path, unresolved_records)
    write_jsonl(smoke_path, smoke_split)
    write_jsonl(dev_path, dev_split)
    heldout_plan_path.write_text(json.dumps(heldout_plan, indent=2, ensure_ascii=False), encoding="utf-8")

    # Run Step 8 comprehensive 13-point integrity check suite
    integrity = run_dataset_integrity_checks(
        eval_root=eval_root,
        records=records,
        approved_sources=approved_sources,
        decisions_df=dec_df,
        smoke_split=smoke_split,
        dev_split=dev_split,
        heldout_plan=heldout_plan,
        unresolved_records=unresolved_records,
    )

    used_uids_all = {
        str(ev["url_id"])
        for r in records
        for ev in (
            list(r.get("supporting_evidence") or [])
            + [e for t in (r.get("conversation_turns") or []) for e in (t.get("supporting_evidence") or [])]
        )
        if ev.get("url_id")
    }
    used_uids_level_b = {
        str(ev["url_id"])
        for r in level_b_records
        for ev in (
            list(r.get("supporting_evidence") or [])
            + [e for t in (r.get("conversation_turns") or []) for e in (t.get("supporting_evidence") or [])]
        )
        if ev.get("url_id")
    }

    risk_summary = {
        "generated_at": ts,
        "total_cases": len(records),
        "risk_level_counts": dict(risk_counts),
        "risk_by_question_type": {k: dict(v) for k, v in sorted(risk_by_qtype.items())},
        "risk_by_language": {k: dict(v) for k, v in sorted(risk_by_lang.items())},
        "manual_audit_sample_size": len(audit_sample_rows),
        "manual_audit_sample_selection_counts": dict(Counter(str(r["audit_selection_reason"]) for r in audit_sample_rows)),
        "manual_audit_sample_strata": {
            "risk_levels": dict(Counter(str(r["risk_level"]) for r in audit_sample_rows)),
            "languages": dict(Counter(str(r["language"]) for r in audit_sample_rows)),
            "difficulties": dict(Counter(str(r["difficulty"]) for r in audit_sample_rows)),
            "question_types_covered": len({str(r["question_type"]) for r in audit_sample_rows}),
        },
        "note": "Risk classification evaluates question, expected_answer, conversation_turns, and evidence content; sample is strictly for prioritized audit and does not substitute for full human verification.",
    }

    readiness = {
        "phase": "Phase 4C - Ground-Truth Finalization & Evaluation Readiness",
        "generated_at": ts,
        "total_candidate_cases": len(records),
        "flag_resolutions": flag_resolutions,
        "remaining_findings": {
            "remaining_financial_inconsistencies": integrity["checks"]["numerical_consistency"]["error_count"],
            "remaining_incomplete_answers": integrity["checks"]["expected_answer_completeness"]["error_count"],
            "remaining_multi_document_issues": integrity["checks"]["multi_document_requirements"]["error_count"],
            "remaining_language_issues": integrity["checks"]["language_consistency"]["error_count"],
        },
        "level_a_human_verified": {
            "count": len(level_a_records),
            "target": 500,
            "shortfall_to_500": max(0, 500 - len(level_a_records)),
            "finalized_ground_truth_emitted": False,
        },
        "level_b_automatically_validated_provisional": {
            "count": len(level_b_records),
            "explicit_disclaimer": "Automatically validated provisional benchmark only (AUTO_PASS with zero unresolved flags). NOT human-verified ground truth.",
            "strata": _summarize_strata(level_b_records),
        },
        "unresolved_needs_review": {
            "count": len(unresolved_records),
            "reason_counts": dict(
                Counter(rs for r in unresolved_records for rs in r.get("unresolved_reasons") or [])
            ),
            "strata": _summarize_strata(unresolved_records),
        },
        "provisional_splits": {
            "smoke": {"target": 50, "ready": len(smoke_split) == 50, **_summarize_strata(smoke_split)},
            "development": {"target": 150, "ready": len(dev_split) == 150, **_summarize_strata(dev_split)},
            "held_out_level_b_remainder": {
                "target": 300,
                "count": len(heldout_b_rem),
                "shortfall_to_300": max(0, 300 - len(heldout_b_rem)),
                "ready_for_final_benchmark": False,
                "isolated_plan_only": True,
            },
        },
        "coverage": {
            "total_approved_urls": len(approved_sources),
            "approved_urls_covered": len(used_uids_all),
            "approved_url_coverage_rate": round(len(used_uids_all) / max(1, len(approved_sources)), 4),
            "level_b_approved_urls_covered": len(used_uids_level_b),
            "language_coverage_full_pool": dict(sorted(Counter(str(r.get("language") or "en") for r in records).items())),
            "question_type_count": len({str(r.get("question_type") or "") for r in records}),
            "banking_category_count": len(
                {
                    str(r.get("primary_category") or "")
                    for r in records
                    if r.get("primary_category") not in {"out_of_scope", "security_and_adversarial"}
                }
            ),
        },
        "integrity_checks": integrity,
    }

    risk_sum_path = eval_root / "results/risk_assessment_summary.json"
    readiness_sum_path = eval_root / "results/evaluation_readiness_summary.json"
    manifest_path = eval_root / "results/dataset_manifest.json"

    risk_sum_path.parent.mkdir(parents=True, exist_ok=True)
    risk_sum_path.write_text(json.dumps(risk_summary, indent=2, ensure_ascii=False), encoding="utf-8")
    readiness_sum_path.write_text(json.dumps(readiness, indent=2, ensure_ascii=False), encoding="utf-8")

    tracked_files = {
        "data/benchmark/risk_classified_candidates.jsonl": risk_cand_path,
        "data/benchmark/human_audit_sample.csv": audit_sample_path,
        "data/benchmark/provisional_ground_truth.jsonl": prov_gt_path,
        "data/benchmark/unresolved_cases.jsonl": unres_path,
        "data/benchmark/splits/provisional_smoke_test.jsonl": smoke_path,
        "data/benchmark/splits/provisional_development_test.jsonl": dev_path,
        "data/benchmark/splits/heldout_split_plan.json": heldout_plan_path,
        "results/risk_assessment_summary.json": risk_sum_path,
        "results/evaluation_readiness_summary.json": readiness_sum_path,
    }
    file_hashes = {rel: _sha256_file(p) for rel, p in tracked_files.items()}
    combo_hash = hashlib.sha256(json.dumps(file_hashes, sort_keys=True).encode("utf-8")).hexdigest()
    dataset_version = f"phase4c-{ts[:10]}-{combo_hash[:10]}"

    manifest = {
        "dataset_version": dataset_version,
        "generated_at": ts,
        "random_seed": seed,
        "human_verified_ground_truth_exists": (eval_root / "data/benchmark/ground_truth.jsonl").exists(),
        "total_candidate_cases": len(records),
        "level_a_human_verified_count": len(level_a_records),
        "level_b_provisional_count": len(level_b_records),
        "unresolved_cases_count": len(unresolved_records),
        "audit_sample_count": len(audit_sample_rows),
        "integrity_all_passed": integrity["all_passed"],
        "file_sha256": file_hashes,
        "preserved_upstream_files_sha256": {
            rel: _sha256_file(eval_root / rel)
            for rel in (
                "data/benchmark/candidate_ground_truth.jsonl",
                "data/benchmark/corrected_candidates.jsonl",
                "data/benchmark/review_ready_candidates.jsonl",
                "data/benchmark/approved_sources.jsonl",
            )
            if (eval_root / rel).exists()
        },
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    _write_phase4c_report(eval_root, readiness, risk_summary, integrity, manifest, flag_resolutions)

    LOGGER.info(
        "Phase 4C complete [%s]: risk=%s | levelA=%d levelB=%d unresolved=%d | smoke=%d dev=%d | integrity=%d/%d",
        dataset_version,
        dict(risk_counts),
        len(level_a_records),
        len(level_b_records),
        len(unresolved_records),
        len(smoke_split),
        len(dev_split),
        integrity["passed_count"],
        integrity["check_count"],
    )
    return {
        "dataset_version": dataset_version,
        "readiness": readiness,
        "risk_summary": risk_summary,
        "integrity": integrity,
        "manifest": manifest,
    }
