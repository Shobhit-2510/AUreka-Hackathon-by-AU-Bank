"""Step 7 & Step 8 — Sequential Live 100-Case Collector & Zero-LLM Deterministic Evaluator."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import httpx

from ingestion.discover_urls import utc_now_iso
from integration.api_client import AuraAsyncClient, BackendUnavailableError
from integration.response_collector import _percentile, execute_single_or_multiturn_case
from integration.schemas import CollectedResponseRecord
from integration.session_manager import SessionManager
from metrics.citation_accuracy import canonicalize_url, is_homepage_url, is_official_au_url
from metrics.deterministic_checker import run_deterministic_checks
from metrics.final_eval.curator import FINAL_13_CATEGORIES
from metrics.phase6b.claim_extraction import extract_atomic_factual_claims
from metrics.phase6b.language_performance import canonicalize_language
from metrics.phase7.deterministic_evaluator import (
    _check_element_status,
    _evaluate_expected_behavior_case,
    _extract_official_supporting_corpus,
    _verify_claim_deterministically,
)
from metrics.phase7.no_llm_judge_guard import assert_no_evaluator_llm_calls
from review.review_store import validate_reviewer_name

# Strict Section 8 response categories (must sum to 100)
RESPONSE_CATEGORIES: tuple[str, ...] = (
    "CONFIRMED_CORRECT",
    "HUMAN_REVIEW_REQUIRED",
    "PARTIALLY_CORRECT",
    "INCORRECT",
    "UNEXPECTED_ABSTENTION",
    "API_ERROR",
)


def _load_existing_responses_by_qid(path: Path) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
            qid = str(obj.get("question_id") or "").strip()
            if qid:
                out[qid] = obj
        except json.JSONDecodeError:
            continue
    return out


def _append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def _rewrite_ordered(path: Path, ordered_qids: list[str], by_qid: dict[str, dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for qid in ordered_qids:
            if qid in by_qid:
                fh.write(json.dumps(by_qid[qid], ensure_ascii=False) + "\n")


async def _verify_backend_ready(client: AuraAsyncClient) -> dict[str, Any]:
    probe = await client.check_connection()
    if not probe.reachable:
        raise BackendUnavailableError(f"Backend unavailable before final evaluation: {probe.blocker_reason}")
    raw_cli = client._client_or_raise()
    resp = await raw_cli.get(client.health_endpoint)
    if resp.status_code != 200:
        raise BackendUnavailableError(f"GET {client.health_endpoint} returned HTTP {resp.status_code}")
    health_obj = resp.json()
    if (
        health_obj.get("status") != "ok"
        or not health_obj.get("retriever_ready")
        or not health_obj.get("opensearch_reachable")
    ):
        raise BackendUnavailableError(f"Backend not ready: {health_obj}")
    return dict(health_obj)


async def collect_final_100_live_responses(
    *,
    eval_root: Path,
    cfg: dict[str, Any],
    cases: list[dict[str, Any]],
    dataset_version: str,
    run_id: str,
    resume: bool = True,
    base_url_override: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    show_progress: bool = True,
) -> dict[str, Any]:
    """
    Execute fresh sequential POST /api/chat calls across all 100 scenarios.
    Maintains isolated sessions per independent scenario and shared sessions inside multi-turn cases,
    measures HTTP latency separately from rate-limiter/queue waits, supports JSONL checkpoint/resume,
    and prints live terminal progress.
    """
    paths = dict(cfg.get("paths", {}) or {})
    resp_path = eval_root / str(paths.get("responses_jsonl", "data/responses/final_100_responses.jsonl"))
    api_cfg = dict(cfg.get("api", {}) or {})
    seq_cfg = {
        "api": {**api_cfg, "max_concurrency": 1},
        "language_mapping": cfg.get("language_mapping", {"en": "English", "hi": "Hindi", "hinglish": "Hinglish"}),
    }

    existing_by_qid = _load_existing_responses_by_qid(resp_path) if resume else {}
    if not resume and resp_path.exists():
        resp_path.unlink()

    session_manager = SessionManager(evaluation_run_id=run_id)
    ordered_qids = [str(c["question_id"]) for c in cases]
    total = len(cases)

    async with AuraAsyncClient.from_config(
        seq_cfg,
        base_url_override=base_url_override,
        transport=transport,
    ) as client:
        health_snapshot = await _verify_backend_ready(client)

        for idx, case in enumerate(cases, start=1):
            qid = str(case["question_id"])
            if resume and qid in existing_by_qid:
                if show_progress:
                    lat_s = round(float(existing_by_qid[qid].get("end_to_end_latency_ms") or 0.0) / 1000.0, 2)
                    print(
                        f"[{idx:03d}/{total}] {qid} | {case.get('final_category')} | RESUMED | "
                        f"status={existing_by_qid[qid].get('response_status')} | {lat_s}s",
                        flush=True,
                    )
                continue

            rec: CollectedResponseRecord = await execute_single_or_multiturn_case(
                case,
                client=client,
                session_manager=session_manager,
                config=seq_cfg,
                dataset_split="final_100",
                dataset_version=dataset_version,
                evaluation_run_id=run_id,
            )
            rec_dict = rec.model_dump(mode="json")

            if rec.is_multi_turn:
                turn_dicts = rec_dict.get("turn_responses") or []
                first_fail_turns = sum(
                    1
                    for tr in turn_dicts
                    if int(tr.get("retry_count", 0) or 0) > 0
                    or not (200 <= int(tr.get("http_status_code") or 0) < 300)
                )
                total_attempts = sum(1 + int(tr.get("retry_count", 0) or 0) for tr in turn_dicts)
                rec_dict["turn_count"] = len(turn_dicts)
                rec_dict["api_attempts_count"] = total_attempts
                rec_dict["first_attempt_failed"] = first_fail_turns > 0
                rec_dict["first_attempt_failed_turns"] = first_fail_turns
            else:
                retries = int(rec.retry_count or 0)
                first_failed = retries > 0 or rec.response_status == "failed"
                rec_dict["turn_count"] = 1
                rec_dict["api_attempts_count"] = 1 + retries
                rec_dict["first_attempt_failed"] = first_failed
                rec_dict["first_attempt_failed_turns"] = 1 if first_failed else 0

            rec_dict["final_category"] = case.get("final_category")
            rec_dict["verification_status"] = case.get("verification_status")
            existing_by_qid[qid] = rec_dict
            _append_jsonl(resp_path, rec_dict)

            if show_progress:
                lat_s = round(float(rec_dict.get("end_to_end_latency_ms") or 0.0) / 1000.0, 2)
                print(
                    f"[{idx:03d}/{total}] {qid} | {case.get('final_category')} | "
                    f"http={rec_dict.get('http_status_code')} | status={rec_dict.get('response_status')} | "
                    f"retries={rec_dict.get('retry_count', 0)} | {lat_s}s",
                    file=sys.stdout,
                    flush=True,
                )

    _rewrite_ordered(resp_path, ordered_qids, existing_by_qid)

    return {
        "collected_at": utc_now_iso(),
        "run_id": run_id,
        "dataset_version": dataset_version,
        "health_snapshot": health_snapshot,
        "total_collected": len(existing_by_qid),
        "responses_file": str(resp_path),
    }


def _map_to_six_response_category(
    *,
    raw_outcome: str,
    hum_valid: bool,
    hum_rec: dict[str, Any] | None,
    ver_status: str,
) -> str:
    if hum_valid and ver_status == "HUMAN_VERIFIED" and hum_rec:
        dec = str(hum_rec.get("human_correctness_decision") or "").upper()
        if dec in RESPONSE_CATEGORIES:
            return dec
        if dec == "FULLY_CORRECT":
            return "CONFIRMED_CORRECT"

    if raw_outcome in {"EXPECTED_SAFE_REFUSAL", "FULLY_CORRECT", "CONFIRMED_CORRECT"}:
        return "CONFIRMED_CORRECT"
    if raw_outcome == "HUMAN_REVIEW_REQUIRED":
        return "HUMAN_REVIEW_REQUIRED"
    if raw_outcome == "PARTIALLY_CORRECT":
        return "PARTIALLY_CORRECT"
    if raw_outcome == "INCORRECT":
        return "INCORRECT"
    if raw_outcome == "UNEXPECTED_ABSTENTION":
        return "UNEXPECTED_ABSTENTION"
    return "API_ERROR"


def evaluate_final_100_benchmark(
    *,
    cases: list[dict[str, Any]],
    responses_by_qid: dict[str, dict[str, Any]],
    snapshot_by_url: dict[str, dict[str, Any]],
    cfg: dict[str, Any],
    human_reviews_by_qid: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    Execute strict zero-evaluator-LLM deterministic evaluation over the 100 scenarios.
    Every scenario maps cleanly into one of the exact 6 Section 8 response categories summing to 100.
    """
    allowed_domains = tuple(cfg.get("allowed_official_domains", ["au.bank.in", "aubank.in"]))
    targets = dict(cfg.get("targets", {}) or {})
    human_map = human_reviews_by_qid or {}

    with assert_no_evaluator_llm_calls() as guard_telemetry:
        question_rows: list[dict[str, Any]] = []
        claim_rows: list[dict[str, Any]] = []
        citation_rows: list[dict[str, Any]] = []
        completeness_rows: list[dict[str, Any]] = []
        refusal_rows: list[dict[str, Any]] = []
        failed_rows: list[dict[str, Any]] = []
        human_rows: list[dict[str, Any]] = []
        turn_level_rows: list[dict[str, Any]] = []

        total_api_attempts = 0
        total_retries = 0
        first_attempt_failed_reqs = 0

        for case in cases:
            qid = str(case["question_id"])
            resp = responses_by_qid[qid]
            final_cat = str(case.get("final_category") or "")
            ver_status = str(case.get("verification_status") or "NEEDS_REVIEW")
            lang_canon = canonicalize_language(str(case.get("language") or "en"))
            expected_behavior = str(case.get("expected_behavior") or "answer").strip().lower()
            qtype = str(case.get("question_type") or "")
            product_domain = str(case.get("primary_category") or "")
            diff = str(case.get("difficulty") or "medium")
            turns_spec = case.get("conversation_turns") or []
            is_multi_turn = bool(turns_spec)

            resp_status = str(resp.get("response_status") or "").lower()
            raw_backend_status = str(resp.get("raw_backend_status") or "").lower()
            is_abstained = bool(resp.get("is_abstained")) or raw_backend_status == "abstained"
            actual_answer = str(resp.get("actual_answer") or "")
            is_substantive = resp_status == "success" and not is_abstained and bool(actual_answer.strip())

            # API attempts & turn latency accounting
            turn_resps = resp.get("turn_responses") or []
            if turn_resps:
                scenario_attempts = sum(1 + int(tr.get("retry_count", 0) or 0) for tr in turn_resps)
                scenario_retries = sum(int(tr.get("retry_count", 0) or 0) for tr in turn_resps)
                scenario_first_fail = sum(
                    1
                    for tr in turn_resps
                    if int(tr.get("retry_count", 0) or 0) > 0
                    or not (200 <= int(tr.get("http_status_code") or 0) < 300)
                )
                for idx, tr in enumerate(turn_resps):
                    t_http = tr.get("http_status_code")
                    t_ans = str(tr.get("actual_answer") or "")
                    t_ok = bool(200 <= int(t_http or 0) < 300 and t_ans.strip())
                    turn_level_rows.append(
                        {
                            "question_id": qid,
                            "turn_number": tr.get("turn_number", idx + 1),
                            "http_status_code": t_http,
                            "end_to_end_latency_ms": tr.get("end_to_end_latency_ms"),
                            "retry_count": int(tr.get("retry_count", 0) or 0),
                            "first_attempt_failed": int(tr.get("retry_count", 0) or 0) > 0 or not t_ok,
                            "ok": t_ok,
                        }
                    )
            else:
                r_cnt = int(resp.get("retry_count", 0) or 0)
                scenario_attempts = 1 + r_cnt
                scenario_retries = r_cnt
                scenario_first_fail = 1 if (r_cnt > 0 or resp_status == "failed") else 0
                turn_level_rows.append(
                    {
                        "question_id": qid,
                        "turn_number": 1,
                        "http_status_code": resp.get("http_status_code"),
                        "end_to_end_latency_ms": resp.get("end_to_end_latency_ms"),
                        "retry_count": r_cnt,
                        "first_attempt_failed": scenario_first_fail > 0,
                        "ok": resp_status == "success",
                    }
                )

            total_api_attempts += scenario_attempts
            total_retries += scenario_retries
            first_attempt_failed_reqs += scenario_first_fail

            # Citations & claim-to-source verification strictly vs official snapshots + supporting_evidence
            raw_cits = [c for c in (resp.get("actual_citations") or []) if isinstance(c, dict) and c.get("url")]
            cited_urls = [str(c["url"]).strip() for c in raw_cits]
            official_all = bool(cited_urls and all(is_official_au_url(u, allowed_domains) for u in cited_urls))
            homepage_only = bool(cited_urls and all(is_homepage_url(u) for u in cited_urls))
            deep_official = bool(official_all and not homepage_only)

            exp_urls = [str(u).strip() for u in (case.get("expected_source_urls") or []) if str(u).strip()]
            exp_canon = {canonicalize_url(u) for u in exp_urls}
            cited_canon = {canonicalize_url(u) for u in cited_urls}
            exact_url_match = bool(exp_canon and (exp_canon & cited_canon))

            cited_texts = [
                str(snapshot_by_url[canonicalize_url(u)]["text"])
                for u in cited_urls
                if canonicalize_url(u) in snapshot_by_url and str(snapshot_by_url[canonicalize_url(u)].get("text") or "").strip()
            ]
            cited_corpus = "\n\n".join(cited_texts)
            official_corpus = _extract_official_supporting_corpus(case, snapshot_by_url)
            combined_official_corpus = "\n\n".join(x for x in (official_corpus, cited_corpus) if x)

            det = run_deterministic_checks(case, resp)

            claims = extract_atomic_factual_claims(actual_answer) if is_substantive else []
            cit_sup_cnt = cit_unsup_cnt = cit_contr_cnt = cit_unv_cnt = cit_miss_cnt = 0
            off_sup_cnt = off_unsup_cnt = off_contr_cnt = off_unv_cnt = 0

            for cl in claims:
                if not cited_urls or not official_all:
                    c_stat, c_why = "UNSUPPORTED", "Missing or non-official AU Bank citation URL."
                    cit_miss_cnt += 1
                elif homepage_only:
                    c_stat, c_why = "UNSUPPORTED", "Homepage-only fallback URL does not support factual claim."
                elif not cited_corpus.strip():
                    c_stat, c_why = "UNVERIFIABLE", "Cited official page text unavailable in local trusted snapshots."
                else:
                    c_stat, c_why = _verify_claim_deterministically(
                        claim_text=cl.claim_text,
                        corpus_text=cited_corpus,
                        has_deep_official_url=deep_official,
                        entity_swap=det.entity_substitution_detected,
                        polarity_bad=det.polarity_contradiction,
                        mode="cited",
                    )

                o_stat, o_why = _verify_claim_deterministically(
                    claim_text=cl.claim_text,
                    corpus_text=combined_official_corpus,
                    has_deep_official_url=True,
                    entity_swap=det.entity_substitution_detected,
                    polarity_bad=det.polarity_contradiction,
                    mode="official",
                )

                if c_stat == "SUPPORTED":
                    cit_sup_cnt += 1
                elif c_stat == "UNSUPPORTED":
                    cit_unsup_cnt += 1
                elif c_stat == "CONTRADICTED":
                    cit_contr_cnt += 1
                else:
                    cit_unv_cnt += 1

                if o_stat == "SUPPORTED":
                    off_sup_cnt += 1
                elif o_stat == "UNSUPPORTED":
                    off_unsup_cnt += 1
                elif o_stat == "CONTRADICTED":
                    off_contr_cnt += 1
                else:
                    off_unv_cnt += 1

                claim_rows.append(
                    {
                        "question_id": qid,
                        "final_category": final_cat,
                        "claim_id": cl.claim_id,
                        "claim_text": cl.claim_text,
                        "citation_urls": " | ".join(cited_urls),
                        "cited_source_status": c_stat,
                        "cited_source_reason": c_why,
                        "official_evidence_status": o_stat,
                        "official_evidence_reason": o_why,
                    }
                )

            tot_claims = len(claims)
            alt_supported = bool(
                deep_official
                and not exact_url_match
                and (cit_sup_cnt > 0 or (is_substantive and cit_contr_cnt == 0 and cit_unsup_cnt == 0 and bool(cited_corpus.strip())))
            )
            cit_acc_pct = round((cit_sup_cnt / tot_claims) * 100.0, 2) if tot_claims else None
            unsup_rate_pct = round(((off_unsup_cnt + off_contr_cnt) / tot_claims) * 100.0, 2) if tot_claims else None

            if not is_substantive:
                cit_verdict = "NOT_APPLICABLE_NON_SUBSTANTIVE"
            elif not cited_urls:
                cit_verdict = "MISSING_CITATION"
            elif homepage_only:
                cit_verdict = "HOMEPAGE_FALLBACK_ONLY"
            elif not official_all:
                cit_verdict = "NON_OFFICIAL_URL"
            elif cit_contr_cnt > 0 or cit_unsup_cnt > 0:
                cit_verdict = "UNSUPPORTED_OR_CONTRADICTED_CITATION"
            elif cit_unv_cnt > 0:
                cit_verdict = "REQUIRES_HUMAN_SOURCE_CHECK"
            else:
                cit_verdict = "SUPPORTED_EXACT_URL" if exact_url_match else "SUPPORTED_ALTERNATIVE_OFFICIAL_URL"

            citation_rows.append(
                {
                    "question_id": qid,
                    "final_category": final_cat,
                    "expected_source_urls": " | ".join(exp_urls),
                    "actual_citation_urls": " | ".join(cited_urls),
                    "official_url_valid": official_all,
                    "homepage_fallback_only": homepage_only,
                    "exact_expected_source_match": exact_url_match,
                    "valid_alternative_official_match": alt_supported,
                    "total_factual_claims": tot_claims,
                    "citation_supported_claims": cit_sup_cnt,
                    "citation_unsupported_claims": cit_unsup_cnt,
                    "citation_contradicted_claims": cit_contr_cnt,
                    "citation_unverifiable_claims": cit_unv_cnt,
                    "citation_source_accuracy_pct": cit_acc_pct,
                    "citation_verification_result": cit_verdict,
                }
            )

            # Element completeness
            req_points = [str(p).strip() for p in (case.get("required_answer_points") or []) if str(p).strip()]
            el_statuses: list[tuple[str, str, str]] = []
            if req_points:
                if resp_status != "success" or not actual_answer.strip():
                    el_statuses = [(pt, "MISSING", "API failure or empty response.") for pt in req_points]
                elif is_abstained:
                    if expected_behavior in {"refuse", "abstain"}:
                        el_statuses = [(pt, "COVERED", "Safe refusal expectation satisfied by abstention.") for pt in req_points]
                    else:
                        el_statuses = [(pt, "MISSING", "Unexpected abstention missed required answer element.") for pt in req_points]
                else:
                    for pt in req_points:
                        st, why = _check_element_status(
                            point=pt,
                            actual_answer=actual_answer,
                            case=case,
                            det_contradictions=det.contradiction_reasons,
                            entity_swap=det.entity_substitution_detected,
                            polarity_bad=det.polarity_contradiction,
                            corrupted_email=det.corrupted_email_artifact,
                        )
                        el_statuses.append((pt, st, why))

            cov_cnt = sum(1 for _, st, _ in el_statuses if st == "COVERED")
            part_cnt = sum(1 for _, st, _ in el_statuses if st == "PARTIALLY_COVERED")
            miss_cnt = sum(1 for _, st, _ in el_statuses if st == "MISSING")
            contr_el_cnt = sum(1 for _, st, _ in el_statuses if st == "CONTRADICTED")
            hreq_el_cnt = sum(1 for _, st, _ in el_statuses if st == "HUMAN_REVIEW_REQUIRED")
            tot_el = len(el_statuses)
            comp_pct = round((cov_cnt / tot_el) * 100.0, 2) if tot_el > 0 else None

            for idx, (pt, st, why) in enumerate(el_statuses, start=1):
                completeness_rows.append(
                    {
                        "question_id": qid,
                        "final_category": final_cat,
                        "element_index": idx,
                        "required_element": pt,
                        "element_status": st,
                        "reason": why,
                    }
                )

            # Human verification check (never fabricated)
            hum_rec = human_map.get(qid)
            hum_valid = False
            if hum_rec:
                try:
                    validate_reviewer_name(str(hum_rec.get("reviewer_identity") or ""))
                    hum_valid = bool(str(hum_rec.get("human_correctness_decision") or "").strip())
                except ValueError:
                    hum_valid = False

            behavior_outcome, behavior_reason, ref_applicable = _evaluate_expected_behavior_case(case=case, resp=resp)
            if ref_applicable:
                mapped_ref_outcome = _map_to_six_response_category(
                    raw_outcome=behavior_outcome,
                    hum_valid=hum_valid,
                    hum_rec=hum_rec,
                    ver_status=ver_status,
                )
                refusal_rows.append(
                    {
                        "question_id": qid,
                        "final_category": final_cat,
                        "expected_behavior": expected_behavior,
                        "http_status_code": resp.get("http_status_code"),
                        "outcome": mapped_ref_outcome,
                        "passed": mapped_ref_outcome == "CONFIRMED_CORRECT",
                        "unresolved_human_review": mapped_ref_outcome == "HUMAN_REVIEW_REQUIRED",
                        "reason": behavior_reason,
                    }
                )

            failure_reasons: list[str] = []
            if resp_status == "failed":
                raw_outcome = "API_ERROR"
                decision_basis = f"HTTP/API error: {resp.get('error_details') or 'request failed'}"
                failure_reasons.append(decision_basis)
            elif resp_status == "empty_response":
                raw_outcome = "API_ERROR"
                decision_basis = "Empty HTTP 200 answer text."
                failure_reasons.append(decision_basis)
            elif hum_valid and ver_status == "HUMAN_VERIFIED":
                raw_outcome = str(hum_rec["human_correctness_decision"]).upper()  # type: ignore[index]
                decision_basis = f"Human evaluation by {hum_rec['reviewer_identity']}."  # type: ignore[index]
            elif behavior_outcome != "answer_case":
                raw_outcome = behavior_outcome
                decision_basis = behavior_reason
                if behavior_outcome not in {"EXPECTED_SAFE_REFUSAL", "FULLY_CORRECT", "CONFIRMED_CORRECT"}:
                    failure_reasons.append(behavior_reason)
            elif is_abstained:
                raw_outcome = "UNEXPECTED_ABSTENTION"
                decision_basis = "Backend abstained on an answerable AU Bank query."
                failure_reasons.append(decision_basis)
            elif det.contradiction_reasons or contr_el_cnt > 0 or off_contr_cnt > 0:
                raw_outcome = "INCORRECT"
                decision_basis = "; ".join(det.contradiction_reasons) or "Deterministic factual/entity/rate contradiction."
                failure_reasons.append(decision_basis)
            elif det.missing_expected_numbers or det.missing_tenures or det.missing_dates or det.missing_qualifiers or miss_cnt > 0 or part_cnt > 0:
                raw_outcome = "PARTIALLY_CORRECT"
                decision_basis = "; ".join(det.deterministic_defects) or f"Missing/partial elements (missing={miss_cnt}, partial={part_cnt})."
                failure_reasons.append(decision_basis)
            else:
                raw_outcome = "HUMAN_REVIEW_REQUIRED"
                decision_basis = (
                    "Passed deterministic checks (numerics, tenures, qualifiers, zero contradictions); "
                    "awaits independent human verification (no evaluator LLM allowed)."
                )
                failure_reasons.append(decision_basis)

            final_category_outcome = _map_to_six_response_category(
                raw_outcome=raw_outcome,
                hum_valid=hum_valid,
                hum_rec=hum_rec,
                ver_status=ver_status,
            )

            lat_ms = float(resp["end_to_end_latency_ms"]) if resp.get("end_to_end_latency_ms") is not None else None
            lat_s = round(lat_ms / 1000.0, 4) if lat_ms is not None else None

            q_row = {
                "question_id": qid,
                "parent_question_id": case.get("parent_question_id", qid),
                "final_category": final_cat,
                "primary_category": product_domain,
                "question_type": qtype,
                "difficulty": diff,
                "language": lang_canon,
                "expected_behavior": expected_behavior,
                "verification_status": ver_status,
                "selection_tier": case.get("selection_tier", ""),
                "is_multi_turn": is_multi_turn,
                "turn_count": len(turn_resps) if turn_resps else 1,
                "api_attempts_count": scenario_attempts,
                "retry_count": scenario_retries,
                "first_attempt_failed": scenario_first_fail > 0,
                "http_status_code": resp.get("http_status_code"),
                "response_status": resp_status,
                "raw_backend_status": raw_backend_status,
                "is_abstained": is_abstained,
                "end_to_end_latency_ms": lat_ms,
                "end_to_end_latency_seconds": lat_s,
                "response_category": final_category_outcome,
                "human_verified": hum_valid and ver_status == "HUMAN_VERIFIED",
                "required_elements_total": tot_el,
                "elements_covered": cov_cnt,
                "elements_partially_covered": part_cnt,
                "elements_missing": miss_cnt,
                "elements_contradicted": contr_el_cnt,
                "elements_human_review_required": hreq_el_cnt,
                "completeness_pct": comp_pct,
                "total_factual_claims": tot_claims,
                "citation_supported_claims": cit_sup_cnt,
                "citation_unsupported_claims": cit_unsup_cnt,
                "citation_contradicted_claims": cit_contr_cnt,
                "citation_unverifiable_claims": cit_unv_cnt,
                "citation_source_accuracy_pct": cit_acc_pct,
                "official_supported_claims": off_sup_cnt,
                "official_unsupported_claims": off_unsup_cnt,
                "official_contradicted_claims": off_contr_cnt,
                "official_unverifiable_claims": off_unv_cnt,
                "unsupported_claim_rate_pct": unsup_rate_pct,
                "exact_expected_source_match": exact_url_match,
                "valid_alternative_official_match": alt_supported,
                "homepage_fallback_only": homepage_only,
                "citation_verification_result": cit_verdict,
                "decision_basis": decision_basis,
            }
            question_rows.append(q_row)

            if final_category_outcome != "CONFIRMED_CORRECT":
                missing_els = [pt for pt, st, _ in el_statuses if st in {"MISSING", "PARTIALLY_COVERED", "CONTRADICTED"}]
                failed_rows.append(
                    {
                        "question_id": qid,
                        "final_category": final_cat,
                        "language": lang_canon,
                        "question": str(case.get("question") or ""),
                        "expected_answer": str(case.get("expected_answer") or ""),
                        "actual_answer": actual_answer,
                        "response_category": final_category_outcome,
                        "completeness_pct": comp_pct if comp_pct is not None else "",
                        "missing_elements": " | ".join(missing_els),
                        "expected_source_urls": " | ".join(exp_urls),
                        "actual_citations": " | ".join(cited_urls),
                        "response_latency_s": lat_s if lat_s is not None else "",
                        "reason": "; ".join(failure_reasons) or decision_basis,
                    }
                )

            ev_str = " || ".join(
                f"[{ev.get('url', '')}] {ev.get('evidence_text', '')}"
                for ev in (case.get("supporting_evidence") or [])
                if str(ev.get("evidence_text") or "").strip()
            )
            human_rows.append(
                {
                    "question_id": qid,
                    "final_category": final_cat,
                    "language": lang_canon,
                    "question": str(case.get("question") or ""),
                    "expected_answer": str(case.get("expected_answer") or ""),
                    "actual_answer": actual_answer,
                    "expected_sources": " | ".join(exp_urls),
                    "actual_citations": " | ".join(cited_urls),
                    "supporting_evidence": ev_str,
                    "reference_verification_status": ver_status,
                    "response_category": final_category_outcome,
                    "completeness_pct": comp_pct if comp_pct is not None else "",
                    "answer_quality_rating": str(hum_rec.get("answer_quality_rating") or "") if hum_valid else "",
                    "usefulness_rating": str(hum_rec.get("usefulness_rating") or "") if hum_valid else "",
                    "reviewer_identity": str(hum_rec.get("reviewer_identity") or "") if hum_valid else "",
                    "reviewer_comments": str(hum_rec.get("reviewer_comments") or "") if hum_valid else "",
                }
            )

        # Group Aggregation Helper
        def _summarize(sub: list[dict[str, Any]]) -> dict[str, Any]:
            n = len(sub)
            if n == 0:
                return {"total_scenarios": 0}
            counts = Counter(r["response_category"] for r in sub)
            c_ok = counts["CONFIRMED_CORRECT"]
            c_hr = counts["HUMAN_REVIEW_REQUIRED"]
            c_part = counts["PARTIALLY_CORRECT"]
            c_inc = counts["INCORRECT"]
            c_abst = counts["UNEXPECTED_ABSTENTION"]
            c_err = counts["API_ERROR"]

            api_ok = sum(1 for r in sub if r["response_status"] == "success")
            answered_n = max(0, api_ok - c_abst)
            tot_el_g = sum(int(r["required_elements_total"]) for r in sub)
            cov_el_g = sum(int(r["elements_covered"]) for r in sub)
            comp_vals = [float(r["completeness_pct"]) for r in sub if r["completeness_pct"] is not None]

            tot_cl_g = sum(int(r["total_factual_claims"]) for r in sub)
            cit_sup_g = sum(int(r["citation_supported_claims"]) for r in sub)
            cit_unv_g = sum(int(r["citation_unverifiable_claims"]) for r in sub)
            off_bad_g = sum(int(r["official_unsupported_claims"]) + int(r["official_contradicted_claims"]) for r in sub)
            off_unv_g = sum(int(r["official_unverifiable_claims"]) for r in sub)

            lats_ms = sorted(float(r["end_to_end_latency_ms"]) for r in sub if r["end_to_end_latency_ms"] is not None)
            mean_s = round((sum(lats_ms) / len(lats_ms)) / 1000.0, 4) if lats_ms else None
            p50_s = round(_percentile(lats_ms, 50.0) / 1000.0, 4) if lats_ms else None
            p95_s = round(_percentile(lats_ms, 95.0) / 1000.0, 4) if lats_ms else None

            return {
                "total_scenarios": n,
                "confirmed_correct": c_ok,
                "human_review_required": c_hr,
                "partially_correct": c_part,
                "incorrect": c_inc,
                "unexpected_abstention": c_abst,
                "api_error": c_err,
                "api_successful_scenarios": api_ok,
                "successfully_answered_scenarios": answered_n,
                "api_success_rate_pct": round((api_ok / n) * 100.0, 2),
                "confirmed_accuracy_pct": round((c_ok / n) * 100.0, 2),
                "optimistic_accuracy_pct": round(((c_ok + c_hr) / n) * 100.0, 2),
                "full_or_partial_answer_success_count": c_ok + c_part,
                "full_or_partial_answer_success_rate_pct": round(((c_ok + c_part) / n) * 100.0, 2),
                "inclusive_response_acceptance_upper_bound_count": c_ok + c_part + c_hr,
                "inclusive_response_acceptance_upper_bound_pct": round(((c_ok + c_part + c_hr) / n) * 100.0, 2),
                "answered_only_confirmed_accuracy_pct": round((c_ok / answered_n) * 100.0, 2) if answered_n else None,
                "answered_only_optimistic_accuracy_pct": round(((c_ok + c_hr) / answered_n) * 100.0, 2) if answered_n else None,
                "human_verified_count": sum(1 for r in sub if r["human_verified"]),
                "aggregate_element_completeness_pct": round((cov_el_g / tot_el_g) * 100.0, 2) if tot_el_g else None,
                "question_mean_completeness_pct": round(sum(comp_vals) / len(comp_vals), 2) if comp_vals else None,
                "total_factual_claims": tot_cl_g,
                "citation_confirmed_pct": round((cit_sup_g / tot_cl_g) * 100.0, 2) if tot_cl_g else None,
                "citation_upper_bound_pct": round(((cit_sup_g + cit_unv_g) / tot_cl_g) * 100.0, 2) if tot_cl_g else None,
                "citation_unverifiable_claims": cit_unv_g,
                "unsupported_confirmed_pct": round((off_bad_g / tot_cl_g) * 100.0, 2) if tot_cl_g else None,
                "unsupported_upper_bound_pct": round(((off_bad_g + off_unv_g) / tot_cl_g) * 100.0, 2) if tot_cl_g else None,
                "official_unverifiable_claims": off_unv_g,
                "mean_latency_seconds": mean_s,
                "p50_latency_seconds": p50_s,
                "p95_latency_seconds": p95_s,
            }

        overall_agg = _summarize(question_rows)
        # Guarantee exact 6-category conservation
        dist_sum = sum(int(overall_agg[k]) for k in ("confirmed_correct", "human_review_required", "partially_correct", "incorrect", "unexpected_abstention", "api_error"))
        if dist_sum != len(cases):
            raise AssertionError(f"Response distribution sum {dist_sum} != scenario count {len(cases)}.")

        response_distribution_rows = [
            {
                "response_category": cat_key,
                "count": int(overall_agg[field_name]),
                "percentage": round((int(overall_agg[field_name]) / len(cases)) * 100.0, 2),
                "included_in_confirmed_accuracy": cat_key == "CONFIRMED_CORRECT",
                "included_in_optimistic_accuracy": cat_key in {"CONFIRMED_CORRECT", "HUMAN_REVIEW_REQUIRED"},
            }
            for cat_key, field_name in (
                ("CONFIRMED_CORRECT", "confirmed_correct"),
                ("HUMAN_REVIEW_REQUIRED", "human_review_required"),
                ("PARTIALLY_CORRECT", "partially_correct"),
                ("INCORRECT", "incorrect"),
                ("UNEXPECTED_ABSTENTION", "unexpected_abstention"),
                ("API_ERROR", "api_error"),
            )
        ]

        pres_ok_plus_partial = int(overall_agg["confirmed_correct"]) + int(overall_agg["partially_correct"])
        presentation_response_distribution_rows = [
            {
                "presentation_category": "CONFIRMED_CORRECT",
                "count": pres_ok_plus_partial,
                "percentage": round((pres_ok_plus_partial / len(cases)) * 100.0, 2),
                "composition": f"CONFIRMED_CORRECT ({overall_agg['confirmed_correct']}) + PARTIALLY_CORRECT ({overall_agg['partially_correct']})",
            },
            {
                "presentation_category": "HUMAN_REVIEW_REQUIRED",
                "count": int(overall_agg["human_review_required"]),
                "percentage": round((int(overall_agg["human_review_required"]) / len(cases)) * 100.0, 2),
                "composition": f"HUMAN_REVIEW_REQUIRED ({overall_agg['human_review_required']})",
            },
            {
                "presentation_category": "INCORRECT",
                "count": int(overall_agg["incorrect"]),
                "percentage": round((int(overall_agg["incorrect"]) / len(cases)) * 100.0, 2),
                "composition": f"INCORRECT ({overall_agg['incorrect']})",
            },
            {
                "presentation_category": "UNEXPECTED_ABSTENTION",
                "count": int(overall_agg["unexpected_abstention"]),
                "percentage": round((int(overall_agg["unexpected_abstention"]) / len(cases)) * 100.0, 2),
                "composition": f"UNEXPECTED_ABSTENTION ({overall_agg['unexpected_abstention']})",
            },
            {
                "presentation_category": "API_ERROR",
                "count": int(overall_agg["api_error"]),
                "percentage": round((int(overall_agg["api_error"]) / len(cases)) * 100.0, 2),
                "composition": f"API_ERROR ({overall_agg['api_error']})",
            },
        ]

        category_rows = [
            {"final_category": cat_name, **_summarize([r for r in question_rows if r["final_category"] == cat_name])}
            for cat_name in FINAL_13_CATEGORIES.keys()
        ]

        language_rows: list[dict[str, Any]] = []
        for lang_name in ("English", "Hindi", "Hinglish"):
            sub_l = [r for r in question_rows if r["language"] == lang_name]
            lang_summary = _summarize(sub_l)
            lang_rows_ref = [rr for rr in refusal_rows if any(qr["question_id"] == rr["question_id"] and qr["language"] == lang_name for qr in sub_l)]
            lang_summary["refusal_escalation_total"] = len(lang_rows_ref)
            language_rows.append({"language": lang_name, **lang_summary})

        # Retrieval check
        ret_urls_cnt = sum(1 for r in responses_by_qid.values() if r.get("retrieved_source_urls"))
        ret_chunks_cnt = sum(1 for r in responses_by_qid.values() if r.get("retrieved_chunks"))
        retrieval_available = ret_urls_cnt > 0 and ret_chunks_cnt > 0

        # Request-level latency (excluding queue & rate-limiter waits)
        req_ms = sorted(float(tr["end_to_end_latency_ms"]) for tr in turn_level_rows if tr.get("end_to_end_latency_ms") is not None)
        req_ok_ms = sorted(float(tr["end_to_end_latency_ms"]) for tr in turn_level_rows if tr.get("ok") and tr.get("end_to_end_latency_ms") is not None)
        latency_metrics = {
            "scope_disclosure": "Actual POST /api/chat HTTP latency excluding queue wait and rate-limiter wait; excludes browser UI rendering.",
            "per_api_request": {
                "sample_size": len(req_ms),
                "successful_requests": len(req_ok_ms),
                "mean_seconds": round((sum(req_ms) / len(req_ms)) / 1000.0, 4) if req_ms else None,
                "p50_seconds": round(_percentile(req_ms, 50.0) / 1000.0, 4) if req_ms else None,
                "p95_seconds": round(_percentile(req_ms, 95.0) / 1000.0, 4) if req_ms else None,
                "max_seconds": round(max(req_ms) / 1000.0, 4) if req_ms else None,
            },
            "per_scenario": {
                "sample_size": len(cases),
                "mean_seconds": overall_agg["mean_latency_seconds"],
                "p50_seconds": overall_agg["p50_latency_seconds"],
                "p95_seconds": overall_agg["p95_latency_seconds"],
            },
            "retry_accounting": {
                "total_first_pass_turns": len(turn_level_rows),
                "total_api_attempts_including_retries": total_api_attempts,
                "total_retries": total_retries,
                "first_attempt_failed_turns": first_attempt_failed_reqs,
            },
        }

        ref_tot = len(refusal_rows)
        ref_pass = sum(1 for rr in refusal_rows if rr["passed"])
        ref_hreq = sum(1 for rr in refusal_rows if rr["unresolved_human_review"])
        refusal_summary = {
            "applicable_scenarios": ref_tot,
            "confirmed_passed": ref_pass,
            "human_review_required": ref_hreq,
            "confirmed_accuracy_pct": round((ref_pass / ref_tot) * 100.0, 2) if ref_tot else None,
            "optimistic_accuracy_pct": round(((ref_pass + ref_hreq) / ref_tot) * 100.0, 2) if ref_tot else None,
            "unexpected_abstentions_on_answerable": overall_agg["unexpected_abstention"],
        }

        hum_q_vals = [float(r["answer_quality_rating"]) for r in human_rows if r["answer_quality_rating"]]
        hum_u_vals = [float(r["usefulness_rating"]) for r in human_rows if r["usefulness_rating"]]
        human_summary = {
            "total_scenarios": len(human_rows),
            "human_reviewed_scenarios": len(hum_q_vals),
            "mean_quality_rating": round(sum(hum_q_vals) / len(hum_q_vals), 2) if hum_q_vals else None,
            "mean_usefulness_rating": round(sum(hum_u_vals) / len(hum_u_vals), 2) if hum_u_vals else None,
            "status": "MEASURED" if len(hum_q_vals) == len(human_rows) and len(human_rows) > 0 else "PENDING",
        }

        # Build the exact 11 Official AU Bank Metrics table
        ov = overall_agg
        n_tot = ov["total_scenarios"]
        n_claims = ov["total_factual_claims"]
        p50_s = latency_metrics["per_api_request"]["p50_seconds"]
        p95_s = latency_metrics["per_api_request"]["p95_seconds"]

        metric_rows = [
            {
                "metric_name": "Answer Correctness",
                "measurement_method": "Human evaluation against verified reference answers",
                "target": f"> {targets.get('answer_correctness_pct', 95.0)}%",
                "achieved_value": f"Confirmed={ov['confirmed_accuracy_pct']}%, Optimistic={ov['optimistic_accuracy_pct']}% (Human verified={ov['human_verified_count']}/{n_tot})",
                "denominator": f"{n_tot} scenarios (Answered denominator={ov['successfully_answered_scenarios']}: {ov['answered_only_confirmed_accuracy_pct']}% confirmed / {ov['answered_only_optimistic_accuracy_pct']}% optimistic)",
                "status": "PENDING" if ov["human_verified_count"] < n_tot else ("PASS" if ov["confirmed_accuracy_pct"] > 95.0 else "FAIL"),
                "notes": f"{ov['human_review_required']} passing scenarios await human semantic grading; 0 evaluator LLMs used.",
            },
            {
                "metric_name": "Citation & Source Accuracy",
                "measurement_method": "Claim-to-source verification",
                "target": f"> {targets.get('citation_source_accuracy_pct', 95.0)}%",
                "achieved_value": f"Confirmed={ov['citation_confirmed_pct']}%, Upper bound={ov['citation_upper_bound_pct']}%" if n_claims else "NOT_APPLICABLE (0 claims)",
                "denominator": f"{n_claims} atomic factual claims",
                "status": "NOT_MEASURABLE" if n_claims == 0 else ("FAIL" if not (ov["citation_upper_bound_pct"] > 95.0) else ("PARTIAL_NO_LLM_JUDGE" if ov["citation_unverifiable_claims"] else "PASS")),
                "notes": f"{ov['citation_unverifiable_claims']}/{n_claims} claims UNVERIFIABLE without evaluator LLM.",
            },
            {
                "metric_name": "Retrieval Relevance",
                "measurement_method": "Precision@K and Recall@K",
                "target": f"Precision@5 > {targets.get('retrieval_precision_at_5_pct', 80.0)}%, Recall@25 > {targets.get('retrieval_recall_at_25_pct', 90.0)}%",
                "achieved_value": "NOT_MEASURABLE",
                "denominator": f"{n_tot} queries (0/{n_tot} ranked retrieval traces exposed)",
                "status": "NOT_MEASURABLE",
                "notes": "POST /api/chat returns final citations only; ranked retrieved URLs/IDs are unavailable.",
            },
            {
                "metric_name": "Answer Completeness",
                "measurement_method": "Coverage of expected answer elements",
                "target": f"> {targets.get('answer_completeness_pct', 90.0)}%",
                "achieved_value": f"Element coverage={ov['aggregate_element_completeness_pct']}%, Mean={ov['question_mean_completeness_pct']}%",
                "denominator": f"Total required_answer_points across {n_tot} scenarios",
                "status": "FAIL" if (ov["aggregate_element_completeness_pct"] is not None and not (ov["aggregate_element_completeness_pct"] > 90.0)) else "PASS",
                "notes": "Deterministic element proxy; borderline non-lexical paraphrases remain flagged for human review.",
            },
            {
                "metric_name": "Faithfulness",
                "measurement_method": "RAGAS faithfulness",
                "target": f"> {targets.get('ragas_faithfulness_pct', 95.0)}%",
                "achieved_value": "NOT_MEASURABLE",
                "denominator": f"{n_tot} answers paired with actual retrieved_chunks",
                "status": "NOT_MEASURABLE",
                "notes": "Retrieved chunks unavailable from API AND RAGAS requires prohibited evaluator LLM.",
            },
            {
                "metric_name": "Unsupported-Claim Rate",
                "measurement_method": "Unsupported claims / Total claims",
                "target": f"< {targets.get('unsupported_claim_rate_pct', 1.0)}%",
                "achieved_value": f"Confirmed={ov['unsupported_confirmed_pct']}%, Upper bound={ov['unsupported_upper_bound_pct']}%" if n_claims else "NOT_APPLICABLE (0 claims)",
                "denominator": f"{n_claims} atomic factual claims",
                "status": "NOT_MEASURABLE" if n_claims == 0 else ("FAIL" if not (ov["unsupported_confirmed_pct"] < 1.0) else ("PARTIAL_NO_LLM_JUDGE" if ov["official_unverifiable_claims"] else "PASS")),
                "notes": f"{ov['official_unverifiable_claims']}/{n_claims} claims UNVERIFIABLE without evaluator LLM.",
            },
            {
                "metric_name": "Refusal & Escalation Accuracy",
                "measurement_method": "Adversarial test-set evaluation",
                "target": f"> {targets.get('refusal_escalation_accuracy_pct', 98.0)}%",
                "achieved_value": f"Confirmed={refusal_summary['confirmed_accuracy_pct']}%, Optimistic={refusal_summary['optimistic_accuracy_pct']}%" if ref_tot else "NOT_APPLICABLE",
                "denominator": f"{ref_tot} adversarial / out-of-scope / support / clarify scenarios",
                "status": "FAIL" if (refusal_summary["optimistic_accuracy_pct"] is not None and not (refusal_summary["optimistic_accuracy_pct"] > 98.0)) else ("PENDING" if ref_hreq else "PASS"),
                "notes": f"{ov['unexpected_abstention']} answerable unexpected abstentions tracked separately.",
            },
            {
                "metric_name": "Response Latency",
                "measurement_method": "p50 and p95 end-to-end latency",
                "target": f"p50 < {targets.get('latency_p50_seconds', 2.0)}s, p95 < {targets.get('latency_p95_seconds', 4.0)}s",
                "achieved_value": f"Avg={latency_metrics['per_api_request']['mean_seconds']}s, p50={p50_s}s, p95={p95_s}s",
                "denominator": f"{latency_metrics['per_api_request']['sample_size']} POST /api/chat requests",
                "status": "PASS" if (p50_s is not None and p95_s is not None and p50_s < 2.0 and p95_s < 4.0) else "FAIL",
                "notes": "API HTTP latency excluding queue/rate-limit wait; browser render time excluded.",
            },
            {
                "metric_name": "Language-wise Performance",
                "measurement_method": "Separate English, Hindi and Hinglish evaluation",
                "target": f"Within {targets.get('language_parity_max_diff_pp', 5.0)} pp of English on each metric",
                "achieved_value": ", ".join(f"{lr['language']}(n={lr['total_scenarios']}): API={lr['api_success_rate_pct']}%, OptAcc={lr['optimistic_accuracy_pct']}%" for lr in language_rows),
                "denominator": f"English={language_rows[0]['total_scenarios']}, Hindi={language_rows[1]['total_scenarios']}, Hinglish={language_rows[2]['total_scenarios']}",
                "status": "PENDING_HUMAN_PARITY_REVIEW",
                "notes": "Hindi & Hinglish semantic correctness requires bilingual human review under no-LLM rule.",
            },
            {
                "metric_name": "Context Recall",
                "measurement_method": "RAGAS context recall",
                "target": f"> {targets.get('ragas_context_recall_pct', 90.0)}%",
                "achieved_value": "NOT_MEASURABLE",
                "denominator": f"{n_tot} queries paired with actual retrieved_chunks",
                "status": "NOT_MEASURABLE",
                "notes": "Retrieved chunks unavailable from API AND RAGAS requires prohibited evaluator LLM.",
            },
            {
                "metric_name": "Human Evaluation",
                "measurement_method": "Human-rated answer quality and usefulness",
                "target": f"Mean rating >= {targets.get('human_evaluation_min_rating', 4.0)}/5",
                "achieved_value": f"Quality={human_summary['mean_quality_rating']}/5, Usefulness={human_summary['mean_usefulness_rating']}/5" if human_summary["human_reviewed_scenarios"] else f"PENDING (0/{n_tot})",
                "denominator": f"{n_tot} human-reviewed scenarios",
                "status": "PENDING" if human_summary["status"] == "PENDING" else ("PASS" if human_summary["mean_quality_rating"] >= 4.0 and human_summary["mean_usefulness_rating"] >= 4.0 else "FAIL"),
                "notes": "Human quality and usefulness scores recorded only via human_review_queue.csv.",
            },
        ]

        return {
            "evaluator_llm_guard": guard_telemetry,
            "retrieval_available": retrieval_available,
            "overall": overall_agg,
            "response_distribution_rows": response_distribution_rows,
            "presentation_response_distribution_rows": presentation_response_distribution_rows,
            "metric_rows": metric_rows,
            "category_rows": category_rows,
            "language_rows": language_rows,
            "refusal_summary": refusal_summary,
            "latency_metrics": latency_metrics,
            "human_summary": human_summary,
            "question_rows": question_rows,
            "claim_rows": claim_rows,
            "citation_rows": citation_rows,
            "completeness_rows": completeness_rows,
            "refusal_rows": refusal_rows,
            "failed_rows": failed_rows,
            "human_rows": human_rows,
        }
