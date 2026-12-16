import os
from pathlib import Path

# --- Repository & File Paths ---
INGESTION_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = INGESTION_DIR.parents[1]
ENV_FILE = INGESTION_DIR.parent / ".env"
DEFAULT_RECORD_FILE = INGESTION_DIR / "vectorized_links.json"
DEFAULT_CRAWL_HISTORY_FILE = INGESTION_DIR / "crawl_history.json"

# --- Sitemap, Domain & HTTP Crawl Settings ---
ALLOWED_DOMAIN = "au.bank.in"
ALLOWED_URL_SCHEMES = ("http", "https")
USER_AGENT = os.environ.setdefault("USER_AGENT", "AUrekaHackathon/1.0")
SITEMAP_USER_AGENT = (
    f"{USER_AGENT} (+https://github.com/Shobhit-2510/AUreka-Hackathon-by-AU-Bank)"
)
SITEMAPS = {
    "sitemap.xml": "https://au.bank.in/sitemap.xml",
    "blog-sitemap.xml": "https://www.au.bank.in/blog-sitemap.xml",
}
DEFAULT_SITEMAP_FILES = tuple(SITEMAPS)
SITEMAP_NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
ROBOTS_URL = "https://www.au.bank.in/robots.txt"

SITEMAP_TIMEOUT = 20
ROBOTS_TIMEOUT = 15
FETCH_TIMEOUT = 30
HTTP_RETRY_TOTAL = 3
HTTP_RETRY_BACKOFF = 1.0
HTTP_RETRY_STATUSES = (429, 500, 502, 503, 504)

# --- Chunking, Embeddings & OpenSearch ---
INDEX_NAME = "website-documents"
EMBEDDING_MODEL = "FrontiersMind/EmbeddingNandi-450M"
EMBED_BATCH_SIZE = 8
CHUNK_SIZE = 800
CHUNK_OVERLAP = 150
MAX_TABLE_CHUNK_CHARS = 2000
MAX_CRAWL_HISTORY = 30
OPENSEARCH_ENGINE = "lucene"
OPENSEARCH_MAX_RETRIES = 5
OPENSEARCH_UPLOAD_MAX_ATTEMPTS = 3
OPENSEARCH_QUERY_BATCH_SIZE = 500
DEACTIVATE_CHUNK_SCRIPT = (
    "if (ctx._source.metadata == null) { ctx._source.metadata = [:]; } "
    "ctx._source.metadata.is_active = false; "
    "ctx._source.metadata.deactivated_at = params.ts;"
)

# --- Shared Runtime Defaults ---
DEFAULT_URL_BATCH_SIZE = 50
DEFAULT_REFRESH_INTERVAL_HOURS = 24
DEFAULT_RESET_INDEX = False
DEFAULT_RESPECT_SITEMAP_LASTMOD = True
