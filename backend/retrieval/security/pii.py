"""Credential & PII detection and redaction for AUra.

Strictly separates:
1. Never-collect credentials & account secrets (card numbers, CVV, PIN, OTP,
   passwords, bank account numbers) -> hard-blocked before retrieval/LLM/storage.
2. Sensitive personal/government PII (PAN, Aadhaar, UPI ID, email, phone) ->
   redacted with category placeholders so raw PII is never stored or sent to LLMs.
"""

from dataclasses import dataclass
import re

CREDENTIAL_CATEGORIES = frozenset(
    {
        "CARD_NUMBER",
        "CVV_VALUE",
        "PIN_VALUE",
        "OTP_VALUE",
        "PASSWORD_VALUE",
        "ACCOUNT_NUMBER",
    }
)

PII_CATEGORIES = frozenset(
    {
        "PAN",
        "AADHAAR",
        "UPI_ID",
        "EMAIL",
        "PHONE",
    }
)

_VERHOEFF_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)

_VERHOEFF_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)


def is_luhn_valid(number_str: str) -> bool:
    """Validate a 13-19 digit payment card number using the Luhn checksum."""
    digits = re.sub(r"\D", "", number_str)
    if not (13 <= len(digits) <= 19) or len(set(digits)) == 1:
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        d = int(ch)
        if idx % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def is_verhoeff_valid(number_str: str) -> bool:
    """Validate a 12-digit Indian Aadhaar number using the Verhoeff checksum."""
    digits = re.sub(r"\D", "", number_str)
    if len(digits) != 12 or digits[0] in {"0", "1"} or len(set(digits)) == 1:
        return False
    c = 0
    for idx, ch in enumerate(reversed(digits)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[idx % 8][int(ch)]]
    return c == 0


_CURRENCY_PREFIX_RE = re.compile(r"(?:₹|rs\.?|inr)\s*$", re.IGNORECASE)

# Payment card candidate: 13 to 19 digits possibly separated by single spaces or hyphens
_CARD_CANDIDATE_RE = re.compile(r"(?<![A-Za-z0-9])(?:\d[ -]?){12,18}\d(?![A-Za-z0-9])")

# CVV / CVC value patterns (avoids matching conceptual questions like "what is cvv?")
_CVV_PATTERNS = (
    re.compile(
        r"\b(?:cvv2?|cvc2?|security\s*code)\b(?:\s*(?:no\.?|number|code))?\s*(?:is|hai|:|=|-)?\s*\d{3,4}\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b\d{3,4}\s+(?:is|hai)\s+(?:my|the|mera)\s+(?:cvv2?|cvc2?|security\s*code)\b",
        re.IGNORECASE,
    ),
)

# ATM / UPI / MPIN patterns (excludes postal PIN codes like "pincode 302001")
_PIN_PATTERNS = (
    re.compile(
        r"\b(?:(?:my|mera|meri|enter|use|new|old|current|atm|upi|debit|card)\s+)*(?:m-?pin|t-?pin|upi\s*pin|atm\s*pin|debit\s*pin|card\s*pin|(?<!postal\s)pin(?!\s*code))\b"
        r"\s*(?:is|hai|was|:|=|-)\s*\d{4,6}\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:my|mera|meri)\s+(?:atm\s+|upi\s+|debit\s+|card\s+)?(?:m-?pin|t-?pin|pin(?!\s*code))\s+\d{4,6}\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b\d{4,6}\s+(?:is|hai)\s+(?:my|mera|meri)\s+(?:atm\s+|upi\s+|debit\s+|card\s+)?(?:m-?pin|t-?pin|pin(?!\s*code))\b",
        re.IGNORECASE,
    ),
)

# OTP value patterns
_OTP_PATTERNS = (
    re.compile(
        r"\b(?:otp|one[\s-]*time\s*password|verification\s*code)\b\s*(?:is|hai|was|:|=|-)?\s*\d{4,8}\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b\d{4,8}\s+(?:is|hai)\s+(?:my|the|mera)\s+(?:otp|verification\s*code)\b",
        re.IGNORECASE,
    ),
)

# Password / NetBanking passcode assignment patterns
_PASSWORD_PATTERNS = (
    re.compile(
        r"\b(?:(?:my|mera|meri|netbanking|login|account)\s+)*(?:password|passcode|passphrase)\b\s*(?:is|hai|:|=)\s*\S{3,}",
        re.IGNORECASE,
    ),
)

# Bank account number patterns (9-18 digits with explicit account context)
_ACCOUNT_NUMBER_PATTERNS = (
    re.compile(
        r"\b(?:bank\s+)?(?:account|acct|a/c|khata)\s*(?:no\.?|number|num|#)\s*(?:is|hai|was|:|=|-)?\s*\d{9,18}\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:my|mera|meri)\s+(?:bank\s+)?(?:account|acct|a/c|khata)\s*(?:is|hai|:|=|-)?\s*\d{9,18}\b",
        re.IGNORECASE,
    ),
)

# Aadhaar (12 digits with context OR Verhoeff-valid 12 digits)
_AADHAAR_CONTEXT_RE = re.compile(
    r"\b(?:aadhaar|aadhar|uidai|uid)\b(?:\s*(?:no\.?|number|card|#))?\s*(?:is|hai|:|=|-)?\s*(?:\d[ -]?){11}\d\b",
    re.IGNORECASE,
)
_AADHAAR_BARE_RE = re.compile(r"(?<![A-Za-z0-9])\d{4}[ -]?\d{4}[ -]?\d{4}(?![A-Za-z0-9])")

# PAN (strict uppercase entity-typed PAN anywhere, or case-insensitive with "pan" context)
_PAN_CONTEXT_RE = re.compile(
    r"\b(?:pan(?:\s*card)?)\b(?:\s*(?:no\.?|number|#))?\s*(?:is|hai|:|=|-)?\s*[A-Za-z]{5}\d{4}[A-Za-z]\b",
    re.IGNORECASE,
)
_PAN_STRICT_RE = re.compile(r"\b[A-Z]{3}[ABCFGHLJPTF][A-Z]\d{4}[A-Z]\b")

# UPI IDs (common PSP handles)
_UPI_ID_RE = re.compile(
    r"\b[A-Za-z0-9._-]{2,}@(?:ok(?:axis|icici|sbi|hdfcbank)|ybl|ibl|axl|paytm|upi|aubank|apl|rapl|ikwik|pingpay|sbi|hdfcbank|icici|axisbank)\b",
    re.IGNORECASE,
)

# Email (skips official au.bank.in addresses)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")

# Indian mobile phone numbers
_PHONE_CONTEXT_RE = re.compile(
    r"\b(?:phone|mobile|mob|contact|call|whatsapp)\b(?:\s*(?:no\.?|number|#))?\s*(?:is|hai|:|=|-)?\s*(?:\+?91[\s-]?)?[6-9]\d{9}\b",
    re.IGNORECASE,
)
_PHONE_INTL_RE = re.compile(r"(?<!\d)(?:\+91[\s-]?|0)[6-9]\d{9}(?!\d)")
_PHONE_BARE_RE = re.compile(r"(?<![A-Za-z0-9₹.,])[6-9]\d{9}(?![A-Za-z0-9])")


@dataclass(frozen=True)
class PiiInspectionResult:
    """Result of credential and PII scanning without retaining raw secret values."""

    redacted_text: str
    categories: tuple[str, ...]
    has_credentials: bool
    has_pii: bool


def _replace_matches(
    text: str,
    pattern: re.Pattern[str],
    placeholder: str,
    category: str,
    found: set[str],
    *,
    predicate=None,
) -> str:
    def _sub(match: re.Match[str]) -> str:
        if predicate is not None and not predicate(text, match):
            return match.group(0)
        found.add(category)
        return placeholder

    return pattern.sub(_sub, text)


def _card_predicate(full_text: str, match: re.Match[str]) -> bool:
    prefix = full_text[max(0, match.start() - 8) : match.start()]
    if _CURRENCY_PREFIX_RE.search(prefix):
        return False
    return is_luhn_valid(match.group(0))


def _aadhaar_bare_predicate(full_text: str, match: re.Match[str]) -> bool:
    prefix = full_text[max(0, match.start() - 8) : match.start()]
    if _CURRENCY_PREFIX_RE.search(prefix):
        return False
    return is_verhoeff_valid(match.group(0))


def _email_predicate(_full_text: str, match: re.Match[str]) -> bool:
    domain = match.group(1).lower()
    return domain != "au.bank.in" and not domain.endswith(".au.bank.in")


def _phone_bare_predicate(full_text: str, match: re.Match[str]) -> bool:
    prefix = full_text[max(0, match.start() - 8) : match.start()]
    return not _CURRENCY_PREFIX_RE.search(prefix)


def inspect_and_redact_pii(text: str) -> PiiInspectionResult:
    """Detect and mask credentials and sensitive PII while preserving legitimate queries."""
    found: set[str] = set()
    redacted = text

    # 1. Never-collect credentials & account numbers (order: structured secrets first)
    for pat in _PASSWORD_PATTERNS:
        redacted = _replace_matches(redacted, pat, "[REDACTED_PASSWORD]", "PASSWORD_VALUE", found)
    for pat in _CVV_PATTERNS:
        redacted = _replace_matches(redacted, pat, "[REDACTED_CVV]", "CVV_VALUE", found)
    for pat in _OTP_PATTERNS:
        redacted = _replace_matches(redacted, pat, "[REDACTED_OTP]", "OTP_VALUE", found)
    for pat in _PIN_PATTERNS:
        redacted = _replace_matches(redacted, pat, "[REDACTED_PIN]", "PIN_VALUE", found)
    for pat in _ACCOUNT_NUMBER_PATTERNS:
        redacted = _replace_matches(redacted, pat, "[REDACTED_ACCOUNT_NUMBER]", "ACCOUNT_NUMBER", found)

    redacted = _replace_matches(
        redacted,
        _CARD_CANDIDATE_RE,
        "[REDACTED_CARD_NUMBER]",
        "CARD_NUMBER",
        found,
        predicate=_card_predicate,
    )

    # 2. Sensitive Indian & personal PII
    redacted = _replace_matches(redacted, _AADHAAR_CONTEXT_RE, "[REDACTED_AADHAAR]", "AADHAAR", found)
    redacted = _replace_matches(
        redacted,
        _AADHAAR_BARE_RE,
        "[REDACTED_AADHAAR]",
        "AADHAAR",
        found,
        predicate=_aadhaar_bare_predicate,
    )
    redacted = _replace_matches(redacted, _PAN_CONTEXT_RE, "[REDACTED_PAN]", "PAN", found)
    redacted = _replace_matches(redacted, _PAN_STRICT_RE, "[REDACTED_PAN]", "PAN", found)
    redacted = _replace_matches(redacted, _UPI_ID_RE, "[REDACTED_UPI]", "UPI_ID", found)
    redacted = _replace_matches(
        redacted, _EMAIL_RE, "[REDACTED_EMAIL]", "EMAIL", found, predicate=_email_predicate
    )
    redacted = _replace_matches(redacted, _PHONE_CONTEXT_RE, "[REDACTED_PHONE]", "PHONE", found)
    redacted = _replace_matches(redacted, _PHONE_INTL_RE, "[REDACTED_PHONE]", "PHONE", found)
    redacted = _replace_matches(
        redacted,
        _PHONE_BARE_RE,
        "[REDACTED_PHONE]",
        "PHONE",
        found,
        predicate=_phone_bare_predicate,
    )

    categories = tuple(sorted(found))
    has_credentials = any(cat in CREDENTIAL_CATEGORIES for cat in found)
    has_pii = any(cat in PII_CATEGORIES for cat in found)
    return PiiInspectionResult(
        redacted_text=redacted,
        categories=categories,
        has_credentials=has_credentials,
        has_pii=has_pii,
    )
