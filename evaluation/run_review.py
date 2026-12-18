"""Phase 4B CLI Entrypoint: Corrections, Review Store Sync, Finalization Gate & Streamlit Launcher."""

from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any

from ingestion.discover_urls import utc_now_iso
from review.correction_engine import run_phase4b_corrections
from review.finalize_ground_truth import finalize_verified_ground_truth
from review.readiness_pipeline import run_phase4c_preparation
from review.review_store import sync_review_store

LOGGER = logging.getLogger("phase4b_review")


def _configure_logging(log_path: Path) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(log_path, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )


def _write_phase4b_report(
    eval_root: Path,
    corr_summary: dict[str, Any],
    rev_summary: dict[str, Any],
) -> Path:
    cov = corr_summary["source_coverage"]
    rem = corr_summary["remaining_findings_after_4b"]
    ev = corr_summary["evidence_matching_after_4b"]
    auto_cnts = corr_summary["automated_status_counts_after_4b"]

    newly_urls = ", ".join(cov["newly_activated_urls"]) or "None"
    still_unused = ", ".join(cov["still_unused_approved_urls"]) or "None"

    fin_qids = ", ".join(rem["remaining_financial_inconsistency_qids"]) or "None"
    incomp_qids = ", ".join(rem["remaining_incomplete_answer_qids"]) or "None"
    md_qids = ", ".join(rem["remaining_multi_doc_issue_qids"]) or "None"

    report_md = f"""# AUreka Phase 4B — Ground-Truth Corrections & Independent Review Report

Generated at: `{utc_now_iso()}`

> [!IMPORTANT]
> **Independent Human Verification Gate:** `human_approved_cases = {rev_summary['human_approved_cases']} / {rev_summary['total_cases']}`. Automated fixes and source-coverage replacements improve dataset factual accuracy and topic breadth, while final `ground_truth.jsonl` and split generation (`50 smoke / 150 development / 300 held_out`) remain strictly blocked until an independent reviewer approves records via the Streamlit Review Workbench or `reviewer_decisions.csv`.

---

## 1. Phase 4B Corrections & Coverage Summary

| Metric | Phase 4A Before | Phase 4B After |
|---|---:|---:|
| Total test cases | 500 | **{corr_summary['total_cases']}** |
| Cases corrected in-place (factual / Hindi / qualifiers / points) | — | **{corr_summary['cases_corrected_in_place']}** |
| Cases replaced 1-for-1 for source coverage & deduplication | — | **{corr_summary['cases_replaced_for_coverage']}** |
| Automated `AUTO_PASS` | 250 | **{auto_cnts.get('AUTO_PASS', 0)}** |
| Automated `NEEDS_REVIEW` | 228 | **{auto_cnts.get('NEEDS_REVIEW', 0)}** |
| Automated `CORRECTION_REQUIRED` | 22 | **{auto_cnts.get('CORRECTION_REQUIRED', 0)}** |
| Evidence exact match rate (incl. turns) | 783 / 783 (100.00%) | **{ev['exact_matches']} / {ev['total_evidence_items']} ({ev['exact_match_rate'] * 100:.2f}%)** |
| Raw HTML / PDF verified items | 783 / 783 | **{ev['raw_file_verified']} / {ev['total_evidence_items']}** |
| Financial / numerical inconsistency cases | 16 | **{rem['remaining_financial_inconsistencies_count']}** |
| Incomplete `required_answer_points` cases | 36 | **{rem['remaining_incomplete_answers_count']}** |
| Multilingual Hindi script deficits | 6 | **{rem['remaining_hindi_script_deficits_count']}** |
| Questionable multi-document single-source flags | 9 | **{rem['remaining_multi_doc_issues_count']}** |
| Unique approved sources represented (`out of 84`) | **{cov['used_urls_before_4b']} / 84 ({cov['coverage_rate_before_4b'] * 100:.2f}%)** | **{cov['used_urls_after_4b']} / 84 ({cov['coverage_rate_after_4b'] * 100:.2f}%)** |
| Independent `HUMAN_VERIFIED` cases | 0 | **{rev_summary['human_approved_cases']}** |

---

## 2. Specific Corrections Applied

1. **Critical Tenure Slab Fix (`AURA_Q_0175`):** Corrected `'4-year'` (`48` months) FD comparison from erroneous `'36 months 1 day to 45 months'` (`7.1%` vs `6.6%`) to verbatim `'45 months 1 day to 60 months'` (`AURA_URL_053_T01` ROW 24 = `6.9%` Non-Financial Callable vs `AURA_URL_053_T02` ROW 24 = `6.6%` Financial Callable on ₹100 Cr, `w.e.f. 17-Dec-26`).
2. **Savings Account Incremental & Bulk Slab Methodology (`11` cases citing `AURA_URL_051`):**
   - For balances `< ₹100 Crores` (`AURA_Q_0042`, `0212`, `0314`, `0315`, `0336`, `0342`, `0343`, `0344`, `0357`), appended AU Bank's incremental slab calculation rule and `AURA_URL_051_T01` ROW 1 + `w.e.f. 1st Oct'2026`.
   - For bulk slabs `₹100 Cr to <₹750 Cr` (`AURA_Q_0215`) and `>= ₹750 Cr` (`AURA_Q_0214`), explicitly documented ROW 7/8's flat-above-₹1L methodology vs `<₹100 Cr` incremental slabs.
3. **Numerical Evidence Grounding (`4` cases):**
   - `AURA_Q_0141`: Added `AURA_URL_017_S10` prose evidence (`INR 1,000`) alongside `AURA_URL_018_S03`.
   - `AURA_Q_0221`: Added `AURA_URL_053_T03` ROW 2 header slab row (`>25 Cr to <=35 Cr`) alongside ROW 24.
   - `AURA_Q_0301`: Attached `AURA_URL_001_S11`, `AURA_URL_038_S08`, and `AURA_URL_038_S22` full cover excerpt (`1800-1200-1200`, `₹75,000`, `₹20,000`, `₹1 Lakh`, `30 days`).
   - `AURA_Q_0309`: Attached `AURA_URL_018_S06` (`₹5,000 Minimum Deposit Amount` for Planet First AU Green FD).
4. **Restrictive Qualifiers, Dates & Completeness (`AURA_Q_0271`, `0330`, `0365`, `0279`, `0093`, `0196`, `0311`, `0317`):** Restored reward point cap (`10,000/cycle`) & co-excluded MCCs (`0271`), BSBDA restriction + no-closure-fee revision rule + GST exclusion (`0330`), FD payout principal maturity caveat (`0365`), `60+` years senior citizen age threshold (`0279`), explicit `₹28,000 < ₹30,000` evaluation (`0093`), `Option 1 / Option 2` APY spouse labels (`0196`), relationship link (`0311`), and `₹10 Lacs` cash deposit + `5th Apr 2026` SOC date (`0317`).
5. **Multilingual Hindi Fixes (`6` cases):** Translated `expected_answer` and `required_answer_points` into natural Devanagari Hindi for `AURA_Q_0396`, `0411`, `0412`, `0413`, `0414`, and `0415` while preserving all numerical figures, formulas, and effective dates.
6. **Multi-Document Rebalancing & High-Value Source Replacements (`2` rebalanced + `{corr_summary['cases_replaced_for_coverage']}` replaced 1-for-1):**
   - Rebalanced genuine multi-doc cases `AURA_Q_0155` and `AURA_Q_0305`.
   - Replaced `{corr_summary['cases_replaced_for_coverage']}` redundant/near-duplicate or boilerplate cases while preserving **100% identical** `question_type` and `language` counts at `500` total cases.

---

## 3. Source Coverage Expansion (`{cov['used_urls_before_4b']} -> {cov['used_urls_after_4b']} / 84` Approved URLs)

- **Newly Activated URLs (`{cov['newly_activated_urls_count']}`):** `{newly_urls}`
- **Topics Now Covered:** Instant Personal Loan (`AURA_URL_049`), Credit Card Fuel Fair Usage Fees PDF (`AURA_URL_029`), Xpress Loan (`AURA_URL_030`), Government Schemes PMAY-U 2.0 / AIF / PM-KUSUM (`AURA_URL_073`), Insurance Commission Disclosures (`AURA_URL_100`) & Card Insurance T&Cs (`AURA_URL_099`), AU Platinum World (`AURA_URL_006`), AU Platinum Savings (`AURA_URL_010`), AU Eternity Salary (`AURA_URL_007`), Enterprise Salary Welcome T&Cs (`AURA_URL_074`), Overdraft Against FD (`AURA_URL_022`), Planet First Green FD (`AURA_URL_024`), Recurring E-Mandate T&Cs (`AURA_URL_089`), UPI T&Cs (`AURA_URL_090`), Regulatory Disclosures (`AURA_URL_092`), Home Construction Loan (`AURA_URL_046`), Loan Servicing & Toll-Free Escalation (`AURA_URL_079`), Send Money to Canada FAQ (`AURA_URL_084`), and NRI Banking (`AURA_URL_095`).
- **Remaining Deliberately Unforced Approved URLs (`{cov['still_unused_approved_urls_count']}`):** `{still_unused}`

---

## 4. Remaining Open Automated Flags

- **Remaining Financial Inconsistencies (`{rem['remaining_financial_inconsistencies_count']}`):** `{fin_qids}`
- **Remaining Incomplete `required_answer_points` (`{rem['remaining_incomplete_answers_count']}`):** `{incomp_qids}`
- **Remaining Multi-Doc Single-Source Review Flags (`{rem['remaining_multi_doc_issues_count']}`):** `{md_qids}`
- **Remaining Hindi Script Deficits:** `{rem['remaining_hindi_script_deficits_count']}`

---

## 5. Launching the Local Reviewer Interface

```bash
cd evaluation
python run_review.py --launch-ui --port 8502
```
Or directly:
```bash
cd evaluation
streamlit run review/review_app.py --server.port 8502 --server.headless true
```

Once reviewers complete independent verification inside the UI (which persists to `data/benchmark/reviewer_decisions.csv`), run:
```bash
cd evaluation
python run_review.py --finalize
```
"""
    report_path = eval_root / "reports/phase4b_review_report.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report_md, encoding="utf-8")
    return report_path


def main() -> None:
    parser = argparse.ArgumentParser(description="AUreka Phase 4B Ground-Truth Correction & Review CLI")
    parser.add_argument("--prepare", action="store_true", help="Apply Phase 4B corrections, replacements & sync review store")
    parser.add_argument("--phase4c", action="store_true", help="Run Phase 4C risk classification, provisional splits & integrity checks")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic random seed for sampling and splits")
    parser.add_argument("--status", action="store_true", help="Print current Phase 4B correction and human review status")
    parser.add_argument("--finalize", action="store_true", help="Run final human-approval gate & split exporter")
    parser.add_argument("--allow-partial", action="store_true", help="Allow emitting verified subset if <500 approved")
    parser.add_argument("--launch-ui", action="store_true", help="Start standalone Streamlit review dashboard")
    parser.add_argument("--port", type=int, default=8502, help="Streamlit HTTP port")
    args = parser.parse_args()

    eval_root = Path(__file__).resolve().parent
    _configure_logging(eval_root / "logs/phase4b_review.log")

    if not any([args.prepare, args.phase4c, args.status, args.finalize, args.launch_ui]):
        args.prepare = True

    if args.prepare:
        corr_summary = run_phase4b_corrections(eval_root)
        _, _, rev_summary = sync_review_store(eval_root)
        report_path = _write_phase4b_report(eval_root, corr_summary, rev_summary)
        print("\n=== AUreka Phase 4B Correction & Review Readiness ===")
        print(f"Total review-ready cases           : {corr_summary['total_cases']}")
        print(f"Step 2 corrections / Step 3 swaps  : {corr_summary['cases_corrected_in_place']} / {corr_summary['cases_replaced_for_coverage']}")
        print(f"Automated statuses after 4B        : {corr_summary['automated_status_counts_after_4b']}")
        print(f"Evidence exact match rate          : {corr_summary['evidence_matching_after_4b']['exact_matches']}/{corr_summary['evidence_matching_after_4b']['total_evidence_items']} ({corr_summary['evidence_matching_after_4b']['exact_match_rate']*100:.2f}%)")
        print(f"Source coverage (before -> after)  : {corr_summary['source_coverage']['used_urls_before_4b']}/84 -> {corr_summary['source_coverage']['used_urls_after_4b']}/84 ({corr_summary['source_coverage']['coverage_rate_after_4b']*100:.2f}%)")
        print(f"Remaining fin / incomp / hi / md   : {corr_summary['remaining_findings_after_4b']['remaining_financial_inconsistencies_count']} / {corr_summary['remaining_findings_after_4b']['remaining_incomplete_answers_count']} / {corr_summary['remaining_findings_after_4b']['remaining_hindi_script_deficits_count']} / {corr_summary['remaining_findings_after_4b']['remaining_multi_doc_issues_count']}")
        print(f"Human approved / Pending           : {rev_summary['human_approved_cases']} / {rev_summary['pending_cases']}")
        print(f"Review report                      : {report_path}")
        print("======================================================\n")

    if args.status and not args.prepare and not args.phase4c:
        _, _, rev_summary = sync_review_store(eval_root)
        print(json.dumps(rev_summary, indent=2, ensure_ascii=False))

    if args.phase4c:
        out = run_phase4c_preparation(eval_root, seed=args.seed)
        r = out["readiness"]
        rk = out["risk_summary"]
        ig = out["integrity"]
        print("\n=== AUreka Phase 4C Evaluation Readiness Summary ===")
        print(f"Dataset version                 : {out['dataset_version']}")
        print(f"Total candidate cases           : {r['total_candidate_cases']}")
        print(f"Level A (HUMAN_VERIFIED)        : {r['level_a_human_verified']['count']} (shortfall={r['level_a_human_verified']['shortfall_to_500']})")
        print(f"Level B (Auto Provisional)      : {r['level_b_automatically_validated_provisional']['count']}")
        print(f"Unresolved NEEDS_REVIEW         : {r['unresolved_needs_review']['count']}")
        print(f"Risk distribution               : {rk['risk_level_counts']}")
        print(f"Manual audit sample size        : {rk['manual_audit_sample_size']}")
        print(f"Provisional smoke / dev splits  : {r['provisional_splits']['smoke']['count']} / {r['provisional_splits']['development']['count']}")
        print(f"Level B held-out remainder/gap  : {r['provisional_splits']['held_out_level_b_remainder']['count']} / shortfall {r['provisional_splits']['held_out_level_b_remainder']['shortfall_to_300']}")
        print(f"Source URL coverage             : {r['coverage']['approved_urls_covered']}/{r['coverage']['total_approved_urls']} ({r['coverage']['approved_url_coverage_rate']*100:.2f}%)")
        print(f"Integrity checks passed         : {ig['passed_count']}/{ig['check_count']} (all_passed={ig['all_passed']})")
        print("=====================================================\n")

    if args.finalize:
        res = finalize_verified_ground_truth(eval_root, allow_partial_release=args.allow_partial)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        if not res["finalized"]:
            sys.exit(2)

    if args.launch_ui:
        ready_path = eval_root / "data/benchmark/review_ready_candidates.jsonl"
        if not ready_path.exists():
            corr_summary = run_phase4b_corrections(eval_root)
            _, _, rev_summary = sync_review_store(eval_root)
            _write_phase4b_report(eval_root, corr_summary, rev_summary)
        app_path = eval_root / "review/review_app.py"
        cmd = [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(app_path),
            "--server.port",
            str(args.port),
            "--server.headless",
            "true",
        ]
        LOGGER.info("Launching Streamlit review dashboard at http://localhost:%d", args.port)
        subprocess.run(cmd, cwd=str(eval_root), check=True)


if __name__ == "__main__":
    main()
