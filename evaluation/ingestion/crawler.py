"""Phase 2 - Step 4 & 5: Selected URL audit and polite resumable web crawler."""

from __future__ import annotations

import hashlib
import json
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
    utc_now_iso,
)


logger = logging.getLogger(__name__)


EXCLUDED_AUTH_PATH_FRAGMENTS = (
    "/login",
    "/signin",
    "/sign-in",
    "/netbanking",
    "/internet-banking",
    "/auth/",
    "/sso/",
    "/oauth",
    "/logout",
)

CAPTCHA_TITLE_PHRASES = (
    "attention required! | cloudflare",
    "just a moment...",
    "verify you are human",
    "access denied",
)


def sha256_bytes(payload: bytes) -> str:
    """Compute hex SHA-256 digest of raw bytes."""
    return hashlib.sha256(payload).hexdigest()


def _safe_str(value: Any) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = str(value).strip()
    return "" if text.lower() in {"nan", "none", "nat"} else text


def review_selected_urls(
    selected_df: pd.DataFrame,
    approved_domains: list[str] | None = None,
) -> dict[str, Any]:
    """
    Audit selected_100_urls.csv for uniqueness, traceability, coverage,
    multi-document pairing, and questionable URLs without mutating the file.
    """
    approved = approved_domains or [
        "www.au.bank.in",
        "au.bank.in",
        "www.aubank.in",
        "aubank.in",
    ]
    total_rows = int(len(selected_df))
    url_ids = [_safe_str(v) for v in selected_df.get("url_id", [])]
    source_urls = [_safe_str(v) for v in selected_df.get("source_url", [])]
    final_urls = [_safe_str(v) for v in selected_df.get("final_url", [])]

    unique_url_ids = len(set(filter(None, url_ids)))
    unique_final_urls = len(set(filter(None, final_urls)))
    unique_source_urls = len(set(filter(None, source_urls)))

    flagged_urls: list[dict[str, Any]] = []
    unapproved_count = 0

    for _, row in selected_df.iterrows():
        url_id = _safe_str(row.get("url_id"))
        src = _safe_str(row.get("source_url"))
        fin = _safe_str(row.get("final_url")) or src
        title = _safe_str(row.get("page_title"))
        category = _safe_str(row.get("primary_category"))
        ctype = _safe_str(row.get("content_type"))

        flags: list[str] = []
        reasons: list[str] = []

        if not fin or not is_approved_domain(fin, approved):
            unapproved_count += 1
            flags.append("unapproved_or_missing_domain")
            reasons.append("Final URL is missing or outside approved AU Bank domains.")

        lower_url = fin.lower()
        lower_title = title.lower()

        if "/blogs/" in lower_url:
            flags.append("blog_article_editorial")
            reasons.append("Blog/editorial URL; verify authoritative facts against official product/SOC pages.")

        if "calculator" in lower_url:
            flags.append("interactive_calculator_page")
            reasons.append("Calculator page may rely on client-side JS widgets with limited static banking text.")

        if "fincare" in lower_url or "fincare" in lower_title:
            flags.append("legacy_merged_brand_fincare")
            reasons.append("References erstwhile Fincare brand; check for outdated terms or conflicts with current AU Bank disclosures.")

        if any(lang in lower_url or lang in lower_title for lang in ("hindi", "urdu", "marathi", "gujarati")):
            flags.append("non_english_document")
            reasons.append("Non-English document (valuable for multilingual testing; verify font/script extraction).")

        if any(frag in lower_url for frag in EXCLUDED_AUTH_PATH_FRAGMENTS):
            flags.append("auth_or_portal_path")
            reasons.append("URL path resembles a login/auth endpoint.")

        if "pdf" in ctype.lower() and not lower_url.endswith(".pdf"):
            flags.append("content_type_extension_mismatch")
            reasons.append("CSV content_type indicates PDF without .pdf extension.")

        if flags:
            flagged_urls.append(
                {
                    "url_id": url_id,
                    "final_url": fin,
                    "primary_category": category,
                    "content_type": ctype,
                    "flags": flags,
                    "reason": " ".join(reasons),
                }
            )

    # Check multi-document support across related categories
    categories = {_safe_str(v) for v in selected_df.get("primary_category", [])}
    html_count = sum(1 for v in selected_df.get("content_type", []) if "html" in _safe_str(v).lower())
    pdf_count = sum(1 for v in selected_df.get("content_type", []) if "pdf" in _safe_str(v).lower())

    return {
        "total_rows": total_rows,
        "unique_url_ids": unique_url_ids,
        "unique_source_urls": unique_source_urls,
        "unique_final_urls": unique_final_urls,
        "all_ids_unique": unique_url_ids == total_rows,
        "all_final_urls_unique": unique_final_urls == total_rows,
        "all_domains_approved": unapproved_count == 0,
        "html_count": html_count,
        "pdf_count": pdf_count,
        "category_count": len(categories - {""}),
        "has_rates_and_charges_docs": (
            "interest_rates" in categories and "fees_and_schedule_of_charges" in categories
        ),
        "has_eligibility_and_policy_docs": (
            "eligibility_and_documentation" in categories
            and "policies_and_regulatory_disclosures" in categories
        ),
        "flagged_for_review_count": len(flagged_urls),
        "flagged_urls": flagged_urls,
    }


def _load_robots_manager(
    settings_cfg: dict[str, Any],
    http_cfg: dict[str, Any],
    target_urls: list[str],
    approved_domains: list[str],
    timeout_seconds: int,
) -> RobotsManager:
    """Fetch and register robots.txt rules for AU Bank hosts without failing on WAF-blocked hosts."""
    user_agent = http_cfg.get("user_agent", "AUreka-Eval-Bot/1.0 (+https://www.au.bank.in/)")
    robots_mgr = RobotsManager(user_agent=user_agent)
    session = build_http_session(http_cfg, pool_size=4)

    candidate_robots: list[str] = list(
        settings_cfg.get("candidate_endpoints", {}).get("robots", [])
    )
    hosts_seen = {
        f"{urlparse(u).scheme or 'https'}://{urlparse(u).netloc}/robots.txt"
        for u in target_urls
        if urlparse(u).netloc
    }
    for r_url in sorted(hosts_seen):
        if r_url not in candidate_robots:
            candidate_robots.append(r_url)

    registered_hosts: set[str] = set()
    for robots_url in candidate_robots:
        if not is_approved_domain(robots_url, approved_domains):
            continue
        host = (urlparse(robots_url).hostname or "").lower()
        if host in registered_hosts:
            continue
        try:
            resp = session.get(robots_url, timeout=timeout_seconds, allow_redirects=True)
            if resp.status_code == 200 and resp.text:
                robots_mgr.register(resp.url, resp.text)
                registered_hosts.add(host)
                logger.info("Loaded robots.txt for crawler: %s", resp.url)
            else:
                logger.info(
                    "robots.txt lookup %s returned HTTP %s; continuing with approved URL list",
                    robots_url,
                    resp.status_code,
                )
        except requests.RequestException as exc:
            logger.warning("robots.txt fetch failed for %s: %s", robots_url, exc)
    session.close()
    return robots_mgr


def _expected_kind(csv_content_type: str, target_url: str) -> str:
    ct_lower = (csv_content_type or "").lower()
    if "pdf" in ct_lower or urlparse(target_url).path.lower().endswith(".pdf"):
        return "pdf"
    return "html"


def _detect_error_or_captcha_html(
    raw_bytes: bytes,
    final_url: str,
    soft_404_phrases: list[str],
    min_html_bytes: int,
) -> tuple[bool, str]:
    """Detect empty HTML, Cloudflare/CAPTCHA challenges, or soft-404 pages."""
    if len(raw_bytes) < min_html_bytes:
        return True, f"HTML payload too small ({len(raw_bytes)} bytes < {min_html_bytes})"

    sample_text = raw_bytes[:120000].decode("utf-8", errors="replace")
    soup = BeautifulSoup(sample_text, "lxml")
    title = soup.title.get_text(" ", strip=True).lower() if soup.title else ""
    h1_el = soup.find("h1")
    h1_text = h1_el.get_text(" ", strip=True).lower() if h1_el else ""
    body_text = soup.get_text(" ", strip=True)
    body_lower = body_text[:12000].lower()

    if len(body_text.strip()) < 40:
        return True, f"Near-empty HTML body text ({len(body_text.strip())} chars)"

    for phrase in CAPTCHA_TITLE_PHRASES:
        if phrase in title:
            return True, f"CAPTCHA or access block detected in <title>: {phrase}"

    if ("cf-browser-verification" in sample_text.lower() or "challenge-platform" in sample_text.lower()) and len(raw_bytes) < 50000:
        return True, "Cloudflare browser challenge detected"

    for phrase in soft_404_phrases:
        p = phrase.lower().strip()
        if not p:
            continue
        if p in title or p in h1_text:
            return True, f"Soft-404 / error phrase detected in heading/title: '{p}'"
        if len(raw_bytes) < 25000 and p in body_lower:
            return True, f"Soft-404 / error phrase detected on small page: '{p}'"

    if any(frag in urlparse(final_url).path.lower() for frag in EXCLUDED_AUTH_PATH_FRAGMENTS):
        return True, f"Redirected to excluded login/auth path: {final_url}"

    return False, ""


def _load_manifest(manifest_path: Path) -> dict[str, dict[str, Any]]:
    if not manifest_path.exists():
        return {}
    try:
        with open(manifest_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return {str(k): v for k, v in data.items() if isinstance(v, dict)}
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Could not read existing download manifest %s: %s", manifest_path, exc)
    return {}


def _save_manifest(manifest_path: Path, manifest: dict[str, dict[str, Any]]) -> None:
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    ordered = {k: manifest[k] for k in sorted(manifest)}
    with open(manifest_path, "w", encoding="utf-8") as fh:
        json.dump(ordered, fh, indent=2, ensure_ascii=False)


def _extract_row_input(row: dict[str, Any]) -> dict[str, str]:
    source_url = _safe_str(row.get("source_url"))
    final_url = _safe_str(row.get("final_url")) or source_url
    return {
        "url_id": _safe_str(row.get("url_id")),
        "source_url": source_url,
        "target_url": final_url,
        "csv_content_type": _safe_str(row.get("content_type")),
        "csv_last_modified": _safe_str(row.get("last_modified")),
        "primary_category": _safe_str(row.get("primary_category")),
    }


def crawl_selected_urls(
    selected_df: pd.DataFrame,
    settings_cfg: dict[str, Any],
    extraction_cfg: dict[str, Any],
    eval_root: Path,
    force_download: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    Download selected HTML and PDF documents respectfully and resumably.

    Returns:
      - list of download records ordered consistently with selected_df
      - crawl summary stats dictionary
    """
    crawler_cfg = extraction_cfg.get("crawler", {})
    paths_cfg = extraction_cfg.get("paths", {})
    http_cfg = dict(settings_cfg.get("http", {}))

    max_workers = max(1, int(crawler_cfg.get("max_workers", 6)))
    delay_seconds = max(0.0, float(crawler_cfg.get("request_delay_seconds", 0.08)))
    timeout_seconds = int(crawler_cfg.get("timeout_seconds", http_cfg.get("timeout_seconds", 25)))
    max_retries = max(1, int(crawler_cfg.get("max_retries", http_cfg.get("max_retries", 3))))
    backoff_factor = float(crawler_cfg.get("backoff_factor", http_cfg.get("backoff_factor", 1.0)))
    resume_enabled = bool(crawler_cfg.get("resume", True)) and not force_download
    min_html_bytes = int(crawler_cfg.get("min_html_bytes", 512))
    min_pdf_bytes = int(crawler_cfg.get("min_pdf_bytes", 256))
    soft_404_phrases = list(crawler_cfg.get("soft_404_phrases", []))

    http_cfg["max_retries"] = max_retries
    http_cfg["backoff_factor"] = backoff_factor

    raw_html_dir = eval_root / paths_cfg.get("raw_html_dir", "data/raw/html")
    raw_pdf_dir = eval_root / paths_cfg.get("raw_pdf_dir", "data/raw/pdf")
    manifest_path = eval_root / paths_cfg.get("download_manifest_json", "data/raw/download_manifest.json")
    raw_html_dir.mkdir(parents=True, exist_ok=True)
    raw_pdf_dir.mkdir(parents=True, exist_ok=True)

    approved_domains = list(
        settings_cfg.get(
            "approved_domains",
            ["www.au.bank.in", "au.bank.in", "www.aubank.in", "aubank.in"],
        )
    )

    row_inputs = [_extract_row_input(r) for r in selected_df.to_dict(orient="records")]
    target_urls = [r["target_url"] for r in row_inputs if r["target_url"]]
    robots_mgr = _load_robots_manager(
        settings_cfg=settings_cfg,
        http_cfg=http_cfg,
        target_urls=target_urls,
        approved_domains=approved_domains,
        timeout_seconds=timeout_seconds,
    )

    existing_manifest = _load_manifest(manifest_path) if resume_enabled else {}
    thread_local = threading.local()
    rate_lock = threading.Lock()
    last_request_time = [0.0]
    created_sessions: list[requests.Session] = []
    sessions_lock = threading.Lock()

    def _get_session() -> requests.Session:
        sess = getattr(thread_local, "session", None)
        if sess is None:
            sess = build_http_session(http_cfg, pool_size=4)
            thread_local.session = sess
            with sessions_lock:
                created_sessions.append(sess)
        return sess

    def _polite_throttle() -> None:
        if delay_seconds <= 0:
            return
        with rate_lock:
            now = time.monotonic()
            wait = delay_seconds - (now - last_request_time[0])
            if wait > 0:
                time.sleep(wait)
            last_request_time[0] = time.monotonic()

    def _download_one(item: dict[str, str]) -> dict[str, Any]:
        url_id = item["url_id"]
        source_url = item["source_url"]
        target_url = item["target_url"]
        expected_kind = _expected_kind(item["csv_content_type"], target_url)

        base_record: dict[str, Any] = {
            "url_id": url_id,
            "source_url": source_url,
            "requested_url": target_url,
            "final_url": target_url,
            "redirect_chain": [],
            "expected_content_type": expected_kind,
            "detected_content_type": expected_kind,
            "response_content_type": "",
            "http_status": None,
            "etag": None,
            "last_modified": item["csv_last_modified"] or None,
            "downloaded_at": None,
            "byte_length": 0,
            "raw_file_path": None,
            "raw_file_hash": None,
            "download_status": "failed",
            "failure_reason": "",
            "resumed_from_cache": False,
        }

        if not target_url:
            base_record["failure_reason"] = "Missing target URL"
            return base_record

        if not is_approved_domain(target_url, approved_domains):
            base_record["failure_reason"] = f"Unapproved domain: {target_url}"
            return base_record

        if not robots_mgr.is_allowed(target_url):
            base_record["failure_reason"] = f"Disallowed by robots.txt: {target_url}"
            return base_record

        # Check resumable manifest cache
        cached = existing_manifest.get(url_id)
        if resume_enabled and cached and cached.get("download_status") == "success":
            cached_rel = cached.get("raw_file_path")
            if cached_rel:
                cached_abs = eval_root / cached_rel
                if cached_abs.exists() and cached_abs.is_file() and cached_abs.stat().st_size > 0:
                    if cached.get("requested_url") == target_url:
                        resumed = dict(cached)
                        resumed["resumed_from_cache"] = True
                        return resumed

        session = _get_session()
        last_err = ""
        resp: requests.Response | None = None

        for attempt in range(max_retries):
            _polite_throttle()
            try:
                resp = session.get(target_url, timeout=timeout_seconds, allow_redirects=True)
            except requests.RequestException as exc:
                last_err = f"Request error: {exc}"
                if attempt + 1 < max_retries:
                    time.sleep(backoff_factor * (2**attempt))
                continue

            base_record["http_status"] = int(resp.status_code)
            base_record["final_url"] = resp.url or target_url
            base_record["redirect_chain"] = [h.url for h in resp.history] if resp.history else []
            base_record["response_content_type"] = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            base_record["etag"] = resp.headers.get("ETag")
            if resp.headers.get("Last-Modified"):
                base_record["last_modified"] = resp.headers.get("Last-Modified")

            # Respect 401/403 security blocks immediately without bypass attempts
            if resp.status_code in {401, 403}:
                base_record["failure_reason"] = (
                    f"Access restricted by server/WAF (HTTP {resp.status_code})"
                )
                return base_record

            if resp.status_code == 404 or resp.status_code == 410:
                base_record["failure_reason"] = f"HTTP {resp.status_code} ({resp.reason})"
                return base_record

            if resp.status_code >= 400:
                last_err = f"HTTP {resp.status_code} ({resp.reason})"
                if attempt + 1 < max_retries:
                    time.sleep(backoff_factor * (2**attempt))
                continue

            # Validate all redirect destinations stayed within approved domains and robots.txt
            hop_urls = [resp.url] + [h.url for h in resp.history]
            for hop in hop_urls:
                if not is_approved_domain(hop, approved_domains):
                    base_record["failure_reason"] = f"Redirected to unapproved domain: {hop}"
                    return base_record
                if not robots_mgr.is_allowed(hop):
                    base_record["failure_reason"] = f"Redirect destination disallowed by robots.txt: {hop}"
                    return base_record

            raw_bytes = resp.content or b""
            resp_ct = str(base_record["response_content_type"])
            is_pdf_bytes = raw_bytes.lstrip().startswith(b"%PDF-")
            is_pdf_header = "application/pdf" in resp_ct or "octet-stream" in resp_ct and expected_kind == "pdf"

            if expected_kind == "pdf" or is_pdf_bytes or is_pdf_header:
                if not is_pdf_bytes:
                    last_err = f"Expected PDF bytes (%PDF-) but received Content-Type='{resp_ct}'"
                    if "html" in resp_ct:
                        is_bad, err_detail = _detect_error_or_captcha_html(
                            raw_bytes, base_record["final_url"], soft_404_phrases, min_html_bytes
                        )
                        if is_bad:
                            last_err = err_detail
                    if attempt + 1 < max_retries:
                        time.sleep(backoff_factor * (2**attempt))
                    continue

                if len(raw_bytes) < min_pdf_bytes:
                    base_record["failure_reason"] = f"PDF payload too small ({len(raw_bytes)} bytes)"
                    return base_record

                detected_kind = "pdf"
                target_file = raw_pdf_dir / f"{url_id}.pdf"
                rel_path = f"{paths_cfg.get('raw_pdf_dir', 'data/raw/pdf')}/{url_id}.pdf"
            else:
                if "html" not in resp_ct and "xml" not in resp_ct and resp_ct != "":
                    base_record["failure_reason"] = f"Unsupported response Content-Type '{resp_ct}' for HTML target"
                    return base_record

                is_bad, reason = _detect_error_or_captcha_html(
                    raw_bytes, base_record["final_url"], soft_404_phrases, min_html_bytes
                )
                if is_bad:
                    last_err = reason
                    # Retry transient edge anomalies unless it is an explicit auth/CAPTCHA block
                    if "captcha" in reason.lower() or "cloudflare" in reason.lower() or "auth" in reason.lower():
                        base_record["failure_reason"] = reason
                        return base_record
                    if attempt + 1 < max_retries:
                        time.sleep(backoff_factor * (2**attempt))
                    continue

                detected_kind = "html"
                target_file = raw_html_dir / f"{url_id}.html"
                rel_path = f"{paths_cfg.get('raw_html_dir', 'data/raw/html')}/{url_id}.html"

            target_file.write_bytes(raw_bytes)
            base_record["detected_content_type"] = detected_kind
            base_record["downloaded_at"] = utc_now_iso()
            base_record["byte_length"] = len(raw_bytes)
            base_record["raw_file_path"] = rel_path.replace("\\", "/")
            base_record["raw_file_hash"] = sha256_bytes(raw_bytes)
            base_record["download_status"] = "success"
            base_record["failure_reason"] = ""
            return base_record

        base_record["failure_reason"] = last_err or "Download failed after retries"
        return base_record

    results_by_id: dict[str, dict[str, Any]] = {}
    try:
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_map = {executor.submit(_download_one, item): item["url_id"] for item in row_inputs}
            completed = 0
            total = len(row_inputs)
            for fut in as_completed(future_map):
                uid = future_map[fut]
                try:
                    rec = fut.result()
                except Exception as exc:  # noqa: BLE001
                    logger.exception("Unexpected crawler error for %s", uid)
                    rec = {
                        "url_id": uid,
                        "source_url": "",
                        "requested_url": "",
                        "final_url": "",
                        "redirect_chain": [],
                        "expected_content_type": "html",
                        "detected_content_type": "html",
                        "response_content_type": "",
                        "http_status": None,
                        "etag": None,
                        "last_modified": None,
                        "downloaded_at": utc_now_iso(),
                        "byte_length": 0,
                        "raw_file_path": None,
                        "raw_file_hash": None,
                        "download_status": "failed",
                        "failure_reason": f"Unhandled exception: {exc}",
                        "resumed_from_cache": False,
                    }
                results_by_id[uid] = rec
                completed += 1
                if completed % 20 == 0 or completed == total:
                    logger.info("Crawler progress: %d/%d URLs processed", completed, total)
    finally:
        for sess in created_sessions:
            try:
                sess.close()
            except Exception:  # noqa: BLE001
                pass

    ordered_records = [results_by_id[item["url_id"]] for item in row_inputs if item["url_id"] in results_by_id]

    # Merge into persistent manifest so sample runs preserve cache for full runs cleanly
    merged_manifest = dict(existing_manifest) if existing_manifest else _load_manifest(manifest_path)
    for rec in ordered_records:
        # Store manifest clean record without runtime flag
        to_store = {k: v for k, v in rec.items() if k != "resumed_from_cache"}
        merged_manifest[rec["url_id"]] = to_store
    _save_manifest(manifest_path, merged_manifest)

    successful = sum(1 for r in ordered_records if r["download_status"] == "success")
    failed = len(ordered_records) - successful
    resumed = sum(1 for r in ordered_records if r.get("resumed_from_cache"))
    summary = {
        "total_input_urls": len(ordered_records),
        "successful_downloads": successful,
        "failed_downloads": failed,
        "resumed_from_cache": resumed,
        "html_downloaded": sum(1 for r in ordered_records if r["download_status"] == "success" and r["detected_content_type"] == "html"),
        "pdf_downloaded": sum(1 for r in ordered_records if r["download_status"] == "success" and r["detected_content_type"] == "pdf"),
        "manifest_path": str(manifest_path),
    }
    return ordered_records, summary
