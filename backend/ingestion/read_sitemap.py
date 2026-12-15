import xml.etree.ElementTree as ET
from pathlib import Path

def load_sitemap_urls() -> list[str]:
    
    sitemap_file = Path(__file__).parent / "sitemap.xml"
    tree = ET.parse(sitemap_file)
    root = tree.getroot()

    namespace = {
        "sm": "http://www.sitemaps.org/schemas/sitemap/0.9"
    }

    links = []
    for url_element in root.findall("sm:url", namespace):
        loc = url_element.find("sm:loc", namespace)
        if loc is not None and loc.text:
            links.append(loc.text.strip())
            
    return links