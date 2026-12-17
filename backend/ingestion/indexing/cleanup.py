from datetime import datetime

from opensearchpy import OpenSearch
from opensearchpy.exceptions import NotFoundError

from ingestion.config import (
    DEACTIVATE_CHUNK_SCRIPT,
    INDEX_NAME,
    IngestConfig,
    OPENSEARCH_QUERY_BATCH_SIZE,
)
from ingestion.indexing.opensearch_store import get_opensearch_client


def mark_or_delete_url_chunks(
    cfg: IngestConfig,
    urls: list[str],
    *,
    delete: bool = False,
    os_client: OpenSearch | None = None,
    deactivated_at: str | None = None,
) -> int:
    """Soft-deactivate (is_active=False) or delete OpenSearch chunks for stale/replaced URLs."""
    unique_urls = list(dict.fromkeys(u for u in urls if u))
    if not unique_urls:
        return 0

    client = os_client or get_opensearch_client(cfg)
    total_affected = 0
    ts = deactivated_at or datetime.now().astimezone().isoformat()
    op, count_key = (
        (client.delete_by_query, "deleted") if delete else (client.update_by_query, "updated")
    )
    try:
        if not client.indices.exists(index=INDEX_NAME):
            return 0
        for start in range(0, len(unique_urls), OPENSEARCH_QUERY_BATCH_SIZE):
            body: dict[str, object] = {
                "query": {
                    "terms": {
                        "metadata.source.keyword": unique_urls[
                            start : start + OPENSEARCH_QUERY_BATCH_SIZE
                        ]
                    }
                }
            }
            if not delete:
                body["script"] = {
                    "source": DEACTIVATE_CHUNK_SCRIPT,
                    "lang": "painless",
                    "params": {"ts": ts},
                }
            resp = op(index=INDEX_NAME, body=body, conflicts="proceed", refresh=True)
            total_affected += int(resp.get(count_key, 0) or 0)
    except NotFoundError:
        return total_affected
    return total_affected
