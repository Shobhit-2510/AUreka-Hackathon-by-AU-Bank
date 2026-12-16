from pathlib import Path
import sys

import requests

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import INGESTION_DIR, SITEMAP_TIMEOUT, SITEMAP_USER_AGENT, SITEMAPS  # noqa: E402


def download_sitemaps(output_dir: Path | None = None) -> None:
    """Download configured sitemaps to disk."""
    target_dir = output_dir or INGESTION_DIR
    with requests.Session() as session:
        session.headers["User-Agent"] = SITEMAP_USER_AGENT
        for filename, url in SITEMAPS.items():
            output_file = target_dir / filename
            try:
                response = session.get(url, timeout=SITEMAP_TIMEOUT)
                response.raise_for_status()
                output_file.write_bytes(response.content)
                print(f"{filename} saved successfully")
            except requests.exceptions.RequestException as error:
                print(f"Request failed for {url}: {error}")


if __name__ == "__main__":
    download_sitemaps()
