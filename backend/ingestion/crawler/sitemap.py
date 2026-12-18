import hashlib
from pathlib import Path
from urllib.parse import urlparse
import xml.etree.ElementTree as ET

import requests

from ingestion.config import (
    DEFAULT_SITEMAP_FILES,
    SITEMAP_NS,
    SITEMAP_TIMEOUT,
    SITEMAP_USER_AGENT,
    SITEMAPS,
    SITEMAPS_DIR,
)
from ingestion.crawler import policy

MAX_SITEMAP_DEPTH = 5


def child_sitemap_filename(url: str) -> str:
    """Return a deterministic, collision-free local filename for a child sitemap URL."""
    for filename, configured_url in SITEMAPS.items():
        if url == configured_url:
            return filename
    stem = Path(urlparse(url).path).stem or "sitemap"
    safe_stem = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in stem)
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:8]
    return f"{safe_stem}_{digest}.xml"


def extract_child_sitemap_urls(root: ET.Element) -> list[str]:
    """Extract child sitemap <loc> URLs from a <sitemapindex> XML root."""
    urls: list[str] = []
    for sm_el in root.findall("sm:sitemap", SITEMAP_NS):
        loc = sm_el.find("sm:loc", SITEMAP_NS)
        if loc is not None and loc.text and loc.text.strip():
            urls.append(loc.text.strip())
    return urls


def _download_sitemap_tree(
    session: requests.Session,
    url: str,
    output_file: Path,
    target_dir: Path,
    visited: set[str],
    depth: int = 0,
) -> list[Path]:
    if url in visited or depth > MAX_SITEMAP_DEPTH:
        return []
    visited.add(url)

    saved: list[Path] = []
    try:
        response = session.get(url, timeout=SITEMAP_TIMEOUT)
        response.raise_for_status()
        root = ET.fromstring(response.content)
        root_name = root.tag.rsplit("}", 1)[-1].lower()
        if root_name not in {"urlset", "sitemapindex"}:
            print(f"Unexpected sitemap root tag '{root.tag}' for {url}; keeping existing file")
            return saved
        output_file.parent.mkdir(parents=True, exist_ok=True)
        output_file.write_bytes(response.content)
        saved.append(output_file)
        print(f"{output_file.name} saved successfully")
    except requests.exceptions.RequestException as error:
        print(f"Request failed for {url}: {error}")
        return saved
    except ET.ParseError as error:
        print(f"XML parse failed for {url}: {error}")
        return saved

    for child_url in extract_child_sitemap_urls(root):
        if not policy.is_allowed_au_url(child_url):
            continue
        child_file = target_dir / child_sitemap_filename(child_url)
        saved.extend(
            _download_sitemap_tree(session, child_url, child_file, target_dir, visited, depth + 1)
        )
    return saved


def download_sitemaps(output_dir: Path | None = None) -> list[Path]:
    """Download configured sitemaps and any recursive <sitemapindex> child sitemaps to disk."""
    target_dir = output_dir or SITEMAPS_DIR
    saved_files: list[Path] = []
    visited: set[str] = set()
    with requests.Session() as session:
        session.headers["User-Agent"] = SITEMAP_USER_AGENT
        for filename, url in SITEMAPS.items():
            saved_files.extend(
                _download_sitemap_tree(session, url, target_dir / filename, target_dir, visited)
            )
    return saved_files


def _merge_sitemap_file(
    sitemap_file: Path,
    entries: dict[str, str | None],
    *,
    visited: set[Path] | None = None,
    depth: int = 0,
) -> None:
    resolved = sitemap_file.resolve()
    seen = visited if visited is not None else set()
    if resolved in seen or depth > MAX_SITEMAP_DEPTH or not resolved.exists():
        return
    seen.add(resolved)

    root = ET.parse(resolved).getroot()
    for child_url in extract_child_sitemap_urls(root):
        candidate = resolved.parent / child_sitemap_filename(child_url)
        if not candidate.exists():
            fallback_name = Path(urlparse(child_url).path).name
            if fallback_name:
                candidate = resolved.parent / fallback_name
        if candidate.exists():
            _merge_sitemap_file(candidate, entries, visited=seen, depth=depth + 1)

    for url_el in root.findall("sm:url", SITEMAP_NS):
        loc = url_el.find("sm:loc", SITEMAP_NS)
        if loc is None or not loc.text or not loc.text.strip():
            continue
        url = loc.text.strip()
        lastmod_el = url_el.find("sm:lastmod", SITEMAP_NS)
        lastmod = lastmod_el.text.strip() if lastmod_el is not None and lastmod_el.text else None
        existing = entries.get(url)
        if url not in entries or (lastmod and (existing is None or lastmod > existing)):
            entries[url] = lastmod or None


def load_sitemap_entries(
    sitemap_files: tuple[str, ...] = DEFAULT_SITEMAP_FILES,
    sitemaps_dir: Path | None = None,
) -> dict[str, str | None]:
    """Load deduplicated {url: lastmod} mappings across configured local sitemap XML files."""
    base_dir = sitemaps_dir or SITEMAPS_DIR
    entries: dict[str, str | None] = {}
    loaded_any = False

    for filename in sitemap_files:
        sitemap_file = base_dir / filename
        if not sitemap_file.exists():
            print(f"Warning: {filename} not found; run download_sitemaps() to fetch it")
            continue
        _merge_sitemap_file(sitemap_file, entries)
        loaded_any = True

    if not loaded_any:
        raise FileNotFoundError(
            f"No sitemap files found in {base_dir}. Run download_sitemaps() first."
        )
    return entries


def load_sitemap_urls(
    sitemap_files: tuple[str, ...] = DEFAULT_SITEMAP_FILES,
    sitemaps_dir: Path | None = None,
) -> list[str]:
    """Load and deduplicate URLs across all configured local sitemap XML files."""
    return list(load_sitemap_entries(sitemap_files, sitemaps_dir=sitemaps_dir))
