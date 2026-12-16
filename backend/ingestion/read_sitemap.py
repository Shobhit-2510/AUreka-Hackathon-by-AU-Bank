from pathlib import Path
import xml.etree.ElementTree as ET

DEFAULT_SITEMAP_FILES = ("sitemap.xml", "blog-sitemap.xml")
SITEMAP_NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}


def _parse_sitemap_file(sitemap_file: Path) -> list[str]:
    tree = ET.parse(sitemap_file)
    root = tree.getroot()
    return [
        loc.text.strip()
        for url_element in root.findall("sm:url", SITEMAP_NS)
        if (loc := url_element.find("sm:loc", SITEMAP_NS)) is not None and loc.text and loc.text.strip()
    ]


def load_sitemap_urls(sitemap_files: tuple[str, ...] = DEFAULT_SITEMAP_FILES) -> list[str]:
    """Load and deduplicate URLs across all configured local sitemap XML files."""
    base_dir = Path(__file__).parent
    links: list[str] = []
    loaded_any = False

    for filename in sitemap_files:
        sitemap_file = base_dir / filename
        if not sitemap_file.exists():
            print(f"Warning: {filename} not found; run import_sitemap.py to download it")
            continue
        links.extend(_parse_sitemap_file(sitemap_file))
        loaded_any = True

    if not loaded_any:
        raise FileNotFoundError(
            f"No sitemap files found in {base_dir}. Run import_sitemap.py first."
        )

    return list(dict.fromkeys(links))
