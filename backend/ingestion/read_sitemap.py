from pathlib import Path
import sys
import xml.etree.ElementTree as ET

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import config  # noqa: E402

INGESTION_DIR = config.INGESTION_DIR


def _merge_sitemap_file(sitemap_file: Path, entries: dict[str, str | None]) -> None:
    for url_el in ET.parse(sitemap_file).getroot().findall("sm:url", config.SITEMAP_NS):
        loc = url_el.find("sm:loc", config.SITEMAP_NS)
        if loc is None or not loc.text or not loc.text.strip():
            continue
        url = loc.text.strip()
        lastmod_el = url_el.find("sm:lastmod", config.SITEMAP_NS)
        lastmod = lastmod_el.text.strip() if lastmod_el is not None and lastmod_el.text else None
        existing = entries.get(url)
        if url not in entries or (lastmod and (existing is None or lastmod > existing)):
            entries[url] = lastmod or None


def load_sitemap_entries(
    sitemap_files: tuple[str, ...] = config.DEFAULT_SITEMAP_FILES,
) -> dict[str, str | None]:
    """Load deduplicated {url: lastmod} mappings across configured local sitemap XML files."""
    entries: dict[str, str | None] = {}
    loaded_any = False

    for filename in sitemap_files:
        sitemap_file = INGESTION_DIR / filename
        if not sitemap_file.exists():
            print(f"Warning: {filename} not found; run import_sitemap.py to download it")
            continue
        _merge_sitemap_file(sitemap_file, entries)
        loaded_any = True

    if not loaded_any:
        raise FileNotFoundError(
            f"No sitemap files found in {INGESTION_DIR}. Run import_sitemap.py first."
        )
    return entries


def load_sitemap_urls(sitemap_files: tuple[str, ...] = config.DEFAULT_SITEMAP_FILES) -> list[str]:
    """Load and deduplicate URLs across all configured local sitemap XML files."""
    return list(load_sitemap_entries(sitemap_files))
