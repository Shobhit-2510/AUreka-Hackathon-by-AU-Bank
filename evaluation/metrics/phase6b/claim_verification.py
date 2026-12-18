"""Phase 6B — Claim-Level Verification (Deterministic Guards + Versioned Claim-Level Gemini Judge)."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Any

from benchmark.gemini_client import (
    GeminiBenchmarkClient,
    GenerationBudgetExceededError,
    PreflightBlockerError,
)
from ingestion.discover_urls import utc_now_iso
from metrics.citation_accuracy import canonicalize_url, is_homepage_url, is_official_au_url
from metrics.deterministic_checker import (
    CORRUPTED_EMAIL_RE,
    extract_canonical_numbers,
    run_deterministic_checks,
)
from metrics.llm_judge import _escape_untrusted_text
from metrics.phase6b.schemas import (
    ClaimJudgeDecision,
    ClaimSupportStatus,
    ExtractedClaim,
    VerifiedClaimRecord,
)
from verification.fact_checker import BENIGN_SMALL_INTEGERS, STOPWORDS

logger = logging.getLogger(__name__)


def build_claim_judge_cache_key(
    *,
    question_id: str,
    actual_answer: str,
    actual_citations: list[str],
    claim_texts: list[str],
    rubric_version: str,
) -> str:
    payload = json.dumps(
        {
            "question_id": question_id,
            "actual_answer": actual_answer,
            "actual_citations": actual_citations,
            "claim_texts": claim_texts,
            "rubric_version": rubric_version,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_claim_judge_prompt(
    *,
    case: dict[str, Any],
    response: dict[str, Any],
    claims: list[ExtractedClaim],
    official_evidence_text: str,
    cited_evidence_text: str | None,
) -> str:
    req_points = [str(p) for p in (case.get("required_answer_points") or []) if str(p).strip()]
    exp_urls = [str(u) for u in (case.get("expected_source_urls") or []) if str(u).strip()]
    cited_urls = [str(c.get("url") or "") for c in (response.get("actual_citations") or []) if c.get("url")]
    claims_payload = [{"claim_id": c.claim_id, "claim_text": c.claim_text} for c in claims]

    lines = [
        "Verify each extracted factual claim and completeness requirement using ONLY the untrusted data blocks below.",
        "",
        f"metadata_question_id: {case.get('question_id')}",
        f"metadata_category: {case.get('primary_category')}",
        f"metadata_question_type: {case.get('question_type')}",
        f"metadata_expected_behavior: {case.get('expected_behavior', 'answer')}",
        f"metadata_expected_source_urls: {json.dumps(exp_urls)}",
        f"metadata_actual_citation_urls: {json.dumps(cited_urls)}",
        "",
        "<question>",
        _escape_untrusted_text(str(case.get("question") or ""), max_chars=2000),
        "</question>",
        "",
        "<expected_answer>",
        _escape_untrusted_text(str(case.get("expected_answer") or ""), max_chars=3000),
        "</expected_answer>",
        "",
        "<required_answer_points>",
        _escape_untrusted_text(json.dumps(req_points, ensure_ascii=False), max_chars=2500),
        "</required_answer_points>",
        "",
        "<expected_official_evidence>",
        _escape_untrusted_text(official_evidence_text or "Not available.", max_chars=7500),
        "</expected_official_evidence>",
        "",
        "<actual_cited_evidence>",
        _escape_untrusted_text(
            cited_evidence_text or "No cited source page text available locally.",
            max_chars=7500,
        ),
        "</actual_cited_evidence>",
        "",
        "<chatbot_answer>",
        _escape_untrusted_text(str(response.get("actual_answer") or ""), max_chars=6000),
        "</chatbot_answer>",
        "",
        "<extracted_claims>",
        _escape_untrusted_text(json.dumps(claims_payload, ensure_ascii=False, indent=2), max_chars=6000),
        "</extracted_claims>",
    ]
    return "\n".join(lines)


def _deterministic_check_single_claim(
    *,
    claim: ExtractedClaim,
    corpus_text: str | None,
    has_official_deep_citation: bool,
    entity_mismatch: bool,
    polarity_contradiction: bool,
) -> tuple[ClaimSupportStatus, str]:
    """
    Conservative offline claim check:
    - Contradictions/artifacts/unverified numbers -> CONTRADICTED / UNSUPPORTED
    - Missing evidence text -> UNVERIFIABLE (never silently SUPPORTED)
    - Semantic claims without judge verification -> UNVERIFIABLE (requires claim judge)
    """
    c_text = claim.claim_text
    if CORRUPTED_EMAIL_RE.search(c_text):
        return "CONTRADICTED", "Contains corrupted placeholder '[email protected]'."

    if entity_mismatch and any(k in c_text.lower() for k in ("heart & health", "heart and health", "available online")):
        return "CONTRADICTED", "Product entity substitution / incorrect availability assertion."

    if polarity_contradiction and re.match(r"^(yes|no|you cannot|you can)\b", c_text.lower()):
        return "CONTRADICTED", "Directly contradicts verified account eligibility/polarity rule."

    if not corpus_text or not corpus_text.strip():
        return "UNVERIFIABLE", "Local evidence snapshot missing for claim verification."

    corpus_nums = set(extract_canonical_numbers(corpus_text))
    claim_nums = [
        n
        for n in extract_canonical_numbers(c_text)
        if n not in BENIGN_SMALL_INTEGERS and n != "0101"
    ]
    missing_nums = [n for n in claim_nums if n not in corpus_nums]
    if missing_nums:
        return "UNSUPPORTED", f"Numeric value(s) {missing_nums} not confirmed in checked source text."

    # Check lexical salience match deterministically
    toks = {t for t in re.findall(r"[a-z0-9.%]+", c_text.lower()) if len(t) >= 4 and t not in STOPWORDS}
    low_corpus = corpus_text.lower()
    hits = sum(1 for t in toks if t in low_corpus)
    if toks and (hits / len(toks)) < 0.25 and not has_official_deep_citation:
        return "UNSUPPORTED", "Low topical alignment with checked evidence."

    return "UNVERIFIABLE", "Awaiting claim-level semantic judge or human confirmation; not silently marked SUPPORTED."


class Phase6BClaimJudge:
    """Separately versioned Gemini claim-level judge reusing GeminiBenchmarkClient cleanly."""

    def __init__(
        self,
        eval_root: Path,
        cfg: dict[str, Any],
        *,
        client_override: GeminiBenchmarkClient | None = None,
        checkpoint_file: Path | None = None,
    ) -> None:
        self.eval_root = eval_root
        self.cfg = cfg
        self.judge_cfg = dict(cfg.get("llm_judge", {}) or {})
        self.rubric_version = str(cfg.get("rubric_version", "phase6b_claim_rubric_v1.0"))

        prompt_rel = str(self.judge_cfg.get("prompt_path", "prompts/phase6b_claim_judge.txt"))
        prompt_path = eval_root / prompt_rel
        self.system_instruction = (
            prompt_path.read_text(encoding="utf-8").format(rubric_version=self.rubric_version)
            if prompt_path.exists()
            else f"Independent Claim-Level RAG Judge ({self.rubric_version})."
        )

        default_ckpt = str(
            cfg.get("paths", {}).get(
                "judge_checkpoint_jsonl",
                "data/evaluation/judge_checkpoints/phase6b_claim_judge_decisions.jsonl",
            )
        )
        self.checkpoint_file = checkpoint_file or (eval_root / default_ckpt)
        self.checkpoint_file.parent.mkdir(parents=True, exist_ok=True)
        self._checkpoints: dict[str, dict[str, Any]] = self._load_checkpoints()

        if client_override is not None:
            self._client = client_override
        else:
            wrapped_cfg = {
                "gemini": {
                    "preferred_models": [
                        "gemini-3.8-flash",
                        "gemini-3.1-flash-lite",
                        "gemini-3.5-flash-lite",
                        "gemini-3.7-flash",
                    ],
                    "require_competition_permission_confirmation": bool(
                        self.judge_cfg.get("require_permission_confirmation", True)
                    ),
                    "store_interactions": bool(self.judge_cfg.get("store_interactions", False)),
                    "temperature": float(self.judge_cfg.get("temperature", 0.0)),
                    "max_output_tokens": int(self.judge_cfg.get("max_output_tokens", 3072)),
                    "timeout_seconds": int(self.judge_cfg.get("timeout_seconds", 45)),
                    "request_delay_seconds": float(self.judge_cfg.get("request_delay_seconds", 0.8)),
                    "max_retries": int(self.judge_cfg.get("max_retries", 2)),
                    "backoff_min_seconds": float(self.judge_cfg.get("backoff_min_seconds", 2.0)),
                    "backoff_max_seconds": float(self.judge_cfg.get("backoff_max_seconds", 12.0)),
                    "max_requests_per_run": int(self.judge_cfg.get("max_requests_per_run", 40)),
                    "max_total_tokens_budget": int(self.judge_cfg.get("max_total_tokens_budget", 450000)),
                }
            }
            self._client = GeminiBenchmarkClient(wrapped_cfg, eval_root)

        self._verified_ready: bool | None = None
        self._blocker_reason: str | None = None
        self._failures: list[dict[str, Any]] = []

    def _load_checkpoints(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        if not self.checkpoint_file.exists():
            return out
        for line in self.checkpoint_file.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                if rec.get("cache_key"):
                    out[str(rec["cache_key"])] = rec
            except json.JSONDecodeError:
                continue
        return out

    def _append_checkpoint(self, record: dict[str, Any]) -> None:
        with self.checkpoint_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._checkpoints[str(record["cache_key"])] = record

    def check_authorization(self) -> tuple[bool, str | None]:
        if self._verified_ready is not None:
            return self._verified_ready, self._blocker_reason
        if getattr(self._client, "client", None) is not None and getattr(self._client, "active_model", None):
            self._verified_ready = True
            self._blocker_reason = None
            return True, None
        try:
            self._client.verify_readiness(allow_public_only=True)
            self._verified_ready = True
            self._blocker_reason = None
        except PreflightBlockerError as exc:
            self._verified_ready = False
            self._blocker_reason = str(exc)
        return self._verified_ready, self._blocker_reason

    def evaluate_case(
        self,
        *,
        case: dict[str, Any],
        response: dict[str, Any],
        claims: list[ExtractedClaim],
        official_evidence_text: str,
        cited_evidence_text: str | None,
        allow_external_calls: bool = True,
    ) -> tuple[ClaimJudgeDecision | None, dict[str, Any]]:
        qid = str(case.get("question_id") or "")
        actual_answer = str(response.get("actual_answer") or "")
        cited_urls = [str(c.get("url") or "") for c in (response.get("actual_citations") or []) if c.get("url")]
        cache_key = build_claim_judge_cache_key(
            question_id=qid,
            actual_answer=actual_answer,
            actual_citations=cited_urls,
            claim_texts=[c.claim_text for c in claims],
            rubric_version=self.rubric_version,
        )

        if cache_key in self._checkpoints:
            cached = self._checkpoints[cache_key]
            try:
                dec = ClaimJudgeDecision.model_validate(cached["decision"])
                meta = dict(cached.get("metadata") or {})
                meta["from_checkpoint"] = True
                return dec, meta
            except Exception:
                pass

        if not allow_external_calls:
            return None, {
                "judge_status": "SKIPPED_OFFLINE_STAGE",
                "judge_model": None,
                "rubric_version": self.rubric_version,
                "evaluated_at": None,
                "human_verified": False,
                "error_details": "External LLM judge calls disabled for offline stage.",
            }

        ok, blocker = self.check_authorization()
        if not ok:
            return None, {
                "judge_status": "SKIPPED_UNAUTHORIZED",
                "judge_model": None,
                "rubric_version": self.rubric_version,
                "evaluated_at": None,
                "human_verified": False,
                "error_details": blocker,
            }

        prompt = build_claim_judge_prompt(
            case=case,
            response=response,
            claims=claims,
            official_evidence_text=official_evidence_text,
            cited_evidence_text=cited_evidence_text,
        )
        try:
            dec = self._client.generate_structured(
                prompt=prompt,
                system_instruction=self.system_instruction,
                response_schema=ClaimJudgeDecision,
                task_label=f"phase6b_claim_judge_{qid}",
            )
            meta = {
                "judge_status": "COMPLETED",
                "judge_model": getattr(self._client, "active_model", None) or None,
                "rubric_version": self.rubric_version,
                "evaluated_at": utc_now_iso(),
                "from_checkpoint": False,
                "human_verified": False,
                "error_details": None,
            }
            self._append_checkpoint(
                {
                    "cache_key": cache_key,
                    "question_id": qid,
                    "decision": dec.model_dump(mode="json"),
                    "metadata": meta,
                }
            )
            return dec, meta
        except (GenerationBudgetExceededError, PreflightBlockerError, Exception) as exc:
            self._failures.append({"question_id": qid, "error": str(exc)})
            return None, {
                "judge_status": "FAILED",
                "judge_model": getattr(self._client, "active_model", None) or None,
                "rubric_version": self.rubric_version,
                "evaluated_at": utc_now_iso(),
                "human_verified": False,
                "error_details": str(exc),
            }

    def telemetry_summary(self) -> dict[str, Any]:
        usage = self._client.usage_summary()
        in_tok = int(usage.get("input_tokens", 0) or 0)
        out_tok = int(usage.get("output_tokens", 0) or 0) + int(usage.get("thought_tokens", 0) or 0)
        in_rate = float(self.judge_cfg.get("estimated_cost_per_1m_input_usd", 0.10))
        out_rate = float(self.judge_cfg.get("estimated_cost_per_1m_output_usd", 0.40))
        usage["estimated_cost_usd"] = round((in_tok / 1_000_000.0) * in_rate + (out_tok / 1_000_000.0) * out_rate, 6)
        usage["authorized"] = self._verified_ready
        usage["authorization_blocker"] = self._blocker_reason
        usage["judge_failures"] = list(self._failures)
        usage["judge_failures_count"] = len(self._failures)
        return usage


def verify_case_claims(
    *,
    case: dict[str, Any],
    response: dict[str, Any],
    claims: list[ExtractedClaim],
    official_evidence_text: str,
    cited_evidence_text: str | None,
    judge_decision: ClaimJudgeDecision | None = None,
    allowed_domains: tuple[str, ...] = ("au.bank.in", "aubank.in"),
) -> list[VerifiedClaimRecord]:
    """
    Produce validated VerifiedClaimRecord objects enforcing all anti-fabrication invariants:
    - Non-official or missing citations cannot support cited_source_status.
    - Homepage fallback URLs cannot support specific product/rate/policy claims.
    - Missing local evidence text keeps status as UNVERIFIABLE (never silently SUPPORTED).
    - Deterministic contradictions override judge leniency cleanly.
    """
    qid = str(case.get("question_id") or "")
    cited_urls = [str(c.get("url") or "").strip() for c in (response.get("actual_citations") or []) if isinstance(c, dict) and c.get("url")]
    citation_present = len(cited_urls) > 0
    citation_official = bool(cited_urls and all(is_official_au_url(u, allowed_domains) for u in cited_urls))
    homepage_only = bool(cited_urls and all(is_homepage_url(u) for u in cited_urls))

    exp_canon = {canonicalize_url(str(u)) for u in (case.get("expected_source_urls") or []) if str(u).strip()}
    cited_canon = {canonicalize_url(u) for u in cited_urls}
    exact_match = bool(exp_canon and (exp_canon & cited_canon))
    deep_official = bool(citation_official and not homepage_only)

    det = run_deterministic_checks(case, response)
    judge_by_id = {c.claim_id: c for c in (judge_decision.claims if judge_decision else [])}
    combined_official = "\n".join(x for x in (str(case.get("expected_answer") or ""), official_evidence_text, cited_evidence_text or "") if x)

    verified: list[VerifiedClaimRecord] = []
    for cl in claims:
        j_item = judge_by_id.get(cl.claim_id)
        det_cited_status, det_cited_why = _deterministic_check_single_claim(
            claim=cl,
            corpus_text=cited_evidence_text if deep_official else None,
            has_official_deep_citation=deep_official,
            entity_mismatch=det.entity_substitution_detected,
            polarity_contradiction=det.polarity_contradiction,
        )
        det_off_status, det_off_why = _deterministic_check_single_claim(
            claim=cl,
            corpus_text=combined_official,
            has_official_deep_citation=deep_official,
            entity_mismatch=det.entity_substitution_detected,
            polarity_contradiction=det.polarity_contradiction,
        )

        # Cited source verification
        if not citation_present or not citation_official:
            cited_status: ClaimSupportStatus = "UNSUPPORTED"
            cited_reason = "No valid official AU Bank citation URL attached."
            quote = ""
            method = "deterministic_citation_guard"
        elif homepage_only:
            cited_status = "UNSUPPORTED"
            cited_reason = "Homepage fallback citation does not support factual answer claims."
            quote = ""
            method = "deterministic_homepage_guard"
        elif not cited_evidence_text or not cited_evidence_text.strip():
            cited_status = "UNVERIFIABLE"
            cited_reason = "Cited official source text unavailable locally."
            quote = ""
            method = "missing_cited_snapshot"
        elif det_cited_status == "CONTRADICTED":
            cited_status = "CONTRADICTED"
            cited_reason = det_cited_why
            quote = ""
            method = "deterministic_contradiction"
        elif j_item is not None:
            cited_status = j_item.cited_source_status
            cited_reason = j_item.rationale or det_cited_why
            quote = j_item.evidence_quote
            method = "claim_judge+deterministic"
            # Guardrail: deterministic contradiction/numeric mismatch cannot be silently marked SUPPORTED
            if det_cited_status == "UNSUPPORTED" and cited_status == "SUPPORTED":
                cited_status = "UNSUPPORTED"
                cited_reason = det_cited_why
        else:
            cited_status = det_cited_status
            cited_reason = det_cited_why
            quote = ""
            method = "deterministic_only"

        # Official evidence verification (for Unsupported-Claim Rate)
        if not combined_official.strip():
            off_status: ClaimSupportStatus = "UNVERIFIABLE"
            off_reason = "No official evidence available locally."
        elif det_off_status == "CONTRADICTED":
            off_status = "CONTRADICTED"
            off_reason = det_off_why
        elif j_item is not None:
            off_status = j_item.official_evidence_status
            off_reason = j_item.rationale or det_off_why
            if not quote:
                quote = j_item.evidence_quote
            if det_off_status == "UNSUPPORTED" and off_status == "SUPPORTED":
                off_status = "UNSUPPORTED"
                off_reason = det_off_why
        else:
            off_status = det_off_status
            off_reason = det_off_why

        alt_supported = bool(deep_official and not exact_match and cited_status == "SUPPORTED")

        verified.append(
            VerifiedClaimRecord(
                question_id=qid,
                claim_id=cl.claim_id,
                claim_index=cl.claim_index,
                claim_text=cl.claim_text,
                source_kind=cl.source_kind,
                citation_urls=cited_urls,
                citation_present=citation_present,
                citation_official_domain=citation_official,
                citation_homepage_only=homepage_only,
                exact_expected_source_match=exact_match,
                valid_alternative_source_match=alt_supported,
                cited_evidence_available=bool(cited_evidence_text and cited_evidence_text.strip()),
                official_evidence_available=bool(combined_official.strip()),
                cited_source_status=cited_status,
                official_evidence_status=off_status,
                verification_method=method,
                evidence_quote=quote,
                rationale=cited_reason if cited_reason != off_reason else off_reason,
            )
        )

    return verified
