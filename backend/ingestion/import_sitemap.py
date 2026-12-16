from pathlib import Path
import requests

SITEMAPS = {
    "sitemap.xml": "https://au.bank.in/sitemap.xml",
    "blog-sitemap.xml": "https://www.au.bank.in/blog-sitemap.xml",
}

HEADERS = {
    "User-Agent": "AUrekaHackathon/1.0 (+https://github.com/Shobhit-2510/AUreka-Hackathon-by-AU-Bank)"
}


def download_sitemaps(output_dir: Path | None = None) -> None:
    """Download configured sitemaps to disk."""
    target_dir = output_dir or Path(__file__).parent
    for filename, url in SITEMAPS.items():
        output_file = target_dir / filename
        try:
            response = requests.get(url, headers=HEADERS, timeout=20)
            response.raise_for_status()
            output_file.write_bytes(response.content)
            print(f"{filename} saved successfully")
        except requests.exceptions.RequestException as error:
            print(f"Request failed for {url}: {error}")


if __name__ == "__main__":
    download_sitemaps()
