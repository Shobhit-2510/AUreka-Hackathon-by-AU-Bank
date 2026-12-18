"""Phase 3 - Evidence formatting, multi-document pairing, and deterministic calculations."""

from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from urllib.parse import urlparse


def _normalize_url_key(url: str) -> str:
    parsed = urlparse((url or "").strip())
    path = (parsed.path or "/").rstrip("/") or "/"
    return f"{(parsed.hostname or '').lower()}{path}"


class SourceCorpusIndex:
    """In-memory lookup index over approved Phase 2 sources."""

    def __init__(self, approved_sources: list[dict[str, Any]]) -> None:
        self.sources = approved_sources
        self.by_id: dict[str, dict[str, Any]] = {str(s["url_id"]): s for s in approved_sources}
        self.by_url_key: dict[str, dict[str, Any]] = {}
        self.by_category: dict[str, list[dict[str, Any]]] = {}

        for src in approved_sources:
            for field_name in ("final_url", "source_url"):
                u = str(src.get(field_name) or "")
                if u:
                    self.by_url_key[_normalize_url_key(u)] = src
            cat = str(src.get("primary_category_slug") or "")
            self.by_category.setdefault(cat, []).append(src)

    def resolve_source(self, url_id: str | None = None, url: str | None = None) -> dict[str, Any] | None:
        if url_id and url_id in self.by_id:
            return self.by_id[url_id]
        if url:
            return self.by_url_key.get(_normalize_url_key(url))
        return None


def format_source_for_prompt(
    src: dict[str, Any],
    max_chars: int = 12000,
    max_sections: int = 10,
    max_tables: int = 4,
    prioritize_keywords: tuple[str, ...] = (),
) -> str:
    """
    Serialize an approved source record with exact IDs (url_id, section_id,
    page_number, table_id, rows) so Gemini copies verbatim evidence substrings.
    """
    lines: list[str] = [
        f"=== SOURCE {src['url_id']} ===",
        f"url_id: {src['url_id']}",
        f"source_url: {src.get('final_url') or src.get('source_url')}",
        f"page_title: {src.get('page_title')}",
        f"primary_category: {src.get('primary_category_slug')}",
        f"content_type: {src.get('content_type')}",
        f"source_snapshot_date: {src.get('source_snapshot_date')}",
        f"effective_dates: {src.get('effective_dates') or []}",
        f"source_content_hash: {src.get('content_hash')}",
        "",
    ]

    sections = list(src.get("sections") or [])
    if prioritize_keywords and sections:
        kw_low = [k.lower() for k in prioritize_keywords]
        sections = sorted(
            sections,
            key=lambda s: (
                -sum(1 for k in kw_low if k in f"{s.get('heading','')} {s.get('text','')}".lower()),
                -len(str(s.get("text") or "")),
            ),
        )
    else:
        sections = sorted(sections, key=lambda s: -min(len(str(s.get("text") or "")), 900))[:max_sections]
        sections.sort(key=lambda s: str(s.get("section_id") or ""))

    lines.append("--- SECTIONS ---")
    used_chars = sum(len(x) + 1 for x in lines)
    for sec in sections[:max_sections]:
        sec_block = (
            f"[section_id={sec.get('section_id')} | page_number={sec.get('page_number')} "
            f"| heading={sec.get('heading')}]\n{sec.get('text')}\n"
        )
        if used_chars + len(sec_block) > max_chars:
            remaining = max_chars - used_chars - 80
            if remaining > 160:
                lines.append(sec_block[:remaining] + "...")
                used_chars += remaining
            break
        lines.append(sec_block)
        used_chars += len(sec_block)

    tables = list(src.get("tables") or [])
    if prioritize_keywords and tables:
        kw_low = [k.lower() for k in prioritize_keywords]
        tables = sorted(
            tables,
            key=lambda t: -sum(
                1 for k in kw_low if k in f"{t.get('heading','')} {t.get('headers','')}".lower()
            ),
        )

    if tables and used_chars < max_chars - 300:
        lines.append("--- TABLES ---")
        for tbl in tables[:max_tables]:
            hdr = " | ".join(str(h) for h in (tbl.get("headers") or []))
            tbl_lines = [
                f"[table_id={tbl.get('table_id')} | page_number={tbl.get('page_number')} "
                f"| heading={tbl.get('heading')}]",
                f"HEADERS: {hdr}",
            ]
            for r_idx, row in enumerate((tbl.get("rows") or [])[:15], start=1):
                tbl_lines.append(f"ROW {r_idx}: " + " | ".join(str(c) for c in row))
            for fn in (tbl.get("footnotes") or [])[:3]:
                tbl_lines.append(f"FOOTNOTE: {fn}")
            block = "\n".join(tbl_lines) + "\n"
            if used_chars + len(block) > max_chars:
                break
            lines.append(block)
            used_chars += len(block)

    return "\n".join(lines)


def build_multi_document_pairs(
    index: SourceCorpusIndex,
    max_pairs: int = 35,
) -> list[tuple[dict[str, Any], dict[str, Any], str]]:
    """
    Identify authentic multi-document combinations across approved sources:
      1) Related internal links (product -> rate sheet / MITC / SOC / eligibility / T&C)
      2) Complementary category pairs (product + rates/charges/eligibility/policy)
    """
    pairs: list[tuple[dict[str, Any], dict[str, Any], str]] = []
    seen_keys: set[tuple[str, str]] = set()

    priority_hub_ids = [
        "AURA_URL_056",  # /service-fee
        "AURA_URL_057",  # Credit card MITC + SOC PDF
        "AURA_URL_051",  # Savings account interest rates
        "AURA_URL_053",  # Bulk FD interest rates
        "AURA_URL_055",  # FD/RD Press Note rates
        "AURA_URL_025",  # Credit card issuance & conduct policy PDF
        "AURA_URL_064",  # Officially valid documents for KYC
        "AURA_URL_076",  # Customer grievance redressal policy PDF
    ]

    # 1. Explicit hyperlinks resolving inside approved corpus
    for src in index.sources:
        uid_a = str(src["url_id"])
        cat_a = str(src.get("primary_category_slug") or "")
        for rel_url in src.get("related_urls") or []:
            target = index.resolve_source(url=rel_url)
            if not target:
                continue
            uid_b = str(target["url_id"])
            if uid_a == uid_b:
                continue
            pair_key = (min(uid_a, uid_b), max(uid_a, uid_b))
            if pair_key in seen_keys:
                continue
            cat_b = str(target.get("primary_category_slug") or "")
            if cat_a != cat_b or target.get("content_type") == "pdf":
                seen_keys.add(pair_key)
                pairs.append(
                    (src, target, f"Explicit website link ({cat_a} -> {cat_b})")
                )
                if len(pairs) >= max_pairs:
                    return pairs

    # 2. Complementary domain pairs (Product page + Rates/Charges/Eligibility/Policy hub),
    # interleaved round-robin across product categories for balanced coverage
    product_cats = [
        ("savings_accounts", ["AURA_URL_051", "AURA_URL_056", "AURA_URL_064"]),
        ("current_and_salary_accounts", ["AURA_URL_056", "AURA_URL_064", "AURA_URL_076"]),
        ("fixed_and_recurring_deposits", ["AURA_URL_055", "AURA_URL_053", "AURA_URL_056"]),
        ("credit_cards", ["AURA_URL_057", "AURA_URL_025", "AURA_URL_063"]),
        ("loans", ["AURA_URL_064", "AURA_URL_065", "AURA_URL_079"]),
        ("digital_banking_and_upi", ["AURA_URL_090", "AURA_URL_076"]),
        ("nri_banking", ["AURA_URL_051", "AURA_URL_071"]),
    ]
    cat_pair_buckets: list[list[tuple[dict[str, Any], dict[str, Any], str]]] = []
    for cat, hub_ids in product_cats:
        bucket: list[tuple[dict[str, Any], dict[str, Any], str]] = []
        for doc in index.by_category.get(cat, []):
            uid_a = str(doc["url_id"])
            for hub_id in hub_ids:
                hub = index.by_id.get(hub_id)
                if not hub:
                    continue
                uid_b = str(hub["url_id"])
                if uid_a == uid_b:
                    continue
                pair_key = (min(uid_a, uid_b), max(uid_a, uid_b))
                if pair_key in seen_keys:
                    continue
                seen_keys.add(pair_key)
                bucket.append(
                    (doc, hub, f"Complementary banking pair ({cat} + {hub.get('primary_category_slug')})")
                )
        cat_pair_buckets.append(bucket)

    max_bucket = max((len(b) for b in cat_pair_buckets), default=0)
    for r_idx in range(max_bucket):
        for bucket in cat_pair_buckets:
            if r_idx < len(bucket):
                pairs.append(bucket[r_idx])
                if len(pairs) >= max_pairs:
                    return pairs

    # 3. Ensure at least one hub comparison/policy pair if still short
    for i in range(len(priority_hub_ids)):
        for j in range(i + 1, len(priority_hub_ids)):
            a = index.by_id.get(priority_hub_ids[i])
            b = index.by_id.get(priority_hub_ids[j])
            if a and b:
                pair_key = (min(a["url_id"], b["url_id"]), max(a["url_id"], b["url_id"]))
                if pair_key not in seen_keys:
                    seen_keys.add(pair_key)
                    pairs.append((a, b, "Core banking rate/fee/policy pair"))
                    if len(pairs) >= max_pairs:
                        return pairs
    return pairs


def round_robin_sources_by_category(
    index: SourceCorpusIndex,
    min_words: int = 80,
    category_offset: int = 0,
) -> list[dict[str, Any]]:
    """Order approved sources round-robin across all categories to avoid front-loading one category."""
    cats = sorted(index.by_category.keys())
    if not cats:
        return []
    shift = category_offset % len(cats)
    rotated = cats[shift:] + cats[:shift]
    filtered = {
        c: [d for d in index.by_category[c] if int(d.get("word_count") or 0) >= min_words]
        for c in rotated
    }
    ordered: list[dict[str, Any]] = []
    max_len = max((len(v) for v in filtered.values()), default=0)
    for r_idx in range(max_len):
        for c in rotated:
            docs = filtered[c]
            if r_idx < len(docs):
                ordered.append(docs[r_idx])
    return ordered


def build_comparison_pairs(
    index: SourceCorpusIndex,
    max_pairs: int = 30,
) -> list[tuple[dict[str, Any], dict[str, Any], str]]:
    """Select pairs of comparable AU Bank products interleaved evenly across categories."""
    pairs: list[tuple[dict[str, Any], dict[str, Any], str]] = []
    seen: set[tuple[str, str]] = set()
    comparable_cats = [
        "savings_accounts",
        "current_and_salary_accounts",
        "fixed_and_recurring_deposits",
        "credit_cards",
        "debit_cards",
        "loans",
        "nri_banking",
        "interest_rates",
        "insurance_and_investments",
    ]
    per_cat: list[list[tuple[dict[str, Any], dict[str, Any], str]]] = []
    for cat in comparable_cats:
        cat_bucket: list[tuple[dict[str, Any], dict[str, Any], str]] = []
        docs = [d for d in index.by_category.get(cat, []) if int(d.get("word_count") or 0) >= 100]
        for idx in range(0, len(docs) - 1):
            a, b = docs[idx], docs[idx + 1]
            key = (min(a["url_id"], b["url_id"]), max(a["url_id"], b["url_id"]))
            if key in seen:
                continue
            seen.add(key)
            cat_bucket.append((a, b, f"Within-category product comparison ({cat})"))
        per_cat.append(cat_bucket)

    max_len = max((len(b) for b in per_cat), default=0)
    for r_idx in range(max_len):
        for cat_bucket in per_cat:
            if r_idx < len(cat_bucket):
                pairs.append(cat_bucket[r_idx])
                if len(pairs) >= max_pairs:
                    return pairs
    return pairs


def calculate_amb_shortfall_fee(
    required_amb_inr: float,
    maintained_amb_inr: float,
    shortfall_rate_pct: float,
    max_fee_inr: float,
) -> dict[str, str]:
    """
    Deterministic AMB non-maintenance fee helper using Decimal arithmetic.
    Example source rule from /service-fee: '6% of Shortfall; Maximum INR 600 (Urban) / INR 300 (Core)'.
    """
    req = Decimal(str(required_amb_inr))
    maint = Decimal(str(maintained_amb_inr))
    shortfall = max(Decimal("0"), req - maint)
    raw_fee = (shortfall * Decimal(str(shortfall_rate_pct)) / Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    capped_fee = min(raw_fee, Decimal(str(max_fee_inr))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return {
        "shortfall_inr": f"{shortfall:.2f}",
        "uncapped_fee_inr": f"{raw_fee:.2f}",
        "capped_fee_inr": f"{capped_fee:.2f}",
        "formula": f"min(({required_amb_inr} - {maintained_amb_inr}) * {shortfall_rate_pct}%, {max_fee_inr})",
    }


def hydrate_evidence_list(
    draft_items: list[Any],
    index: SourceCorpusIndex,
    fallback_sources: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """
    Resolve model-emitted DraftEvidenceItem objects against SourceCorpusIndex,
    attaching verified source_url and source_content_hash without inventing URLs.
    """
    hydrated: list[dict[str, Any]] = []
    source_urls: list[str] = []
    seen_urls: set[str] = set()
    fallback_by_id = {str(s["url_id"]): s for s in (fallback_sources or [])}

    for item in draft_items:
        raw_uid = str(getattr(item, "url_id", "") or "").strip()
        m_uid = re.match(r"^(AURA_URL_\d+)", raw_uid)
        uid = m_uid.group(1) if m_uid else raw_uid
        src = index.resolve_source(url_id=uid) or fallback_by_id.get(uid)
        if not src:
            continue
        url = str(src.get("final_url") or src.get("source_url") or "")
        chash = str(src.get("content_hash") or "")
        hydrated.append(
            {
                "url_id": uid,
                "source_url": url,
                "section_id": getattr(item, "section_id", None),
                "page_number": getattr(item, "page_number", None),
                "table_id": getattr(item, "table_id", None),
                "table_row_reference": getattr(item, "table_row_reference", None),
                "evidence_text": str(getattr(item, "evidence_text", "") or "").strip(),
                "source_content_hash": chash,
            }
        )
        if url and url not in seen_urls:
            seen_urls.add(url)
            source_urls.append(url)
    return hydrated, source_urls


def extract_normalized_numbers(text: str) -> set[str]:
    """Extract normalized numerical values/percentages/amounts for verification checks."""
    cleaned = (text or "").replace(",", "")
    nums = re.findall(r"-?\d+(?:\.\d+)?", cleaned)
    normalized: set[str] = set()
    for n in nums:
        # Strip trailing .00 cleanly when matching 600 vs 600.00
        if "." in n:
            stripped = n.rstrip("0").rstrip(".")
            normalized.add(stripped or "0")
        else:
            normalized.add(n)
    return normalized
