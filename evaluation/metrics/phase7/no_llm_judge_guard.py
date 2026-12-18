"""Phase 7 Mandatory Guardrail: Strictly Forbid Any LLM-as-a-Judge Calls or Judge Checkpoints."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator


class NoEvaluatorLLMViolationError(RuntimeError):
    """Raised immediately if any code attempts an evaluator LLM call or loads judge caches in Phase 7."""


@contextmanager
def assert_no_evaluator_llm_calls() -> Iterator[dict[str, Any]]:
    """
    Runtime guard blocking GeminiBenchmarkClient, Phase 6A/6B judge wrappers, and google.genai.Client
    calls inside Phase 7 evaluation scoring while leaving backend chatbot HTTP calls unaffected.
    """
    telemetry = {
        "evaluator_llm_calls": 0,
        "evaluator_llm_cost_usd": 0.0,
        "cached_judge_decisions_reused": 0,
        "guard_active": True,
    }
    patched: list[tuple[Any, str, Any]] = []

    def _deny(*args: Any, **kwargs: Any) -> Any:
        raise NoEvaluatorLLMViolationError(
            "Phase 7 strictly prohibits LLM-as-a-Judge calls, evaluator LLM clients, and reused judge caches."
        )

    import sys

    # Guard GeminiBenchmarkClient if loaded or imported during evaluation
    for mod_name, attrs in (
        ("benchmark.gemini_client", ("GeminiBenchmarkClient",)),
        ("metrics.llm_judge", ("EvaluationLLMJudge",)),
        ("metrics.phase6b.claim_verification", ("Phase6BClaimJudge",)),
    ):
        mod = sys.modules.get(mod_name)
        if mod is not None:
            for attr in attrs:
                if hasattr(mod, attr):
                    orig = getattr(mod, attr)
                    patched.append((mod, attr, orig))
                    setattr(mod, attr, _deny)

    try:
        import google.genai as genai_mod  # type: ignore[import-not-found]

        if hasattr(genai_mod, "Client"):
            patched.append((genai_mod, "Client", genai_mod.Client))
            setattr(genai_mod, "Client", _deny)
    except Exception:
        pass

    try:
        yield telemetry
    finally:
        for mod, attr, orig in reversed(patched):
            setattr(mod, attr, orig)
