# AUra Evaluation Pipeline — Phases 1, 2, 3 & 4

Independent evaluation pipeline for **AUreka** (AU Bank AI Discovery Assistant).  
This module discovers, validates, categorises, and selects **100 authorised AU Bank URLs** (Phase 1), extracts and validates clean raw & structured banking content (Phase 2), generates a **500-case Gemini candidate benchmark** (Phase 3), and performs **automated ground-truth verification, evidence repair, financial/claim validation, source-coverage audit, and leakage-safe split planning** (Phase 4) — without modifying `frontend/`, `backend/`, `eval/`, or the production RAG pipeline.

## Folder Structure

```text
evaluation/
├── ingestion/                     # Phase 1 & Phase 2 modules (discover, crawl, parse, clean, validate)
├── benchmark/                     # Phase 3 modules (Gemini client, source prep, generators, dedup, validator)
├── verification/                  # Phase 4 modules (evidence repair, fact/claim checks, coverage, splits)
│   ├── evidence_repair.py         # Deterministic verbatim excerpt & table/PDF page repair + raw HTML/PDF check
│   ├── fact_checker.py            # Financial/tenure/incremental slab, multi-doc, multi-turn, i18n & safety checks
│   ├── verify_benchmark.py        # Non-destructive audit trail writer (corrected_candidates, review queue)
│   └── coverage_and_splits.py     # 100-URL coverage gap audit, stratified leakage-safe split plan & report
├── config/
│   ├── settings.yaml              # Phase 1 settings
│   ├── categories.yaml            # Phase 1 category quotas
│   ├── extraction.yaml            # Phase 2 extraction settings
│   ├── benchmark.yaml             # Phase 3 500-case quotas, Gemini budgets & official criteria mapping
│   ├── verification.yaml          # Phase 4 verification thresholds & split targets
│   └── prompts/                   # Phase 3 structured prompt templates
├── data/
│   ├── urls/                      # Phase 1 CSVs (including selected_100_urls.csv)
│   ├── raw/                       # Phase 2 downloaded HTML (84) & PDF (16) documents + manifest
│   ├── processed/                 # Phase 2 page_content.jsonl, metadata.jsonl & content_quality.csv
│   └── benchmark/                 # Phase 3 candidates + Phase 4 corrected_candidates, verification_results & queue
├── logs/
│   ├── extraction.log
│   ├── content_extraction.log
│   ├── benchmark_generation.log
│   └── ground_truth_verification.log
├── reports/
│   └── ground_truth_review.md     # Phase 4 human-readable verification & coverage review report
├── results/
│   ├── url_selection_summary.json
│   ├── content_extraction_summary.json
│   ├── benchmark_summary.json
│   ├── criteria_coverage.csv
│   ├── ground_truth_verification_summary.json
│   ├── source_coverage_analysis.csv
│   ├── dataset_split_plan.json
│   ├── correction_summary.json      # Phase 4B corrections & source coverage deltas
│   ├── human_review_summary.json    # Live independent human review progress summary
│   ├── risk_assessment_summary.json # Phase 4C content-aware risk levels & >=100 audit sample stats
│   ├── evaluation_readiness_summary.json # Level A vs Level B provisional readiness & 13 integrity checks
│   └── dataset_manifest.json        # Reproducible version & SHA-256 checksums for all Phase 4C deliverables
├── review/                        # Phase 4B/4C modules (corrections, store, UI, risk, readiness, integrity)
│   ├── correction_engine.py       # Targeted factual/Hindi/qualifier corrections & high-value replacements
│   ├── review_store.py            # Persistent reviewer decisions with SHA-256 post-edit invalidation
│   └── review_app.py              # Standalone local Streamlit reviewer workbench
│   ├── finalize_ground_truth.py   # Human-verified 50/150/300 stratified leakage-free release gate
│   ├── risk_classifier.py         # Step 3 flag adjudication, CRITICAL/HIGH/MEDIUM/LOW classification & sample
│   ├── integrity_checks.py        # 13-point schema, evidence, numeric, i18n, leakage & approval checks
│   └── readiness_pipeline.py      # Level B provisional vs unresolved split generator & manifest exporter
├── integration/                   # Phase 5 RAG backend integration & provisional response collection
│   ├── discover_backend.py        # Inspects backend/, frontend/, eval/ & live port status
│   ├── api_client.py              # Async httpx client with timeouts, retries, rate limits, streaming & redaction
│   ├── request_builder.py         # Payload builder (never leaks expected answers) + production host guard
│   ├── response_parser.py         # Normalizer matching frontend contract + SSE/NDJSON streaming support
│   ├── session_manager.py         # Isolated per-case session IDs & ordered multi-turn continuity
│   ├── checkpoint_manager.py      # Manifest SHA-256 verification, held-out/unresolved guard & pilot reuse
│   ├── response_collector.py      # Collects smoke pilot/full responses, summaries & phase5_integration_report.md
│   └── schemas.py                 # Strict Pydantic response, citation, turn & discovery schemas
├── tests/
│   ├── test_phase4b.py            # Phase 4B unit & integration test suite
│   ├── test_phase4c.py            # Phase 4C risk, readiness, integrity & split leakage test suite
│   └── test_phase5.py             # Phase 5 request, citation, timeout, retry, session, guard & checkpoint tests
├── run_url_extraction.py          # Phase 1 entry point
├── run_content_extraction.py      # Phase 2 entry point
├── run_benchmark.py               # Phase 3 entry point (--sample 20, --target 500, --prepare-only, --validate-only)
├── run_verification.py            # Phase 4A entry point (automated audit + --apply-human-approvals gate)
├── run_review.py                  # Phase 4B/4C entry point (--prepare, --phase4c, --status, --launch-ui, --finalize)
├── run_integration.py             # Phase 5 entry point (--discover, --check-connection, --dataset, --resume)
├── requirements.txt               # Phase 1-5 Python dependencies (includes streamlit, pytest & httpx)
├── .env.example                   # Safe template for GEMINI_API_KEY, GEMINI_MODEL & permission flag
├── .gitignore
└── README.md
```

## Installation & Execution

**Python requirement:** `google-genai >= 3.8.0` requires **Python >= 3.11**.

```bash
cd evaluation
pip install -r requirements.txt

# Phase 1: URL selection (100 URLs)
python run_url_extraction.py

# Phase 2: Content extraction & validation
python run_content_extraction.py --sample 10
python run_content_extraction.py

# Phase 3: Prepare approved sources & run Gemini benchmark generation
# First configure evaluation/.env (copy from .env.example):
#   GEMINI_API_KEY=...
#   GEMINI_MODEL=gemini-4-hydrogen
#   EXTERNAL_API_PERMISSION_CONFIRMED=true
python run_benchmark.py --prepare-only
python run_benchmark.py --sample 20
python run_benchmark.py --target 500

# Phase 4A: Automated ground-truth verification, evidence repair & manual review queue
python run_verification.py

# Phase 4B: Apply automated factual/Hindi/coverage corrections & prepare local review interface
python run_review.py --prepare
python run_review.py --launch-ui --port 8502
# Or directly:
# streamlit run review/review_app.py --server.port 8502 --server.headless true

# Phase 4C: Classify risk levels, generate >=100 manual audit sample, provisional splits & 13 integrity checks
python run_review.py --phase4c

# Unit & integration tests (Phase 4B + Phase 4C + Phase 5):
pytest tests/ -v

# Finalization gate (only emits ground_truth.jsonl + 50/150/300 splits after actual human approvals):
python run_review.py --finalize

# Phase 5: Discover backend contract, verify connectivity & collect provisional smoke responses
python run_integration.py --discover
python run_integration.py --check-connection
python run_integration.py --dataset smoke --sample 5
python run_integration.py --dataset smoke --limit 50
python run_integration.py --dataset smoke --resume
# Provisional development split (150 cases — run only after smoke report review):
python run_integration.py --dataset development --limit 150
```

## Guardrails & Scope

- **Preflight Gate:** `gemini_client.py` refuses external API calls if `GEMINI_API_KEY` is missing, `EXTERNAL_API_PERMISSION_CONFIRMED` is not `true`, or `GEMINI_MODEL` is unavailable / deprecated (`1.5`/`2.0`/`2.5`).
- **Non-Destructive Verification:** Original Phase 3 candidates (`candidate_ground_truth.jsonl`) and Phase 1/2 extracted sources are never modified; repairs live separately in `corrected_candidates.jsonl` with itemized audit trails.
- **Human Approval Gate:** Automated verification never marks cases `HUMAN_VERIFIED`; `ground_truth.jsonl` and finalized dataset splits are emitted only after independent reviewer sign-offs are recorded via `--apply-human-approvals`.
- **Scope Boundary:** Stops after automated ground-truth verification and manual review queue preparation (does not query the production chatbot or run Ragas/DeepEval scoring).
