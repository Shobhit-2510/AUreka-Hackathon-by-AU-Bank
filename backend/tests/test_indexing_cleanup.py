from pathlib import Path
from unittest.mock import Mock

from conftest import make_test_config
from ingestion.indexing import cleanup


def test_mark_or_delete_url_chunks_soft_and_hard():
    mock_client = Mock()
    mock_client.indices.exists.return_value = True
    mock_client.update_by_query.return_value = {"updated": 4}
    mock_client.delete_by_query.return_value = {"deleted": 3}
    cfg = make_test_config(Path("unused.json"))

    updated = cleanup.mark_or_delete_url_chunks(
        cfg, ["https://www.au.bank.in/old", "https://www.au.bank.in/old"], os_client=mock_client
    )
    assert updated == 4
    mock_client.update_by_query.assert_called_once()
    update_body = mock_client.update_by_query.call_args.kwargs["body"]
    assert update_body["query"] == {"terms": {"metadata.source.keyword": ["https://www.au.bank.in/old"]}}
    assert "ctx._source.metadata.is_active = false" in update_body["script"]["source"]

    deleted = cleanup.mark_or_delete_url_chunks(
        cfg, ["https://www.au.bank.in/old"], delete=True, os_client=mock_client
    )
    assert deleted == 3
    mock_client.delete_by_query.assert_called_once()
