"""AUreka Complete Retrieval Quality Evaluation Package."""

from retrieval_evaluation.ablation import compute_ablation_comparison
from retrieval_evaluation.backend_adapter import ReadOnlyBackendRetrieverAdapter
from retrieval_evaluation.dashboard import format_retrieval_dashboard
from retrieval_evaluation.failure_analysis import analyze_retrieval_failures
from retrieval_evaluation.metrics import (
    compute_chunk_level_metrics,
    compute_experiment_metrics,
    deduplicate_docs_by_url,
    score_single_query_docs,
)
from retrieval_evaluation.query_preparation import prepare_retrieval_queries
from retrieval_evaluation.relevance_judgments import (
    build_initial_qrels,
    pool_and_update_qrels,
)
from retrieval_evaluation.report_writer import write_retrieval_evaluation_outputs
from retrieval_evaluation.retrieval_runner import run_retrieval_experiments

__all__ = [
    "ReadOnlyBackendRetrieverAdapter",
    "analyze_retrieval_failures",
    "build_initial_qrels",
    "compute_ablation_comparison",
    "compute_chunk_level_metrics",
    "compute_experiment_metrics",
    "deduplicate_docs_by_url",
    "format_retrieval_dashboard",
    "pool_and_update_qrels",
    "prepare_retrieval_queries",
    "run_retrieval_experiments",
    "score_single_query_docs",
    "write_retrieval_evaluation_outputs",
]
