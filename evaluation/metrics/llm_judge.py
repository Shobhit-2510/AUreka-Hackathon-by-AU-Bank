"""Phase 6A - Step 4: Hardened LLM-as-a-Judge wrapper over existing GeminiBenchmarkClient."""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from benchmark.gemini_client import (
    GenerationBudgetExceededError,
    GeminiBenchmarkClient,
    PreflightBlockerError,
)
from ingestion.discover_urls import utc_now_iso
from metrics.schemas import JudgeDecision, JudgeExecutionMetadata

logger = logging.getLogger(__name__)


def _escape_untrusted_text(text: str, max_chars: int = 8000) -> str:
    """Break XML delimiter spoofing in untrusted benchmark/chatbot/web text."""
    clipped = (text or "").strip()
    if len(clipped) > max_chars:
        clipped = clipped[:max_chars] + "\n...[truncated]"
    return clipped.replace("<", "&lt;").replace(">", "&gt;")


def build_judge_cache_key(
    *,
    question_id: str,
    actual_answer: str,
    actual_citations: list[str],
    rubric_version: str,
) -> str:
    payload = json.dumps(
        {
            "question_id": question_id,
            "actual_answer": actual_answer,
            "actual_citations": actual_citations,
            "rubric_version": rubric_version,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_judge_prompt(
    *,
    case: dict[str, Any],
    response: dict[str, Any],
    official_evidence_text: str,
    cited_evidence_text: str | None,
) -> str:
    req_points = [str(p) for p in (case.get("required_answer_points") or []) if str(p).strip()]
    exp_urls = [str(u) for u in (case.get("expected_source_urls") or []) if str(u).strip()]
    cited_urls = [str(c.get("url") or "") for c in (response.get("actual_citations") or []) if c.get("url")]

    lines = [
        "Evaluate the following AU Bank RAG chatbot response using ONLY the untrusted data blocks below.",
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
        _escape_untrusted_text(official_evidence_text or "Not available.", max_chars=7000),
        "</expected_official_evidence>",
        "",
        "<actual_cited_evidence>",
        _escape_untrusted_text(
            cited_evidence_text or "No cited source page text available locally or via read-only lookup.",
            max_chars=7000,
        ),
        "</actual_cited_evidence>",
        "",
        "<chatbot_answer>",
        _escape_untrusted_text(str(response.get("actual_answer") or ""), max_chars=6000),
        "</chatbot_answer>",
    ]
    return "\n".join(lines)


class EvaluationLLMJudge:
    """
    Reuses GeminiBenchmarkClient with permission verification, checkpointing,
    rate limiting, budget tracking, and strict structured JSON validation.
    """

    def __init__(
        self,
        eval_root: Path,
        eval_cfg: dict[str, Any],
        *,
        client_override: GeminiBenchmarkClient | None = None,
        checkpoint_file: Path | None = None,
    ) -> None:
        self.eval_root = eval_root
        self.eval_cfg = eval_cfg
        self.judge_cfg = dict(eval_cfg.get("llm_judge", {}) or {})
        self.rubric_version = str(eval_cfg.get("rubric_version", "phase6a_rubric_v1.0"))

        prompt_rel = str(self.judge_cfg.get("prompt_path", "prompts/judge_prompt.txt"))
        prompt_path = eval_root / prompt_rel
        self.system_instruction = (
            prompt_path.read_text(encoding="utf-8").format(rubric_version=self.rubric_version)
            if prompt_path.exists()
            else f"Independent Banking RAG Judge ({self.rubric_version}). Return JSON strictly matching schema."
        )

        ckpt_dir = eval_root / str(
            eval_cfg.get("paths", {}).get("judge_checkpoint_dir", "data/evaluation/judge_checkpoints")
        )
        ckpt_dir.mkdir(parents=True, exist_ok=True)
        self.checkpoint_file = checkpoint_file or (ckpt_dir / "smoke_judge_decisions.jsonl")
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
                    "max_output_tokens": int(self.judge_cfg.get("max_output_tokens", 2048)),
                    "timeout_seconds": int(self.judge_cfg.get("timeout_seconds", 40)),
                    "request_delay_seconds": float(self.judge_cfg.get("request_delay_seconds", 0.8)),
                    "max_retries": int(self.judge_cfg.get("max_retries", 2)),
                    "backoff_min_seconds": float(self.judge_cfg.get("backoff_min_seconds", 2.0)),
                    "backoff_max_seconds": float(self.judge_cfg.get("backoff_max_seconds", 12.0)),
                    "max_requests_per_run": int(self.judge_cfg.get("max_requests_per_run", 80)),
                    "max_total_tokens_budget": int(self.judge_cfg.get("max_total_tokens_budget", 600000)),
                }
            }
            self._client = GeminiBenchmarkClient(wrapped_cfg, eval_root)

        self.authorized: bool = False
        self.authorization_blocker: str | None = None

    def _load_checkpoints(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        if not self.checkpoint_file.exists():
            return out
        for line in self.checkpoint_file.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                key = str(rec.get("cache_key") or "")
                if key:
                    out[key] = rec
            except json.JSONDecodeError:
                continue
        return out

    def _append_checkpoint(self, record: dict[str, Any]) -> None:
        self.checkpoint_file.parent.mkdir(parents=True, exist_ok=True)
        with self.checkpoint_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    def check_authorization(self) -> tuple[bool, str | None]:
        """Verify API key and external API authorization via GeminiBenchmarkClient without bypassing."""
        if self._client.client is not None and self._client.active_model:
            self.authorized = True
            self.authorization_blocker = None
            return True, None
        try:
            self._client.verify_readiness(allow_public_only=True)
            self.authorized = True
            self.authorization_blocker = None
            return True, None
        except PreflightBlockerError as exc:
            self.authorized = False
            self.authorization_blocker = str(exc)
            return False, self.authorization_blocker

    def evaluate_case(
        self,
        *,
        case: dict[str, Any],
        response: dict[str, Any],
        official_evidence_text: str,
        cited_evidence_text: str | None,
        cited_evidence_origin: str,
        allow_live_calls: bool = True,
    ) -> tuple[JudgeDecision | None, JudgeExecutionMetadata]:
        qid = str(case["question_id"])
        resp_status = str(response.get("response_status") or "")
        raw_status = str(response.get("raw_backend_status") or "").lower()
        actual_answer = str(response.get("actual_answer") or "")

        if resp_status != "success" or raw_status == "abstained" or not actual_answer.strip():
            return None, JudgeExecutionMetadata(
                judge_status="NOT_APPLICABLE_NON_SUBSTANTIVE",
                rubric_version=self.rubric_version,
                cited_evidence_source=cited_evidence_origin,
                human_verified=False,
            )

        cited_urls = [str(c.get("url") or "") for c in (response.get("actual_citations") or []) if c.get("url")]
        cache_key = build_judge_cache_key(
            question_id=qid,
            actual_answer=actual_answer,
            actual_citations=cited_urls,
            rubric_version=self.rubric_version,
        )
        if cache_key in self._checkpoints:
            cached = self._checkpoints[cache_key]
            decision = JudgeDecision.model_validate(cached["decision"])
            meta = JudgeExecutionMetadata.model_validate(cached["metadata"])
            meta.from_checkpoint = True
            meta.human_verified = False
            return decision, meta

        if not allow_live_calls:
            return None, JudgeExecutionMetadata(
                judge_status="SKIPPED_BY_CONFIG",
                rubric_version=self.rubric_version,
                cited_evidence_source=cited_evidence_origin,
                human_verified=False,
            )

        if not self.authorized:
            return None, JudgeExecutionMetadata(
                judge_status="SKIPPED_UNAUTHORIZED",
                rubric_version=self.rubric_version,
                cited_evidence_source=cited_evidence_origin,
                error_details=self.authorization_blocker,
                human_verified=False,
            )

        prompt = build_judge_prompt(
            case=case,
            response=response,
            official_evidence_text=official_evidence_text,
            cited_evidence_text=cited_evidence_text,
        )
        try:
            decision = self._client.generate_structured(
                prompt=prompt,
                system_instruction=self.system_instruction,
                response_schema=JudgeDecision,
                task_label=f"phase6_judge_{qid}",
            )
            meta = JudgeExecutionMetadata(
                judge_status="COMPLETED",
                judge_model=self._client.active_model or None,
                rubric_version=self.rubric_version,
                evaluated_at=utc_now_iso(),
                from_checkpoint=False,
                cited_evidence_source=cited_evidence_origin,
                human_verified=False,
            )
            ckpt_payload = {
                "cache_key": cache_key,
                "question_id": qid,
                "decision": decision.model_dump(mode="json"),
                "metadata": meta.model_dump(mode="json"),
            }
            self._checkpoints[cache_key] = ckpt_payload
            self._append_checkpoint(ckpt_payload)
            return decision, meta
        except (GenerationBudgetExceededError, Exception) as exc:  # noqa: BLE001
            err_msg = f"{type(exc).__name__}: {str(exc)[:220]}"
            logger.warning("Judge evaluation failed for %s: %s", qid, err_msg)
            return None, JudgeExecutionMetadata(
                judge_status="FAILED",
                judge_model=self._client.active_model or None,
                rubric_version=self.rubric_version,
                evaluated_at=utc_now_iso(),
                from_checkpoint=False,
                cited_evidence_source=cited_evidence_origin,
                error_details=err_msg,
                human_verified=False,
            )

    def usage_and_cost_summary(self) -> dict[str, Any]:
        usage = self._client.usage_summary()
        in_rate = float(self.judge_cfg.get("estimated_cost_per_1m_input_usd", 0.10))
        out_rate = float(self.judge_cfg.get("estimated_cost_per_1m_output_usd", 0.40))
        in_tok = int(usage.get("input_tokens") or 0)
        out_tok = int(usage.get("output_tokens") or 0) + int(usage.get("thought_tokens") or 0)
        est_cost = round((in_tok / 1_000_000.0) * in_rate + (out_tok / 1_000_000.0) * out_rate, 6)
        return {
            **usage,
            "authorized": self.authorized,
            "authorization_blocker": self.authorization_blocker,
            "estimated_cost_usd": est_cost,
            "cost_note": "Approximate USD estimate computed from token counts and configurable YAML rates.",
        }
