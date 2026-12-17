from pathlib import Path

import pytest

from ingestion import config


def test_resolve_repo_path_handles_repo_rooted_relative_and_absolute(tmp_path):
    default_path = config.DEFAULT_RECORD_FILE

    assert config.resolve_repo_path("", default_path, repo_root=tmp_path) == default_path
    assert config.resolve_repo_path(
        "/backend/ingestion/vectorized_links.json # comment", default_path, repo_root=tmp_path
    ) == (tmp_path / "backend" / "ingestion" / "vectorized_links.json").resolve()
    assert config.resolve_repo_path(
        r"\backend\ingestion\vectorized_links.json", default_path, repo_root=tmp_path
    ) == (tmp_path / "backend" / "ingestion" / "vectorized_links.json").resolve()
    assert config.resolve_repo_path(
        "data/links.json", default_path, repo_root=tmp_path
    ) == (tmp_path / "data" / "links.json").resolve()

    abs_target = (tmp_path / "outside.json").resolve()
    assert config.resolve_repo_path(str(abs_target), default_path, repo_root=tmp_path) == abs_target


def test_load_ingest_config_defaults_and_overrides(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "ENV_FILE", tmp_path / "missing.env")
    monkeypatch.setenv("OPENSEARCH_URL", "https://example.es.amazonaws.com")
    monkeypatch.setenv("OPENSEARCH_USERNAME", "user")
    monkeypatch.setenv("OPENSEARCH_PASSWORD", "pass")
    monkeypatch.setenv("VECTORIZED_LINKS_FILE", "/backend/ingestion/vectorized_links.json")
    for var in (
        "INGEST_URL_BATCH_SIZE",
        "REFRESH_INTERVAL_HOURS",
        "INGEST_REFRESH_SITEMAPS",
        "INGEST_DELTA_REFRESH",
        "INGEST_LINKED_PDFS",
        "INGEST_RESPECT_SITEMAP_LASTMOD",
    ):
        monkeypatch.delenv(var, raising=False)

    cfg = config.load_ingest_config()
    direct_cfg = config.IngestConfig(
        opensearch_url="https://example.es.amazonaws.com", http_auth=("user", "pass")
    )
    assert direct_cfg.url_batch_size == config.DEFAULT_URL_BATCH_SIZE
    assert direct_cfg.refresh_interval_hours == config.DEFAULT_REFRESH_INTERVAL_HOURS
    assert cfg.record_file == (config.REPO_ROOT / "backend" / "ingestion" / "vectorized_links.json").resolve()
    assert cfg.refresh_interval_hours == 24
    assert cfg.refresh_sitemaps is False
    assert cfg.delta_refresh is False
    assert cfg.ingest_linked_pdfs is True
    assert cfg.respect_sitemap_lastmod is True

    monkeypatch.setenv("REFRESH_INTERVAL_HOURS", "12 # twice daily")
    monkeypatch.setenv("INGEST_REFRESH_SITEMAPS", "true")
    monkeypatch.setenv("INGEST_DELTA_REFRESH", "true")
    monkeypatch.setenv("INGEST_LINKED_PDFS", "false")
    monkeypatch.setenv("INGEST_RESPECT_SITEMAP_LASTMOD", "false")

    overridden = config.load_ingest_config()
    assert overridden.refresh_interval_hours == 12
    assert overridden.refresh_sitemaps is True
    assert overridden.delta_refresh is True
    assert overridden.ingest_linked_pdfs is False
    assert overridden.respect_sitemap_lastmod is False

    monkeypatch.setenv("REFRESH_INTERVAL_HOURS", "0")
    with pytest.raises(ValueError, match="REFRESH_INTERVAL_HOURS"):
        config.load_ingest_config()


def test_load_ingest_config_preserves_password_starting_with_hash(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "ENV_FILE", tmp_path / "missing.env")
    monkeypatch.setenv("OPENSEARCH_URL", "https://example.es.amazonaws.com")
    monkeypatch.setenv("OPENSEARCH_USERNAME", "user")
    monkeypatch.setenv("OPENSEARCH_PASSWORD", "#secret")

    cfg = config.load_ingest_config()

    assert cfg.http_auth == ("user", "#secret")
