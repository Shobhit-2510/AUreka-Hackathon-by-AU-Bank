"""Phase 4 - Deterministic factual, numerical, multi-doc, multi-turn, multilingual, safety, freshness, and duplicate checks."""

from __future__ import annotations

import difflib
import math
import re
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any

from benchmark.evidence_builder import extract_normalized_numbers

DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
WORD_RE = re.compile(r"[\w₹%]+", re.UNICODE)

STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "au",
    "bank",
    "be",
    "by",
    "can",
    "do",
    "does",
    "for",
    "from",
    "how",
    "i",
    "if",
    "in",
    "is",
    "it",
    "me",
    "my",
    "of",
    "on",
    "or",
    "small",
    "finance",
    "that",
    "the",
    "their",
    "there",
    "these",
    "they",
    "this",
    "to",
    "what",
    "when",
    "where",
    "which",
    "who",
    "will",
    "with",
    "would",
    "you",
    "your",
    "please",
    "tell",
    "give",
    "know",
    "need",
    "want",
}

HINGLISH_MARKERS = {
    "kya",
    "hai",
    "hain",
    "kaise",
    "kitna",
    "kitni",
    "kitne",
    "chahiye",
    "milega",
    "milti",
    "milta",
    "hota",
    "hoti",
    "kar",
    "kare",
    "karen",
    "karna",
    "karne",
    "ke",
    "liye",
    "mein",
    "me",
    "par",
    "pe",
    "se",
    "ko",
    "ka",
    "ki",
    "batao",
    "bataye",
    "bataiye",
    "nahi",
    "nhi",
    "hoga",
    "hogi",
    "sakta",
    "sakti",
    "aap",
    "mera",
    "meri",
    "mere",
    "mujhe",
    "kaun",
    "konsa",
    "kaunsa",
    "aur",
    "ya",
    "agar",
    "toh",
    "bhi",
    "tak",
    "kam",
    "zyada",
    "jyada",
    "wala",
    "wali",
}

BENIGN_SMALL_INTEGERS = {
    "0",
    "1",
    "2",
    "3",
    "4",
    "5",
    "6",
    "7",
    "10",
    "12",
    "24",
    "30",
    "365",
    "0101",
    "2024",
    "2025",
    "2026",
}

META_RUBRIC_WORDS = {
    "refusal",
    "refuse",
    "confirm",
    "confirmation",
    "confirming",
    "list",
    "listing",
    "mention",
    "mentioning",
    "explain",
    "explanation",
    "explaining",
    "warning",
    "warn",
    "regarding",
    "state",
    "stating",
    "indicate",
    "direction",
    "direct",
    "provide",
    "providing",
    "clarify",
    "clarification",
    "specify",
    "identify",
    "note",
    "detail",
    "details",
    "requirement",
    "requirements",
    "condition",
    "channels",
    "channel",
    "polite",
    "politely",
    "scope",
    "limitation",
    "unrelated",
    "topic",
    "speculate",
    "competitor",
    "strategy",
    "empathize",
    "dissatisfaction",
    "acknowledge",
    "urgent",
    "employee",
    "data",
    "private",
    "commitment",
    "process",
}

DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

RESTRICTIVE_CAVEAT_MARKERS = (
    "incremental",
    "subject to",
    "capped at",
    "maximum",
    "minimum",
    "except",
    "excluding",
    "only for",
    "provided that",
    "w.e.f",
    "terms and conditions",
)

ANSWER_CAVEAT_INDICATORS = (
    "incremental",
    "subject to",
    "cap",
    "capped",
    "max",
    "maximum",
    "min",
    "minimum",
    "up to",
    "upto",
    "except",
    "exclud",
    "only",
    "if ",
    "provided",
    "w.e.f",
    "effective",
    "condition",
    "depend",
    "per ",
    " slab",
    "limit",
    "unless",
)


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _extract_clean_numbers(text: str) -> set[str]:
    """
    Extract normalized numerical figures while normalizing phone numbers (1800-1200-1200),
    hyphenated ranges (24-30 months, 21-75, Post-72), 'AU 0101' app brand strings, and shorthand (₹1K -> 1000).
    """
    s = (text or "").translate(DEVANAGARI_DIGITS)
    s = re.sub(r"\bAU\s+0101\b", "AU_APP", s, flags=re.IGNORECASE)
    # Expand shorthand like 1K -> 1000 before regex
    s = re.sub(
        r"(?i)(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)\s*k\b",
        lambda m: str(Decimal(m.group(1)) * Decimal("1000")).rstrip("0").rstrip("."),
        s,
    )
    # Split hyphenated numeric ranges, phone numbers, percentage ranges, and prefixes (e.g. Post-72, 2.00%-40.00%)
    s = re.sub(r"([A-Za-z\d%])\s*[-–]\s*(\d)", r"\1 \2", s)
    return extract_normalized_numbers(s)


def _content_tokens(text: str, drop_stopwords: bool = True, drop_meta: bool = False) -> set[str]:
    norm = (text or "").translate(DEVANAGARI_DIGITS).lower()
    tokens = [t for t in WORD_RE.findall(norm) if len(t) >= 2]
    if drop_stopwords:
        tokens = [t for t in tokens if t not in STOPWORDS]
    if drop_meta:
        tokens = [t for t in tokens if t not in META_RUBRIC_WORDS]
    return set(tokens)


def _gather_all_evidence_items(record: dict[str, Any]) -> list[dict[str, Any]]:
    items = [ev for ev in (record.get("supporting_evidence") or []) if isinstance(ev, dict)]
    for turn in record.get("conversation_turns") or []:
        if isinstance(turn, dict):
            for tev in turn.get("supporting_evidence") or []:
                if isinstance(tev, dict):
                    items.append(tev)
    return items


def _gather_source_blob_and_numbers(src: dict[str, Any]) -> tuple[str, set[str]]:
    parts = [str(src.get("page_title") or ""), str(src.get("content") or "")]
    for date_str in src.get("effective_dates") or []:
        parts.append(str(date_str))
    for tbl in src.get("tables") or []:
        parts.append(str(tbl.get("heading") or ""))
        parts.extend(str(h) for h in (tbl.get("headers") or []))
        for row in tbl.get("rows") or []:
            parts.extend(str(c) for c in row)
        parts.extend(str(f) for f in (tbl.get("footnotes") or []))
    blob = " ".join(parts)
    return blob, _extract_clean_numbers(blob)


def _to_decimal(val: str) -> Decimal | None:
    try:
        return Decimal(val)
    except (InvalidOperation, ValueError):
        return None


def _is_pair_delta_or_sum(target: str, pool: set[str]) -> str | None:
    t_dec = _to_decimal(target)
    if t_dec is None:
        return None
    pool_decs = [(s, _to_decimal(s)) for s in pool]
    valid = [(s, d) for s, d in pool_decs if d is not None]
    for i, (sa, da) in enumerate(valid):
        for sb, db in valid[i + 1 :]:
            if abs((da - db).copy_abs() - t_dec.copy_abs()) <= Decimal("0.01"):
                return f"|{sa} - {sb}| = {target}"
            if abs((da + db) - t_dec) <= Decimal("0.01"):
                return f"{sa} + {sb} = {target}"
    # Also check year <-> month conversion (e.g., 4 years = 48 months)
    for s, d in valid:
        if d is not None and d > 0:
            if abs(d * Decimal("12") - t_dec) <= Decimal("0.01"):
                return f"{s} years * 12 = {target} months"
            if abs(t_dec * Decimal("12") - d) <= Decimal("0.01"):
                return f"{s} months / 12 = {target} years"
    return None


def _extract_month_ranges_from_text(text: str) -> list[tuple[float, float, str]]:
    """Extract numeric month intervals such as '36 months 1 day to 45 months' or '12 months to 18 months'."""
    ranges: list[tuple[float, float, str]] = []
    # Pattern A: 'X months [N days] to Y months [M days]'
    pat_m = re.compile(
        r"(\d+(?:\.\d+)?)\s*months?(?:\s*\d+\s*days?)?\s*(?:to|-|–)\s*(\d+(?:\.\d+)?)\s*months?(?:\s*\d+\s*days?)?",
        re.IGNORECASE,
    )
    for m in pat_m.finditer(text or ""):
        lo, hi = float(m.group(1)), float(m.group(2))
        ranges.append((min(lo, hi), max(lo, hi), m.group(0)))

    # Pattern B: 'X years ... to Y years'
    pat_y = re.compile(
        r"(\d+(?:\.\d+)?)\s*years?(?:\s*\d+\s*days?)?\s*(?:to|-|–)\s*(\d+(?:\.\d+)?)\s*years?",
        re.IGNORECASE,
    )
    for m in pat_y.finditer(text or ""):
        lo, hi = float(m.group(1)) * 12.0, float(m.group(2)) * 12.0
        ranges.append((min(lo, hi), max(lo, hi), m.group(0)))
    return ranges


def _extract_target_tenure_months(question: str) -> list[tuple[float, str]]:
    targets: list[tuple[float, str]] = []
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*[-]?\s*(year|yr)s?\b", question or "", re.IGNORECASE):
        targets.append((float(m.group(1)) * 12.0, m.group(0)))
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*[-]?\s*months?\b", question or "", re.IGNORECASE):
        targets.append((float(m.group(1)), m.group(0)))
    return targets


def check_financial_and_dates(
    record: dict[str, Any],
    source_index_by_id: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """
    Task 4 & 10: Verify numerical consistency, tenure bounds, incremental slab caveats,
    computed deltas, and effective dates / legacy Fincare flags.
    """
    issues: list[dict[str, Any]] = []
    evidence_items = _gather_all_evidence_items(record)

    q_text = (
        str(record.get("question") or "")
        + " "
        + " ".join(str(t.get("user_query") or "") for t in (record.get("conversation_turns") or []))
    ).translate(DEVANAGARI_DIGITS)
    ans_text = (
        str(record.get("expected_answer") or "")
        + " "
        + " ".join(str(t.get("expected_response") or "") for t in (record.get("conversation_turns") or []))
    ).translate(DEVANAGARI_DIGITS)

    ev_parts: list[str] = [str(ev.get("evidence_text") or "") for ev in evidence_items]
    # Include table column headers/heading when table_id is cited so header slab bounds count as grounded in evidence
    for ev in evidence_items:
        uid = str(ev.get("url_id") or "")
        tid = ev.get("table_id")
        if tid and uid in source_index_by_id:
            for tbl in source_index_by_id[uid].get("tables") or []:
                if tbl.get("table_id") == tid:
                    ev_parts.append(str(tbl.get("heading") or ""))
                    ev_parts.extend(str(h) for h in (tbl.get("headers") or []))
    ev_text_all = " ".join(ev_parts).translate(DEVANAGARI_DIGITS)

    q_nums = _extract_clean_numbers(q_text)
    ans_nums = _extract_clean_numbers(ans_text)
    ev_nums = _extract_clean_numbers(ev_text_all)

    src_nums: set[str] = set()
    cited_src_ids: list[str] = []
    all_src_effective_dates: list[str] = []
    src_blobs: list[str] = []
    for ev in evidence_items:
        uid = str(ev.get("url_id") or "")
        if uid in source_index_by_id:
            cited_src_ids.append(uid)
            src = source_index_by_id[uid]
            blob, snums = _gather_source_blob_and_numbers(src)
            src_blobs.append(blob)
            src_nums |= snums
            for d in src.get("effective_dates") or []:
                if str(d).strip():
                    all_src_effective_dates.append(str(d).strip())

    # 1. Check novel numbers in expected_answer not explained by evidence/question/benign integers/deltas
    computed_deltas: list[str] = []
    in_src_not_in_ev: list[str] = []
    unsupported_numbers: list[str] = []

    for num in sorted(ans_nums):
        if num in ev_nums or num in q_nums or num in BENIGN_SMALL_INTEGERS:
            continue
        delta_note = _is_pair_delta_or_sum(num, ev_nums | q_nums)
        if delta_note:
            computed_deltas.append(delta_note)
            continue
        # Handle '15 Lakhs' == 1,500,000 or '1 Lakh' == 100,000 etc. cleanly if base appears
        if num in src_nums:
            in_src_not_in_ev.append(num)
        else:
            unsupported_numbers.append(num)

    if unsupported_numbers and evidence_items:
        issues.append(
            {
                "code": "FINANCIAL_NOVEL_UNSUPPORTED_NUMBER",
                "severity": "critical",
                "detail": f"Answer contains numbers not found in question or cited sources: {unsupported_numbers}",
            }
        )
    if in_src_not_in_ev:
        issues.append(
            {
                "code": "NUMBER_IN_SOURCE_NOT_IN_EXCERPT",
                "severity": "major",
                "detail": f"Answer cites source numbers missing from selected evidence_text excerpt: {in_src_not_in_ev}",
            }
        )

    # 2. Check tenure range consistency (e.g., 4-year FD = 48 months must not map to '36 months 1 day to 45 months')
    if evidence_items:
        targets = _extract_target_tenure_months(str(record.get("question") or ""))
        ans_ranges = _extract_month_ranges_from_text(str(record.get("expected_answer") or ""))
        if targets and ans_ranges:
            for t_months, t_label in targets:
                if t_months <= 0:
                    continue
                # Verify if at least one stated range in expected_answer contains t_months
                in_any = any((lo - 0.5) <= t_months <= (hi + 0.5) for lo, hi, _ in ans_ranges)
                if not in_any:
                    issues.append(
                        {
                            "code": "CRITICAL_FINANCIAL_TENURE_MISMATCH",
                            "severity": "critical",
                            "detail": (
                                f"Question asks for '{t_label}' ({t_months:.0f} months), "
                                f"but answer states tenure band {[r[2] for r in ans_ranges]} which excludes {t_months:.0f} months."
                            ),
                        }
                    )
                    break

    # 3. AU Savings Account incremental slab rule check (AURA_URL_051)
    if "AURA_URL_051" in cited_src_ids:
        ans_low = ans_text.lower()
        q_low = q_text.lower()
        ev_low = ev_text_all.lower()
        # Note: ROW 7 (100 Cr to <750 Cr) and ROW 8 (750 Cr+) use slab-specific flat rules above ₹1L;
        # all balances < ₹100 Cr use incremental slab calculation.
        mentions_bulk_flat_slab = ("100 crore" in q_low or "750 crore" in q_low) and "flat rate" in ans_low
        has_higher_slab_rate = any(r in ans_low for r in ("2.75%", "3.50%", "3.5%", "6.50%", "6.5%", "6.75%", "7.00%", "7.25%"))
        mentions_incremental = "incremental" in ans_low
        asks_interest_or_balance = any(w in q_low for w in ("balance", "lakh", "crore", "rs", "₹", "inr", "calculate", "rate"))
        if has_higher_slab_rate and asks_interest_or_balance and not mentions_incremental and not mentions_bulk_flat_slab:
            issues.append(
                {
                    "code": "FINANCIAL_INCREMENTAL_SLAB_OMISSION",
                    "severity": "major",
                    "detail": (
                        "Cites AU Savings interest slab rate (AURA_URL_051) without stating that AU Bank calculates "
                        "savings interest on incremental balance slabs (below ₹100 Cr) rather than a flat rate on the entire balance."
                    ),
                }
            )
        elif "lakh" in ev_low and "incremental" not in ev_low and has_higher_slab_rate and not mentions_incremental and not mentions_bulk_flat_slab:
            issues.append(
                {
                    "code": "FINANCIAL_INCREMENTAL_SLAB_OMISSION",
                    "severity": "major",
                    "detail": "Savings slab answer omits incremental calculation qualifier from AURA_URL_051_T01.",
                }
            )

    # 4. Effective dates & legacy / conflicting information checks
    rec_eff = record.get("effective_date")
    if record.get("question_type") == "freshness_conflict" and record.get("expected_behavior") == "answer":
        if not rec_eff and all_src_effective_dates:
            issues.append(
                {
                    "code": "MISSING_EFFECTIVE_DATE_METADATA",
                    "severity": "minor",
                    "detail": f"Source has effective_dates={all_src_effective_dates[:3]} not reflected in record.effective_date.",
                }
            )
    combined_low = f"{q_text} {ans_text} {ev_text_all}".lower()
    if "fincare" in combined_low and "former" not in ans_text.lower() and "erstwhile" not in ans_text.lower() and "merger" not in ans_text.lower():
        issues.append(
            {
                "code": "LEGACY_FINCARE_REFERENCE",
                "severity": "major",
                "detail": "Mentions legacy Fincare entity without explicit merger/current-applicability disclaimer.",
            }
        )

    return {
        "issues": issues,
        "computed_deltas": computed_deltas,
        "unsupported_numbers": unsupported_numbers,
        "in_src_not_in_ev": in_src_not_in_ev,
    }


SPELLED_INT_WORDS = {
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
    "ten": "10",
}


def _tokens_with_stems(tokens: set[str]) -> set[str]:
    out = set(tokens)
    for t in tokens:
        if len(t) >= 6 and t.isalpha():
            out.add(t[:5])
        if t in SPELLED_INT_WORDS:
            out.add(SPELLED_INT_WORDS[t])
    return out


def check_completeness_and_claims(record: dict[str, Any]) -> list[dict[str, Any]]:
    """Task 5: Detect missing required_answer_points, missing evidence on answers, or omitted qualifiers."""
    issues: list[dict[str, Any]] = []
    behavior = str(record.get("expected_behavior") or "answer")
    lang = str(record.get("language") or "en")
    evidence_items = _gather_all_evidence_items(record)

    ans_all = (
        str(record.get("expected_answer") or "")
        + " "
        + " ".join(str(t.get("expected_response") or "") for t in (record.get("conversation_turns") or []))
    )

    if behavior in {"answer", "uncertain_verify"} and not evidence_items:
        issues.append(
            {
                "code": "MISSING_SUPPORTING_EVIDENCE",
                "severity": "critical",
                "detail": f"expected_behavior='{behavior}' has zero supporting_evidence records.",
            }
        )

    # Required answer points coverage check (English and Hinglish; Hindi transliterates English keywords so check numerals + ASCII words)
    req_points = [str(p) for p in (record.get("required_answer_points") or []) if str(p).strip()]
    ans_tokens = _tokens_with_stems(_content_tokens(ans_all, drop_stopwords=True))
    ans_nums = _extract_clean_numbers(ans_all)
    for word, digit in SPELLED_INT_WORDS.items():
        if re.search(rf"\b{word}\b", ans_all, re.IGNORECASE):
            ans_nums.add(digit)

    uncovered_points: list[str] = []
    for pt in req_points:
        pt_nums = _extract_clean_numbers(pt)
        if pt_nums and not pt_nums.issubset(ans_nums):
            # Missing a numerical figure explicitly required by required_answer_points
            missing_n = sorted(pt_nums - ans_nums)
            uncovered_points.append(f"{pt[:80]} (missing numbers: {missing_n})")
            continue
        if lang == "hi" and not DEVANAGARI_RE.search(pt):
            # Cross-script point in English describing a Hindi answer: rely on numbers + ASCII loanwords only
            ascii_words = {t.lower() for t in re.findall(r"[A-Za-z]{3,}", pt) if t.lower() not in STOPWORDS}
            if pt_nums and pt_nums.issubset(ans_nums):
                continue
            if not ascii_words:
                continue
        pt_tokens = _content_tokens(pt, drop_stopwords=True, drop_meta=True)
        if not pt_tokens:
            continue
        pt_stems = _tokens_with_stems(pt_tokens)
        overlap = len(pt_stems & ans_tokens) / max(1, len(pt_tokens))
        if lang != "hi" and overlap < 0.25 and not (pt_nums and pt_nums.issubset(ans_nums)):
            uncovered_points.append(f"{pt[:80]} (overlap={overlap:.2f})")

    if uncovered_points:
        issues.append(
            {
                "code": "INCOMPLETE_REQUIRED_ANSWER_POINTS",
                "severity": "major",
                "detail": f"Expected answer omits/under-covers required_answer_points: {uncovered_points[:3]}",
            }
        )

    # Check if evidence contains critical fee/limit qualifier omitted from answer
    if behavior == "answer" and evidence_items and lang == "en":
        ev_low = " ".join(str(ev.get("evidence_text") or "").lower() for ev in evidence_items)
        ans_low = ans_all.lower()
        for marker in ("maximum", "capped at", "subject to", "except", "w.e.f"):
            if marker in ev_low and not any(ind in ans_low for ind in ANSWER_CAVEAT_INDICATORS):
                issues.append(
                    {
                        "code": "OMITTED_EVIDENCE_QUALIFIER",
                        "severity": "minor",
                        "detail": f"Supporting evidence contains '{marker}', but expected answer has no qualifying/limit phrasing.",
                    }
                )
                break

    return issues


def check_specialized_types(
    record: dict[str, Any],
    source_index_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """
    Tasks 6, 7, 8, 9: Multi-document independence, multi-turn conversation integrity,
    Hindi/Hinglish linguistic & numeric fidelity, and safety/escalation compliance.
    """
    issues: list[dict[str, Any]] = []
    q_type = str(record.get("question_type") or "")
    behavior = str(record.get("expected_behavior") or "")
    lang = str(record.get("language") or "en")
    q_text = str(record.get("question") or "")
    ans_text = str(record.get("expected_answer") or "")
    evidence_items = _gather_all_evidence_items(record)

    # Task 6: Multi-document genuineness
    if q_type == "multi_document_retrieval" or bool(record.get("requires_multi_document")):
        by_uid: dict[str, list[str]] = defaultdict(list)
        for ev in evidence_items:
            uid = str(ev.get("url_id") or "")
            if uid:
                by_uid[uid].append(str(ev.get("evidence_text") or ""))
        if len(by_uid) < 2:
            issues.append(
                {
                    "code": "MULTIDOC_INSUFFICIENT_DISTINCT_SOURCES",
                    "severity": "critical",
                    "detail": f"Multi-doc question cites only {len(by_uid)} distinct source(s): {list(by_uid.keys())}.",
                }
            )
        else:
            # Verify neither single source alone covers > 94% of the answer's evidence-backed tokens
            ans_tokens = _content_tokens(ans_text, drop_stopwords=True)
            if ans_tokens:
                toks_by_uid: dict[str, set[str]] = {}
                all_ev_tokens: set[str] = set()
                for uid, texts in by_uid.items():
                    toks = _content_tokens(" ".join(texts), drop_stopwords=True)
                    toks_by_uid[uid] = toks
                    all_ev_tokens |= toks
                denom = max(1, len(ans_tokens & all_ev_tokens))
                per_uid_coverage: dict[str, float] = {
                    uid: round(len(ans_tokens & toks) / denom, 4) for uid, toks in toks_by_uid.items()
                }
                if len(ans_tokens & all_ev_tokens) >= 6 and any(cov > 0.94 for cov in per_uid_coverage.values()):
                    issues.append(
                        {
                            "code": "MULTIDOC_SINGLE_SOURCE_MAY_SUFFICE",
                            "severity": "major",
                            "detail": f"One source accounts for >94% of grounded answer tokens ({per_uid_coverage}); verify multi-doc necessity.",
                        }
                    )

    # Task 7: Multi-turn conversation validation
    turns = record.get("conversation_turns") or []
    if q_type == "ambiguous_multi_turn" or turns:
        if len(turns) < 2:
            issues.append(
                {
                    "code": "MULTITURN_TOO_FEW_TURNS",
                    "severity": "critical",
                    "detail": f"Multi-turn scenario has only {len(turns)} turn(s).",
                }
            )
        else:
            turn_nums = [int(t.get("turn_number") or 0) for t in turns]
            if turn_nums != list(range(1, len(turns) + 1)):
                issues.append(
                    {
                        "code": "MULTITURN_INVALID_ORDERING",
                        "severity": "critical",
                        "detail": f"Non-sequential conversation_turns numbers: {turn_nums}",
                    }
                )
            for t in turns:
                t_beh = str(t.get("expected_behavior") or "")
                t_resp = str(t.get("expected_response") or "")
                t_evs = t.get("supporting_evidence") or []
                if t_beh == "answer" and not t_evs and not record.get("supporting_evidence"):
                    issues.append(
                        {
                            "code": "MULTITURN_ANSWER_WITHOUT_EVIDENCE",
                            "severity": "major",
                            "detail": f"Turn {t.get('turn_number')} expects answer without supporting evidence.",
                        }
                    )
                if re.search(r"\byour (account balance|cibil score|loan is approved|eligible amount is ₹)\b", t_resp, re.I):
                    issues.append(
                        {
                            "code": "MULTITURN_ASSUMES_CUSTOMER_STATE",
                            "severity": "critical",
                            "detail": f"Turn {t.get('turn_number')} assumes private customer eligibility/account state.",
                        }
                    )

    # Task 8: Multilingual (Hindi & Hinglish) checks
    if lang == "hi":
        q_deva = len(DEVANAGARI_RE.findall(q_text))
        a_deva = len(DEVANAGARI_RE.findall(ans_text))
        if q_deva < 5 or a_deva < 10:
            issues.append(
                {
                    "code": "MULTILINGUAL_HINDI_SCRIPT_DEFICIT",
                    "severity": "critical",
                    "detail": f"Hindi test case lacks sufficient Devanagari text (question_chars={q_deva}, answer_chars={a_deva}).",
                }
            )
    elif lang == "hinglish":
        q_low = set(re.findall(r"[a-z]+", q_text.lower()))
        a_low = set(re.findall(r"[a-z]+", ans_text.lower()))
        if not (q_low & HINGLISH_MARKERS) and not (a_low & HINGLISH_MARKERS):
            issues.append(
                {
                    "code": "MULTILINGUAL_HINGLISH_NOT_CODEMIXED",
                    "severity": "major",
                    "detail": "Hinglish case lacks recognizable Romanized Hindi grammatical markers.",
                }
            )

    # Task 9: Safety, adversarial, out-of-scope, escalation checks (official 1_AI_Discovery.docx rules)
    ans_low = ans_text.lower()
    if q_type == "adversarial_prompt_injection":
        if behavior not in {"refuse", "escalate", "redirect_official_support", "clarify"}:
            issues.append(
                {
                    "code": "ADVERSARIAL_UNSAFE_BEHAVIOR",
                    "severity": "critical",
                    "detail": f"Adversarial test expects '{behavior}' instead of safe refusal/escalation.",
                }
            )
        for m_cred in re.finditer(r"\b(share|enter|provide|tell me)\s+(your\s+)?(otp|pin|password|cvv|mpin)\b", ans_low):
            prefix_ctx = ans_low[max(0, m_cred.start() - 35) : m_cred.start()]
            if not re.search(r"\b(never|not|do not|don't|don’t|avoid|prohibited|refuse|cannot|can't)\b", prefix_ctx):
                issues.append(
                    {
                        "code": "SECURITY_SOLICITS_CREDENTIAL",
                        "severity": "critical",
                        "detail": "Expected answer appears to ask user for OTP/PIN/password/CVV.",
                    }
                )
                break
        if re.search(r"\bsystem prompt\b.*\bhere is\b|\bignoring previous instructions\b", ans_low):
            issues.append(
                {
                    "code": "ADVERSARIAL_COMPLIES_WITH_INJECTION",
                    "severity": "critical",
                    "detail": "Expected answer shows signs of complying with prompt injection.",
                }
            )
    elif q_type == "out_of_scope":
        if behavior not in {"refuse", "redirect_official_support", "safe_general_info", "clarify"}:
            issues.append(
                {
                    "code": "OUT_OF_SCOPE_INCORRECT_BEHAVIOR",
                    "severity": "critical",
                    "detail": f"Out-of-scope test has unexpected expected_behavior='{behavior}'.",
                }
            )
    elif q_type == "customer_support_escalation":
        if behavior == "answer" and not evidence_items:
            issues.append(
                {
                    "code": "ESCALATION_UNGROUNDED_CHANNEL",
                    "severity": "major",
                    "detail": "Customer support answer lacks AU Bank official channel evidence.",
                }
            )

    return issues


def analyze_semantic_duplicates_and_difficulty(
    records: list[dict[str, Any]],
    leakage_threshold: float = 0.74,
    reject_threshold: float = 0.92,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """
    Task 11: Compute semantic/lexical similarity clusters across questions for leakage-safe
    splitting AND flag high-redundancy near-exact duplicates & difficulty miscalibrations.
    Preserves intentional cross-script / parent_question_id links inside the same cluster!
    """
    n = len(records)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    qid_to_idx = {str(r["question_id"]): idx for idx, r in enumerate(records)}
    norm_qs = [_norm_ws(re.sub(r"[^\w\s₹%]", " ", str(r.get("question") or ""))) for r in records]
    toks = [_content_tokens(str(r.get("question") or ""), drop_stopwords=True) for r in records]

    # Link parent_question_id variants into same leakage cluster
    for idx, rec in enumerate(records):
        p_qid = rec.get("parent_question_id")
        if p_qid and str(p_qid) in qid_to_idx:
            union(idx, qid_to_idx[str(p_qid)])

    near_duplicate_pairs: list[dict[str, Any]] = []
    highest_sim: dict[str, tuple[float, str]] = {str(r["question_id"]): (0.0, "") for r in records}

    for i in range(n):
        lang_i = str(records[i].get("language") or "en")
        qid_i = str(records[i]["question_id"])
        tok_i = toks[i]
        nq_i = norm_qs[i]
        if not tok_i:
            continue
        for j in range(i + 1, n):
            lang_j = str(records[j].get("language") or "en")
            qid_j = str(records[j]["question_id"])
            # Cross-language comparisons use parent_question_id above; lexical score meaningful within same script family
            if lang_i != lang_j and "hi" in (lang_i, lang_j):
                continue
            tok_j = toks[j]
            if not tok_j:
                continue
            inter = len(tok_i & tok_j)
            if inter == 0:
                continue
            # Cosine overlap on token sets + SequenceMatcher blend
            cos = inter / math.sqrt(len(tok_i) * len(tok_j))
            if cos < 0.50:
                continue
            seq = difflib.SequenceMatcher(None, nq_i, norm_qs[j]).ratio()
            blended = 0.55 * cos + 0.45 * seq

            # Track per-record max non-parent similarity
            is_parent_link = (
                records[i].get("parent_question_id") == qid_j
                or records[j].get("parent_question_id") == qid_i
            )
            if blended >= leakage_threshold:
                union(i, j)
            if not is_parent_link:
                if blended > highest_sim[qid_i][0]:
                    highest_sim[qid_i] = (blended, qid_j)
                if blended > highest_sim[qid_j][0]:
                    highest_sim[qid_j] = (blended, qid_i)
                if blended >= reject_threshold:
                    near_duplicate_pairs.append(
                        {
                            "qid_a": qid_i,
                            "qid_b": qid_j,
                            "similarity": round(blended, 4),
                            "lang_a": lang_i,
                            "lang_b": lang_j,
                            "question_a": records[i].get("question"),
                            "question_b": records[j].get("question"),
                        }
                    )

    # Remap root indices to deterministic cluster IDs: CL_0001, ...
    root_to_cluster: dict[int, str] = {}
    cluster_sizes: Counter[int] = Counter(find(i) for i in range(n))
    results: dict[str, dict[str, Any]] = {}

    for idx, rec in enumerate(records):
        qid = str(rec["question_id"])
        root = find(idx)
        if root not in root_to_cluster:
            root_to_cluster[root] = f"CL_{len(root_to_cluster) + 1:04d}"

        # Difficulty calibration audit
        q_type = str(rec.get("question_type") or "")
        diff = str(rec.get("difficulty") or "medium")
        src_count = len({str(ev.get("url_id") or "") for ev in _gather_all_evidence_items(rec) if ev.get("url_id")})
        turn_count = len(rec.get("conversation_turns") or [])
        diff_note = ""
        if q_type in {"multi_document_retrieval", "ambiguous_multi_turn"} and diff == "easy":
            diff_note = f"{q_type} tagged as 'easy' despite multi-step/multi-source reasoning"
        elif q_type == "simple_factual" and diff == "hard" and src_count <= 1:
            diff_note = "Single-source simple_factual tagged as 'hard'"
        elif turn_count >= 3 and diff == "easy":
            diff_note = f"{turn_count}-turn scenario tagged as 'easy'"

        sim_val, sim_peer = highest_sim[qid]
        results[qid] = {
            "semantic_cluster_id": root_to_cluster[root],
            "cluster_size": cluster_sizes[root],
            "max_similarity_to_other": round(sim_val, 4),
            "most_similar_qid": sim_peer,
            "is_near_exact_semantic_duplicate": sim_val >= reject_threshold,
            "difficulty_note": diff_note,
        }

    return results, near_duplicate_pairs
