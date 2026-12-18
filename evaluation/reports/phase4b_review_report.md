# AUreka Phase 4B — Ground-Truth Corrections & Independent Review Report

Generated at: `2026-12-17T17:34:20+00:00`

> [!IMPORTANT]
> **Independent Human Verification Gate:** `human_approved_cases = 0 / 500`. Automated fixes and source-coverage replacements improve dataset factual accuracy and topic breadth, while final `ground_truth.jsonl` and split generation (`50 smoke / 150 development / 300 held_out`) remain strictly blocked until an independent reviewer approves records via the Streamlit Review Workbench or `reviewer_decisions.csv`.

---

## 1. Phase 4B Corrections & Coverage Summary

| Metric | Phase 4A Before | Phase 4B After |
|---|---:|---:|
| Total test cases | 500 | **500** |
| Cases corrected in-place (factual / Hindi / qualifiers / points) | — | **32** |
| Cases replaced 1-for-1 for source coverage & deduplication | — | **19** |
| Automated `AUTO_PASS` | 250 | **247** |
| Automated `NEEDS_REVIEW` | 228 | **253** |
| Automated `CORRECTION_REQUIRED` | 22 | **0** |
| Evidence exact match rate (incl. turns) | 783 / 783 (100.00%) | **840 / 840 (100.00%)** |
| Raw HTML / PDF verified items | 783 / 783 | **840 / 840** |
| Financial / numerical inconsistency cases | 16 | **0** |
| Incomplete `required_answer_points` cases | 36 | **5** |
| Multilingual Hindi script deficits | 6 | **0** |
| Questionable multi-document single-source flags | 9 | **4** |
| Unique approved sources represented (`out of 84`) | **54 / 84 (64.29%)** | **73 / 84 (86.90%)** |
| Independent `HUMAN_VERIFIED` cases | 0 | **0** |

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
6. **Multi-Document Rebalancing & High-Value Source Replacements (`2` rebalanced + `19` replaced 1-for-1):**
   - Rebalanced genuine multi-doc cases `AURA_Q_0155` and `AURA_Q_0305`.
   - Replaced `19` redundant/near-duplicate or boilerplate cases while preserving **100% identical** `question_type` and `language` counts at `500` total cases.

---

## 3. Source Coverage Expansion (`54 -> 73 / 84` Approved URLs)

- **Newly Activated URLs (`19`):** `AURA_URL_006, AURA_URL_007, AURA_URL_010, AURA_URL_022, AURA_URL_024, AURA_URL_029, AURA_URL_030, AURA_URL_046, AURA_URL_049, AURA_URL_073, AURA_URL_074, AURA_URL_079, AURA_URL_084, AURA_URL_089, AURA_URL_090, AURA_URL_092, AURA_URL_095, AURA_URL_099, AURA_URL_100`
- **Topics Now Covered:** Instant Personal Loan (`AURA_URL_049`), Credit Card Fuel Fair Usage Fees PDF (`AURA_URL_029`), Xpress Loan (`AURA_URL_030`), Government Schemes PMAY-U 2.0 / AIF / PM-KUSUM (`AURA_URL_073`), Insurance Commission Disclosures (`AURA_URL_100`) & Card Insurance T&Cs (`AURA_URL_099`), AU Platinum World (`AURA_URL_006`), AU Platinum Savings (`AURA_URL_010`), AU Eternity Salary (`AURA_URL_007`), Enterprise Salary Welcome T&Cs (`AURA_URL_074`), Overdraft Against FD (`AURA_URL_022`), Planet First Green FD (`AURA_URL_024`), Recurring E-Mandate T&Cs (`AURA_URL_089`), UPI T&Cs (`AURA_URL_090`), Regulatory Disclosures (`AURA_URL_092`), Home Construction Loan (`AURA_URL_046`), Loan Servicing & Toll-Free Escalation (`AURA_URL_079`), Send Money to Canada FAQ (`AURA_URL_084`), and NRI Banking (`AURA_URL_095`).
- **Remaining Deliberately Unforced Approved URLs (`11`):** `AURA_URL_009, AURA_URL_016, AURA_URL_031, AURA_URL_032, AURA_URL_047, AURA_URL_048, AURA_URL_083, AURA_URL_085, AURA_URL_086, AURA_URL_091, AURA_URL_096`

---

## 4. Remaining Open Automated Flags

- **Remaining Financial Inconsistencies (`0`):** `None`
- **Remaining Incomplete `required_answer_points` (`5`):** `AURA_Q_0462, AURA_Q_0470, AURA_Q_0475, AURA_Q_0492, AURA_Q_0496`
- **Remaining Multi-Doc Single-Source Review Flags (`4`):** `AURA_Q_0134, AURA_Q_0303, AURA_Q_0343, AURA_Q_0346`
- **Remaining Hindi Script Deficits:** `0`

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
