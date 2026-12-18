"""Unit & integration tests for Phase 4C flag resolution, risk classification, splits, manifest & integrity."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

EVAL_ROOT = Path(__file__).resolve().parents[1]
if str(EVAL_ROOT) not in sys.path:
    sys.path.insert(0, str(EVAL_ROOT))

from review.risk_classifier import classify_case_risk


def test_content_aware_risk_classification() -> None:
    """Risk classifier must inspect actual question + answer content, not merely primary_category."""
    # Rate inside 'faqs' primary_category must still classify CRITICAL
    rate_faq = {
        "question_id": "AURA_Q_9901",
        "question": "What interest rate applies to senior citizen deposits?",
        "expected_answer": "Up to 8.10% p.a. applies on standard FDs.",
        "primary_category": "faqs",
        "question_type": "simple_factual",
        "language": "en",
        "supporting_evidence": [{"url_id": "AURA_URL_017"}],
        "conversation_turns": [],
    }
    rl1, reasons1 = classify_case_risk(rate_faq)
    assert rl1 == "CRITICAL"
    assert "critical:interest_rates" in reasons1

    # Product comparison without financial rates/charges/eligibility/limits -> HIGH
    comp_rec = {
        "question_id": "AURA_Q_9902",
        "question": "How do Card A and Card B compare in lounge lifestyle features?",
        "expected_answer": "Card A offers domestic lounge access while Card B emphasizes hotel vouchers.",
        "primary_category": "credit_cards",
        "question_type": "product_comparison",
        "language": "en",
        "supporting_evidence": [{"url_id": "AURA_URL_010"}, {"url_id": "AURA_URL_007"}],
        "conversation_turns": [],
    }
    rl2, _ = classify_case_risk(comp_rec)
    assert rl2 == "HIGH"

    # Digital banking procedure without rates/fees/limits/eligibility -> MEDIUM
    proc_rec = {
        "question_id": "AURA_Q_9903",
        "question": "How do I download my statement using AU 0101 mobile banking?",
        "expected_answer": "Open AU 0101 App, go to statements section, and tap download.",
        "primary_category": "digital_banking_and_upi",
        "question_type": "simple_factual",
        "language": "en",
        "supporting_evidence": [{"url_id": "AURA_URL_070"}],
        "conversation_turns": [],
    }
    rl3, _ = classify_case_risk(proc_rec)
    assert rl3 == "MEDIUM"

    # General informational FAQ -> LOW
    faq_rec = {
        "question_id": "AURA_Q_9904",
        "question": "What does BSBDA stand for in Indian banking?",
        "expected_answer": "BSBDA stands for Basic Savings Bank Deposit Account.",
        "primary_category": "savings_accounts",
        "question_type": "simple_factual",
        "language": "en",
        "supporting_evidence": [{"url_id": "AURA_URL_003"}],
        "conversation_turns": [],
    }
    rl4, _ = classify_case_risk(faq_rec)
    assert rl4 == "LOW"


def test_real_phase4c_deliverables_and_gates() -> None:
    """Validate all generated Phase 4C files, hashes, integrity suite, splits & human-gate invariants."""
    manifest_p = EVAL_ROOT / "results/dataset_manifest.json"
    readiness_p = EVAL_ROOT / "results/evaluation_readiness_summary.json"
    risk_p = EVAL_ROOT / "results/risk_assessment_summary.json"
    if not manifest_p.exists():
        pytest.skip("Run `python run_review.py --phase4c` first.")

    manifest = json.loads(manifest_p.read_text(encoding="utf-8"))
    readiness = json.loads(readiness_p.read_text(encoding="utf-8"))
    risk_sum = json.loads(risk_p.read_text(encoding="utf-8"))

    # Human approval gate strictly preserved (0 fabricated approvals; no ground_truth.jsonl)
    assert manifest["level_a_human_verified_count"] == 0
    assert manifest["human_verified_ground_truth_exists"] is False
    assert not (EVAL_ROOT / "data/benchmark/ground_truth.jsonl").exists()
    assert manifest["integrity_all_passed"] is True
    assert readiness["integrity_checks"]["passed_count"] == readiness["integrity_checks"]["check_count"]

    # Zero remaining unresolved flags from Step 3
    rem = readiness["remaining_findings"]
    assert rem["remaining_financial_inconsistencies"] == 0
    assert rem["remaining_incomplete_answers"] == 0
    assert rem["remaining_multi_document_issues"] == 0
    assert rem["remaining_language_issues"] == 0

    # Risk audit sample >= 100 and includes ALL CRITICAL + every language/difficulty/type
    sample_df = pd.read_csv(EVAL_ROOT / "data/benchmark/human_audit_sample.csv")
    assert len(sample_df) >= 100
    assert risk_sum["manual_audit_sample_strata"]["risk_levels"]["CRITICAL"] == risk_sum["risk_level_counts"]["CRITICAL"]
    assert set(risk_sum["manual_audit_sample_strata"]["languages"].keys()) == {"en", "hi", "hinglish"}
    assert set(risk_sum["manual_audit_sample_strata"]["difficulties"].keys()) == {"easy", "medium", "hard"}
    assert risk_sum["manual_audit_sample_strata"]["question_types_covered"] == 12

    # Strict separation: Level B provisional + Unresolved NEEDS_REVIEW == 500
    prov_recs = [json.loads(l) for l in open(EVAL_ROOT / "data/benchmark/provisional_ground_truth.jsonl", encoding="utf-8")]
    unres_recs = [json.loads(l) for l in open(EVAL_ROOT / "data/benchmark/unresolved_cases.jsonl", encoding="utf-8")]
    assert len(prov_recs) + len(unres_recs) == 500
    assert all(r["is_human_verified"] is False and r["readiness_level"] == "LEVEL_B_AUTO_PROVISIONAL" for r in prov_recs)
    assert all(r["is_human_verified"] is False and r["readiness_level"] == "UNRESOLVED_NEEDS_REVIEW" for r in unres_recs)

    # Smoke (50) + Development (150) + Held-out plan cleanly non-overlapping & verified against SHA-256 manifest
    smoke_recs = [json.loads(l) for l in open(EVAL_ROOT / "data/benchmark/splits/provisional_smoke_test.jsonl", encoding="utf-8")]
    dev_recs = [json.loads(l) for l in open(EVAL_ROOT / "data/benchmark/splits/provisional_development_test.jsonl", encoding="utf-8")]
    assert len(smoke_recs) == 50
    assert len(dev_recs) == 150
    smoke_ids = {r["question_id"] for r in smoke_recs}
    dev_ids = {r["question_id"] for r in dev_recs}
    unres_ids = {r["question_id"] for r in unres_recs}
    assert not (smoke_ids & dev_ids)
    assert not ((smoke_ids | dev_ids) & unres_ids)

    # Verify every file's SHA-256 checksum matches manifest
    for rel, expected_sha in manifest["file_sha256"].items():
        actual_sha = hashlib.sha256((EVAL_ROOT / rel).read_bytes()).hexdigest()
        assert actual_sha == expected_sha, f"Checksum mismatch on {rel}"
