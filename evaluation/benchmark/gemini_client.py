"""Phase 3 - Step 6: Secure Google Gen AI SDK client with preflight checks, retries, and budget tracking."""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Any, Type, TypeVar

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel
from tenacity import Retrying, retry_if_exception, stop_after_attempt, wait_exponential

from ingestion.discover_urls import utc_now_iso


logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class PreflightBlockerError(RuntimeError):
    """Raised before making external generation calls when key/model/permission checks fail."""


class GenerationBudgetExceededError(RuntimeError):
    """Raised cleanly when max_requests_per_run or max_total_tokens_budget is reached."""


def _is_retryable_api_error(exc: BaseException) -> bool:
    msg = str(exc).lower()
    if any(tok in msg for tok in ("permission_denied", "unauthenticated", "api_key_invalid", "401", "403")):
        return False
    if "limit: 0" in msg:
        return False
    return any(
        tok in msg
        for tok in ("429", "rate", "quota", "resource_exhausted", "500", "502", "503", "504", "timeout", "temporarily", "validationerror", "json")
    )


class GeminiBenchmarkClient:
    """Wrapper over google-genai Interactions API with key/model preflight, backoff, and token accounting."""

    def __init__(self, benchmark_cfg: dict[str, Any], eval_root: Path) -> None:
        self.benchmark_cfg = benchmark_cfg
        self.gemini_cfg = benchmark_cfg.get("gemini", {})
        self.eval_root = eval_root

        # Load evaluation/.env without overriding already-set process environment vars
        # and NEVER printing/logging secret values.
        env_path = eval_root / ".env"
        if env_path.exists():
            load_dotenv(dotenv_path=env_path, override=False)

        self._api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        self._configured_model = os.environ.get("GEMINI_MODEL", "").strip()
        self._permission_flag = os.environ.get("EXTERNAL_API_PERMISSION_CONFIRMED", "").strip().lower()

        self.client: genai.Client | None = None
        self.active_model: str = ""
        self.candidate_models: list[str] = []

        # Budget & telemetry counters
        self.max_requests = int(self.gemini_cfg.get("max_requests_per_run", 350))
        self.max_total_tokens = int(self.gemini_cfg.get("max_total_tokens_budget", 2500000))
        self.request_delay = float(self.gemini_cfg.get("request_delay_seconds", 0.35))
        self.max_retries = max(1, int(self.gemini_cfg.get("max_retries", 2)))
        self.backoff_min = float(self.gemini_cfg.get("backoff_min_seconds", 1.5))
        self.backoff_max = float(self.gemini_cfg.get("backoff_max_seconds", 15.0))
        self.timeout_seconds = max(10, int(self.gemini_cfg.get("timeout_seconds", 35)))

        self.api_request_count = 0
        self.input_tokens_total = 0
        self.output_tokens_total = 0
        self.thought_tokens_total = 0
        self.api_failures: list[dict[str, Any]] = []
        self.model_failovers: list[dict[str, str]] = []
        self._last_call_monotonic = 0.0

    def _is_forbidden_legacy_model(self, model_name: str) -> bool:
        low = model_name.lower().replace("models/", "")
        prefixes = self.gemini_cfg.get(
            "forbidden_legacy_prefixes",
            ["gemini-1.", "gemini-2.0", "gemini-2.5", "gemini-4-argon"],
        )
        return any(low.startswith(str(p).lower()) for p in prefixes)

    def verify_readiness(self, allow_public_only: bool = True) -> dict[str, Any]:
        """
        Preflight check before any generation calls:
          1. API key present
          2. Competition external API permission confirmed
          3. Authorised public banking content assertion
          4. Live model discovery via client.models.list() confirming an available current model
        """
        if not self._api_key:
            raise PreflightBlockerError(
                "GEMINI_API_KEY is not configured in environment variables or evaluation/.env. "
                "Add GEMINI_API_KEY to evaluation/.env (without committing secrets) and rerun."
            )

        require_perm = bool(self.gemini_cfg.get("require_competition_permission_confirmation", True))
        if require_perm and self._permission_flag not in {"true", "1", "yes"}:
            raise PreflightBlockerError(
                "External API permission check not confirmed: EXTERNAL_API_PERMISSION_CONFIRMED is not 'true'. "
                "Competition doc 1_AI_Discovery.docx specifies isolated AWS Bedrock / ChatGPT API infra support and "
                "requires explicit competition compliance & third-party model/API disclosure. "
                "Confirm competition permission for Google Gemini API and set EXTERNAL_API_PERMISSION_CONFIRMED=true in evaluation/.env."
            )

        if not allow_public_only:
            raise PreflightBlockerError("Refusing to transmit non-public banking content to external APIs.")

        # Validate model choice safely and build fast HTTP timeout options
        http_opts = types.HttpOptions(
            timeout=self.timeout_seconds * 1000,
            retry_options=types.HttpRetryOptions(attempts=1),
        )
        client = genai.Client(api_key=self._api_key, http_options=http_opts)
        available_models: list[str] = []
        try:
            for m in client.models.list():
                name = getattr(m, "name", "") or ""
                short_name = name.replace("models/", "")
                if short_name:
                    available_models.append(short_name)
        except Exception as exc:  # noqa: BLE001
            self.api_failures.append(
                {
                    "timestamp": utc_now_iso(),
                    "stage": "preflight_models_list",
                    "error": type(exc).__name__,
                }
            )
            raise PreflightBlockerError(
                f"Failed to verify available Gemini models via client.models.list(): {type(exc).__name__}"
            ) from exc

        preferred = list(
            self.gemini_cfg.get(
                "preferred_models",
                ["gemini-4-hydrogen", "gemini-4-neon", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"],
            )
        )
        selected_model = ""
        if self._configured_model:
            req_model = self._configured_model.replace("models/", "")
            if self._is_forbidden_legacy_model(req_model):
                raise PreflightBlockerError(
                    f"Configured GEMINI_MODEL '{req_model}' is a legacy/deprecated model. "
                    f"Choose a current available model such as: {preferred}"
                )
            if req_model not in available_models:
                raise PreflightBlockerError(
                    f"Configured GEMINI_MODEL '{req_model}' was not found in available API models for this key. "
                    f"Available non-legacy candidates: {[m for m in preferred if m in available_models][:5]}"
                )
            selected_model = req_model
        else:
            for cand in preferred:
                if cand in available_models and not self._is_forbidden_legacy_model(cand):
                    selected_model = cand
                    break

        if not selected_model:
            raise PreflightBlockerError(
                "No preferred current Gemini model found in models.list() for the supplied API key. "
                "Set GEMINI_MODEL explicitly in evaluation/.env."
            )

        self.client = client
        self.active_model = selected_model
        self.candidate_models = [selected_model] + [
            m
            for m in preferred
            if m in available_models and m != selected_model and not self._is_forbidden_legacy_model(m)
        ]
        logger.info(
            "Gemini preflight verified cleanly: active_model=%s (fallbacks=%s)",
            self.active_model,
            self.candidate_models[1:],
        )
        return {
            "ready": True,
            "active_model": self.active_model,
            "fallback_models": self.candidate_models[1:],
            "available_model_count": len(available_models),
        }

    def _respect_rate_and_budget(self) -> None:
        if self.api_request_count >= self.max_requests:
            raise GenerationBudgetExceededError(
                f"Reached max_requests_per_run budget ({self.max_requests}). Checkpoints preserved."
            )
        used_tokens = self.input_tokens_total + self.output_tokens_total + self.thought_tokens_total
        if used_tokens >= self.max_total_tokens:
            raise GenerationBudgetExceededError(
                f"Reached max_total_tokens_budget ({used_tokens} >= {self.max_total_tokens}). Checkpoints preserved."
            )
        if self.request_delay > 0 and self._last_call_monotonic > 0:
            elapsed = time.monotonic() - self._last_call_monotonic
            if elapsed < self.request_delay:
                time.sleep(self.request_delay - elapsed)

    def generate_structured(
        self,
        prompt: str,
        system_instruction: str,
        response_schema: Type[T],
        task_label: str = "generation",
    ) -> T:
        """
        Invoke Gemini Interactions API returning strictly schema-validated Pydantic JSON.
        Uses store=False to avoid unnecessary remote retention of prompts.
        """
        if self.client is None or not self.active_model:
            raise PreflightBlockerError("Gemini client is not initialized; call verify_readiness() first.")

        self._respect_rate_and_budget()

        temperature = float(self.gemini_cfg.get("temperature", 0.3))
        max_output_tokens = int(self.gemini_cfg.get("max_output_tokens", 8192))
        store_flag = bool(self.gemini_cfg.get("store_interactions", False))

        models_to_try = [self.active_model] + [m for m in self.candidate_models if m != self.active_model]
        # Allow a second pass after brief cooldown ONLY on transient server spikes (503/timeout)
        attempts_schedule = [(m, False) for m in models_to_try] + [
            (m, True) for m in models_to_try[:2]
        ]
        last_exc: Exception | None = None

        for idx, (model_name, after_cooldown) in enumerate(attempts_schedule):
            if model_name not in self.candidate_models and model_name != self.active_model:
                continue
            if after_cooldown:
                logger.info("Cooldown 12s before retrying '%s' after transient service wave...", model_name)
                time.sleep(12.0)

            retryer = Retrying(
                retry=retry_if_exception(_is_retryable_api_error),
                stop=stop_after_attempt(self.max_retries),
                wait=wait_exponential(min=self.backoff_min, max=self.backoff_max),
                reraise=True,
            )
            try:
                for attempt in retryer:
                    with attempt:
                        self._respect_rate_and_budget()
                        self._last_call_monotonic = time.monotonic()
                        self.api_request_count += 1
                        interaction = self.client.interactions.create(
                            model=model_name,
                            input=prompt,
                            system_instruction=system_instruction,
                            store=store_flag,
                            generation_config={
                                "temperature": temperature,
                                "max_output_tokens": max_output_tokens,
                            },
                            response_format={
                                "type": "text",
                                "mime_type": "application/json",
                                "schema": response_schema.model_json_schema(),
                            },
                        )
                        usage = getattr(interaction, "usage", None)
                        if usage is not None:
                            in_tok = int(getattr(usage, "total_input_tokens", 0) or getattr(usage, "input_tokens", 0) or 0)
                            out_tok = int(getattr(usage, "total_output_tokens", 0) or getattr(usage, "output_tokens", 0) or 0)
                            th_tok = int(getattr(usage, "total_thought_tokens", 0) or 0)
                            self.input_tokens_total += in_tok
                            self.output_tokens_total += out_tok
                            self.thought_tokens_total += th_tok

                        raw_text = getattr(interaction, "output_text", None) or ""
                        if not raw_text.strip():
                            raise ValueError(f"Empty JSON output from model '{model_name}' for task '{task_label}'")

                        parsed = response_schema.model_validate_json(raw_text)
                        if model_name != self.active_model:
                            self.model_failovers.append(
                                {"from": self.active_model, "to": model_name, "task": task_label}
                            )
                            self.active_model = model_name
                            # Keep newly working model first in candidate_models
                            if model_name in self.candidate_models:
                                self.candidate_models.remove(model_name)
                                self.candidate_models.insert(0, model_name)
                        return parsed
            except GenerationBudgetExceededError:
                raise
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                err_str = str(exc)
                err_short = f"{type(exc).__name__}: {err_str[:220]}"
                self.api_failures.append(
                    {"timestamp": utc_now_iso(), "model": model_name, "task": task_label, "error": err_short}
                )
                logger.warning("Gemini API error on %s (%s): %s", model_name, task_label, err_short)

                # Permanently retire zero-quota Free Tier models; demote slow/transiently-failing models
                if "limit: 0" in err_str.lower() or "free tier" in err_str.lower():
                    if model_name in self.candidate_models:
                        self.candidate_models.remove(model_name)
                    if idx + 1 < len(attempts_schedule):
                        continue
                elif _is_retryable_api_error(exc) and idx + 1 < len(attempts_schedule):
                    if not after_cooldown and model_name in self.candidate_models:
                        self.candidate_models.remove(model_name)
                        self.candidate_models.append(model_name)
                    logger.warning(
                        "Failing over from '%s' to '%s' for subsequent requests...",
                        model_name,
                        attempts_schedule[idx + 1][0],
                    )
                    continue
                raise

        if last_exc is not None:
            raise last_exc
        raise RuntimeError(f"Unexpected retry exit for {task_label}")

    def usage_summary(self) -> dict[str, Any]:
        return {
            "active_model": self.active_model or None,
            "api_request_count": self.api_request_count,
            "input_tokens": self.input_tokens_total,
            "output_tokens": self.output_tokens_total,
            "thought_tokens": self.thought_tokens_total,
            "total_tokens": self.input_tokens_total + self.output_tokens_total + self.thought_tokens_total,
            "model_failovers": self.model_failovers,
            "api_failures_count": len(self.api_failures),
            "api_failures": self.api_failures,
        }
