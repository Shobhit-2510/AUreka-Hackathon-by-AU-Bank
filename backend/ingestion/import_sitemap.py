import requests
from pathlib import Path
url = "https://au.bank.in/sitemap.xml"

headers = {
    "User-Agent" : "AUrekaHackathon/1.0 (+https://github.com/Shobhit-2510/AUreka-Hackathon-by-AU-Bank)"
}

output_file = Path(__file__).parent / "sitemap.xml"
try:
    response = requests.get(url, headers=headers, timeout=20)
    response.raise_for_status()
    output_file.write_bytes(response.content)
    print("Sitemap saved successfully")

except requests.exceptions.RequestException as error:
    print(f"Request failed: {error}")