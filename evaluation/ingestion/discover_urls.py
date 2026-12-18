"""Phase 1 - Step 3: URL Discovery for AU Bank's authorized public pages and PDFs."""

from __future__ import annotations

import gzip
import logging
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import pandas as pd
import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


logger = logging.getLogger(__name__)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def is_approved_domain(url: str, approved_domains: list[str]) -> bool:
    """Return True only when url has http/https scheme and an approved AU Bank host."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme.lower() not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    approved_set = {d.lower() for d in approved_domains}
    return host in approved_set


def normalize_url(url: str, tracking_params: list[str] | None = None) -> tuple[str, bool]:
    """
    Normalize a URL for equivalence comparison without altering meaningful query params.
    Returns (normalized_url, stripped_tracking_param_flag).
    """
    parsed = urlparse(url.strip())
    scheme = (parsed.scheme or "https").lower()
    host = (parsed.hostname or "").lower()
    port = parsed.port
    netloc = host if (port is None or (scheme == "http" and port == 80) or (scheme == "https" and port == 443)) else f"{host}:{port}"

    path = re.sub(r"/{2,}", "/", parsed.path or "/")
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")

    tracking_set = {p.lower() for p in (tracking_params or [])}
    kept_params = []
    had_tracking = False
    for k, v in parse_qsl(parsed.query, keep_blank_values=True):
        if k.lower() in tracking_set:
            had_tracking = True
        else:
            kept_params.append((k, v))

    query = urlencode(sorted(kept_params))
    normalized = urlunparse((scheme, netloc, path, "", query, ""))
    return normalized, had_tracking


def build_http_session(http_cfg: dict[str, Any], pool_size: int = 12) -> requests.Session:
    """Create a requests.Session configured with conservative retries and keep-alive pooling."""
    session = requests.Session()
    retry = Retry(
        total=int(http_cfg.get("max_retries", 3)),
        connect=int(http_cfg.get("max_retries", 3)),
        read=int(http_cfg.get("max_retries", 3)),
        backoff_factor=float(http_cfg.get("backoff_factor", 1.0)),
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=frozenset(["GET", "HEAD"]),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(
        max_retries=retry,
        pool_connections=pool_size,
        pool_maxsize=pool_size,
    )
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(
        {
            "User-Agent": http_cfg.get(
                "user_agent", "AUreka-Eval-Bot/1.0 (+https://www.au.bank.in/)"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml,application/pdf;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
    )
    return session


@dataclass
class RobotsRuleset:
    """RFC 9309-inspired robots.txt rule evaluator for one host."""

    host: str
    sitemaps: list[str] = field(default_factory=list)
    rules_by_agent: dict[str, list[tuple[str, str]]] = field(default_factory=dict)

    @classmethod
    def parse(cls, host: str, content: str) -> "RobotsRuleset":
        ruleset = cls(host=host.lower())
        current_agents: list[str] = []
        seen_rule_in_group = False

        for raw_line in content.splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if not line or ":" not in line:
                continue
            directive, value = line.split(":", 1)
            directive = directive.strip().lower()
            value = value.strip()

            if directive == "sitemap":
                if value and value not in ruleset.sitemaps:
                    ruleset.sitemaps.append(value)
                continue

            if directive == "user-agent":
                if seen_rule_in_group:
                    current_agents = []
                    seen_rule_in_group = False
                agent = value.lower()
                if agent not in current_agents:
                    current_agents.append(agent)
                    ruleset.rules_by_agent.setdefault(agent, [])
                continue

            if directive in {"allow", "disallow"} and current_agents:
                seen_rule_in_group = True
                for agent in current_agents:
                    ruleset.rules_by_agent.setdefault(agent, []).append((directive, value))

        return ruleset

    @staticmethod
    def _pattern_matches(path_and_query: str, pattern: str) -> bool:
        if pattern == "":
            return False
        anchored_end = pattern.endswith("$")
        core = pattern[:-1] if anchored_end else pattern
        parts = [re.escape(part) for part in core.split("*")]
        regex_str = "^" + ".*".join(parts) + ("$" if anchored_end else "")
        return bool(re.match(regex_str, path_and_query))

    def is_allowed(self, url: str, user_agent: str) -> bool:
        parsed = urlparse(url)
        path_and_query = parsed.path or "/"
        if parsed.query:
            path_and_query = f"{path_and_query}?{parsed.query}"

        ua_lower = user_agent.lower()
        matching_agents = [
            agent
            for agent in self.rules_by_agent
            if agent != "*" and agent in ua_lower
        ]
        if matching_agents:
            best_agent = max(matching_agents, key=len)
            rules = self.rules_by_agent.get(best_agent, [])
        else:
            rules = self.rules_by_agent.get("*", [])

        best_match_len = -1
        best_allow = True
        for directive, pattern in rules:
            if not pattern and directive == "disallow":
                continue
            if self._pattern_matches(path_and_query, pattern):
                match_len = len(pattern)
                is_allow = directive == "allow"
                if match_len > best_match_len or (
                    match_len == best_match_len and is_allow
                ):
                    best_match_len = match_len
                    best_allow = is_allow
        return best_allow


class RobotsManager:
    """Tracks parsed RobotsRuleset per hostname."""

    def __init__(self, user_agent: str) -> None:
        self.user_agent = user_agent
        self.rulesets: dict[str, RobotsRuleset] = {}

    def register(self, url: str, content: str) -> RobotsRuleset:
        host = (urlparse(url).hostname or "").lower()
        ruleset = RobotsRuleset.parse(host, content)
        self.rulesets[host] = ruleset
        return ruleset

    def is_allowed(self, url: str) -> bool:
        host = (urlparse(url).hostname or "").lower()
        ruleset = self.rulesets.get(host)
        if not ruleset:
            return True
        return ruleset.is_allowed(url, self.user_agent)


def _decode_xml_payload(raw_bytes: bytes, url: str, headers: dict[str, str]) -> str:
    """Decompress gzipped sitemaps cleanly if compressed via .gz or Content-Encoding."""
    content_encoding = (headers.get("Content-Encoding") or "").lower()
    is_gzip_magic = len(raw_bytes) >= 2 and raw_bytes[:2] == b"\x1f\x8b"
    if url.lower().endswith(".gz") or is_gzip_magic or (
        "gzip" in content_encoding and not raw_bytes.lstrip().startswith(b"<")
    ):
        try:
            raw_bytes = gzip.decompress(raw_bytes)
        except OSError:
            pass
    return raw_bytes.decode("utf-8", errors="replace")


def _extract_sitemap_entries(xml_text: str) -> tuple[str, list[dict[str, str]]]:
    """
    Parse XML sitemap or sitemapindex using xml.etree.ElementTree.
    Returns (kind: 'sitemapindex'|'urlset', entries).
    """
    root = ET.fromstring(xml_text.encode("utf-8"))
    tag_name = root.tag.split("}")[-1].lower()

    entries: list[dict[str, str]] = []
    if tag_name == "sitemapindex":
        for node in root.findall(".//{*}sitemap"):
            loc_el = node.find("{*}loc")
            lastmod_el = node.find("{*}lastmod")
            if loc_el is not None and loc_el.text:
                entries.append(
                    {
                        "loc": loc_el.text.strip(),
                        "lastmod": lastmod_el.text.strip()
                        if lastmod_el is not None and lastmod_el.text
                        else "",
                    }
                )
        return "sitemapindex", entries

    for node in root.findall(".//{*}url"):
        loc_el = node.find("{*}loc")
        if loc_el is None or not loc_el.text:
            continue
        lastmod_el = node.find("{*}lastmod")
        changefreq_el = node.find("{*}changefreq")
        priority_el = node.find("{*}priority")
        entries.append(
            {
                "loc": loc_el.text.strip(),
                "lastmod": lastmod_el.text.strip()
                if lastmod_el is not None and lastmod_el.text
                else "",
                "changefreq": changefreq_el.text.strip()
                if changefreq_el is not None and changefreq_el.text
                else "",
                "priority": priority_el.text.strip()
                if priority_el is not None and priority_el.text
                else "",
            }
        )
    return "urlset", entries


def _score_pdf_link(pdf_url: str, link_text: str) -> tuple[int, str]:
    """Score discovered PDF URLs so current English tariff/SOC/policy docs sort first."""
    combined = f"{pdf_url} {link_text}".lower()
    priority_terms = [
        ("schedule", 5),
        ("service-fee", 5),
        ("soc", 5),
        ("casa", 4),
        ("credit-card", 4),
        ("debit-card", 4),
        ("mitc", 5),
        ("tariff", 4),
        ("interest", 4),
        ("loan", 4),
        ("policy", 4),
        ("disclosure", 4),
        ("pillar-iii", 3),
        ("pillar-3", 3),
        ("kyc", 4),
        ("grievance", 4),
        ("terms", 3),
        ("product-disclosure", 5),
        ("english", 3),
    ]
    score = sum(w for term, w in priority_terms if term in combined)
    if "/old/" in combined or "-old." in combined:
        score -= 5
    regional_langs = (
        "gujarati",
        "marathi",
        "bengali",
        "kannada",
        "odia",
        "tamil",
        "telugu",
        "malayalam",
        "assamese",
        "panjabi",
        "punjabi",
    )
    if any(lang in combined for lang in regional_langs):
        score -= 6
    return -score, pdf_url


def _discover_hub_pdfs(
    session: requests.Session,
    hub_urls: list[str],
    approved_domains: list[str],
    robots_mgr: RobotsManager,
    timeout: int,
    delay: float,
    max_pdfs_per_hub: int,
) -> list[dict[str, str]]:
    """Extract authorized same-domain PDF links from configured official AU Bank pages."""
    discovered_pdfs: list[dict[str, str]] = []
    for hub_url in hub_urls:
        if not is_approved_domain(hub_url, approved_domains) or not robots_mgr.is_allowed(
            hub_url
        ):
            logger.info("Skipping PDF hub URL due to domain/robots rule: %s", hub_url)
            continue
        try:
            time.sleep(delay)
            resp = session.get(hub_url, timeout=timeout, allow_redirects=True)
            if resp.status_code != 200 or "html" not in (
                resp.headers.get("Content-Type", "").lower()
            ):
                logger.warning(
                    "Hub PDF page returned status %s (%s): %s",
                    resp.status_code,
                    resp.headers.get("Content-Type", ""),
                    hub_url,
                )
                continue

            soup = BeautifulSoup(resp.text, "lxml")
            candidates: dict[str, str] = {}
            for anchor in soup.find_all("a", href=True):
                href = anchor["href"].strip()
                if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
                    continue
                abs_url = urljoin(resp.url, href)
                parsed = urlparse(abs_url)
                if ".pdf" not in parsed.path.lower():
                    continue
                if not is_approved_domain(abs_url, approved_domains):
                    continue
                if not robots_mgr.is_allowed(abs_url):
                    continue
                clean_abs = urlunparse(
                    (parsed.scheme.lower(), parsed.netloc.lower(), parsed.path, "", parsed.query, "")
                )
                link_text = " ".join(anchor.get_text(" ", strip=True).split())
                candidates.setdefault(clean_abs, link_text)

            ranked_pdfs = sorted(
                candidates.items(),
                key=lambda kv: _score_pdf_link(kv[0], kv[1]),
            )[:max_pdfs_per_hub]

            now_iso = utc_now_iso()
            for pdf_url, _ in ranked_pdfs:
                discovered_pdfs.append(
                    {
                        "url": pdf_url,
                        "source_origin": resp.url,
                        "discovery_method": "hub_pdf_link",
                        "last_modified": "",
                        "changefreq": "",
                        "priority": "",
                        "discovered_at": now_iso,
                    }
                )
            logger.info(
                "Hub PDF scan on %s found %d unique PDFs (retained %d)",
                hub_url,
                len(candidates),
                len(ranked_pdfs),
            )
        except requests.RequestException as exc:
            logger.warning("Failed to scan hub PDF page %s: %s", hub_url, exc)
    return discovered_pdfs


def discover_urls(
    settings: dict[str, Any], base_dir: Path
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """
    Discover authorized AU Bank URLs from robots.txt, XML sitemaps (including nested
    and gzipped sitemaps), and official PDF document hubs.
    """
    http_cfg = settings.get("http", {})
    approved_domains: list[str] = settings.get("approved_domains", [])
    timeout = int(http_cfg.get("timeout_seconds", 15))
    delay = float(http_cfg.get("request_delay_seconds", 0.04))
    sitemap_retries = int(http_cfg.get("sitemap_retry_attempts", 5))
    user_agent = http_cfg.get("user_agent", "AUreka-Eval-Bot/1.0")

    session = build_http_session(http_cfg)
    robots_mgr = RobotsManager(user_agent=user_agent)

    failed_sitemaps: list[dict[str, Any]] = []
    discovered_sitemaps: list[str] = []
    sitemap_queue: list[str] = []
    seen_sitemaps: set[str] = set()

    # 1. Inspect robots.txt endpoints first
    for robots_url in settings.get("candidate_endpoints", {}).get("robots", []):
        try:
            time.sleep(delay)
            resp = session.get(robots_url, timeout=timeout, allow_redirects=True)
            if resp.status_code == 200:
                ruleset = robots_mgr.register(resp.url, resp.text)
                logger.info(
                    "Fetched robots.txt (%s): %d sitemap(s) listed",
                    resp.url,
                    len(ruleset.sitemaps),
                )
                for sm in ruleset.sitemaps:
                    if is_approved_domain(sm, approved_domains) and sm not in sitemap_queue:
                        sitemap_queue.append(sm)
            else:
                logger.warning(
                    "robots.txt endpoint %s returned HTTP %s",
                    robots_url,
                    resp.status_code,
                )
                failed_sitemaps.append(
                    {
                        "url": robots_url,
                        "status_code": resp.status_code,
                        "reason": f"HTTP {resp.status_code} ({resp.reason})",
                    }
                )
        except requests.RequestException as exc:
            logger.warning("Failed to fetch robots.txt %s: %s", robots_url, exc)
            failed_sitemaps.append(
                {"url": robots_url, "status_code": None, "reason": str(exc)}
            )

    # Also add candidate sitemaps explicitly configured (e.g., https://www.aubank.in/sitemap.xml)
    for cand_sm in settings.get("candidate_endpoints", {}).get("sitemaps", []):
        if cand_sm not in sitemap_queue:
            sitemap_queue.append(cand_sm)

    raw_records: list[dict[str, str]] = []
    unapproved_domain_skipped = 0
    aem_publish_host_anomalies = 0
    robots_disallowed_skipped = 0

    # 2. Traverse sitemaps recursively (supports sitemapindex + gzip)
    while sitemap_queue:
        sm_url = sitemap_queue.pop(0)
        if sm_url in seen_sitemaps:
            continue
        seen_sitemaps.add(sm_url)

        if not is_approved_domain(sm_url, approved_domains):
            logger.info("Skipping sitemap outside approved domains: %s", sm_url)
            continue

        parsed_entries: list[dict[str, str]] = []
        kind = ""
        fetch_ok = False
        last_error = ""
        last_status: int | None = None

        for attempt in range(sitemap_retries):
            try:
                time.sleep(delay)
                ae = "identity" if attempt % 2 == 1 else "gzip, deflate"
                resp = requests.get(
                    sm_url,
                    timeout=timeout,
                    headers={
                        "User-Agent": user_agent,
                        "Accept": "application/xml,text/xml,*/*;q=0.8",
                        "Accept-Encoding": ae,
                        "Cache-Control": "no-cache",
                        "Connection": "close",
                    },
                    allow_redirects=True,
                )
                last_status = resp.status_code
                if resp.status_code != 200:
                    last_error = f"HTTP {resp.status_code} ({resp.reason})"
                    if resp.status_code == 403:
                        # Respect website security / Cloudflare block without attempting bypasses
                        break
                    continue

                xml_text = _decode_xml_payload(resp.content, sm_url, dict(resp.headers))
                kind, parsed_entries = _extract_sitemap_entries(xml_text)

                if (
                    kind == "urlset"
                    and parsed_entries
                    and any("adobeaemcloud.com" in e["loc"] for e in parsed_entries[:5])
                ):
                    aem_publish_host_anomalies += 1
                    last_error = "Edge node returned internal AEM publish host (adobeaemcloud.com)"
                    logger.warning(
                        "Sitemap %s attempt %d returned internal AEM publish host; retrying healthy edge",
                        sm_url,
                        attempt + 1,
                    )
                    time.sleep(0.5)
                    continue

                fetch_ok = True
                break
            except (requests.RequestException, ET.ParseError) as exc:
                last_error = str(exc)
                time.sleep(0.4)

        if not fetch_ok:
            logger.warning("Failed sitemap %s: %s", sm_url, last_error)
            failed_sitemaps.append(
                {
                    "url": sm_url,
                    "status_code": last_status,
                    "reason": last_error or "Unknown sitemap error",
                }
            )
            continue

        discovered_sitemaps.append(sm_url)
        logger.info("Parsed %s (%s): %d entries", sm_url, kind, len(parsed_entries))

        if kind == "sitemapindex":
            for entry in parsed_entries:
                child_loc = entry["loc"]
                if child_loc not in seen_sitemaps and child_loc not in sitemap_queue:
                    sitemap_queue.append(child_loc)
            continue

        now_iso = utc_now_iso()
        for entry in parsed_entries:
            loc = entry["loc"]
            if not is_approved_domain(loc, approved_domains):
                unapproved_domain_skipped += 1
                continue
            if not robots_mgr.is_allowed(loc):
                robots_disallowed_skipped += 1
                continue
            raw_records.append(
                {
                    "url": loc,
                    "source_origin": sm_url,
                    "discovery_method": "xml_sitemap",
                    "last_modified": entry.get("lastmod", ""),
                    "changefreq": entry.get("changefreq", ""),
                    "priority": entry.get("priority", ""),
                    "discovered_at": now_iso,
                }
            )

    # 3. Discover authorized official PDF documents from official AU Bank hub pages
    pdf_cfg = settings.get("hub_pdf_discovery", {})
    if pdf_cfg.get("enabled", True):
        seed_hubs = pdf_cfg.get("seed_hub_urls", [])[: int(pdf_cfg.get("max_hub_pages", 20))]
        pdf_records = _discover_hub_pdfs(
            session=session,
            hub_urls=seed_hubs,
            approved_domains=approved_domains,
            robots_mgr=robots_mgr,
            timeout=timeout,
            delay=delay,
            max_pdfs_per_hub=int(pdf_cfg.get("max_pdfs_per_hub", 35)),
        )
        raw_records.extend(pdf_records)

    # 4. Exact deduplication while preserving last_modified where available
    deduped_map: dict[str, dict[str, str]] = {}
    exact_duplicates_removed = 0
    for rec in raw_records:
        u = rec["url"]
        if u in deduped_map:
            exact_duplicates_removed += 1
            if not deduped_map[u]["last_modified"] and rec["last_modified"]:
                deduped_map[u]["last_modified"] = rec["last_modified"]
        else:
            deduped_map[u] = rec

    columns = [
        "url",
        "source_origin",
        "discovery_method",
        "last_modified",
        "changefreq",
        "priority",
        "discovered_at",
    ]
    df_all = pd.DataFrame(list(deduped_map.values()), columns=columns)

    out_path = base_dir / settings["paths"]["all_urls_csv"]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    df_all.to_csv(out_path, index=False, encoding="utf-8")
    logger.info(
        "Saved %d unique discovered URLs to %s (exact duplicates removed: %d)",
        len(df_all),
        out_path,
        exact_duplicates_removed,
    )

    metadata = {
        "robots_manager": robots_mgr,
        "failed_sitemaps": failed_sitemaps,
        "discovered_sitemaps": discovered_sitemaps,
        "exact_duplicates_removed": exact_duplicates_removed,
        "unapproved_domain_skipped": unapproved_domain_skipped,
        "robots_disallowed_skipped": robots_disallowed_skipped,
        "aem_publish_host_anomalies": aem_publish_host_anomalies,
    }
    return df_all, metadata
