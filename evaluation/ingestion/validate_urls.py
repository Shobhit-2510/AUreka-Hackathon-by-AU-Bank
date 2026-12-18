"""Phase 1 - Step 4: HTTP validation, redirect resolution, filtering, and deduplication."""

from __future__ import annotations

import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pandas as pd
import requests
from bs4 import BeautifulSoup

from ingestion.discover_urls import (
    RobotsManager,
    build_http_session,
    is_approved_domain,
    normalize_url,
    utc_now_iso,
)


logger = logging.getLogger(__name__)


def _matches_login_or_portal(
    url: str,
    login_path_patterns: list[re.Pattern[str]],
    login_domains: set[str],
) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host in login_domains:
        return True
    path_lower = (parsed.path or "/").lower()
    # Keep informational FAQ/guide articles (e.g., ".../login-issue-app-biz-app") unless exact portal path
    if path_lower.startswith("/support/contact-us/") and any(
        token in path_lower for token in ("how-", "what-", "which-", "login-issue")
    ):
        return False
    return any(pattern.search(path_lower) for pattern in login_path_patterns)


def _has_excluded_extension(url: str, excluded_exts: set[str]) -> bool:
    path_lower = (urlparse(url).path or "").lower()
    return any(path_lower.endswith(ext) for ext in excluded_exts)


def _extract_html_metadata(html_bytes: bytes) -> dict[str, Any]:
    """Parse <title>, <meta>, <link rel='canonical'>, and first <h1> from head/early body."""
    html_text = html_bytes.decode("utf-8", errors="replace")
    soup = BeautifulSoup(html_text, "lxml")

    title = ""
    if soup.title and soup.title.string:
        title = " ".join(soup.title.string.split())

    meta_desc = ""
    desc_tag = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
    if desc_tag and desc_tag.get("content"):
        meta_desc = " ".join(str(desc_tag["content"]).split())

    meta_keywords = ""
    kw_tag = soup.find("meta", attrs={"name": re.compile(r"^keywords$", re.I)})
    if kw_tag and kw_tag.get("content"):
        meta_keywords = " ".join(str(kw_tag["content"]).split())

    robots_meta = ""
    rob_tag = soup.find("meta", attrs={"name": re.compile(r"^robots$", re.I)})
    if rob_tag and rob_tag.get("content"):
        robots_meta = str(rob_tag["content"]).lower()

    canonical_url = ""
    canon_tag = soup.find("link", attrs={"rel": lambda v: v and "canonical" in [x.lower() for x in (v if isinstance(v, list) else [v])]})
    if canon_tag and canon_tag.get("href"):
        canonical_url = str(canon_tag["href"]).strip()

    h1_text = ""
    h1_tag = soup.find("h1")
    if h1_tag:
        h1_text = " ".join(h1_tag.get_text(" ", strip=True).split())

    return {
        "page_title": title,
        "meta_description": meta_desc,
        "meta_keywords": meta_keywords,
        "robots_meta": robots_meta,
        "canonical_url": canonical_url,
        "h1_text": h1_text,
    }


def _derive_pdf_title(url: str) -> str:
    filename = Path(urlparse(url).path).name
    stem = re.sub(r"\.pdf$", "", filename, flags=re.I)
    cleaned = re.sub(r"[-_]+", " ", stem).strip()
    return f"{cleaned} (PDF)" if cleaned else "AU Bank Document (PDF)"


def validate_urls(
    df_all: pd.DataFrame,
    settings: dict[str, Any],
    base_dir: Path,
    robots_mgr: RobotsManager | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """
    Validate discovered URLs via pre-checks, polite HTTP streaming verification,
    redirect resolution, access/portal exclusion, and canonical deduplication.
    """
    http_cfg = settings.get("http", {})
    val_cfg = settings.get("validation", {})

    approved_domains: list[str] = settings.get("approved_domains", [])
    excluded_exts = {ext.lower() for ext in val_cfg.get("excluded_extensions", [])}
    tracking_params: list[str] = val_cfg.get("tracking_query_params", [])
    login_domains = {d.lower() for d in val_cfg.get("login_auth_domains", [])}
    login_patterns = [
        re.compile(pat, re.I) for pat in val_cfg.get("login_auth_path_patterns", [])
    ]
    allowed_cts = {ct.lower() for ct in val_cfg.get("allowed_content_types", [])}
    exclude_noindex = bool(val_cfg.get("exclude_noindex", True))

    timeout = int(http_cfg.get("timeout_seconds", 15))
    delay = float(http_cfg.get("request_delay_seconds", 0.04))
    max_workers = int(http_cfg.get("max_workers", 10))
    max_head_bytes = int(http_cfg.get("max_head_bytes", 98304))

    rejected_records: list[dict[str, Any]] = []
    candidates_for_http: list[dict[str, Any]] = []
    seen_normalized_pre: set[str] = set()
    duplicate_count = 0

    # Stage 1: Deterministic pre-HTTP validation & normalization deduplication
    for _, row in df_all.iterrows():
        raw_url = str(row.get("url", "")).strip()
        source_origin = str(row.get("source_origin", ""))
        discovery_method = str(row.get("discovery_method", ""))
        last_modified = str(row.get("last_modified", "") or "")

        if not is_approved_domain(raw_url, approved_domains):
            rejected_records.append(
                {
                    "url": raw_url,
                    "final_url": "",
                    "rejection_reason": "unapproved_or_invalid_domain",
                    "http_status": "",
                    "content_type": "",
                    "source_origin": source_origin,
                    "checked_at": utc_now_iso(),
                }
            )
            continue

        if robots_mgr and not robots_mgr.is_allowed(raw_url):
            rejected_records.append(
                {
                    "url": raw_url,
                    "final_url": "",
                    "rejection_reason": "disallowed_by_robots_txt",
                    "http_status": "",
                    "content_type": "",
                    "source_origin": source_origin,
                    "checked_at": utc_now_iso(),
                }
            )
            continue

        if _has_excluded_extension(raw_url, excluded_exts):
            rejected_records.append(
                {
                    "url": raw_url,
                    "final_url": "",
                    "rejection_reason": "excluded_media_or_asset_extension",
                    "http_status": "",
                    "content_type": "",
                    "source_origin": source_origin,
                    "checked_at": utc_now_iso(),
                }
            )
            continue

        if _matches_login_or_portal(raw_url, login_patterns, login_domains):
            rejected_records.append(
                {
                    "url": raw_url,
                    "final_url": "",
                    "rejection_reason": "excluded_login_auth_or_portal",
                    "http_status": "",
                    "content_type": "",
                    "source_origin": source_origin,
                    "checked_at": utc_now_iso(),
                }
            )
            continue

        norm_url, had_tracking = normalize_url(raw_url, tracking_params)
        if had_tracking:
            rejected_records.append(
                {
                    "url": raw_url,
                    "final_url": "",
                    "rejection_reason": "excluded_tracking_parameters",
                    "http_status": "",
                    "content_type": "",
                    "source_origin": source_origin,
                    "checked_at": utc_now_iso(),
                }
            )
            continue

        if norm_url in seen_normalized_pre:
            duplicate_count += 1
            rejected_records.append(
                {
                    "url": raw_url,
                    "final_url": "",
                    "rejection_reason": "duplicate_normalized_url",
                    "http_status": "",
                    "content_type": "",
                    "source_origin": source_origin,
                    "checked_at": utc_now_iso(),
                }
            )
            continue

        seen_normalized_pre.add(norm_url)
        candidates_for_http.append(
            {
                "source_url": raw_url,
                "normalized_source_url": norm_url,
                "source_origin": source_origin,
                "discovery_method": discovery_method,
                "last_modified": last_modified,
            }
        )

    logger.info(
        "Pre-HTTP checks complete: %d queued for HTTP check, %d rejected early (%d duplicates)",
        len(candidates_for_http),
        len(rejected_records),
        duplicate_count,
    )

    # Stage 2: Thread-safe HTTP validation with per-thread keep-alive Session
    thread_local = threading.local()

    def _get_session() -> requests.Session:
        if not hasattr(thread_local, "session"):
            thread_local.session = build_http_session(http_cfg, pool_size=4)
        return thread_local.session

    def _validate_one(item: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
        url = item["source_url"]
        session = _get_session()
        checked_at = utc_now_iso()

        try:
            time.sleep(delay)
            resp = session.get(url, timeout=timeout, stream=True, allow_redirects=True)
            status = resp.status_code
            final_url = resp.url
            raw_ct = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            http_lastmod = resp.headers.get("Last-Modified", "") or ""
            is_redirected = len(resp.history) > 0

            # Read minimal payload for HTML metadata or PDF magic header check
            buf = b""
            is_pdf = "pdf" in raw_ct or urlparse(final_url).path.lower().endswith(".pdf")
            read_limit = 2048 if is_pdf else max_head_bytes
            for chunk in resp.iter_content(8192):
                buf += chunk
                if is_pdf:
                    break
                if b"</head>" in buf.lower() and b"<h1" in buf.lower():
                    if len(buf) >= 32768:
                        break
                if len(buf) >= read_limit:
                    break
            resp.close()
        except requests.RequestException as exc:
            return False, {
                "url": url,
                "final_url": "",
                "rejection_reason": f"http_request_error: {type(exc).__name__}",
                "http_status": "",
                "content_type": "",
                "source_origin": item["source_origin"],
                "checked_at": checked_at,
            }

        if status != 200:
            return False, {
                "url": url,
                "final_url": final_url,
                "rejection_reason": f"non_200_http_status_{status}",
                "http_status": status,
                "content_type": raw_ct,
                "source_origin": item["source_origin"],
                "checked_at": checked_at,
            }

        if not is_approved_domain(final_url, approved_domains):
            return False, {
                "url": url,
                "final_url": final_url,
                "rejection_reason": "redirected_to_unapproved_domain",
                "http_status": status,
                "content_type": raw_ct,
                "source_origin": item["source_origin"],
                "checked_at": checked_at,
            }

        if robots_mgr and not robots_mgr.is_allowed(final_url):
            return False, {
                "url": url,
                "final_url": final_url,
                "rejection_reason": "final_url_disallowed_by_robots",
                "http_status": status,
                "content_type": raw_ct,
                "source_origin": item["source_origin"],
                "checked_at": checked_at,
            }

        if _matches_login_or_portal(final_url, login_patterns, login_domains):
            return False, {
                "url": url,
                "final_url": final_url,
                "rejection_reason": "redirected_to_login_or_portal",
                "http_status": status,
                "content_type": raw_ct,
                "source_origin": item["source_origin"],
                "checked_at": checked_at,
            }

        if raw_ct and raw_ct not in allowed_cts:
            return False, {
                "url": url,
                "final_url": final_url,
                "rejection_reason": f"unsupported_content_type: {raw_ct}",
                "http_status": status,
                "content_type": raw_ct,
                "source_origin": item["source_origin"],
                "checked_at": checked_at,
            }

        if raw_ct == "application/pdf" or is_pdf:
            if b"%PDF-" not in buf[:1024] and raw_ct != "application/pdf":
                return False, {
                    "url": url,
                    "final_url": final_url,
                    "rejection_reason": "invalid_pdf_signature",
                    "http_status": status,
                    "content_type": raw_ct,
                    "source_origin": item["source_origin"],
                    "checked_at": checked_at,
                }
            meta = {
                "page_title": _derive_pdf_title(final_url),
                "meta_description": "",
                "meta_keywords": "",
                "robots_meta": "",
                "canonical_url": final_url,
                "h1_text": "",
            }
            content_kind = "application/pdf"
        else:
            meta = _extract_html_metadata(buf)
            if exclude_noindex and "noindex" in meta["robots_meta"]:
                return False, {
                    "url": url,
                    "final_url": final_url,
                    "rejection_reason": "meta_robots_noindex",
                    "http_status": status,
                    "content_type": raw_ct or "text/html",
                    "source_origin": item["source_origin"],
                    "checked_at": checked_at,
                }
            title_lower = meta["page_title"].lower()
            if any(
                phrase in title_lower
                for phrase in ("page not found", "404 error", "access denied", "attention required! | cloudflare")
            ):
                return False, {
                    "url": url,
                    "final_url": final_url,
                    "rejection_reason": "soft_404_or_blocked_page",
                    "http_status": status,
                    "content_type": raw_ct or "text/html",
                    "source_origin": item["source_origin"],
                    "checked_at": checked_at,
                }
            content_kind = raw_ct or "text/html"

        norm_final, _ = normalize_url(final_url, tracking_params)
        return True, {
            "source_url": url,
            "final_url": norm_final,
            "canonical_url": meta["canonical_url"],
            "page_title": meta["page_title"],
            "meta_description": meta["meta_description"],
            "meta_keywords": meta["meta_keywords"],
            "h1_text": meta["h1_text"],
            "content_type": content_kind,
            "http_status": status,
            "last_modified": item["last_modified"] or http_lastmod,
            "validated_at": checked_at,
            "source_origin": item["source_origin"],
            "discovery_method": item["discovery_method"],
            "redirected": is_redirected,
        }

    http_valid_rows: list[dict[str, Any]] = []
    total_to_check = len(candidates_for_http)
    processed = 0

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [executor.submit(_validate_one, item) for item in candidates_for_http]
        for fut in as_completed(futures):
            ok, payload = fut.result()
            processed += 1
            if ok:
                http_valid_rows.append(payload)
            else:
                rejected_records.append(payload)
            if processed % 250 == 0 or processed == total_to_check:
                logger.info(
                    "HTTP validation progress: %d/%d checked (valid=%d, rejected=%d)",
                    processed,
                    total_to_check,
                    len(http_valid_rows),
                    len(rejected_records),
                )

    # Stage 3: Deduplicate by final_url (preferring non-redirected canonical entries)
    http_valid_rows.sort(
        key=lambda r: (
            1 if r["redirected"] else 0,
            0 if r["discovery_method"] == "xml_sitemap" else 1,
            r["source_url"],
        )
    )

    deduped_valid: list[dict[str, Any]] = []
    seen_final: dict[str, dict[str, Any]] = {}

    for row in http_valid_rows:
        final_key = row["final_url"]
        if final_key in seen_final:
            duplicate_count += 1
            existing = seen_final[final_key]
            if not existing["last_modified"] and row["last_modified"]:
                existing["last_modified"] = row["last_modified"]
            rejected_records.append(
                {
                    "url": row["source_url"],
                    "final_url": row["final_url"],
                    "rejection_reason": "duplicate_final_url",
                    "http_status": row["http_status"],
                    "content_type": row["content_type"],
                    "source_origin": row["source_origin"],
                    "checked_at": row["validated_at"],
                }
            )
            continue
        seen_final[final_key] = row
        deduped_valid.append(row)

    valid_cols = [
        "source_url",
        "final_url",
        "canonical_url",
        "page_title",
        "meta_description",
        "meta_keywords",
        "h1_text",
        "content_type",
        "http_status",
        "last_modified",
        "validated_at",
        "source_origin",
        "discovery_method",
        "redirected",
    ]
    rejected_cols = [
        "url",
        "final_url",
        "rejection_reason",
        "http_status",
        "content_type",
        "source_origin",
        "checked_at",
    ]

    df_valid = pd.DataFrame(deduped_valid, columns=valid_cols)
    df_rejected = pd.DataFrame(rejected_records, columns=rejected_cols)

    valid_path = base_dir / settings["paths"]["validated_urls_csv"]
    rejected_path = base_dir / settings["paths"]["rejected_urls_csv"]
    valid_path.parent.mkdir(parents=True, exist_ok=True)
    df_valid.to_csv(valid_path, index=False, encoding="utf-8")
    df_rejected.to_csv(rejected_path, index=False, encoding="utf-8")

    logger.info(
        "Validation finished: %d valid URLs saved to %s; %d rejected URLs saved to %s",
        len(df_valid),
        valid_path,
        len(df_rejected),
        rejected_path,
    )

    stats = {
        "duplicate_count": duplicate_count,
        "pre_http_checked": len(candidates_for_http),
    }
    return df_valid, df_rejected, stats
