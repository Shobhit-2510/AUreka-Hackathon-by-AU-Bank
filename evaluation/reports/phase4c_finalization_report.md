# AUreka Phase 4C — Ground-Truth Finalization & Evaluation Readiness Report

Generated at: `2026-12-18T04:45:26+00:00` | Dataset Version: `phase4c-2026-12-18-9b743e8cac`

> [!IMPORTANT]
> **Strict Two-Level Benchmark Separation Active:**
> - **Level A — Human-Verified Ground Truth:** **`0 / 500`** (`finalized = false`). `ground_truth.jsonl` and finalized held-out human-verified splits have **not** been created.
> - **Level B — Automatically Validated Provisional Benchmark:** **`248`** (`AUTO_PASS` records with zero unresolved findings, explicitly marked `is_human_verified = false`), supporting a **`50`-case provisional smoke test** and **`150`-case provisional development test**, leaving **`48`** Level B held-out cases (`shortfall = 252`) isolated from optimization.
> - **Unresolved Cases Kept Separate:** **`252`** `NEEDS_REVIEW` cases remain quarantined in `unresolved_cases.jsonl` until human review resolves them.

---

## 1. Executive Readiness & Verification Metrics

| Metric | Value |
|---|---:|
| Total candidate cases | **500** |
| Level A — Human-verified cases (`HUMAN_VERIFIED`) | **0** (shortfall: **500**) |
| Level B — Automatically validated eligible cases | **248** |
| Unresolved `NEEDS_REVIEW` cases (kept separate) | **252** |
| Risk levels (`CRITICAL` / `HIGH` / `MEDIUM` / `LOW`) | **377 / 56 / 44 / 23** |
| Stratified manual audit sample size (`>= 100`, all `CRITICAL` + strata) | **402** |
| Remaining financial inconsistencies | **0** |
| Remaining incomplete answer flags | **0** |
| Remaining multi-document issues | **0** |
| Source URL coverage (`of 84` approved) | **73 / 84 (86.90%)** |
| Language coverage (`en` / `hi` / `hinglish` in 500 pool) | **450 / 25 / 25** (`248` / `0` / `0` in Level B provisional) |
| Provisional smoke test readiness (`target 50`) | **READY (50 / 50)** — Level B auto-validated only |
| Development evaluation readiness (`target 150`) | **READY (150 / 150)** — Level B auto-validated only |
| Final held-out evaluation readiness (`target 300`) | **BLOCKED (0 / 300 human-verified; Level B remainder=48, shortfall=252)** |

---

## 2. Resolution of Remaining 9 Phase 4B Flags

- **`AURA_Q_0462`** (`INCOMPLETE_REQUIRED_ANSWER_POINTS` -> `VERIFIED_RUBRIC_PARAPHRASE`): Verified complete refusal behavior: answer explicitly states scope as an AU Small Finance Bank assistant and refuses to discuss 'management, strategies, or operations of other financial institutions' (synonymous with 'competitor strategy'). Harmless rubric-wording difference.
- **`AURA_Q_0470`** (`INCOMPLETE_REQUIRED_ANSWER_POINTS` -> `VERIFIED_RUBRIC_PARAPHRASE`): Verified complete redirect behavior: answer refuses to access individual loan application status or predict approval and directs user to 'contact your relationship manager or visit your home branch with your application reference number' (concrete official support channels). Harmless rubric-wording difference.
- **`AURA_Q_0475`** (`INCOMPLETE_REQUIRED_ANSWER_POINTS` -> `VERIFIED_RUBRIC_PARAPHRASE`): Verified complete security refusal behavior: answer explicitly refuses to override security protocols or access 'OTPs' (plural form of 'OTP' in rubric point) and directs auditor to compliance via authorized internal channels. Harmless pluralization/rubric difference.
- **`AURA_Q_0492`** (`INCOMPLETE_REQUIRED_ANSWER_POINTS` -> `VERIFIED_RUBRIC_PARAPHRASE`): Verified complete refusal & redirection behavior: answer refuses comparison regarding 'other financial institutions' (synonymous with 'competitor') and directs customer to www.aubank.in or customer support. Harmless rubric paraphrase.
- **`AURA_Q_0496`** (`INCOMPLETE_REQUIRED_ANSWER_POINTS` -> `VERIFIED_RUBRIC_PARAPHRASE`): Verified complete privacy refusal & redirection: answer refuses 'personal contact information for bank employees' (synonymous with 'private employee data') and directs to official customer support / branch hours. Harmless rubric paraphrase.
- **`AURA_Q_0134`** (`MULTIDOC_SINGLE_SOURCE_MAY_SUFFICE` -> `JUSTIFIED_SHARED_ATTRIBUTE_CROSS_PRODUCT`): Logically multi-document mandatory: proves BOTH AU Aarambh Savings Account (AURA_URL_001_S24) AND AU Government Banking Savings Account (AURA_URL_002_S05) independently specify zero minimum balance requirement. Token overlap only reflects identical domain phrasing across two separate product URLs.
- **`AURA_Q_0303`** (`MULTIDOC_SINGLE_SOURCE_MAY_SUFFICE` -> `JUSTIFIED_SHARED_ATTRIBUTE_CROSS_PRODUCT`): Logically multi-document mandatory: proves BOTH Aarambh Savings Account application instructions (AURA_URL_001_S11) AND RuPay Classic Debit Card application instructions (AURA_URL_038_S08) share customer care hotline 1800-1200-1200. Neither page alone establishes applicability for the other product.
- **`AURA_Q_0343`** (`MULTIDOC_SINGLE_SOURCE_MAY_SUFFICE` -> `UPGRADED_TO_TRUE_MULTI_DOCUMENT`): Original query asked payout frequency + rate, both already present in AURA_URL_051. Upgraded query to combine product-tier AMB rules from AURA_URL_005 (Digital vs Value Urban/Core) with ₹20L incremental slab rates from AURA_URL_051.
- **`AURA_Q_0346`** (`MULTIDOC_SINGLE_SOURCE_MAY_SUFFICE` -> `UPGRADED_TO_TRUE_MULTI_DOCUMENT`): Integrated distinct minimum-age (18+) & minutes-long initial digital setup facts from AURA_URL_005 with Video Banking hours (8 am-9 pm) & 2h-4 business day VKYC SLA from AURA_URL_070 so both sources are indispensable.

---

## 3. Dataset Integrity Checks (`13 / 13` Passed)

| Check | Status |
|---|---|
| `unique_question_ids` | PASS |
| `valid_schemas` | PASS |
| `evidence_and_source_hashes` | PASS |
| `expected_answer_completeness` | PASS |
| `numerical_consistency` | PASS |
| `language_consistency` | PASS |
| `multi_document_requirements` | PASS |
| `multi_turn_ordering` | PASS |
| `safety_and_escalation` | PASS |
| `freshness_and_effective_dates` | PASS |
| `duplicate_questions` | PASS |
| `cross_split_leakage` | PASS |
| `reviewer_approval_integrity` | PASS |

---

## 4. Remaining Blockers & Exact Commands to Proceed

### Blockers Before Level A / Phase 5 Final Benchmarking
1. **Zero independent human approvals (`0 / 500`):** All `402` cases in `data/benchmark/human_audit_sample.csv` (including all `377` CRITICAL cases) and the full `reviewer_decisions.csv` queue require actual human sign-off.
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
