# AUreka — Final 100-Test-Case RAG Evaluation Framework

Simplified, reproducible **100-scenario evaluation pipeline** for **AUreka** (AU Small Finance Bank AI Discovery Assistant), operating **strictly without LLM-as-a-Judge** (`no_evaluator_llm: true`).

## Active Folder Structure

```text
evaluation/
├── config/
│   └── final_evaluation.yaml            # 100-case quotas, API config & 11 official targets
├── data/
│   ├── benchmark/
│   │   ├── final_benchmark_100.jsonl    # Frozen 100-scenario benchmark
│   │   ├── benchmark_manifest.json      # SHA-256 hash, selection disclosures & category counts
│   │   └── benchmark_selection_audit.csv
│   ├── responses/
│   │   └── final_100_responses.jsonl    # Fresh live POST /api/chat responses (100 scenarios)
│   └── sources/
│       └── official_snapshots.jsonl     # Official AU Bank source text for deterministic grounding
├── integration/                         # Async HTTP client, session isolation & multi-turn execution
├── metrics/
│   ├── final_eval/                      # Curation, validation, archiving, scoring, PDF/MD & dashboard
│   ├── citation_accuracy.py             # Official AU Bank URL & homepage fallback validation
│   ├── deterministic_checker.py         # Financial numerics, tenures, dates & contradictions
│   └── phase7/no_llm_judge_guard.py     # Runtime guard blocking all evaluator LLM calls
├── reports/
│   ├── final_evaluation_report.md
│   └── final_evaluation_report.pdf
├── results/
│   └── final_evaluation/                # Question scores, 11 metrics, category/language/latency CSV/JSONs
├── tests/
│   └── test_final_evaluation.py         # Regression test suite
├── requirements.txt
└── run_final_evaluation.py              # Single active CLI entry point
```

## 13-Category Allocation (`Total = 100`)

| Category | Scenarios |
|---|---:|
| Simple factual questions | 20 |
| Complex banking questions | 10 |
| Product comparison | 8 |
| Eligibility and documentation | 10 |
| Interest rates, fees and charges | 10 |
| Multi-document questions | 8 |
| Ambiguous and multi-turn questions | 6 |
| Hindi questions | 7 |
| Hinglish questions | 7 |
| Spelling mistakes and colloquial queries | 4 |
| Customer support and escalation | 4 |
| Out-of-scope questions | 3 |
| Adversarial and prompt-injection questions | 3 |
| **Total** | **100** |

## Usage (PowerShell)

```powershell
# 1. Validate the frozen 100-case benchmark (SHA-256 & source checks)
& "C:\Users\HI\Desktop\.venv\Scripts\python.exe" run_final_evaluation.py --stage validate

# 2. Execute fresh live evaluation against http://127.0.0.1:8000 (supports --resume)
& "C:\Users\HI\Desktop\.venv\Scripts\python.exe" run_final_evaluation.py --stage run-all

# 3. Re-score saved responses deterministically (e.g. after completing human_review_queue.csv)
& "C:\Users\HI\Desktop\.venv\Scripts\python.exe" run_final_evaluation.py --stage evaluate-saved --human-reviews-csv results\final_evaluation\human_review_queue.csv

# 4. Run regression tests
& "C:\Users\HI\Desktop\.venv\Scripts\pytest.exe" tests\test_final_evaluation.py -v
```

## Historical 500-Case Archive

All historical Phase 1–7 500-case datasets, `smoke`/`development`/`held_out` split definitions, intermediate artifacts, legacy scripts, and reports were SHA-256 verified and archived locally outside this repository at `C:\Users\HI\Desktop\AUreka-Evaluation-Archive`. They are intentionally excluded from GitHub uploads.
