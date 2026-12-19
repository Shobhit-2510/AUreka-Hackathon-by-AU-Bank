"""AUreka Final 100-Test-Case RAG Evaluation Package (Strictly Zero Evaluator LLM)."""

from metrics.final_eval.archiver import archive_historical_evaluation
from metrics.final_eval.curator import FINAL_13_CATEGORIES, curate_final_100_benchmark
from metrics.final_eval.dashboard import format_final_dashboard
from metrics.final_eval.evaluator import (
    RESPONSE_CATEGORIES,
    collect_final_100_live_responses,
    evaluate_final_100_benchmark,
)
from metrics.final_eval.report_writer import write_final_evaluation_outputs
from metrics.final_eval.validator import validate_final_100_benchmark

__all__ = [
    "FINAL_13_CATEGORIES",
    "RESPONSE_CATEGORIES",
    "archive_historical_evaluation",
    "collect_final_100_live_responses",
    "curate_final_100_benchmark",
    "evaluate_final_100_benchmark",
    "format_final_dashboard",
    "validate_final_100_benchmark",
    "write_final_evaluation_outputs",
]
