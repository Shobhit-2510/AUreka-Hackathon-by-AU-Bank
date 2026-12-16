# --- HTML, PDF & Stale-Content Rules ---
HTML_CONTENT_TYPES = frozenset({"text/html", "application/xhtml+xml"})
PDF_CONTENT_TYPES = frozenset({"application/pdf"})
BOILERPLATE_TAGS = ("script", "style", "noscript", "svg", "header", "footer", "nav")
TABLE_MAX_COLSPAN = 20
MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_LINKED_PDFS_PER_RUN = 200
MIN_PAGE_CHARS = 100
BLOCKED_TEXT_MAX_CHARS = 2000

BLOCKED_TITLE_MARKERS = (
    "just a moment...",
    "attention required! | cloudflare",
    "access denied",
    "403 forbidden",
    "404 not found",
    "page not found",
)
BLOCKED_TEXT_MARKERS = (
    "enable javascript and cookies to continue",
    "checking your browser before accessing",
    "verify you are human",
    "sorry, you have been blocked",
    "why have i been blocked",
)
STALE_HTTP_REASONS = frozenset({"HTTP 404", "HTTP 410"})
TRACKED_META_KEYS = (
    "title",
    "description",
    "language",
    "canonical_url",
    "content_sha256",
    "sitemap_lastmod",
    "content_type",
)
