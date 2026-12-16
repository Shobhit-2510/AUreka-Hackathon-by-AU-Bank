from datetime import datetime, timedelta

import read_sitemap
from tracking import freshness


def test_needs_refresh_respects_24h_window_and_missing_hash():
    now = datetime.now().astimezone()
    fresh = {
        "is_active": True,
        "content_sha256": "abc",
        "last_checked_at": (now - timedelta(hours=2)).isoformat(),
    }
    stale = {
        "is_active": True,
        "content_sha256": "abc",
        "last_checked_at": (now - timedelta(hours=25)).isoformat(),
    }
    assert freshness.needs_refresh(fresh, 24, now=now) is False
    assert freshness.needs_refresh(stale, 24, now=now) is True
    assert freshness.needs_refresh({"is_active": True, "last_checked_at": now.isoformat()}, 24, now=now) is True
    assert freshness.needs_refresh({**fresh, "is_active": False}, 24, now=now) is True


def test_sitemap_entries_and_lastmod_refresh(monkeypatch, tmp_path):
    xml = (
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        "<url><loc>https://www.au.bank.in/a</loc><lastmod>2026-12-10T00:00:00Z</lastmod></url>"
        "<url><loc>https://www.au.bank.in/a</loc><lastmod>2026-12-15T00:00:00Z</lastmod></url>"
        "</urlset>"
    )
    (tmp_path / "sitemap.xml").write_text(xml, encoding="utf-8")
    monkeypatch.setattr(read_sitemap, "INGESTION_DIR", tmp_path)

    entries = read_sitemap.load_sitemap_entries(("sitemap.xml",))
    assert entries == {"https://www.au.bank.in/a": "2026-12-15T00:00:00Z"}

    entry = {
        "is_active": True,
        "content_sha256": "abc",
        "last_checked_at": "2026-12-16T00:00:00+00:00",
    }
    now = datetime.fromisoformat("2026-12-18T00:00:00+00:00")
    assert freshness.needs_refresh(entry, 24, now=now, sitemap_lastmod="2026-12-15T00:00:00Z") is False
    assert freshness.needs_refresh(
        entry,
        24,
        now=datetime.fromisoformat("2026-12-16T00:10:00+00:00"),
        sitemap_lastmod="2026-12-16T00:05:00Z",
    ) is True
