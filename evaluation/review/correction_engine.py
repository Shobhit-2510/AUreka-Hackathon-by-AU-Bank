"""Phase 4B - Automated Factual Corrections, Hindi/Qualifier Fixes & High-Value Source Replacements."""

from __future__ import annotations

import copy
import json
import logging
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd

from ingestion.discover_urls import utc_now_iso
from verification.evidence_repair import RawDocumentCache, is_exact_evidence_match
from verification.fact_checker import (
    analyze_semantic_duplicates_and_difficulty,
    check_completeness_and_claims,
    check_financial_and_dates,
    check_specialized_types,
)
from verification.verify_benchmark import load_jsonl, write_jsonl

LOGGER = logging.getLogger(__name__)


def _index_sources(sources: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(s["url_id"]): s for s in sources}


def _extract_section_excerpt(
    src: dict[str, Any],
    section_id: str,
    start_marker: str | None = None,
    max_chars: int = 620,
) -> tuple[str, int | None]:
    """Extract a verbatim substring from src['sections'] matching section_id."""
    for sec in src.get("sections") or []:
        if sec.get("section_id") == section_id:
            txt = str(sec.get("text") or "").strip()
            if start_marker:
                idx = txt.lower().find(start_marker.lower())
                if idx != -1:
                    sub = txt[idx : idx + max_chars].strip()
                    return sub, sec.get("page_number")
            return txt[:max_chars].strip(), sec.get("page_number")
    raise ValueError(f"Missing section {section_id} in {src.get('url_id')}")


def _extract_table_row_excerpt(
    src: dict[str, Any],
    table_id: str,
    row_number_1based: int,
) -> tuple[str, int | None, str | None]:
    """Extract canonical non-empty pipe-delimited row string directly from src['tables']."""
    for tbl in src.get("tables") or []:
        if tbl.get("table_id") == table_id:
            rows = tbl.get("rows") or []
            if 1 <= row_number_1based <= len(rows):
                row_txt = " | ".join(str(c).strip() for c in rows[row_number_1based - 1] if str(c).strip())
                return row_txt, tbl.get("page_number"), tbl.get("section_id")
    raise ValueError(f"Missing table {table_id} row {row_number_1based} in {src.get('url_id')}")


def _build_section_evidence(
    src: dict[str, Any],
    section_id: str,
    start_marker: str | None = None,
    max_chars: int = 620,
) -> dict[str, Any]:
    txt, page_num = _extract_section_excerpt(src, section_id, start_marker=start_marker, max_chars=max_chars)
    return {
        "url_id": str(src["url_id"]),
        "source_url": str(src.get("final_url") or src.get("source_url") or ""),
        "section_id": section_id,
        "page_number": page_num,
        "table_id": None,
        "table_row_reference": None,
        "evidence_text": txt,
        "source_content_hash": str(src.get("content_hash") or ""),
    }


def _build_table_evidence(
    src: dict[str, Any],
    table_id: str,
    row_number_1based: int,
    section_id_fallback: str | None = None,
) -> dict[str, Any]:
    row_txt, page_num, tbl_sec = _extract_table_row_excerpt(src, table_id, row_number_1based)
    return {
        "url_id": str(src["url_id"]),
        "source_url": str(src.get("final_url") or src.get("source_url") or ""),
        "section_id": tbl_sec or section_id_fallback,
        "page_number": page_num,
        "table_id": table_id,
        "table_row_reference": f"ROW {row_number_1based}",
        "evidence_text": row_txt,
        "source_content_hash": str(src.get("content_hash") or ""),
    }


def _apply_step2_factual_corrections(
    records: list[dict[str, Any]],
    srcs: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """
    Apply grounded deterministic fixes across:
      1. AURA_Q_0175 (48-month FD tenure slab -> 45m 1d to 60m)
      2. All 11 Savings Account slab questions citing AURA_URL_051 (incremental vs >=100Cr flat methodology)
      3. All 4 NUMBER_IN_SOURCE_NOT_IN_EXCERPT cases (AURA_Q_0141, 0221, 0301, 0309)
      4. Missing restrictive qualifiers, effective dates & incomplete points (0271, 0330, 0365, 0279, 0093, 0196, 0311, 0317)
      5. Genuine multi-doc substance enrichments (AURA_Q_0155, 0305)
      6. All 6 Hindi expected_answer translations (0396, 0411, 0412, 0413, 0414, 0415)
    """
    audit_rows: list[dict[str, Any]] = []
    by_qid = {str(r["question_id"]): r for r in records}

    def _snapshot_and_log(
        rec: dict[str, Any],
        correction_category: str,
        resolved_codes: list[str],
        rationale: str,
    ) -> None:
        if "phase4a_original_answer" not in rec:
            rec["phase4a_original_question"] = rec.get("question")
            rec["phase4a_original_answer"] = rec.get("expected_answer")
            rec["phase4a_original_evidence"] = copy.deepcopy(rec.get("supporting_evidence") or [])
        rec["phase4b_action"] = "corrected"
        rec["phase4b_correction_category"] = correction_category
        rec["phase4b_rationale"] = rationale
        audit_rows.append(
            {
                "question_id": rec["question_id"],
                "action_type": "corrected",
                "correction_category": correction_category,
                "question_type": rec.get("question_type"),
                "primary_category": rec.get("primary_category"),
                "language": rec.get("language"),
                "issues_targeted": "|".join(resolved_codes),
                "before_question": rec["phase4a_original_question"],
                "after_question": rec.get("question"),
                "before_expected_answer": rec["phase4a_original_answer"],
                "after_expected_answer": rec.get("expected_answer"),
                "source_url_ids": "|".join(sorted({str(e.get("url_id")) for e in (rec.get("supporting_evidence") or [])})),
                "rationale": rationale,
            }
        )

    # ------------------------------------------------------------------
    # 1. CRITICAL FIX: AURA_Q_0175 (4-year = 48-month FD tenure slab)
    # ------------------------------------------------------------------
    if "AURA_Q_0175" in by_qid:
        r = by_qid["AURA_Q_0175"]
        s53 = srcs["AURA_URL_053"]
        ev_nonfin = _build_table_evidence(s53, "AURA_URL_053_T01", 24, section_id_fallback="AURA_URL_053_S01")
        ev_fin = _build_table_evidence(s53, "AURA_URL_053_T02", 24, section_id_fallback="AURA_URL_053_S02")
        ev_slab_hdr = _build_table_evidence(s53, "AURA_URL_053_T01", 2, section_id_fallback="AURA_URL_053_S01")
        _snapshot_and_log(
            r,
            "critical_financial_tenure_correction",
            ["CRITICAL_FINANCIAL_TENURE_MISMATCH"],
            "4-year tenure equals 48 months, which falls in '45 months 1 day to 60 months' (ROW 24) rather than '36 months 1 day to 45 months' (ROW 23). Updated rates to 6.9% vs 6.6% on 100 Cr (>95 Cr to <=105 Cr) w.e.f. 17-Dec-26.",
        )
        r["expected_answer"] = (
            "For a 4-year (48-month) tenure—which falls under the '45 months 1 day to 60 months' slab (w.e.f. 17-Dec-26)—on a ₹100 Cr deposit "
            "(>95 Cr to <=105 Cr slab), the Non-Financial Callable FD offers 6.9% p.a., while the Financial Callable FD offers 6.6% p.a. "
            "Therefore, the Non-Financial Callable FD provides a higher interest rate."
        )
        r["supporting_evidence"] = [ev_nonfin, ev_fin, ev_slab_hdr]
        r["required_answer_points"] = [
            "45 months 1 day to 60 months slab for 4-year (48-month) tenure",
            "Non-Financial Callable rate: 6.9% (>95 Cr to <=105 Cr slab)",
            "Financial Callable rate: 6.6% (>95 Cr to <=105 Cr slab)",
            "Non-Financial Callable FD offers higher rate",
        ]
        r["effective_date"] = "w.e.f. 17-Dec-26"

    # ------------------------------------------------------------------
    # 2. SAVINGS ACCOUNT INCREMENTAL vs BULK SLAB METHODOLOGY (11 cases)
    # ------------------------------------------------------------------
    s51 = srcs["AURA_URL_051"]
    ev_51_inc_rule = _build_table_evidence(s51, "AURA_URL_051_T01", 1, section_id_fallback="AURA_URL_051_S03")
    ev_51_hdr_date = _build_section_evidence(s51, "AURA_URL_051_S03", start_marker="Applicable Interest Rates", max_chars=70)

    incremental_slabs_qids = (
        "AURA_Q_0042",
        "AURA_Q_0212",
        "AURA_Q_0314",
        "AURA_Q_0315",
        "AURA_Q_0336",
        "AURA_Q_0342",
        "AURA_Q_0343",
        "AURA_Q_0344",
    )
    for qid in incremental_slabs_qids:
        if qid not in by_qid:
            continue
        r = by_qid[qid]
        _snapshot_and_log(
            r,
            "financial_incremental_slab_clarification",
            ["FINANCIAL_INCREMENTAL_SLAB_OMISSION"],
            "Restored AU Bank's incremental slab calculation methodology (< ₹100 Crores) and effective date w.e.f. 1st Oct'2026 from AURA_URL_051_T01 ROW 1.",
        )
        orig_ans = str(r["expected_answer"]).rstrip()
        r["expected_answer"] = (
            f"{orig_ans} Note: For Domestic / NRE / NRO Savings Account balances below ₹100 Crores (w.e.f. 1st Oct'2026), AU Bank calculates interest on an incremental slab basis—meaning "
            "each slab's rate (e.g., 2.50% up to ₹3 Lakhs, 2.75% on the next ₹2 Lakhs, 3.50% on the next ₹5 Lakhs, and 6.50%/6.75% on subsequent slabs up to <₹100 Crores) applies only "
            "to the incremental balance within that slab rather than flat on the entire balance."
        )
        r["effective_date"] = r.get("effective_date") or "w.e.f. 1st Oct'2026"
        existing_texts = {str(e.get("evidence_text") or "") for e in r.get("supporting_evidence") or []}
        if ev_51_inc_rule["evidence_text"] not in existing_texts:
            r["supporting_evidence"].append(copy.deepcopy(ev_51_inc_rule))
        if ev_51_hdr_date["evidence_text"] not in existing_texts:
            r["supporting_evidence"].append(copy.deepcopy(ev_51_hdr_date))

    # Bulk >= 100 Cr savings slabs (AURA_Q_0214, AURA_Q_0215): cite exact ROW 7 / ROW 8 methodology cleanly
    if "AURA_Q_0214" in by_qid:
        r = by_qid["AURA_Q_0214"]
        ev_r8 = _build_table_evidence(s51, "AURA_URL_051_T01", 8, section_id_fallback="AURA_URL_051_S03")
        _snapshot_and_log(
            r,
            "financial_bulk_savings_slab_clarification",
            ["FINANCIAL_INCREMENTAL_SLAB_OMISSION"],
            "Clarified distinction between <₹100 Cr incremental slab methodology and >=₹750 Cr flat slab rule per AURA_URL_051_T01 ROW 8 (w.e.f. 1st Oct'2026).",
        )
        r["expected_answer"] = (
            str(r["expected_answer"]).rstrip()
            + " Note: Unlike balances below ₹100 Crores (which earn interest on an incremental slab basis), for balances of INR 750 Crores & above (w.e.f. 1st Oct'2026), "
            "this slab applies a flat rate structure of 2.50% p.a. below ₹1 Lakh, flat 7.00% from ₹1 Lakh to less than ₹750 Crores, and flat 4.00% for ₹750 Crores and above."
        )
        r["effective_date"] = r.get("effective_date") or "w.e.f. 1st Oct'2026"
        r["supporting_evidence"] = [ev_r8, copy.deepcopy(ev_51_inc_rule)]

    if "AURA_Q_0215" in by_qid:
        r = by_qid["AURA_Q_0215"]
        ev_r7 = _build_table_evidence(s51, "AURA_URL_051_T01", 7, section_id_fallback="AURA_URL_051_S03")
        _snapshot_and_log(
            r,
            "financial_bulk_savings_slab_clarification",
            ["FINANCIAL_INCREMENTAL_SLAB_OMISSION"],
            "Clarified distinction between <₹100 Cr incremental slab methodology and ₹100 Cr to <₹750 Cr flat slab rule per AURA_URL_051_T01 ROW 7 (w.e.f. 1st Oct'2026).",
        )
        r["expected_answer"] = (
            str(r["expected_answer"]).rstrip()
            + " Note: Unlike balances below ₹100 Crores (which earn interest on an incremental slab basis), the 'INR 100 Crores to less than INR 750 Crores' slab (w.e.f. 1st Oct'2026) "
            "applies a flat rate of 7.00% on the balance from ₹1 Lakh upward (with 2.50% p.a. on the first ₹1 Lakh)."
        )
        r["effective_date"] = r.get("effective_date") or "w.e.f. 1st Oct'2026"
        r["supporting_evidence"] = [ev_r7, copy.deepcopy(ev_51_inc_rule)]

    # Multi-turn savings incremental scenario: AURA_Q_0357
    if "AURA_Q_0357" in by_qid:
        r = by_qid["AURA_Q_0357"]
        _snapshot_and_log(
            r,
            "financial_incremental_slab_clarification",
            ["FINANCIAL_INCREMENTAL_SLAB_OMISSION"],
            "Added explicit incremental slab rule (<₹100 Crores) and w.e.f. 1st Oct'2026 note to multi-turn summary & Turn 1 response.",
        )
        r["expected_answer"] = (
            str(r["expected_answer"]).rstrip()
            + " Note: For balances below ₹100 Crores, AU Bank calculates savings interest on an incremental slab basis (w.e.f. 1st Oct'2026)."
        )
        r["effective_date"] = r.get("effective_date") or "w.e.f. 1st Oct'2026"
        existing_texts = {str(e.get("evidence_text") or "") for e in r.get("supporting_evidence") or []}
        if ev_51_inc_rule["evidence_text"] not in existing_texts:
            r["supporting_evidence"].append(copy.deepcopy(ev_51_inc_rule))
        for turn in r.get("conversation_turns") or []:
            if turn.get("turn_number") == 1 and "incremental" not in str(turn.get("expected_response") or "").lower():
                turn["expected_response"] = (
                    str(turn.get("expected_response") or "").rstrip()
                    + " Interest for balances under ₹100 Crores is calculated on an incremental slab basis (w.e.f. 1st Oct'2026)."
                )
                turn.setdefault("supporting_evidence", []).append(copy.deepcopy(ev_51_inc_rule))

    # ------------------------------------------------------------------
    # 3. NUMERICAL EVIDENCE INCONSISTENCIES (0141, 0221, 0301, 0309)
    # ------------------------------------------------------------------
    if "AURA_Q_0141" in by_qid:
        r = by_qid["AURA_Q_0141"]
        ev_17_s10 = _build_section_evidence(srcs["AURA_URL_017"], "AURA_URL_017_S10")
        ev_18_s03 = _build_section_evidence(srcs["AURA_URL_018"], "AURA_URL_018_S03")
        _snapshot_and_log(
            r,
            "numerical_evidence_grounding_fix",
            ["NUMBER_IN_SOURCE_NOT_IN_EXCERPT"],
            "Replaced calculator shorthand '₹1K' with exact prose evidence 'Start your investment journey with us with as little as INR 1,000.' from AURA_URL_017_S10.",
        )
        r["supporting_evidence"] = [ev_17_s10, ev_18_s03]

    if "AURA_Q_0221" in by_qid:
        r = by_qid["AURA_Q_0221"]
        s53 = srcs["AURA_URL_053"]
        ev_r2_slabs = _build_table_evidence(s53, "AURA_URL_053_T03", 2, section_id_fallback="AURA_URL_053_S03")
        ev_r24_rates = _build_table_evidence(s53, "AURA_URL_053_T03", 24, section_id_fallback="AURA_URL_053_S03")
        _snapshot_and_log(
            r,
            "numerical_evidence_grounding_fix",
            ["NUMBER_IN_SOURCE_NOT_IN_EXCERPT"],
            "Added column header slab row (ROW 2) from AURA_URL_053_T03 containing '>25 Cr to <=35 Cr' and synced w.e.f. 17-Dec-26 effective date.",
        )
        r["supporting_evidence"] = [ev_r24_rates, ev_r2_slabs]
        r["effective_date"] = r.get("effective_date") or "w.e.f. 17-Dec-26"

    if "AURA_Q_0301" in by_qid:
        r = by_qid["AURA_Q_0301"]
        ev_01_apply = _build_section_evidence(srcs["AURA_URL_001"], "AURA_URL_001_S11")
        ev_01_elig = _build_section_evidence(srcs["AURA_URL_001"], "AURA_URL_001_S12")
        ev_38_apply = _build_section_evidence(srcs["AURA_URL_038"], "AURA_URL_038_S08")
        ev_38_cov = _build_section_evidence(srcs["AURA_URL_038"], "AURA_URL_038_S22", start_marker="If your card is lost or stolen", max_chars=700)
        _snapshot_and_log(
            r,
            "numerical_evidence_grounding_fix",
            ["NUMBER_IN_SOURCE_NOT_IN_EXCERPT"],
            "Attached missing application channel sections (1800-1200-1200 / customercare@aubank.in) and full accident cover excerpt (₹1 Lakh / 30 days) verbatim.",
        )
        r["supporting_evidence"] = [ev_01_elig, ev_01_apply, ev_38_apply, ev_38_cov]

    if "AURA_Q_0309" in by_qid:
        r = by_qid["AURA_Q_0309"]
        ev_18_green = _build_section_evidence(srcs["AURA_URL_018"], "AURA_URL_018_S06")
        _snapshot_and_log(
            r,
            "numerical_evidence_grounding_fix",
            ["NUMBER_IN_SOURCE_NOT_IN_EXCERPT"],
            "Added AURA_URL_018_S06 verbatim excerpt proving the ₹5,000 minimum deposit amount for Planet First - AU Green Fixed Deposit.",
        )
        r["supporting_evidence"].append(ev_18_green)

    # ------------------------------------------------------------------
    # 4. RESTRICTIVE QUALIFIERS, EFFECTIVE DATES & INCOMPLETE POINTS
    # ------------------------------------------------------------------
    if "AURA_Q_0271" in by_qid:
        r = by_qid["AURA_Q_0271"]
        ev_27_full = _build_section_evidence(srcs["AURA_URL_027"], "AURA_URL_027_S06", max_chars=650)
        _snapshot_and_log(
            r,
            "restrictive_qualifier_restoration",
            ["OMITTED_EVIDENCE_QUALIFIER"],
            "Restored maximum reward cap (10,000 Reward Points per statement cycle) and co-excluded MCC categories from AURA_URL_027_S06.",
        )
        r["expected_answer"] = (
            "No, rent transactions (MCC- 6513) are not considered for earning Base Reward Points on the AU LIT Credit Card "
            "(subject to program exclusions covering Cash Withdrawal, BBPS, EMI, Fuel, Education & Govt MCCs; overall Base Reward Points "
            "earning is also capped at a maximum of 10,000 Reward Points per statement cycle)."
        )
        r["supporting_evidence"] = [ev_27_full]

    if "AURA_Q_0330" in by_qid:
        r = by_qid["AURA_Q_0330"]
        ev_03 = _build_section_evidence(srcs["AURA_URL_003"], "AURA_URL_003_S23")
        ev_03_elig = _build_section_evidence(srcs["AURA_URL_003"], "AURA_URL_003_S12")
        ev_56_s01 = _build_section_evidence(srcs["AURA_URL_056"], "AURA_URL_056_S01")
        ev_56_s11 = _build_section_evidence(srcs["AURA_URL_056"], "AURA_URL_056_S11", start_marker="Fees mentioned are exclusive", max_chars=520)
        _snapshot_and_log(
            r,
            "restrictive_qualifier_restoration",
            ["OMITTED_EVIDENCE_QUALIFIER"],
            "Restored account closure fee exemption during charge revision, GST exclusion, and BSBDA single-account restriction + 5th Apr 2026 effective date.",
        )
        r["expected_answer"] = (
            "Yes, BSBDA account holders are eligible to open another regular savings account in AU Small Finance Bank "
            "(provided they do not hold any other BSBDA with AU Small Finance Bank or another bank). Regarding service charges "
            "(current SOC w.e.f. 5th Apr 2026, fees exclusive of GST), the bank reserves the right to revise them with 30 days' prior intimation, "
            "and account closure due to a revision of charges will not incur account closure charges."
        )
        r["effective_date"] = "W.e.f 5th Apr 2026"
        r["supporting_evidence"] = [ev_03, ev_03_elig, ev_56_s01, ev_56_s11]

    if "AURA_Q_0365" in by_qid:
        r = by_qid["AURA_Q_0365"]
        _snapshot_and_log(
            r,
            "restrictive_qualifier_restoration",
            ["OMITTED_EVIDENCE_QUALIFIER"],
            "Clarified monthly/quarterly payout principal-maturity rule and senior citizen extra-interest boundary condition.",
        )
        r["expected_answer"] = (
            "Yes, AU Bank offers monthly, quarterly, and cumulative (at maturity) payout options for Fixed Deposits "
            "(note that for monthly and quarterly payouts, the maturity amount equals the invested principal amount, subject to TDS deductions where applicable)."
        )
        for turn in r.get("conversation_turns") or []:
            if turn.get("turn_number") == 1 and "maturity amount equals" not in str(turn.get("expected_response") or "").lower():
                turn["expected_response"] = (
                    str(turn.get("expected_response") or "").rstrip()
                    + " For monthly and quarterly payouts, the maturity amount equals the invested principal (subject to applicable TDS deductions)."
                )

    if "AURA_Q_0279" in by_qid:
        r = by_qid["AURA_Q_0279"]
        ev_17_s13 = _build_section_evidence(srcs["AURA_URL_017"], "AURA_URL_017_S13")
        _snapshot_and_log(
            r,
            "incomplete_points_and_qualifier_fix",
            ["INCOMPLETE_REQUIRED_ANSWER_POINTS"],
            "Added missing senior citizen age qualifier '(60+ years)' and verified AURA_URL_017_S13 caveat source.",
        )
        r["expected_answer"] = (
            "Yes, both the standard AU Fixed Deposit and the AU 5 Year Tax Saving Fixed Deposit offer resident Indian senior citizens "
            "(aged 60 years and above) an additional interest rate of up to 0.50% p.a. on deposits below ₹3 Crore (excluding non-callable deposits)."
        )
        r["supporting_evidence"] = list(r.get("supporting_evidence") or []) + [ev_17_s13]
        if "https://www.au.bank.in/personal-banking/term-deposits/fixed-deposit" not in (r.get("expected_source_urls") or []):
            r["expected_source_urls"] = list(r.get("expected_source_urls") or []) + [ev_17_s13["source_url"]]

    if "AURA_Q_0093" in by_qid:
        r = by_qid["AURA_Q_0093"]
        ev_11_s14 = _build_section_evidence(srcs["AURA_URL_011"], "AURA_URL_011_S14")
        _snapshot_and_log(
            r,
            "incomplete_points_fix",
            ["INCOMPLETE_REQUIRED_ANSWER_POINTS"],
            "Explicitly addressed the user's ₹28,000 salary relative to the > INR 30,000 requirement and corporate salary relationship condition.",
        )
        r["expected_answer"] = (
            "No, with a net monthly salary of ₹28,000 you do not qualify for the AU Platinum Salary Account, because your net monthly salary credit "
            "must be more than INR 30,000 (in addition to being employed with an entity having a salary relationship with AU Small Finance Bank)."
        )
        r["supporting_evidence"] = [ev_11_s14]

    if "AURA_Q_0196" in by_qid:
        r = by_qid["AURA_Q_0196"]
        ev_66_full = _build_section_evidence(srcs["AURA_URL_066"], "AURA_URL_066_S27", max_chars=650)
        _snapshot_and_log(
            r,
            "incomplete_points_fix",
            ["INCOMPLETE_REQUIRED_ANSWER_POINTS"],
            "Explicitly labeled Option 1 and Option 2 matching required_answer_points and source text AURA_URL_066_S27.",
        )
        r["expected_answer"] = (
            "No, the spouse does not have to close it; two options are available to the spouse/nominee if the subscriber dies before attaining age 60: "
            "Option 1: The spouse can continue contributing to the APY account until the original subscriber would have attained 60 years to receive the pension; or "
            "Option 2: The entire accumulated pension wealth (corpus) up to the date of death is returned to the spouse/nominee."
        )
        r["supporting_evidence"] = [ev_66_full]

    if "AURA_Q_0311" in by_qid:
        r = by_qid["AURA_Q_0311"]
        _snapshot_and_log(
            r,
            "incomplete_points_fix",
            ["INCOMPLETE_REQUIRED_ANSWER_POINTS"],
            "Explicitly connected existing eligible AU loan / banking relationship requirement of Aarambh Savings Account with Recurring Deposit eligibility.",
        )
        r["expected_answer"] = (
            "Yes, as an existing AU banking customer holding an Aarambh Savings Account (which requires being an Indian citizen with an eligible "
            "AU Home, Vehicle, Gold, or Micro Business Loan), you meet the banking relationship criteria and can open an AU Recurring Deposit "
            "with a minimum deposit amount of ₹100."
        )

    if "AURA_Q_0317" in by_qid:
        r = by_qid["AURA_Q_0317"]
        ev_02_s07 = _build_section_evidence(srcs["AURA_URL_002"], "AURA_URL_002_S07")
        ev_56_s01 = _build_section_evidence(srcs["AURA_URL_056"], "AURA_URL_056_S01")
        ev_56_s11 = _build_section_evidence(srcs["AURA_URL_056"], "AURA_URL_056_S11", start_marker="Fees mentioned", max_chars=240)
        _snapshot_and_log(
            r,
            "incomplete_points_and_date_fix",
            ["INCOMPLETE_REQUIRED_ANSWER_POINTS"],
            "Acknowledged AU Government Banking Savings Account cash deposit limit (up to ₹10 Lacs free) and attached effective date section AURA_URL_056_S01.",
        )
        r["expected_answer"] = (
            "For an AU Government Banking Savings Account—which provides free cash deposits up to ₹10 Lacs and zero minimum balance requirements—"
            "applicable service charges are exclusive of GST and subject to applicable taxes/cess. The current Service Fee Reckoner (SOC) is effective from 5th April 2026."
        )
        r["effective_date"] = "W.e.f 5th Apr 2026"
        r["supporting_evidence"] = [ev_02_s07, ev_56_s01, ev_56_s11]

    # Genuine multi-document enrichments (0155, 0305)
    if "AURA_Q_0155" in by_qid:
        r = by_qid["AURA_Q_0155"]
        ev_35_s09 = _build_section_evidence(srcs["AURA_URL_035"], "AURA_URL_035_S09")
        ev_35_s11 = _build_section_evidence(srcs["AURA_URL_035"], "AURA_URL_035_S11")
        ev_36_s08 = _build_section_evidence(srcs["AURA_URL_036"], "AURA_URL_036_S08")
        _snapshot_and_log(
            r,
            "multi_doc_evidence_rebalance",
            ["MULTIDOC_SINGLE_SOURCE_MAY_SUFFICE"],
            "Balanced multi-document evidence with verbatim feature comparisons across both AU Gold Debit Card (AURA_URL_035/036) and swipe&save platinum (AURA_URL_035_S11).",
        )
        r["expected_answer"] = (
            "The AU Gold Debit Card (up to ₹75,000 daily transaction limit) explicitly includes air travel insurance cover (along with purchase protection and personal accident cover). "
            "In contrast, the AU swipe&save platinum Debit Card (daily purchase limit up to ₹2 lacs and withdrawal limit ₹50,000) highlights personal accident insurance cover rather than air travel insurance."
        )
        r["supporting_evidence"] = [ev_36_s08, ev_35_s09, ev_35_s11]

    if "AURA_Q_0305" in by_qid:
        r = by_qid["AURA_Q_0305"]
        ev_01_s12 = _build_section_evidence(srcs["AURA_URL_001"], "AURA_URL_001_S12")
        ev_56_s01 = _build_section_evidence(srcs["AURA_URL_056"], "AURA_URL_056_S01")
        ev_56_s03 = _build_section_evidence(srcs["AURA_URL_056"], "AURA_URL_056_S03", max_chars=260)
        ev_56_s11 = _build_section_evidence(srcs["AURA_URL_056"], "AURA_URL_056_S11", start_marker="Penal fees", max_chars=300)
        _snapshot_and_log(
            r,
            "multi_doc_evidence_rebalance",
            ["MULTIDOC_SINGLE_SOURCE_MAY_SUFFICE"],
            "Added AURA_URL_056 Service Fee Reckoner terms (w.e.f 5th Apr 2026 & dormant fee exemption) alongside Aarambh Savings Account eligibility (AURA_URL_001_S12).",
        )
        r["expected_answer"] = (
            "Per the Aarambh Savings Account page, you must be an Indian citizen holding an AU Home, Vehicle, Gold, or Micro Business Loan, not holding any other AU Savings Account, "
            "and applying in an individual capacity (zero minimum balance / AMB non-maintenance charges apply). Per AU Bank's Service Fee Reckoner (w.e.f 5th Apr 2026), AU Aarambh Savings Account "
            "is covered under the official fee schedule, where penal and non-maintenance fees cease once an account becomes dormant/inoperative and all fees are exclusive of GST."
        )
        r["supporting_evidence"] = [ev_01_s12, ev_56_s01, ev_56_s03, ev_56_s11]

    # ------------------------------------------------------------------
    # 5. ALL 6 HINDI EXPECTED ANSWERS (0396, 0411, 0412, 0413, 0414, 0415)
    # ------------------------------------------------------------------
    hindi_translations: dict[str, tuple[str, str, list[str]]] = {
        "AURA_Q_0396": (
            "यदि किसी बैंक खाते में लगातार 2 वर्ष की अवधि तक कोई 'कस्टमर इंड्यूस्ड ट्रांज़ैक्शन' (जैसे ATM निकासी, चेक जमा, ऑनलाइन लेन-देन आदि) नहीं होता है, "
            "तो उस खाते को 'Dormant' या 'Inoperative' (निष्क्रिय) खाता माना जाता है। बैंक द्वारा लगाए गए सेवा शुल्क (service charges) या बैंक द्वारा जमा किए गए ब्याज को 'कस्टमर-इंड्यूस्ड ट्रांज़ैक्शन' नहीं माना जाता है।",
            "Translated English answer into Devanagari Hindi preserving 2-year inactivity definition and bank charge/interest exclusion.",
            ["लगातार 2 वर्ष की अवधि", "कस्टमर इंड्यूस्ड ट्रांज़ैक्शन (ATM, चेक, ऑनलाइन) का न होना", "बैंक सेवा शुल्क या ब्याज शामिल नहीं"],
        ),
        "AURA_Q_0411": (
            "AU Small Finance Bank अपने सेविंग्स अकाउंट पर उद्योग की उच्चतम ब्याज दरों में से एक — 7% प्रति वर्ष (7.00% p.a.) तक — प्रदान करता है "
            "(मासिक ब्याज क्रेडिट के साथ; ध्यान दें कि ₹100 करोड़ से कम बैलेंस पर ब्याज इंक्रीमेंटल स्लैब आधार पर और ₹100 करोड़ से ₹750 करोड़ से कम बैलेंस पर 7.00% की दर लागू होती है, 1 अक्टूबर 2026 से प्रभावी)।",
            "Translated English answer into Devanagari Hindi preserving 7% p.a. max rate, monthly interest credit, and slab applicability note.",
            ["7% प्रति वर्ष तक ब्याज दर", "मासिक ब्याज क्रेडिट", "स्लैब नियमों के अधीन"],
        ),
        "AURA_Q_0412": (
            "AU Small Finance Bank के सेविंग्स अकाउंट पर ब्याज का भुगतान मासिक आधार (monthly basis) पर किया जाता है। इसका अर्थ है कि आपकी अर्जित ब्याज आय हर महीने के अंत में आपके खाते में जमा (credit) कर दी जाती है।",
            "Translated English answer into Devanagari Hindi preserving monthly payout frequency at the end of each month.",
            ["मासिक आधार पर ब्याज भुगतान", "हर महीने के अंत में खाते में जमा"],
        ),
        "AURA_Q_0413": (
            "₹1 Lakh से कम बैलेंस वाले डोमेस्टिक सेविंग्स अकाउंट पर 2.50% प्रति वर्ष (p.a.) की ब्याज दर लागू होती है। "
            "(₹100 करोड़ से कम कुल बैलेंस के लिए ब्याज प्रत्येक स्लैब में आने वाली राशि पर इंक्रीमेंटल स्लैब आधार पर गणना किया जाता है, 1 अक्टूबर 2026 से प्रभावी)।",
            "Translated English answer into Devanagari Hindi preserving 2.50% p.a. rate for <₹1 Lakh and incremental slab calculation rule.",
            ["₹1 Lakh से कम बैलेंस पर 2.50% प्रति वर्ष", "₹100 करोड़ से कम बैलेंस पर इंक्रीमेंटल स्लैब गणना"],
        ),
        "AURA_Q_0414": (
            "सेविंग्स अकाउंट में ब्याज की गणना आपके दैनिक क्लोज़िंग बैलेंस (Daily Closing Balance) के आधार पर की जाती है और इसे हर महीने आपके खाते में जमा किया जाता है। "
            "ब्याज गणना का आधिकारिक सूत्र (Formula) है: Interest = (Daily Closing Balance × Interest Rate × Number of Days) / 365.",
            "Translated English answer into Devanagari Hindi preserving daily closing balance method, monthly credit, and exact division-by-365 formula.",
            ["दैनिक क्लोज़िंग बैलेंस पर गणना", "मासिक क्रेडिट", "Interest = (Daily Closing Balance × Interest Rate × Number of Days) / 365"],
        ),
        "AURA_Q_0415": (
            "AU 0101 Mobile Banking ऐप के माध्यम से ग्राहक कभी भी और कहीं भी सुरक्षित रूप से भुगतान (Pay), खरीदारी (Shop), निवेश (Invest) और सुरक्षा (Protect) से जुड़े बैंकिंग कार्य कर सकते हैं।",
            "Translated English answer into Devanagari Hindi grounded strictly in AURA_URL_051 AU 0101 app excerpt (Pay, Shop, Invest, Protect).",
            ["AU 0101 Mobile Banking ऐप", "Pay, Shop, Invest और Protect कार्य"],
        ),
    }

    for qid, (hi_ans, rationale, hi_pts) in hindi_translations.items():
        if qid not in by_qid:
            continue
        r = by_qid[qid]
        _snapshot_and_log(
            r,
            "multilingual_hindi_script_correction",
            ["MULTILINGUAL_HINDI_SCRIPT_DEFICIT"],
            rationale,
        )
        r["expected_answer"] = hi_ans
        r["required_answer_points"] = hi_pts
        if qid == "AURA_Q_0411":
            ev_r7_hi = _build_table_evidence(s51, "AURA_URL_051_T01", 7, section_id_fallback="AURA_URL_051_S03")
            existing_texts = {str(e.get("evidence_text") or "") for e in r.get("supporting_evidence") or []}
            if ev_51_inc_rule["evidence_text"] not in existing_texts:
                r["supporting_evidence"].append(copy.deepcopy(ev_51_inc_rule))
            if ev_r7_hi["evidence_text"] not in existing_texts:
                r["supporting_evidence"].append(ev_r7_hi)
            r["effective_date"] = r.get("effective_date") or "w.e.f. 1st Oct'2026"
        elif qid == "AURA_Q_0413":
            existing_texts = {str(e.get("evidence_text") or "") for e in r.get("supporting_evidence") or []}
            if ev_51_inc_rule["evidence_text"] not in existing_texts:
                r["supporting_evidence"].append(copy.deepcopy(ev_51_inc_rule))
            r["effective_date"] = r.get("effective_date") or "w.e.f. 1st Oct'2026"

    return audit_rows


def _apply_step3_coverage_replacements(
    records: list[dict[str, Any]],
    srcs: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Replace redundant/low-value/boilerplate candidate cases 1-for-1 (preserving exact
    question_type and language counts at 500) using unused high-value approved sources:
      - Personal loans (AURA_URL_049)
      - Credit card fair-usage fees (AURA_URL_029, AURA_URL_030)
      - Government schemes (AURA_URL_073)
      - Insurance disclosures & T&Cs (AURA_URL_099, AURA_URL_100)
      - Savings benefits & T&Cs (AURA_URL_006, 007, 010, 074)
      - Regulatory & digital policies (AURA_URL_089, 090, 092)
      - Customer support, FDOD, Green FD, NRI & remit FAQs (AURA_URL_079, 022, 024, 084, 095, 046)
    """
    s = srcs
    ts = utc_now_iso()

    specs: list[dict[str, Any]] = [
        # --- 4 weak/boilerplate multi_document_retrieval replacements ---
        {
            "replace_qid": "AURA_Q_0324",
            "reason": "Replaces trivial 'Why AU' boilerplate cross-page check with Personal Loan terms + Loan Servicing support (activates AURA_URL_049, AURA_URL_079).",
            "question": "If I apply for an AU Personal Loan, what is the processing fee and repayment tenure range, and how can I download my loan interest certificate or check upcoming EMI due dates afterward?",
            "expected_answer": (
                "An AU Personal Loan offers flexible repayment tenures from 12 to 60 months (1 to 5 years) with a processing fee of up to 4% of the approved loan amount "
                "(minimum INR 2,000, relaxed for AU Royale/IVY customers, plus applicable taxes). Once the loan is active, you can check existing loan details, find upcoming EMI due dates, "
                "and download loan statements or your Home Loan / Loan Interest Certificate via the AU 0101 App, or reach Banking Services customer support on toll-free 1800 1200 1200."
            ),
            "primary_category": "loans",
            "secondary_categories": ["customer_support_and_grievances"],
            "difficulty": "medium",
            "evaluation_tags": ["multi_document_retrieval", "answer_correctness", "citation_accuracy", "personal_loan", "customer_support"],
            "required_answer_points": [
                "Tenure 12 to 60 months",
                "Processing fee up to 4% with minimum INR 2000 (taxes extra)",
                "Track EMI due date and download loan statement/interest certificate via AU 0101 App or toll-free 1800 1200 1200",
            ],
            "ev": [
                _build_section_evidence(s["AURA_URL_049"], "AURA_URL_049_S03"),
                _build_section_evidence(s["AURA_URL_049"], "AURA_URL_049_S19", start_marker="Processing fee:", max_chars=260),
                _build_section_evidence(s["AURA_URL_079"], "AURA_URL_079_S02"),
                _build_section_evidence(s["AURA_URL_079"], "AURA_URL_079_S09", start_marker="Banking Services", max_chars=160),
            ],
        },
        {
            "replace_qid": "AURA_Q_0307",
            "reason": "Replaces thin 'click here' multi-doc citation with Credit Card Fuel Fair Usage Fees PDF + Recurring E-Mandate T&Cs PDF (activates AURA_URL_029, AURA_URL_089).",
            "question": "Under AU Bank's revised Credit Card Schedule of Charges (w.e.f. 1st July'26) and merchant recurring e-mandate rules, when does the 1% fuel fair usage fee trigger, and how much prior notice does AU Bank give before processing an e-mandate payment?",
            "expected_answer": (
                "Under AU Bank's revised Credit Card Schedule of Charges (w.e.f. 1st July'26), a Fuel Transaction fair usage charge of 1% of the transaction amount + GST applies if a single fuel transaction exceeds Rs 10,000 "
                "or if cumulative fuel category spends (MCC 5172, 5541, 5542, 5552, 5983) exceed Rs 25,000 in a calendar month. Separately, for recurring e-mandates set on merchant platforms, "
                "AU Bank sends an Additional Factor of Authentication (AFA) notification to the cardholder at least 24 hours prior to the due date for OTP approval before processing the debit."
            ),
            "primary_category": "credit_cards",
            "secondary_categories": ["policies_and_regulatory_disclosures", "fees_and_schedule_of_charges"],
            "difficulty": "hard",
            "effective_date": "w.e.f. 1st July'26",
            "evaluation_tags": ["multi_document_retrieval", "answer_correctness", "citation_accuracy", "fees", "e_mandate"],
            "required_answer_points": [
                "1% + GST fuel charge if single transaction > Rs 10,000 or monthly aggregate > Rs 25,000",
                "Effective w.e.f. 1st July'26",
                "AU Bank sends OTP AFA notification at least 24 hours prior to e-mandate due date",
            ],
            "ev": [
                _build_section_evidence(s["AURA_URL_029"], "AURA_URL_029_S01", start_marker="Fuel Spends*", max_chars=260),
                _build_section_evidence(s["AURA_URL_029"], "AURA_URL_029_S02", start_marker="A Fuel Transaction Charge", max_chars=260),
                _build_section_evidence(s["AURA_URL_089"], "AURA_URL_089_S03", start_marker="AU Bank will send", max_chars=300),
            ],
        },
        {
            "replace_qid": "AURA_Q_0339",
            "reason": "Replaces filler 'Other standard terms apply' citation with PMAY-U 2.0 Government Scheme + AU Home Construction Loan (activates AURA_URL_073, AURA_URL_046).",
            "question": "If I want to build my own home with AU Small Finance Bank using PMAY-U 2.0 government subsidy benefits, what percentage of the estimated construction cost can AU Bank fund, and what are the interest subsidy and loan-amount caps under PMAY-U 2.0?",
            "expected_answer": (
                "Through AU Home Construction Loan, AU Bank provides financing of up to 100% of the estimated construction cost (available even for informal income-proof customers with supporting documentation). "
                "For PMAY-U 2.0 (2024–2029) Interest Subsidy Scheme benefits on Home Construction, eligible customers can avail an interest subsidy of up to ₹1.80 lakh, subject to scheme criteria including "
                "a maximum loan amount of ₹25 Lakh, property value up to ₹35 Lakh, carpet area up to 120 sq. m., first-house ownership, female ownership/co-ownership, and sanction on or after 1 September 2024."
            ),
            "primary_category": "loans",
            "secondary_categories": ["eligibility_and_documentation"],
            "difficulty": "hard",
            "evaluation_tags": ["multi_document_retrieval", "answer_correctness", "citation_accuracy", "government_schemes", "home_loan"],
            "required_answer_points": [
                "AU Home Construction Loan up to 100% of estimated cost",
                "PMAY-U 2.0 interest subsidy up to ₹1.80 lakh",
                "Eligible loan up to ₹25 Lakh and property value up to ₹35 Lakh",
            ],
            "ev": [
                _build_section_evidence(s["AURA_URL_046"], "AURA_URL_046_S05"),
                _build_section_evidence(s["AURA_URL_073"], "AURA_URL_073_S13", max_chars=420),
                _build_section_evidence(s["AURA_URL_073"], "AURA_URL_073_S13", start_marker="- Loan Amount:", max_chars=420),
            ],
        },
        {
            "replace_qid": "AURA_Q_0340",
            "reason": "Replaces trivial T&C filler citation with Credit Card Insurance T&Cs PDF + Corporate Agent Insurance Commission Disclosures (activates AURA_URL_099, AURA_URL_100).",
            "question": "What 'Active Card' transaction requirement must an AU Credit Cardholder meet to remain eligible for card insurance benefits, and what commission rate range is AU Bank disclosed to earn as Corporate Agent on Life Protection Plans and Health-Individual insurance?",
            "expected_answer": (
                "Under AU Bank's Insurance Terms & Conditions, only the Primary Credit Cardholder is covered, and the Active Card Clause requires at least one transaction or activity on any ATM/POS/e-commerce terminal "
                "within the last 180 days prior to the date of loss (with claim reporting within 30 days and document submission within 60 days). Separately, per AU Bank's Insurance Commission Disclosures as Corporate Agent, "
                "Life Protection Plans earn 2.00% minimum to 40.00% maximum first-year premium commission (and 0.50% to 10.00% renewal commission), while Non-Life Health-Individual business carries a 15.00% commission rate on premium."
            ),
            "primary_category": "insurance_and_investments",
            "secondary_categories": ["policies_and_regulatory_disclosures", "credit_cards"],
            "difficulty": "hard",
            "evaluation_tags": ["multi_document_retrieval", "answer_correctness", "citation_accuracy", "insurance_disclosures", "financial_numerical_accuracy"],
            "required_answer_points": [
                "Primary cardholder only; 1 transaction in last 180 days (Active Card Clause)",
                "Life Protection Plan commission: 2.00%-40.00% first year and 0.50%-10.00% renewal",
                "Health-Individual Non-Life commission: 15.00%",
            ],
            "ev": [
                _build_section_evidence(s["AURA_URL_099"], "AURA_URL_099_S01", max_chars=450),
                _build_table_evidence(s["AURA_URL_100"], "AURA_URL_100_T01", 2, section_id_fallback="AURA_URL_100_S01"),
                _build_table_evidence(s["AURA_URL_100"], "AURA_URL_100_T02", 6, section_id_fallback="AURA_URL_100_S01"),
            ],
        },
        # --- Single-document redundant/duplicate replacements (exact question_type + language preservation) ---
        {
            "replace_qid": "AURA_Q_0080",
            "reason": "Replaces near-duplicate WhatsApp question (sim=0.7783 vs AURA_Q_0020) with AU Personal Loan amount & interest bounds (AURA_URL_049).",
            "question": "What are the minimum and maximum loan amounts for an AU Personal Loan, and what is the maximum annual interest rate stated on AU Bank's personal loan page?",
            "expected_answer": (
                "AU Small Finance Bank offers unsecured Personal Loans starting from a minimum of INR 25,000 up to ₹15,00,000 under eligibility criteria (note: the FAQ section lists ₹10,00,000 as the maximum online application limit). "
                "The stated annual rate of interest is up to 30%, with an average rate of 18%, and no collateral or security is required."
            ),
            "primary_category": "loans",
            "secondary_categories": ["interest_rates"],
            "difficulty": "medium",
            "evaluation_tags": ["answer_correctness", "citation_accuracy", "personal_loan", "financial_numerical_accuracy"],
            "required_answer_points": [
                "Minimum INR 25,000",
                "Up to ₹15,00,000 / ₹10,00,000 collateral-free",
                "Annual rate up to 30% (average 18%)",
            ],
            "ev": [
                _build_section_evidence(s["AURA_URL_049"], "AURA_URL_049_S36"),
                _build_section_evidence(s["AURA_URL_049"], "AURA_URL_049_S27"),
                _build_section_evidence(s["AURA_URL_049"], "AURA_URL_049_S18", start_marker="You may apply", max_chars=120),
                _build_section_evidence(s["AURA_URL_049"], "AURA_URL_049_S31"),
            ],
        },
        {
            "replace_qid": "AURA_Q_0072",
            "reason": "Replaces near-duplicate debit card purchase protection Q (sim=0.8211 vs AURA_Q_0274) with UPI security T&Cs PDF (AURA_URL_090).",
            "question": "According to AU Bank's UPI Terms & Conditions, what three sensitive details must a customer never share with anyone, and is the bank liable for collect requests authenticated by the customer using a UPI PIN?",
            "expected_answer": (
                "Under AU Bank's Terms & Conditions for UPI Transactions, a customer must never share under any circumstance: (1) UPI PIN, (2) Debit Card / PIN details, and (3) the Long SMS generated during UPI registration. "
                "Additionally, AU Bank does not take responsibility for collect requests accepted on the UPI app by the customer using UPI PIN authentication."
            ),
            "primary_category": "policies_and_regulatory_disclosures",
            "secondary_categories": ["digital_banking_and_upi"],
            "difficulty": "easy",
            "evaluation_tags": ["answer_correctness", "citation_accuracy", "upi_policy", "security"],
            "required_answer_points": [
                "Never share UPI PIN, Debit Card / PIN details, Long SMS generated during UPI registration",
                "AU Bank not liable for collect requests approved with UPI PIN",
            ],
            "ev": [
                _build_section_evidence(s["AURA_URL_090"], "AURA_URL_090_S02", start_marker="The customer must not share", max_chars=430),
            ],
        },
        {
            "replace_qid": "AURA_Q_0083",
            "reason": "Replaces near-duplicate PDF-link question (sim=0.7162 vs AURA_Q_0022) with AU Platinum World Program family & forex privileges (AURA_URL_006).",
            "question": "How many family accounts can I add to the AU Platinum World Program, and what onboarding voucher and remittance benefits are offered?",
            "expected_answer": (
                "With the AU Platinum World Program, you can add 3 family accounts to share privileges, receive onboarding joining benefit vouchers worth up to INR 1,500, "
                "earn high interest with monthly payments on NRE and NRO Savings Accounts, and enjoy zero forex margin and charges on inward & outward remittances."
            ),
            "primary_category": "savings_accounts",
            "secondary_categories": ["nri_banking"],
            "difficulty": "easy",
            "evaluation_tags": ["answer_correctness", "citation_accuracy", "savings_benefits"],
            "required_answer_points": [
                "Add 3 family accounts",
                "Joining vouchers up to INR 1,500",
                "Zero forex margin & charges on inward and outward remittances",
            ],
            "ev": [
                _build_section_evidence(s["AURA_URL_006"], "AURA_URL_006_S01"),
                _build_section_evidence(s["AURA_URL_006"], "AURA_URL_006_S04"),
                _build_section_evidence(s["AURA_URL_006"], "AURA_URL_006_S05"),
            ],
        },
        {
            "replace_qid": "AURA_Q_0086",
            "reason": "Replaces repetitive Credit Card Application Form link Q (sim=0.685 vs AURA_Q_0023) with Planet First AU Green Fixed Deposit (AURA_URL_024).",
            "question": "What types of projects does the Planet First - AU Green Fixed Deposit fund, and what maximum interest rate is advertised on it?",
            "expected_answer": (
                "Deposits in the Planet First - AU Green Fixed Deposit fund eco-friendly sectors such as clean transport, sustainable initiatives, renewable energy (like solar energy), electric vehicles (EVs), and recycling, "
                "while offering customers interest rates of up to 8.10%* p.a."
            ),
            "primary_category": "fixed_and_recurring_deposits",
            "secondary_categories": [],
            "difficulty": "easy",
            "evaluation_tags": ["answer_correctness", "citation_accuracy", "green_fd"],
            "required_answer_points": [
                "Funds solar energy, EVs, clean transport, recycling, renewable energy",
                "Earn up to 8.10%* p.a.",
            ],
            "ev": [
                _build_section_evidence(s["AURA_URL_024"], "AURA_URL_024_S01"),
                _build_section_evidence(s["AURA_URL_024"], "AURA_URL_024_S03"),
            ],
        },
        {
            "replace_qid": "AURA_Q_0023",
            "reason": "Replaces redundant CC Application Form online Q with Send Money to Canada FAQs (AURA_URL_084).",
            "question": "How long does it typically take to send money to Canada from India using AU Bank's Transfer Funds Abroad facility, and in which currencies can I send it?",
            "expected_answer": (
                "Transfers to Canada from India typically take 1-3 business days depending on the transfer method, and can be sent in Canadian Dollars (CAD) or US Dollars (USD) by eligible Resident Indians and NRIs holding an AU Bank account."
            ),
            "primary_category": "faqs",
            "secondary_categories": ["nri_banking"],
            "difficulty": "easy",
            "evaluation_tags": ["answer_correctness", "citation_accuracy", "remittance_faq"],
            "required_answer_points": [
                "1-3 business days",
                "Canadian Dollars (CAD) or US Dollars (USD)",
            ],
            "ev": [
                _build_section_evidence(s["AURA_URL_084"], "AURA_URL_084_S02"),
                _build_section_evidence(s["AURA_URL_084"], "AURA_URL_084_S04"),
            ],
        },
        {
            "replace_qid": "AURA_Q_0082",
            "reason": "Replaces repetitive fuel document link pointer (AURA_URL_063) with Xpress Loan on Credit Cards processing fee & tenure (AURA_URL_030).",
            "question": "Who is eligible for AU Bank's Xpress Loan on Credit Cards, what documentation is required, and what are the available repayment tenures and processing fee?",
            "expected_answer": (
                "Xpress Loan is offered exclusively to pre-approved existing AU Small Finance Bank Credit Cardholders within their card limit. Because it is pre-approved, no documentation is required. "
                "The processing fee is as low as 2% of the loan amount, with repayment tenures of 6, 12, 18, 24, and 36 months and instant disbursement via fund transfer, IMPS, or UPI."
            ),
            "primary_category": "credit_cards",
            "secondary_categories": ["loans"],
            "difficulty": "medium",
            "evaluation_tags": ["answer_correctness", "citation_accuracy", "xpress_loan"],
            "required_answer_points": [
                "Pre-approved existing AU Credit Cardholders only",
                "No documentation required",
                "Processing fee as low as 2%; tenures 6, 12, 18, 24, 36 months",
            ],
            "ev": [
                _build_section_evidence(s["AURA_URL_030"], "AURA_URL_030_S20"),
                _build_section_evidence(s["AURA_URL_030"], "AURA_URL_030_S21"),
                _build_section_evidence(s["AURA_URL_030"], "AURA_URL_030_S22"),
                _build_section_evidence(s["AURA_URL_030"], "AURA_URL_030_S06"),
            ],
        },
        {
            "replace_qid": "AURA_Q_0198",
            "reason": "Replaces repetitive KYC documents Q (sim=0.6643 vs AURA_Q_0382) with AU Personal Loan Eligibility & Pre-Closure Charges (AURA_URL_049).",
            "question": "What are the age, residency, and repayment tenure eligibility criteria for an AU Small Finance Bank Personal Loan?",
            "expected_answer": (
                "To be eligible for an AU Personal Loan, you must be an Indian resident aged at least 21 years at the time of application and no more than 65 years at loan maturity, "
                "with repayment tenures from a minimum of 12 months (twelve months) up to a maximum of 5 years (five years / 60 months) for loan amounts up to ₹15,00,000."
            ),
            "primary_category": "eligibility_and_documentation",
            "secondary_categories": ["loans"],
            "difficulty": "easy",
            "evaluation_tags": ["answer_correctness", "citation_accuracy", "eligibility", "personal_loan"],
            "required_answer_points": [
                "Indian resident",
                "Age minimum 21 years at application and maximum 65 years at maturity",
                "Tenure 12 months to 5 years (up to ₹15,00,000)",
            ],
            "ev": [
                _build_section_evidence(s["AURA_URL_049"], "AURA_URL_049_S18"),
                _build_section_evidence(s["AURA_URL_049"], "AURA_URL_049_S03"),
            ],
        },
        {
            "replace_qid": "AURA_Q_0245",
            "reason": "Replaces near-duplicate senior citizen FD TDS threshold Q (sim=0.7512 vs AURA_Q_0034) with Credit Card Fuel & Transportation Fair Usage Fees PDF (AURA_URL_029).",
            "question": "On AU Bank Credit Cards, if I make three fuel transactions of Rs 9,000 each in a calendar month (total Rs 27,000), will the revised 1% fair usage fuel fee apply w.e.f. 1st July'26, and why?",
            "expected_answer": (
                "Yes, the 1% + GST Fuel Transaction Charge (Rs 270 + GST on the cumulative Rs 27,000 spend) will be levied. Under the revised Credit Card Schedule of Charges (w.e.f. 1st July'26), "
                "a 1% charge applies either when a single transaction exceeds Rs 10,000 OR when cumulative monthly fuel spends exceed Rs 25,000 in a calendar month—even though each individual transaction of Rs 9,000 was below Rs 10,000."
            ),
            "primary_category": "fees_and_schedule_of_charges",
            "secondary_categories": ["credit_cards", "interest_rates"],
            "difficulty": "medium",
            "effective_date": "w.e.f. 1st July'26",
            "evaluation_tags": ["answer_correctness", "citation_accuracy", "credit_card_fees", "financial_numerical_accuracy"],
            "required_answer_points": [
                "Yes, 1% + GST applies (Rs 270 + GST on Rs 27,000)",
                "Cumulative monthly fuel spend exceeded Rs 25,000 threshold",
            ],
            "ev": [
                _build_section_evidence(s["AURA_URL_029"], "AURA_URL_029_S01", start_marker="Fuel Spends*", max_chars=260),
                _build_section_evidence(s["AURA_URL_029"], "AURA_URL_029_S02", start_marker="Illustration 2", max_chars=360),
            ],
        },
        {
            "replace_qid": "AURA_Q_0104",
            "reason": "Replaces overlapping swipe&save daily limit Q with Overdraft Against Fixed Deposit interest, LTV & foreclosure rules (AURA_URL_022).",
            "question": "If I take an Overdraft Against Fixed Deposit (FDOD) instead of breaking my FD, what percentage of the FD value can I access and how is the overdraft interest rate determined?",
            "expected_answer": (
                "Under AU Bank's Overdraft Against Fixed Deposit (FDOD), you get instant access to up to 80% of your Fixed Deposit amount via the AU 0101 App or AU 0101 Business App, "
                "while continuing to earn interest on your underlying FD. You pay interest only on the amount borrowed at 2% above the interest rate applicable on your AU Fixed Deposit "
                "(available to full-KYC individuals, senior citizens, sole proprietors, NRIs, HUFs, and companies)."
            ),
            "primary_category": "fixed_and_recurring_deposits",
            "secondary_categories": ["loans"],
            "difficulty": "medium",
            "evaluation_tags": ["answer_correctness", "citation_accuracy", "fd_overdraft", "interest_rates"],
            "required_answer_points": [
                "Instant access to 80% of FD value",
                "Charged 2% above applicable FD interest rate only on amount utilized",
                "FD continues earning interest without premature closure",
            ],
            "ev": [
                _build_section_evidence(s["AURA_URL_022"], "AURA_URL_022_S01"),
                _build_section_evidence(s["AURA_URL_022"], "AURA_URL_022_S06", max_chars=160),
                _build_section_evidence(s["AURA_URL_022"], "AURA_URL_022_S07", max_chars=180),
            ],
        },
        {
            "replace_qid": "AURA_Q_0120",
            "reason": "Replaces near-duplicate LRS USA remittance Q (sim=0.7425 vs AURA_Q_0026) with Government Agricultural & Solar Schemes AIF & PM-KUSUM (AURA_URL_073).",
            "question": "What financial assistance and interest subvention does the Agriculture Infrastructure Fund (AIF) offer through AU Bank, and how does PM-KUSUM support farmers separately?",
            "expected_answer": (
                "Under AU Bank's Government Schemes & Subsidies portal, the Agriculture Infrastructure Fund (AIF) helps farmers, FPOs, and agri-entrepreneurs establish warehouses, cold storages, and processing units "
                "by offering a 3% interest subvention on eligible loans up to Rs. 2 crore alongside credit guarantee support. Separately, PM-KUSUM promotes agricultural solar energy by supporting solar pumps "
                "and decentralized solar power plants, reducing diesel/grid dependence and enabling surplus power sales to DISCOMs."
            ),
            "primary_category": "loans",
            "secondary_categories": ["digital_banking_and_upi"],
            "difficulty": "medium",
            "evaluation_tags": ["answer_correctness", "citation_accuracy", "government_schemes"],
            "required_answer_points": [
                "AIF: 3% interest subvention on eligible loans up to Rs. 2 crore for warehouses/cold storages/FPOs",
                "PM-KUSUM: solar pumps & decentralized solar plants reducing diesel dependence and enabling power sales to DISCOMs",
            ],
            "ev": [
                _build_section_evidence(s["AURA_URL_073"], "AURA_URL_073_S15", max_chars=430),
                _build_section_evidence(s["AURA_URL_073"], "AURA_URL_073_S14", max_chars=380),
            ],
        },
        {
            "replace_qid": "AURA_Q_0115",
            "reason": "Replaces thin CC application form download pointer with Regulatory Disclosures Basel II Pillar III, NSFR & LCR (AURA_URL_092).",
            "question": "Which regulatory disclosure documents and financial periods does AU Small Finance Bank publish on its Regulatory Disclosures & Compliance page?",
            "expected_answer": (
                "AU Small Finance Bank publishes regulatory disclosures spanning financial years from 2017-2018 through 2026-2027, including Basel II Pillar III Disclosures "
                "(such as 30th Jun 2025, 30 September 2025, and Pillar III Disclosures 31st December 2025), Net Stable Funding Ratio (NSFR for 30 June, 30 September, and 31 December 2025), "
                "and quarterly Liquidity Coverage Ratio (LCR) disclosures."
            ),
            "primary_category": "policies_and_regulatory_disclosures",
            "secondary_categories": [],
            "difficulty": "medium",
            "evaluation_tags": ["answer_correctness", "citation_accuracy", "regulatory_disclosures"],
            "required_answer_points": [
                "Financial years 2017-2018 to 2026-2027",
                "Basel II / Pillar III Disclosures, Net Stable Funding Ratio (NSFR), Liquidity Coverage Ratio (LCR)",
            ],
            "ev": [
                _build_section_evidence(s["AURA_URL_092"], "AURA_URL_092_S01", max_chars=420),
            ],
        },
        {
            "replace_qid": "AURA_Q_0118",
            "reason": "Replaces overlapping regional MITC download pointer with NRI Banking tier programs (effective 01 July 2025, AURA_URL_095).",
            "question": "What savings account programs are featured on AU Small Finance Bank's NRI Banking overview (effective 01 July 2025), and what distinct lifestyle privileges differentiate AU Ivy World, Eternity World, and Platinum World?",
            "expected_answer": (
                "On AU Bank's NRI Banking page (effective 01 July 2025), AU Ivy World offers a Taj Experiences Gift Card, international airport lounge access, and concierge services; "
                "AU Eternity World provides hotel privileges, dedicated wealth management, and MMT cab vouchers; AU Royale World emphasizes high interest rates, Video Banking, and travel/health benefits; "
                "and AU Platinum World includes joining benefits worth ₹1,500 along with Video Banking and high interest rates."
            ),
            "primary_category": "nri_banking",
            "secondary_categories": ["savings_accounts"],
            "difficulty": "medium",
            "effective_date": "effective 01 July 2025",
            "evaluation_tags": ["answer_correctness", "citation_accuracy", "nri_banking"],
            "required_answer_points": [
                "AU Ivy World: Taj card, international lounge access, concierge",
                "AU Eternity World: hotel privileges, dedicated wealth management, MMT cab vouchers",
                "AU Platinum World: ₹1,500 joining benefits; effective 01 July 2025",
            ],
            "ev": [
                _build_section_evidence(s["AURA_URL_095"], "AURA_URL_095_S02"),
                _build_section_evidence(s["AURA_URL_095"], "AURA_URL_095_S03"),
                _build_section_evidence(s["AURA_URL_095"], "AURA_URL_095_S05"),
            ],
        },
        {
            "replace_qid": "AURA_Q_0157",
            "reason": "Replaces single-source product_comparison placeholder with true 2-product comparison between AU Platinum Savings (AURA_URL_010) and AU Eternity Salary (AURA_URL_007).",
            "question": "How do the lifestyle and family banking benefits compare between the AU Platinum Savings Account and the AU Eternity Salary Account?",
            "expected_answer": (
                "The AU Platinum Savings Account offers a 25% discount on locker rentals, family banking extension to 3 additional family members, women-first 'M' circle privileges, and AU Platinum Debit Card purchase protection. "
                "In comparison, the AU Eternity Salary Account is geared toward luxury travel and entertainment, offering dedicated Wealth Specialists, hotel vouchers worth ₹8,000 on milestone criteria in joining/anniversary years, "
                "24 BookMyShow tickets yearly, and 2 International Airport Lounge visits per quarter via Priority Pass/Debit Card."
            ),
            "primary_category": "savings_accounts",
            "secondary_categories": ["current_and_salary_accounts"],
            "difficulty": "medium",
            "evaluation_tags": ["product_comparison", "answer_correctness", "citation_accuracy", "savings_benefits"],
            "required_answer_points": [
                "AU Platinum Savings: 25% locker discount, extend to 3 family members, Women 'M' circle",
                "AU Eternity Salary: Dedicated Wealth Specialists, ₹8,000 hotel vouchers, 24 BookMyShow tickets yearly, 2 international lounge visits/quarter",
            ],
            "ev": [
                _build_section_evidence(s["AURA_URL_010"], "AURA_URL_010_S01"),
                _build_section_evidence(s["AURA_URL_010"], "AURA_URL_010_S04"),
                _build_section_evidence(s["AURA_URL_007"], "AURA_URL_007_S03", max_chars=430),
            ],
        },
        {
            "replace_qid": "AURA_Q_0158",
            "reason": "Replaces repetitive debit card contactless check with Enterprise Salary Platinum vs Value Welcome Offer T&Cs comparison (AURA_URL_074).",
            "question": "Under AU Bank's Enterprise Salary welcome offer T&Cs, how do the maximum Amazon voucher privileges and qualifying Debit Card / Scan & Pay rewards differ between Platinum and Value accounts?",
            "expected_answer": (
                "Under the Enterprise Salary Welcome Offer T&Cs (open to new AUSFB Enterprise Salary Platinum or Value customers), Platinum account holders can earn Amazon vouchers up to INR 1,250 "
                "(including INR 250 on first Debit Card purchase >= INR 1,000 and INR 250 on first Scan and Pay >= INR 1,000 via AU 0101, plus INR 100 on bill payment >= INR 500), whereas Value account holders can earn up to INR 300 total "
                "(earning INR 50 each on those first Debit Card, Scan & Pay, bill payment, Mutual Fund, or FD/RD milestones)."
            ),
            "primary_category": "current_and_salary_accounts",
            "secondary_categories": ["digital_banking_and_upi"],
            "difficulty": "medium",
            "evaluation_tags": ["product_comparison", "answer_correctness", "citation_accuracy", "salary_account"],
            "required_answer_points": [
                "Platinum: up to INR 1,250 (INR 250 Debit Card >= INR 1,000, INR 100 bill pay >= INR 500)",
                "Value: up to INR 300 (INR 50 per milestone)",
            ],
            "ev": [
                _build_section_evidence(s["AURA_URL_074"], "AURA_URL_074_S02"),
                _build_section_evidence(s["AURA_URL_074"], "AURA_URL_074_S03", max_chars=360),
                _build_section_evidence(s["AURA_URL_074"], "AURA_URL_074_S04", max_chars=360),
            ],
        },
        {
            "replace_qid": "AURA_Q_0448",
            "reason": "Replaces duplicate unauthorized-fraud question (overlaps AURA_Q_0443/0451 on AURA_URL_077) with Loan Servicing & Multi-Channel Support Escalation (AURA_URL_079).",
            "question": "I cannot locate my upcoming loan EMI due date or download my Home Loan interest certificate on the app, and I am calling from overseas for NRI banking or credit card assistance. Which official self-service steps and support numbers should I use?",
            "expected_answer": (
                "For loan servicing, AU Bank's Loan Details & Statements Help guide directs you to check existing loan details, find upcoming EMI due dates, view loan statements, and download your Home Loan Interest Certificate directly on the AU 0101 App. "
                "If you require assistance, domestic Banking Services toll-free numbers are 1800 1200 1200 / 1800 26 66677 / 1800 313 313, Credit Card Toll-Free is 1800 1200 1500 (or +91-141 7141100 from overseas), and NRI Banking Services overseas non-toll-free numbers are +91 141 7141000 / +91 141 6673220."
            ),
            "primary_category": "customer_support_and_grievances",
            "secondary_categories": ["loans", "nri_banking"],
            "difficulty": "medium",
            "evaluation_tags": ["customer_support_escalation", "answer_correctness", "citation_accuracy", "loan_support"],
            "required_answer_points": [
                "Use AU 0101 App for Loan Details, EMI due date, loan statement, Home Loan Interest Certificate",
                "Banking toll-free 1800 1200 1200; Credit Card overseas +91-141 7141100; NRI overseas +91 141 7141000",
            ],
            "ev": [
                _build_section_evidence(s["AURA_URL_079"], "AURA_URL_079_S02"),
                _build_section_evidence(s["AURA_URL_079"], "AURA_URL_079_S09", max_chars=420),
            ],
        },
    ]

    by_qid = {str(r["question_id"]): r for r in records}
    replacements_log: list[dict[str, Any]] = []
    audit_rows: list[dict[str, Any]] = []

    for spec in specs:
        target_qid = spec["replace_qid"]
        orig = by_qid.get(target_qid)
        if not orig:
            raise KeyError(f"Replacement target {target_qid} not found!")
        retired_copy = copy.deepcopy(orig)

        new_urls: list[str] = []
        seen_u: set[str] = set()
        for ev in spec["ev"]:
            u = str(ev.get("source_url") or "")
            if u and u not in seen_u:
                seen_u.add(u)
                new_urls.append(u)

        # Preserve question_id, question_type, and language so exact benchmark quotas remain 100% invariant
        orig["phase4a_original_question"] = retired_copy.get("question")
        orig["phase4a_original_answer"] = retired_copy.get("expected_answer")
        orig["phase4a_original_evidence"] = retired_copy.get("supporting_evidence")
        orig["question"] = spec["question"]
        orig["expected_answer"] = spec["expected_answer"]
        orig["expected_behavior"] = "answer"
        orig["primary_category"] = spec["primary_category"]
        orig["secondary_categories"] = spec["secondary_categories"]
        orig["difficulty"] = spec["difficulty"]
        orig["evaluation_tags"] = spec["evaluation_tags"]
        orig["expected_source_urls"] = new_urls
        orig["supporting_evidence"] = spec["ev"]
        orig["required_answer_points"] = spec["required_answer_points"]
        orig["requires_multi_document"] = len({e["url_id"] for e in spec["ev"]}) >= 2
        orig["effective_date"] = spec.get("effective_date")
        orig["phase4b_action"] = "replaced_for_coverage"
        orig["phase4b_correction_category"] = "source_coverage_replacement"
        orig["phase4b_rationale"] = spec["reason"]
        orig["verified_at"] = ts

        replacements_log.append(
            {
                "question_id": target_qid,
                "question_type": orig.get("question_type"),
                "language": orig.get("language"),
                "replacement_reason": spec["reason"],
                "replaced_at": ts,
                "retired_record": retired_copy,
                "replacement_record": copy.deepcopy(orig),
            }
        )
        audit_rows.append(
            {
                "question_id": target_qid,
                "action_type": "replaced_for_coverage",
                "correction_category": "source_coverage_replacement",
                "question_type": orig.get("question_type"),
                "primary_category": orig.get("primary_category"),
                "language": orig.get("language"),
                "issues_targeted": "SOURCE_COVERAGE_AND_REDUNDANCY",
                "before_question": retired_copy.get("question"),
                "after_question": orig.get("question"),
                "before_expected_answer": retired_copy.get("expected_answer"),
                "after_expected_answer": orig.get("expected_answer"),
                "source_url_ids": "|".join(sorted({str(e.get("url_id")) for e in spec["ev"]})),
                "rationale": spec["reason"],
            }
        )

    return replacements_log, audit_rows


def run_phase4b_corrections(eval_root: Path) -> dict[str, Any]:
    """
    Execute Phase 4B factual corrections & source-coverage replacements non-destructively,
    re-run deterministic checks on the entire 500-case pool, and emit Phase 4B artifacts.
    """
    phase4a_path = eval_root / "data/benchmark/corrected_candidates.jsonl"
    approved_path = eval_root / "data/benchmark/approved_sources.jsonl"
    phase4a_summary_path = eval_root / "results/ground_truth_verification_summary.json"

    records = [copy.deepcopy(r) for r in load_jsonl(phase4a_path)]
    approved_sources = load_jsonl(approved_path)
    srcs = _index_sources(approved_sources)
    raw_cache = RawDocumentCache(eval_root)

    phase4a_summary = json.loads(phase4a_summary_path.read_text(encoding="utf-8")) if phase4a_summary_path.exists() else {}

    # Preserve pre-4B counts safely
    before_qtype_counts = Counter(str(r.get("question_type") or "") for r in records)
    before_lang_counts = Counter(str(r.get("language") or "") for r in records)
    before_used_urls = {
        str(ev["url_id"])
        for r in records
        for ev in (
            list(r.get("supporting_evidence") or [])
            + [e for t in (r.get("conversation_turns") or []) for e in (t.get("supporting_evidence") or [])]
        )
        if ev.get("url_id")
    }

    step2_audit = _apply_step2_factual_corrections(records, srcs)
    replacements_log, step3_audit = _apply_step3_coverage_replacements(records, srcs)
    all_audit = step2_audit + step3_audit

    # Re-run full deterministic verification across all 500 records after corrections/replacements
    sem_info_by_qid, near_dup_pairs = analyze_semantic_duplicates_and_difficulty(
        records, leakage_threshold=0.74, reject_threshold=0.92
    )

    status_counts: Counter[str] = Counter()
    issue_counts: Counter[str] = Counter()
    ev_total = 0
    ev_exact = 0
    ev_raw_verified = 0
    remaining_fin_qids: list[str] = []
    remaining_incomp_qids: list[str] = []
    remaining_multidoc_qids: list[str] = []
    remaining_hindi_qids: list[str] = []

    review_ready_path = eval_root / "data/benchmark/review_ready_candidates.jsonl"
    verified_at = utc_now_iso()

    for rec in records:
        qid = str(rec["question_id"])
        lang = str(rec.get("language") or "en")
        q_type = str(rec.get("question_type") or "")
        all_evs = list(rec.get("supporting_evidence") or [])
        for turn in rec.get("conversation_turns") or []:
            all_evs.extend(turn.get("supporting_evidence") or [])

        issues: list[dict[str, Any]] = []
        raw_meta: list[dict[str, Any]] = []
        seen_raw: set[str] = set()
        repaired_any = False

        for ev in all_evs:
            ev_total += 1
            uid = str(ev.get("url_id") or "")
            src = srcs.get(uid)
            if not src:
                issues.append(
                    {"code": "UNRESOLVABLE_SOURCE_ID", "severity": "critical", "detail": f"Missing source {uid}"}
                )
                continue
            if is_exact_evidence_match(str(ev.get("evidence_text") or ""), src):
                ev_exact += 1
            else:
                issues.append(
                    {"code": "NON_EXACT_EVIDENCE", "severity": "major", "detail": f"Excerpt in {uid} not exact verbatim match."}
                )
            if raw_cache.contains_text(src, str(ev.get("evidence_text") or "")):
                ev_raw_verified += 1
            if uid not in seen_raw:
                seen_raw.add(uid)
                raw_meta.append(
                    {
                        "url_id": uid,
                        "source_url": src.get("final_url") or src.get("source_url"),
                        "raw_file_path": src.get("raw_file_path"),
                        "content_type": src.get("content_type"),
                        "phase2_quality_status": src.get("quality_status", "PASS"),
                    }
                )

        if (rec.get("repair_audit") or {}).get("repaired_count", 0) > 0:
            repaired_any = True

        fin_res = check_financial_and_dates(rec, srcs)
        issues.extend(fin_res["issues"])
        issues.extend(check_completeness_and_claims(rec))
        issues.extend(check_specialized_types(rec, srcs))

        sem = sem_info_by_qid[qid]
        rec["semantic_cluster_id"] = sem["semantic_cluster_id"]
        rec["max_similarity_to_other"] = sem["max_similarity_to_other"]
        rec["most_similar_qid"] = sem["most_similar_qid"]
        rec["difficulty_note"] = sem["difficulty_note"]
        rec["computed_deltas"] = fin_res["computed_deltas"]
        rec["fact_check_issues"] = issues
        rec["raw_source_files"] = raw_meta
        rec["verified_at"] = verified_at
        # Strictly reset human_verification_status until real independent reviewer sign-off
        rec["human_verification_status"] = "pending"

        codes = [str(i["code"]) for i in issues]
        for c in codes:
            issue_counts[c] += 1

        if any(c.startswith("FINANCIAL_") or c in {"CRITICAL_FINANCIAL_TENURE_MISMATCH", "NUMBER_IN_SOURCE_NOT_IN_EXCERPT"} for c in codes):
            remaining_fin_qids.append(qid)
        if "INCOMPLETE_REQUIRED_ANSWER_POINTS" in codes or "NON_EXACT_EVIDENCE" in codes:
            remaining_incomp_qids.append(qid)
        if any(c.startswith("MULTIDOC_") for c in codes):
            remaining_multidoc_qids.append(qid)
        if "MULTILINGUAL_HINDI_SCRIPT_DEFICIT" in codes:
            remaining_hindi_qids.append(qid)

        if any(i["severity"] == "critical" for i in issues) or any(
            c in {"NON_EXACT_EVIDENCE", "NUMBER_IN_SOURCE_NOT_IN_EXCERPT", "FINANCIAL_INCREMENTAL_SLAB_OMISSION"} for c in codes
        ):
            auto_stat = "CORRECTION_REQUIRED"
        elif (
            repaired_any
            or bool(issues)
            or bool(fin_res["computed_deltas"])
            or lang in {"hi", "hinglish"}
            or q_type in {"freshness_conflict", "adversarial_prompt_injection", "out_of_scope", "ambiguous_multi_turn"}
            or bool(rec.get("phase4b_action"))
            or bool(sem["difficulty_note"])
        ):
            auto_stat = "NEEDS_REVIEW"
        else:
            auto_stat = "AUTO_PASS"

        rec["automated_verification_status"] = auto_stat
        rec["verification_status"] = auto_stat
        status_counts[auto_stat] += 1

    # Verify invariants: 500 cases, exact same question_type & language quotas
    after_qtype_counts = Counter(str(r.get("question_type") or "") for r in records)
    after_lang_counts = Counter(str(r.get("language") or "") for r in records)
    assert len(records) == 500, f"Expected 500 cases, got {len(records)}"
    assert before_qtype_counts == after_qtype_counts, f"Question type quota changed: {before_qtype_counts} != {after_qtype_counts}"
    assert before_lang_counts == after_lang_counts, f"Language quota changed: {before_lang_counts} != {after_lang_counts}"

    after_used_urls = {
        str(ev["url_id"])
        for r in records
        for ev in (
            list(r.get("supporting_evidence") or [])
            + [e for t in (r.get("conversation_turns") or []) for e in (t.get("supporting_evidence") or [])]
        )
        if ev.get("url_id")
    }
    newly_activated_urls = sorted(after_used_urls - before_used_urls)
    still_unused_urls = sorted(set(srcs.keys()) - after_used_urls)

    # Emit Phase 4B datasets
    write_jsonl(review_ready_path, records)
    write_jsonl(eval_root / "data/benchmark/replacement_candidates.jsonl", replacements_log)

    audit_df = pd.DataFrame(all_audit)
    audit_csv_path = eval_root / "data/benchmark/correction_audit.csv"
    audit_csv_path.parent.mkdir(parents=True, exist_ok=True)
    audit_df.to_csv(audit_csv_path, index=False, encoding="utf-8-sig")

    summary = {
        "phase": "Phase 4B - Ground-Truth Corrections & Coverage Enhancement",
        "generated_at": verified_at,
        "total_cases": len(records),
        "cases_corrected_in_place": len(step2_audit),
        "cases_replaced_for_coverage": len(step3_audit),
        "total_modified_cases": len({r["question_id"] for r in all_audit}),
        "multilingual_corrections": sum(1 for r in step2_audit if r.get("correction_category") == "multilingual_hindi_script_correction"),
        "multi_document_corrections": sum(1 for r in step2_audit if r.get("correction_category") == "multi_doc_evidence_rebalance") + sum(1 for r in step3_audit if r.get("question_type") == "multi_document_retrieval"),
        "automated_status_counts_after_4b": dict(status_counts),
        "evidence_matching_after_4b": {
            "total_evidence_items": ev_total,
            "exact_matches": ev_exact,
            "exact_match_rate": round(ev_exact / ev_total, 4) if ev_total else 1.0,
            "raw_file_verified": ev_raw_verified,
        },
        "remaining_findings_after_4b": {
            "issue_code_counts": dict(issue_counts),
            "remaining_financial_inconsistencies_count": len(remaining_fin_qids),
            "remaining_financial_inconsistency_qids": remaining_fin_qids,
            "remaining_incomplete_answers_count": len(remaining_incomp_qids),
            "remaining_incomplete_answer_qids": remaining_incomp_qids,
            "remaining_multi_doc_issues_count": len(remaining_multidoc_qids),
            "remaining_multi_doc_issue_qids": remaining_multidoc_qids,
            "remaining_hindi_script_deficits_count": len(remaining_hindi_qids),
            "near_exact_semantic_duplicate_pairs": len(near_dup_pairs),
        },
        "source_coverage": {
            "total_approved_sources": len(srcs),
            "used_urls_before_4b": len(before_used_urls),
            "coverage_rate_before_4b": round(len(before_used_urls) / len(srcs), 4),
            "used_urls_after_4b": len(after_used_urls),
            "coverage_rate_after_4b": round(len(after_used_urls) / len(srcs), 4),
            "newly_activated_urls_count": len(newly_activated_urls),
            "newly_activated_urls": newly_activated_urls,
            "still_unused_approved_urls_count": len(still_unused_urls),
            "still_unused_approved_urls": still_unused_urls,
        },
        "quota_verification": {
            "total_preserved_500": len(records) == 500,
            "question_type_quotas_preserved": True,
            "language_quotas_preserved": True,
            "question_type_counts": dict(sorted(after_qtype_counts.items())),
            "language_counts": dict(sorted(after_lang_counts.items())),
        },
        "cases_ready_for_independent_review": len(records),
        "actual_human_approved_count": 0,
        "phase4a_correction_required_before": phase4a_summary.get("cases_requiring_correction", 22),
    }

    summary_path = eval_root / "results/correction_summary.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    LOGGER.info(
        "Phase 4B complete: %d step2 corrections, %d coverage replacements | URLs %d/84 -> %d/84 | remaining fin=%d incomp=%d",
        len(step2_audit),
        len(step3_audit),
        len(before_used_urls),
        len(after_used_urls),
        len(remaining_fin_qids),
        len(remaining_incomp_qids),
    )
    return summary
