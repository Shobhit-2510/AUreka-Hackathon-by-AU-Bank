from dataclasses import dataclass, field

from ingestion.pipeline.minhash_lsh import MinHashLSHIndex


@dataclass(frozen=True, slots=True)
class IngestRunSummary:
    """Structured metrics returned by run_ingestion() for CLI and admin API consumers."""

    urls_scanned: int
    urls_updated: int
    urls_skipped: int
    urls_failed: int
    chunks_stored: int
    errors: list[dict[str, str]] = field(default_factory=list)
    urls_deactivated: int = 0
    conflicts: list[dict] = field(default_factory=list)
    started_at: str = ""
    finished_at: str = ""


@dataclass(slots=True)
class BatchState:
    """Mutable cross-batch deduplication and counter state for a single ingestion run."""

    active_hash_owner: dict[str, str]
    known_norm_urls: set[str]
    known_active_urls: set[str]
    sitemap_lastmods: dict[str, str | None]
    lsh_index: MinHashLSHIndex = field(default_factory=MinHashLSHIndex)
    discovered_pdfs: list[str] = field(default_factory=list)
    seen_pdfs: set[str] = field(default_factory=set)
    discovered_pdf_sources: dict[str, list[str]] = field(default_factory=dict)
    embeddings: object = None
    vectorstore: object = None
    urls_updated: int = 0
    urls_skipped: int = 0
    urls_failed: int = 0
    urls_deactivated: int = 0
    chunks_stored: int = 0
    errors: list[dict[str, str]] = field(default_factory=list)
    conflicts: list[dict] = field(default_factory=list)


def build_batch_state(
    allowed_urls: list[str],
    vectorized_links: dict[str, dict],
    sitemap_lastmods: dict[str, str | None],
) -> BatchState:
    """Initialize BatchState from tracked active hashes, MinHash signatures, and sitemap URLs."""
    allowed_set = set(allowed_urls)
    lsh_index = MinHashLSHIndex()
    for url, meta in vectorized_links.items():
        if meta.get("is_active", True) and isinstance(sig := meta.get("minhash_sig"), list):
            lsh_index.add(url, sig)

    return BatchState(
        active_hash_owner={
            meta["content_sha256"]: url
            for url, meta in vectorized_links.items()
            if meta.get("is_active", True) and meta.get("content_sha256")
        },
        known_norm_urls={u.rstrip("/") for u in allowed_set | vectorized_links.keys()},
        known_active_urls=allowed_set
        | {u for u, m in vectorized_links.items() if m.get("is_active", True)},
        sitemap_lastmods=sitemap_lastmods,
        lsh_index=lsh_index,
    )
