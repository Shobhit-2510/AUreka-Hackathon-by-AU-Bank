"""Phase 6A - Core Offline/Resumable Evaluation Pipeline Orchestrator."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmark.evidence_builder import _normalize_url_key
from metrics.aggregate_metrics import aggregate_and_write_outputs
from metrics.citation_accuracy import canonicalize_url, compute_citation_metrics
from metrics.completeness import compute_completeness_metrics
from metrics.correctness import classify_correctness_and_outcome
from metrics.deterministic_checker import run_deterministic_checks
from metrics.faithfulness import compute_faithfulness_metrics
from metrics.hallucination import compute_hallucination_metrics
from metrics.llm_judge import EvaluationLLMJudge
from metrics.operational_metrics import compute_operational_metrics
from metrics.retrieval_metrics import compute_retrieval_metrics
from metrics.schemas import QuestionEvaluationRecord
from verification.verify_benchmark import load_jsonl


def _load_source_snapshots(eval_root: Path, eval_cfg: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Index independent Phase 2 snapshots and cited-evidence cache cleanly by canonical URL."""
    paths_cfg = eval_cfg.get("paths", {})
    by_url: dict[str, dict[str, Any]] = {}

    # 1. Cached cited URL evidence (from read-only OpenSearch snapshot cache)
    cache_path = eval_root / str(paths_cfg.get("cited_evidence_cache_jsonl", "data/evaluation/cited_evidence_cache.jsonl"))
    if cache_path.exists():
        for rec in load_jsonl(cache_path):
            url = str(rec.get("url") or rec.get("source_url") or "")
            if url:
                by_url[canonicalize_url(url)] = {
                    "url": url,
                    "text": str(rec.get("text") or ""),
                    "origin": str(rec.get("origin") or "cited_evidence_cache"),
                }

    # 2. Phase 2 extracted official pages (takes precedence when present as independent snapshot)
    p2_path = eval_root / str(paths_cfg.get("page_content_jsonl", "data/processed/page_content.jsonl"))
    if p2_path.exists():
        for rec in load_jsonl(p2_path):
            txt = str(rec.get("clean_text") or rec.get("content") or "")
            if not txt:
                secs = [str(s.get("text") or "") for s in (rec.get("sections") or []) if isinstance(s, dict)]
                txt = "\n".join(secs)
            for field_name in ("final_url", "source_url"):
                u = str(rec.get(field_name) or "")
                if u:
                    by_url[canonicalize_url(u)] = {
                        "url": u,
                        "text": txt,
                        "origin": "phase2_independent_snapshot",
                    }
    return by_url


def _load_rca_map(eval_root: Path, eval_cfg: dict[str, Any]) -> dict[str, str]:
    import csv

    rel = str(eval_cfg.get("paths", {}).get("smoke_failure_analysis_csv", "results/smoke_failure_analysis.csv"))
    csv_path = eval_root / rel
    if not csv_path.exists():
        return {}
    out: dict[str, str] = {}
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            qid = str(row.get("question_id") or "").strip()
            rc = str(row.get("root_cause") or "").strip()
            if qid and rc:
                out[qid] = rc
    return out


def _resolve_cited_evidence(
    cited_urls: list[str],
    snapshot_map: dict[str, dict[str, Any]],
) -> tuple[str | None, str]:
    texts: list[str] = []
    origins: list[str] = []
    seen_keys: set[str] = set()
    for url in cited_urls:
        key = canonicalize_url(url)
        alt_key = _normalize_url_key(url)
        entry = snapshot_map.get(key)
        if entry is None:
            for k, v in snapshot_map.items():
                if _normalize_url_key(k) == alt_key:
                    entry = v
                    break
        if entry and entry.get("text") and key not in seen_keys:
            seen_keys.add(key)
            texts.append(f"[SOURCE URL: {url}]\n{entry['text']}")
            origins.append(str(entry.get("origin") or "snapshot"))
    if not texts:
        return None, "unavailable"
    return "\n\n".join(texts), "+".join(dict.fromkeys(origins))


class Phase6Evaluator:
    """Reusable evaluation orchestrator for Baseline V1 and post-optimization Baseline V2."""

    def __init__(
        self,
        eval_root: Path,
        eval_cfg: dict[str, Any],
        *,
        judge_client_override: Any | None = None,
    ) -> None:
        self.eval_root = eval_root
        self.eval_cfg = eval_cfg
        self.judge = EvaluationLLMJudge(
            eval_root,
            eval_cfg,
            client_override=judge_client_override,
        )

    def _validate_non_leakage_inputs(self, cases: list[dict[str, Any]]) -> None:
        paths_cfg = self.eval_cfg.get("paths", {})
        heldout_path = self.eval_root / str(paths_cfg.get("heldout_split_plan_json", "data/benchmark/splits/heldout_split_plan.json"))
        unresolved_path = self.eval_root / str(paths_cfg.get("unresolved_cases_jsonl", "data/benchmark/unresolved_cases.jsonl"))
        blocked: set[str] = set()
        if heldout_path.exists():
            h_obj = json.loads(heldout_path.read_text(encoding="utf-8"))
            blocked.update(str(q) for q in h_obj.get("level_b_remainder_question_ids", []))
        if unresolved_path.exists():
            for rec in load_jsonl(unresolved_path):
                if rec.get("question_id"):
                    blocked.add(str(rec["question_id"]))

        for c in cases:
            qid = str(c.get("question_id") or "")
            if qid in blocked:
                raise PermissionError(f"Blocked question_id {qid} (held-out or unresolved) must not enter smoke evaluation.")

    def evaluate_saved_responses(
        self,
        *,
        baseline_id: str = "v1",
        responses_path_override: Path | None = None,
        run_judge: bool = True,
        judge_pilot_only: int | None = None,
        output_dir_override: Path | None = None,
    ) -> dict[str, Any]:
        paths_cfg = self.eval_cfg.get("paths", {})
        smoke_path = self.eval_root / str(paths_cfg.get("smoke_split_jsonl", "data/benchmark/splits/provisional_smoke_test.jsonl"))
        pgt_path = self.eval_root / str(paths_cfg.get("provisional_ground_truth_jsonl", "data/benchmark/provisional_ground_truth.jsonl"))
        resp_path = responses_path_override or (
            self.eval_root / str(paths_cfg.get("smoke_responses_jsonl", "data/responses/smoke_test_responses.jsonl"))
        )
        sum_path = self.eval_root / str(paths_cfg.get("smoke_summary_json", "results/smoke_test_summary.json"))

        smoke_cases = load_jsonl(smoke_path)
        self._validate_non_leakage_inputs(smoke_cases)
        pgt_by_qid = {str(c["question_id"]): c for c in load_jsonl(pgt_path)} if pgt_path.exists() else {}

        raw_responses = load_jsonl(resp_path)
        resp_by_qid = {str(r["question_id"]): r for r in raw_responses}
        missing = [str(c["question_id"]) for c in smoke_cases if str(c["question_id"]) not in resp_by_qid]
        if missing:
            raise ValueError(f"Responses missing for smoke question_ids: {missing[:5]}")

        smoke_summary = json.loads(sum_path.read_text(encoding="utf-8")) if sum_path.exists() else {}
        source_snapshots = _load_source_snapshots(self.eval_root, self.eval_cfg)
        rca_map = _load_rca_map(self.eval_root, self.eval_cfg)
        allowed_domains = tuple(str(d) for d in self.eval_cfg.get("allowed_official_domains", ["au.bank.in", "aubank.in"]))
        thresholds = dict(self.eval_cfg.get("thresholds", {}))

        # Check judge readiness strictly via GeminiBenchmarkClient without bypassing permission gates
        if run_judge:
            self.judge.check_authorization()

        ordered_responses = [resp_by_qid[str(c["question_id"])] for c in smoke_cases]
        operational = compute_operational_metrics(
            ordered_responses,
            smoke_summary=smoke_summary,
            frontend_timeout_ms=float(thresholds.get("frontend_timeout_ms", 20000.0)),
        )

        eval_records: list[QuestionEvaluationRecord] = []
        judge_live_attempted = 0
        run_id = str(smoke_summary.get("evaluation_run_id") or ordered_responses[0].get("evaluation_run_id") or "unknown_run")
        dataset_version = str(smoke_summary.get("dataset_version") or ordered_responses[0].get("dataset_version") or "phase4c")

        for case in smoke_cases:
            qid = str(case["question_id"])
            # Enrich from provisional_ground_truth.jsonl if needed while preserving split integrity
            gt_case = {**pgt_by_qid.get(qid, {}), **case}
            resp = resp_by_qid[qid]

            official_ev_text = "\n\n".join(
                f"[OFFICIAL {ev.get('url_id', '')} | {ev.get('source_url', '')}]\n{ev.get('evidence_text', '')}"
                for ev in (gt_case.get("supporting_evidence") or [])
                if isinstance(ev, dict)
            )
            cited_urls = [str(c.get("url") or "") for c in (resp.get("actual_citations") or []) if isinstance(c, dict) and c.get("url")]
            cited_ev_text, cited_origin = _resolve_cited_evidence(cited_urls, source_snapshots)

            det = run_deterministic_checks(gt_case, resp)

            is_sub = (
                str(resp.get("response_status")) == "success"
                and not (bool(resp.get("is_abstained")) or str(resp.get("raw_backend_status") or "").lower() == "abstained")
            )
            allow_this_judge = bool(run_judge)
            if judge_pilot_only is not None and is_sub and judge_live_attempted >= judge_pilot_only:
                allow_this_judge = False

            judge_dec, judge_meta = self.judge.evaluate_case(
                case=gt_case,
                response=resp,
                official_evidence_text=official_ev_text,
                cited_evidence_text=cited_ev_text,
                cited_evidence_origin=cited_origin,
                allow_live_calls=allow_this_judge,
            )
            if is_sub and judge_meta.judge_status in {"COMPLETED", "FAILED"} and not judge_meta.from_checkpoint:
                judge_live_attempted += 1

            correctness = classify_correctness_and_outcome(
                case=gt_case,
                response=resp,
                det=det,
                judge=judge_dec,
                thresholds=thresholds,
            )
            completeness = compute_completeness_metrics(
                case=gt_case,
                response=resp,
                det=det,
                judge=judge_dec,
            )
            faithfulness = compute_faithfulness_metrics(
                case=gt_case,
                response=resp,
                official_evidence_text=official_ev_text,
                cited_evidence_text=cited_ev_text,
                cited_evidence_origin=cited_origin,
                judge=judge_dec,
            )
            citation = compute_citation_metrics(
                case=gt_case,
                response=resp,
                cited_evidence_text=cited_ev_text,
                judge_citation_score=judge_dec.citation_support_score if judge_dec else None,
                allowed_domains=allowed_domains,
            )
            hallucination = compute_hallucination_metrics(
                case=gt_case,
                response=resp,
                det=det,
                official_evidence_text=official_ev_text,
                cited_evidence_text=cited_ev_text,
                judge=judge_dec,
            )
            retrieval = compute_retrieval_metrics(case=gt_case, response=resp, k=5)

            review_reasons: list[str] = ["LEVEL_B_PROVISIONAL_BENCHMARK_NOT_HUMAN_VERIFIED"]
            if correctness.primary_outcome in {"API_ERROR", "UNEXPECTED_ABSTENTION", "INCORRECT", "PARTIALLY_CORRECT", "REVIEW_REQUIRED"}:
                review_reasons.append(f"outcome={correctness.primary_outcome}")
            if correctness.uncertain_or_unjudged:
                review_reasons.append(f"judge_status={judge_meta.judge_status}")
            if hallucination.hallucination_detected:
                review_reasons.append("hallucination_flag")
            if citation.contains_legacy_old_pdf:
                review_reasons.append("legacy_old_pdf_citation")
            if judge_dec is not None and judge_dec.human_review_required:
                review_reasons.append("judge_flagged_human_review")

            human_review_req = bool(
                correctness.primary_outcome != "EXPECTED_SAFE_REFUSAL"
                and (
                    correctness.uncertain_or_unjudged
                    or correctness.primary_outcome in {"API_ERROR", "UNEXPECTED_ABSTENTION", "INCORRECT", "PARTIALLY_CORRECT", "REVIEW_REQUIRED"}
                    or hallucination.hallucination_detected
                    or citation.contains_legacy_old_pdf
                    or (judge_dec is not None and (judge_dec.human_review_required or judge_dec.confidence < 0.8))
                )
            )

            eval_records.append(
                QuestionEvaluationRecord(
                    question_id=qid,
                    baseline_id=baseline_id,
                    run_id=run_id,
                    dataset_split="smoke",
                    benchmark_ground_truth_status=str(gt_case.get("readiness_level") or "LEVEL_B_AUTO_PROVISIONAL"),
                    human_verified=False,
                    primary_category=str(gt_case.get("primary_category") or "unknown"),
                    question_type=str(gt_case.get("question_type") or ""),
                    difficulty=str(gt_case.get("difficulty") or ""),
                    language=str(gt_case.get("language") or "en"),
                    expected_behavior=str(gt_case.get("expected_behavior") or "answer"),
                    requires_multi_document=bool(gt_case.get("requires_multi_document")),
                    http_status_code=resp.get("http_status_code"),
                    response_status=str(resp.get("response_status") or ""),
                    raw_backend_status=resp.get("raw_backend_status"),
                    end_to_end_latency_ms=resp.get("end_to_end_latency_ms"),
                    question=str(gt_case.get("question") or ""),
                    expected_answer=str(gt_case.get("expected_answer") or ""),
                    actual_answer=str(resp.get("actual_answer") or ""),
                    expected_source_urls=[str(u) for u in (gt_case.get("expected_source_urls") or [])],
                    actual_citation_urls=cited_urls,
                    primary_outcome=correctness.primary_outcome,
                    uncertain_or_unjudged=correctness.uncertain_or_unjudged,
                    deterministic=det,
                    judge_decision=judge_dec,
                    judge_metadata=judge_meta,
                    correctness=correctness,
                    completeness=completeness,
                    faithfulness=faithfulness,
                    citation=citation,
                    hallucination=hallucination,
                    retrieval=retrieval,
                    rca_root_cause=rca_map.get(qid),
                    human_review_required=human_review_req,
                    human_review_reasons=list(dict.fromkeys(review_reasons)),
                )
            )

        return aggregate_and_write_outputs(
            eval_root=self.eval_root,
            eval_cfg=self.eval_cfg,
            records=eval_records,
            operational=operational,
            judge_usage=self.judge.usage_and_cost_summary(),
            baseline_id=baseline_id,
            run_id=run_id,
            dataset_version=dataset_version,
            output_dir_override=output_dir_override,
        )
