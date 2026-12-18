# AUreka Phase 4 — Ground-Truth Verification Review Report

Generated at: `2026-12-17T17:15:47+00:00`

> [!IMPORTANT]
> **Human Approval Gate Active:** Automated checks cannot grant `HUMAN_VERIFIED` status. Currently **`0` of `500`** cases are human-verified. Therefore, final `ground_truth.jsonl` and finalized `smoke` / `development` / `held_out` dataset splits have **not** been emitted yet (`final_splits_created = false`).

---

## 1. Executive Verification Summary

| Metric | Count / Value |
|---|---:|
| Total reviewed candidate cases | **500** |
| Automated `AUTO_PASS` | **250** |
| Automated `NEEDS_REVIEW` | **228** |
| Automated `CORRECTION_REQUIRED` | **22** |
| Automated `REJECTED` | **0** |
| Independent `HUMAN_VERIFIED` | **0** |
| Pending manual review (`non-REJECTED`) | **500** |
| Top-level exact evidence match rate **before** repair (Phase 3 baseline) | **554 / 657 (84.32%)** |
| Top-level exact match rate **before** repair (with pipe-delimited table rows) | **563 / 657 (85.69%)** |
| Top-level exact evidence match rate **after** repair | **657 / 657 (100.00%)** |
| Combined (top-level + conversation turn) exact rate **before** -> **after** | **669/783 (85.44%) -> 783/783 (100.00%)** |
| Evidence items repaired deterministically (copied safely to `corrected_candidates.jsonl`) | **114** |
| Evidence items cross-verified in raw downloaded HTML / PDF files | **783 / 783** |
| Financial / numerical inconsistency cases | **16** |
| Remaining unsupported / incomplete claim cases | **36** |
| Near-exact semantic duplicate pairs (`>= 0.92`) | **0** |

---

## 2. Evidence Repair Audit (Preserving Original Candidates)

Original Phase 3 records in `evaluation/data/benchmark/candidate_ground_truth.jsonl` remain **completely unmodified**. All repaired excerpts, resolved table IDs, and PDF page synchronizations are saved separately in `evaluation/data/benchmark/corrected_candidates.jsonl`.

| Repair Method Applied | Items Repaired |
|---|---:|
| `section_line_window_slice` | 83 |
| `ellipsis_contiguous_slice` | 16 |
| `table_row_repaired` | 12 |
| `ellipsis_primary_clause_slice` | 3 |

---

## 3. Factual, Financial, Multi-Doc, Multi-Turn & Safety Findings

| Automated Issue Code | Triggered Cases |
|---|---:|
| `INCOMPLETE_REQUIRED_ANSWER_POINTS` | 36 |
| `FINANCIAL_INCREMENTAL_SLAB_OMISSION` | 11 |
| `MULTIDOC_SINGLE_SOURCE_MAY_SUFFICE` | 9 |
| `MULTILINGUAL_HINDI_SCRIPT_DEFICIT` | 6 |
| `NUMBER_IN_SOURCE_NOT_IN_EXCERPT` | 4 |
| `OMITTED_EVIDENCE_QUALIFIER` | 3 |
| `CRITICAL_FINANCIAL_TENURE_MISMATCH` | 1 |

### Representative `CORRECTION_REQUIRED` Cases (Up to 12)
- **`AURA_Q_0042`** (`simple_factual`, `interest_rates`): `FINANCIAL_INCREMENTAL_SLAB_OMISSION` — Cites AU Savings interest slab rate (AURA_URL_051) without stating that AU Bank calculates savings interest on incremental balance slabs rather than a flat rate on the entire balance.
- **`AURA_Q_0141`** (`product_comparison`, `fixed_and_recurring_deposits`): `NUMBER_IN_SOURCE_NOT_IN_EXCERPT` — Answer cites source numbers missing from selected evidence_text excerpt: ['1000']
- **`AURA_Q_0175`** (`product_comparison`, `interest_rates`): `CRITICAL_FINANCIAL_TENURE_MISMATCH` — Question asks for '4-year' (48 months), but answer states tenure band ['36 months 1 day to 45 months'] which excludes 48 months.
- **`AURA_Q_0212`** (`interest_rates_charges`, `interest_rates`): `FINANCIAL_INCREMENTAL_SLAB_OMISSION` — Cites AU Savings interest slab rate (AURA_URL_051) without stating that AU Bank calculates savings interest on incremental balance slabs rather than a flat rate on the entire balance.
- **`AURA_Q_0214`** (`interest_rates_charges`, `interest_rates`): `FINANCIAL_INCREMENTAL_SLAB_OMISSION` — Cites AU Savings interest slab rate (AURA_URL_051) without stating that AU Bank calculates savings interest on incremental balance slabs rather than a flat rate on the entire balance.
- **`AURA_Q_0215`** (`interest_rates_charges`, `interest_rates`): `FINANCIAL_INCREMENTAL_SLAB_OMISSION` — Cites AU Savings interest slab rate (AURA_URL_051) without stating that AU Bank calculates savings interest on incremental balance slabs rather than a flat rate on the entire balance.
- **`AURA_Q_0221`** (`interest_rates_charges`, `interest_rates`): `NUMBER_IN_SOURCE_NOT_IN_EXCERPT` — Answer cites source numbers missing from selected evidence_text excerpt: ['25', '35']
- **`AURA_Q_0301`** (`multi_document_retrieval`, `savings_accounts`): `NUMBER_IN_SOURCE_NOT_IN_EXCERPT` — Answer cites source numbers missing from selected evidence_text excerpt: ['1200', '1800']
- **`AURA_Q_0309`** (`multi_document_retrieval`, `fixed_and_recurring_deposits`): `NUMBER_IN_SOURCE_NOT_IN_EXCERPT` — Answer cites source numbers missing from selected evidence_text excerpt: ['5000']
- **`AURA_Q_0314`** (`multi_document_retrieval`, `savings_accounts`): `FINANCIAL_INCREMENTAL_SLAB_OMISSION` — Cites AU Savings interest slab rate (AURA_URL_051) without stating that AU Bank calculates savings interest on incremental balance slabs rather than a flat rate on the entire balance.
- **`AURA_Q_0315`** (`multi_document_retrieval`, `savings_accounts`): `FINANCIAL_INCREMENTAL_SLAB_OMISSION` — Cites AU Savings interest slab rate (AURA_URL_051) without stating that AU Bank calculates savings interest on incremental balance slabs rather than a flat rate on the entire balance.
- **`AURA_Q_0336`** (`multi_document_retrieval`, `savings_accounts`): `FINANCIAL_INCREMENTAL_SLAB_OMISSION` — Cites AU Savings interest slab rate (AURA_URL_051) without stating that AU Bank calculates savings interest on incremental balance slabs rather than a flat rate on the entire balance.

### `REJECTED` Cases (Up to 15)
- None.

---

## 4. Source Coverage Gap Analysis (100 Selected URLs)

- **Used in active candidate benchmark:** `54` approved sources
- **Unused approved (`PASS`) sources:** `30` approved sources
- **Excluded in Phase 2 (`NEEDS_REVIEW` / `FAILED`):** `16` sources (`15 NEEDS_REVIEW` + `1 FAILED` scanned PDF `AURA_URL_058`)

### Unused Approved Sources by Category
| Category | Unused Approved Count |
|---|---:|
| `credit_cards` | 4 |
| `faqs` | 4 |
| `loans` | 4 |
| `policies_and_regulatory_disclosures` | 4 |
| `savings_accounts` | 4 |
| `digital_banking_and_upi` | 2 |
| `fixed_and_recurring_deposits` | 2 |
| `insurance_and_investments` | 2 |
| `nri_banking` | 2 |
| `current_and_salary_accounts` | 1 |
| `customer_support_and_grievances` | 1 |

### High-Signal Unused Approved Sources Recommended for Next Expansion Batch
| `url_id` | Category | Words | Tables | Financial Signals | Page Title |
|---|---|---:|---:|---:|---|
| `AURA_URL_073` | `digital_banking_and_upi` | 2939 | 0 | 96 | Government Schemes & Subsidies for Businesses in India | AU Small Fina |
| `AURA_URL_029` | `credit_cards` | 887 | 11 | 70 | Standalone Document Transportation Fees (PDF) |
| `AURA_URL_100` | `insurance_and_investments` | 459 | 2 | 31 | Insurance Commission Disclosures | AU Small Finance Bank |
| `AURA_URL_074` | `digital_banking_and_upi` | 1144 | 0 | 26 | AU Salary Value & Platinum - Terms & Conditions | AU Small Finance Ban |
| `AURA_URL_006` | `savings_accounts` | 1549 | 0 | 22 | AU Platinum World Program - Family Banking | AU Small Finance Bank |
| `AURA_URL_007` | `savings_accounts` | 1165 | 0 | 18 | AU Eternity Salary Account | Premium Salary Account Online |
| `AURA_URL_010` | `savings_accounts` | 1803 | 0 | 14 | AU Platinum Savings Account Online - Premium Banking | AU Small Financ |
| `AURA_URL_049` | `loans` | 1778 | 0 | 14 | Apply for Instant Personal Loan Online upto 15 lakh | AU Small Finance |
| `AURA_URL_022` | `fixed_and_recurring_deposits` | 596 | 0 | 11 | Fixed Deposit Overdraft Account | AU Small Finance Bank |
| `AURA_URL_009` | `savings_accounts` | 713 | 0 | 10 | Open NRI Savings Account Online in India AU Small Finance Bank |
| `AURA_URL_024` | `fixed_and_recurring_deposits` | 810 | 1 | 9 | Planet First - AU Green Fixed Deposit | AU Small Finance Bank |
| `AURA_URL_046` | `loans` | 1385 | 0 | 9 | Home Construction Loan - Build Your Dream Home | AU Small Finance Bank |

See full 100-row breakdown in `evaluation/results/source_coverage_analysis.csv`.

---

## 5. Stratified Leakage-Safe Split Proposal (`50 / 150 / 300`)

- **Requested targets:** Smoke `50` | Development `150` | Held-out `300` (Total `500`)
- **Currently eligible (`HUMAN_VERIFIED`):** **`0`** (Shortfall: **`500`** total — `50` smoke, `150` dev, `300` held-out)
- **Active non-rejected candidate pool:** `500` across `494` atomic leakage clusters (`5` multi-case clusters keeping paraphrases and Hindi/Hinglish variants together)
- **Cross-split leakage check:** `cross_split_semantic_clusters = 0`, `cross_split_parent_question_links = 0` (`leakage_free = True`)

| Split | Target (Full 500) | Proposed Count (Active Pool) | Currently `HUMAN_VERIFIED` | Shortfall |
|---|---:|---:|---:|---:|
| `smoke` | 50 | 50 | 0 | 50 |
| `development` | 150 | 150 | 0 | 150 |
| `held_out` | 300 | 300 | 0 | 300 |

---

## 6. Independent Human Verification Instructions

1. Open `evaluation/data/benchmark/manual_review_queue.csv` (sorted highest risk/financial/regulatory/correction priority first).
2. Inspect each candidate against its cited `source_urls`, `raw_source_files` (HTML/PDF in `evaluation/data/raw/`), and `pdf_page_numbers`.
3. Fill in `human_decision` (`HUMAN_VERIFIED` or `REJECTED`), `reviewer_name`, `reviewed_at`, and `reviewer_notes`.
4. After independent human sign-offs reach required thresholds, apply them cleanly with:
   ```bash
   python run_verification.py --apply-human-approvals data/benchmark/manual_review_queue.csv
   ```
   which emits `data/benchmark/ground_truth.jsonl` and finalized stratified splits ONLY for `HUMAN_VERIFIED` records.
