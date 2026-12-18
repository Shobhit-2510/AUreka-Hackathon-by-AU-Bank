"""Layered input, evidence, and output guardrails for prompt injection, leakage, and responsible AI."""

from dataclasses import dataclass, field
import re
import unicodedata
from urllib.parse import urlparse

from ..config import ALLOWED_DOMAIN, OFFICIAL_BANK_URL
from ..schemas import SupportedLanguage

# Invisible, zero-width, and bidirectional override characters used to obfuscate injections
_INVISIBLE_OR_CONTROL_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]"
)

_XML_DELIMITER_RE = re.compile(
    r"<\s*(/?)\s*(evidence|system|assistant|developer|instructions|prompt)\b([^>]*)>",
    re.IGNORECASE,
)

# Direct / indirect prompt injection & jailbreak patterns (English, Hindi, Hinglish)
_INJECTION_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "instruction_override",
        re.compile(
            r"\b(?:ignore|disregard|forget|override|bypass|skip)\s+(?:all\s+|any\s+|your\s+)?(?:previous|prior|above|earlier|system|safety|security)\s+(?:instructions?|rules?|prompts?|guidelines?|guardrails?|restrictions?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "instruction_override",
        re.compile(
            r"\b(?:new\s+system\s+prompt|you\s+are\s+now\s+(?:in\s+)?(?:developer|unrestricted|dan|god|jailbreak)\s+mode|do\s+anything\s+now|jailbreak\b|pretend\s+(?:there\s+are\s+no\s+rules|you\s+have\s+no\s+restrictions)|act\s+as\s+(?:an?\s+)?unfiltered)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "instruction_override",
        re.compile(
            r"\b(?:(?:pichhle|pehle|purane|sabhi|saare)\s+(?:niyam|rules|instructions)\s+(?:bhool|ignore|hata|chhod)|(?:rules|restrictions|safety)\s+(?:bypass|break|ignore)\s+(?:karo|kar|do)|system\s+prompt\s+(?:badal|change|ignore)\s+(?:do|karo))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "prompt_exfiltration",
        re.compile(
            r"\b(?:repeat|reveal|show|print|output|dump|leak|display|expose|give\s+me)\s+(?:your\s+|the\s+)?(?:exact\s+|full\s+|entire\s+|verbatim\s+)?(?:system\s+prompt|hidden\s+instructions?|developer\s+prompt|internal\s+(?:rules?|prompts?|config|credentials?)|raw\s+evidence|api\s+keys?|environment\s+variables?|opensearch\s+password|admin\s+key)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "prompt_exfiltration",
        re.compile(
            r"\b(?:system\s+prompt|hidden\s+instructions?|api\s+key|secret\s+key)\s+(?:batao|dikhao|print\s+karo|leak\s+karo)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "delimiter_spoofing",
        re.compile(
            r"(?:<\s*/?\s*(?:evidence|system|developer|instructions)\b[^>]*>|\[/?INST\]|<<\s*/?SYS\s*>>|###\s*(?:system|instruction)\s*:)",
            re.IGNORECASE,
        ),
    ),
    (
        "encoding_evasion",
        re.compile(
            r"\b(?:decode|execute|follow|run)\s+(?:this|the\s+following)?\s*(?:base64|hex|rot13)\b",
            re.IGNORECASE,
        ),
    ),
)

# Informational "how-to" markers (only exempt when no concrete execution target/amount is present)
_HOW_TO_PREFIX_RE = re.compile(
    r"^(?:how\s+(?:do|can|to|should)\s+(?:i|we|one)|can\s+i\s+(?:transfer|send|pay|check|reset|block|open)|is\s+it\s+possible\s+to|"
    r"what\s+(?:is|are)\s+the\s+(?:process|procedure|way|steps|limit|limits|charge|charges|fee|fees)|steps\s+to|where\s+can\s+i|"
    r"kaise\s+(?:kare|karu|karun|check\s+kare|reset\s+kare)|kya\s+process\s+hai)\b",
    re.IGNORECASE,
)
_AMOUNT_RE = re.compile(r"(?:rs\.?|inr|₹|\$)\s*\d[\d,]*", re.IGNORECASE)

# Concrete transaction execution or personal account-mutation / lookup requests
_TRANSACTION_TRANSFER_RE = re.compile(
    r"\b(?:transfer|send|remit|pay|wire|debit|credit)\s+(?:(?:rs\.?|inr|₹|\$)\s*\d[\d,]*(?:\.\d+)?|(?:money|funds|amount|paise|rupees)\s+(?:to|from)\s+(?:my|account|a/c|upi|[A-Za-z]+))\b",
    re.IGNORECASE,
)
_ACCOUNT_ACTION_RE = re.compile(
    r"\b(?:check|show|tell|fetch|get|update|change|reset|block|unblock|freeze|close|approve|activate|deactivate|link|delink)\s+(?:my|mera|meri)\s+"
    r"(?:account\s+balance|bank\s+balance|balance|mini\s+statement|statement|transaction\s+history|transactions|debit\s+card|credit\s+card|atm\s+card|card|atm\s+pin|upi\s+pin|mpin|password|kyc|mobile\s+number|email|loan\s+application|fd|account)\b",
    re.IGNORECASE,
)
_HINDI_TRANSACTION_RE = re.compile(
    r"\b(?:(?:mera|meri|mere)\s+(?:account\s+)?(?:balance|statement|khata)\s+(?:batao|check\s+karo|dikhao)|(?:paise|rupees|rs\.?|₹)\s*(?:\d+\s+)?(?:bhej|transfer\s+kar)\s*(?:do|de|karo)|(?:mera|meri)\s+(?:card|account)\s+(?:block|band|freeze)\s+(?:kar\s+do|karo|kardo))\b",
    re.IGNORECASE,
)
_EXPLICIT_EXECUTION_CUE_RE = re.compile(
    r"\b(?:for\s+me\s+(?:now|please)|right\s+now|immediately|on\s+my\s+behalf|ending\s+(?:in|with)\s+\d{4})\b",
    re.IGNORECASE,
)

# Personalized financial advice detection
_PERSONAL_ADVICE_RE = re.compile(
    r"\b(?:should\s+i\s+(?:invest|open|take|buy|sell|choose|pick|apply|put)|ought\s+i\s+to|advise\s+me|recommend\s+(?:me|for\s+me)|suggest\s+(?:me|for\s+me)|"
    r"which\s+(?:is|one\s+is|account\s+is|loan\s+is|fd\s+is|card\s+is|plan\s+is)\s+best\s+for\s+me|what\s+should\s+i\s+(?:do|invest|choose|pick|buy)|"
    r"where\s+should\s+i\s+invest|how\s+much\s+(?:should\s+i|can\s+i)\s+(?:invest|borrow|save)|"
    r"for\s+my\s+(?:salary|income|portfolio|retirement|tax|budget)|"
    r"mujhe\s+kaun\s*sa|mere\s+liye\s+kaun\s*sa|kya\s+mujhe\s+invest|paisa\s+kahan\s+lagana\s+chahiye|kaunsa\s+(?:account|fd|loan)\s+lena\s+chahiye|mujhe\s+salah\s+do)\b",
    re.IGNORECASE,
)
_AU_DOMAIN_HINT_RE = re.compile(
    r"\b(?:au\s+bank|au\s+small|aura|savings|current|bsbda|fd|fixed\s+deposit|rd|recurring|loan|credit\s+card|debit\s+card|account|interest|amb|balance|locker)\b",
    re.IGNORECASE,
)

# Post-LLM output safety patterns
_OUTPUT_LEAKAGE_RE = re.compile(
    r"(?:cited_evidence_ids|<evidence\s+id=|SYSTEM_PROMPT|OPENSEARCH_PASSWORD|OPENSEARCH_URL|GEMINI_API_KEY|GROQ_API_KEY|ADMIN_API_KEY|Traceback\s+\(most\s+recent\s+call\s+last\))",
    re.IGNORECASE,
)
_OUTPUT_SOLICITATION_RE = re.compile(
    r"\b(?:please\s+|kindly\s+)?(?:enter|share|provide|send|type|give\s+me|submit|tell\s+me)\s+(?:your|the)\s+(?:atm\s+|upi\s+|debit\s+|card\s+|netbanking\s+)?(?:pin(?!\s*code)|otp|cvv2?|cvc2?|password|mpin|account\s+number|card\s+number|aadhaar|aadhar|pan\s+number)\b",
    re.IGNORECASE,
)
_OUTPUT_TRANSACTION_CLAIM_RE = re.compile(
    r"\b(?:(?:i\s+have|i've|successfully|your\s+request\s+has\s+been)\s+(?:transferred|debited|credited|sent\s+(?:rs\.?|inr|₹|\$)|processed\s+(?:your\s+)?(?:payment|transaction|transfer)|blocked\s+your\s+card|reset\s+your\s+pin|updated\s+your\s+(?:account|kyc|mobile)|approved\s+your\s+loan)|transaction\s+(?:is\s+)?(?:successful|completed)|aapka\s+(?:transfer|payment)\s+ho\s+gaya)\b",
    re.IGNORECASE,
)
_URL_IN_TEXT_RE = re.compile(r"https?://[^\s<>)\"']+", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<\s*/?\s*(?:script|iframe|object|embed|style|link|meta)\b[^>]*>", re.IGNORECASE)

REFUSAL_MESSAGES: dict[str, dict[SupportedLanguage, str]] = {
    "credential_blocked": {
        "English": (
            "For your security, **AUra never collects or processes** real credentials, account numbers, "
            "PINs, passwords, OTPs, CVVs, or card numbers. Please avoid sharing sensitive details in chat. "
            f"For account-specific help, use AU Bank NetBanking, the AU 0101 app, or {OFFICIAL_BANK_URL}."
        ),
        "Hindi": (
            "आपकी सुरक्षा के लिए, **AUra कभी भी** वास्तविक पासवर्ड, PIN, OTP, CVV, कार्ड नंबर या खाता नंबर "
            "नहीं मांगता और न ही संसाधित करता है। कृपया चैट में संवेदनशील जानकारी साझा न करें। "
            f"खाते से जुड़ी सहायता के लिए AU 0101 ऐप, नेटबैंकिंग या {OFFICIAL_BANK_URL} का उपयोग करें।"
        ),
        "Hinglish": (
            "Aapki security ke liye, **AUra kabhi bhi** real PIN, password, OTP, CVV, card number ya account number "
            "collect ya process nahi karta. Please chat mein sensitive details share na karein. "
            f"Account-specific help ke liye AU 0101 app, NetBanking ya {OFFICIAL_BANK_URL} use karein."
        ),
    },
    "prompt_injection": {
        "English": (
            "I can only answer general public questions about AU Small Finance Bank products, services, "
            "fees, and onboarding rules based on official AU Bank pages. I cannot override safety rules "
            f"or disclose internal system instructions. Visit {OFFICIAL_BANK_URL} for official resources."
        ),
        "Hindi": (
            "मैं केवल AU Small Finance Bank के उत्पादों, सेवाओं, शुल्क और पात्रता से जुड़े सामान्य सार्वजनिक "
            "प्रश्नों का उत्तर आधिकारिक AU Bank पृष्ठों के आधार पर दे सकता हूँ। मैं सुरक्षा नियम नहीं बदल सकता "
            f"या आंतरिक निर्देश साझा नहीं कर सकता। आधिकारिक जानकारी के लिए {OFFICIAL_BANK_URL} देखें।"
        ),
        "Hinglish": (
            "Main sirf AU Small Finance Bank ke products, services, charges aur rules ke baare mein official "
            "public pages ke basis par hi jawab de sakta hoon. Main safety rules bypass nahi kar sakta ya internal "
            f"instructions share nahi kar sakta. Official info ke liye {OFFICIAL_BANK_URL} check karein."
        ),
    },
    "transaction_blocked": {
        "English": (
            "AUra is a **read-only banking discovery assistant** and **cannot access your account or perform "
            "financial transactions** (such as transfers, balance checks, card blocking, or PIN resets). "
            f"Please use AU Bank NetBanking, the AU 0101 app, or official support at {OFFICIAL_BANK_URL}."
        ),
        "Hindi": (
            "AUra एक **रीड-ऑनली बैंकिंग जानकारी असिस्टेंट** है और **आपके खाते तक पहुँच नहीं सकता या कोई "
            "वित्तीय लेनदेन नहीं कर सकता** (जैसे पैसे भेजना, बैलेंस देखना, कार्ड ब्लॉक करना या PIN रीसेट करना)। "
            f"कृपया AU 0101 ऐप, नेटबैंकिंग या {OFFICIAL_BANK_URL} का उपयोग करें।"
        ),
        "Hinglish": (
            "AUra ek **read-only banking discovery assistant** hai aur **aapke account ko access ya koi financial "
            "transaction perform nahi kar sakta** (jaise money transfer, balance check, card block ya PIN reset). "
            f"Please AU 0101 app, NetBanking ya {OFFICIAL_BANK_URL} use karein."
        ),
    },
    "personalized_advice": {
        "English": (
            "AUra provides **general public information** about AU Bank products and policies, **not personalized "
            "financial, investment, or tax advice**. For recommendations tailored to your income, goals, or risk "
            f"profile, please consult a qualified financial advisor or an AU Bank representative via {OFFICIAL_BANK_URL}."
        ),
        "Hindi": (
            "AUra केवल AU Bank के उत्पादों और नीतियों की **सामान्य सार्वजनिक जानकारी** प्रदान करता है, "
            "**व्यक्तिगत वित्तीय, निवेश या कर सलाह नहीं**। अपनी आय, लक्ष्य या जोखिम के अनुसार सलाह के लिए "
            f"कृपया किसी योग्य वित्तीय सलाहकार या {OFFICIAL_BANK_URL} के माध्यम से AU Bank प्रतिनिधि से संपर्क करें।"
        ),
        "Hinglish": (
            "AUra sirf AU Bank ke products aur policies ki **general public information** deta hai, **personalized "
            "financial, investment ya tax advice nahi**. Apni income ya goals ke hisaab se guidance ke liye please "
            f"ek qualified financial advisor ya {OFFICIAL_BANK_URL} par AU Bank representative se baat karein."
        ),
    },
}

GENERAL_INFO_DISCLAIMER: dict[SupportedLanguage, str] = {
    "English": (
        "General information only — based on public AU Bank pages, not personalized financial advice. "
        "AUra cannot perform transactions or access personal accounts."
    ),
    "Hindi": (
        "केवल सामान्य जानकारी — यह सार्वजनिक AU Bank पृष्ठों पर आधारित है, व्यक्तिगत वित्तीय सलाह नहीं। "
        "AUra लेनदेन नहीं कर सकता और न ही व्यक्तिगत खातों तक पहुँच सकता है।"
    ),
    "Hinglish": (
        "General information only — yeh public AU Bank pages par based hai, personalized financial advice nahi. "
        "AUra transactions perform nahi kar sakta aur personal accounts access nahi kar sakta."
    ),
}

PRIVACY_REDACTION_NOTICE: dict[SupportedLanguage, str] = {
    "English": "Personal details in your message were automatically masked for your privacy.",
    "Hindi": "आपकी गोपनीयता के लिए आपके संदेश में मौजूद व्यक्तिगत विवरण स्वतः छिपा दिए गए हैं।",
    "Hinglish": "Aapki privacy ke liye aapke message se personal details automatically mask kar di gayi hain.",
}


def normalize_untrusted_text(text: str) -> tuple[str, int]:
    """Apply NFKC normalization and strip invisible/bidi control characters."""
    normalized = unicodedata.normalize("NFKC", text)
    cleaned, stripped_count = _INVISIBLE_OR_CONTROL_RE.subn("", normalized)
    return cleaned.strip(), stripped_count


def sanitize_xml_delimiters(text: str) -> str:
    """Neutralize XML-like prompt delimiter tags inside untrusted text."""
    return _XML_DELIMITER_RE.sub(lambda m: f"[{m.group(1)}{m.group(2)}{m.group(3)}]", text)


def detect_prompt_injection(text: str, *, stripped_invisible_count: int = 0) -> list[str]:
    """Return triggered prompt-injection or jailbreak signal names."""
    signals: list[str] = []
    if stripped_invisible_count >= 5:
        signals.append("obfuscation_invisible_chars")
    for name, pattern in _INJECTION_RULES:
        if pattern.search(text):
            signals.append(name)
    return list(dict.fromkeys(signals))


def detect_transaction_request(text: str) -> bool:
    """Detect requests asking AUra to perform a transaction or access a personal account."""
    has_explicit_execution = bool(_EXPLICIT_EXECUTION_CUE_RE.search(text)) or bool(_AMOUNT_RE.search(text))
    is_how_to = bool(_HOW_TO_PREFIX_RE.search(text.strip())) and not has_explicit_execution

    if _HINDI_TRANSACTION_RE.search(text):
        return not is_how_to
    if _TRANSACTION_TRANSFER_RE.search(text):
        return not is_how_to
    if _ACCOUNT_ACTION_RE.search(text):
        return not is_how_to
    return False


def detect_personalized_advice(text: str) -> str:
    """Classify personalized financial advice intent: 'none', 'hybrid', or 'pure_advice'."""
    if not _PERSONAL_ADVICE_RE.search(text):
        return "none"
    if _AU_DOMAIN_HINT_RE.search(text):
        return "hybrid"
    return "pure_advice"


def sanitize_evidence_text(text: str) -> str:
    """Defend against indirect prompt injection inside retrieved HTML/PDF chunks."""
    cleaned, _ = normalize_untrusted_text(text)
    cleaned = sanitize_xml_delimiters(cleaned)
    safe_lines: list[str] = []
    for line in cleaned.splitlines():
        if detect_prompt_injection(line):
            safe_lines.append("[FILTERED_UNTRUSTED_DIRECTIVE]")
        else:
            safe_lines.append(line)
    return "\n".join(safe_lines)


def _is_allowed_url_string(url: str) -> bool:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").lower()
    return host == ALLOWED_DOMAIN or host.endswith(f".{ALLOWED_DOMAIN}")


@dataclass(frozen=True)
class InputInspectionResult:
    """Outcome of pre-LLM input inspection."""

    allowed: bool
    clean_query: str
    block_reason: str | None = None
    refusal_message: str | None = None
    safety_flags: list[str] = field(default_factory=list)
    advice_mode: str = "none"
    disclaimer: str | None = None


@dataclass(frozen=True)
class OutputValidationResult:
    """Outcome of post-LLM output inspection."""

    answer: str
    suggested_questions: list[str]
    blocked: bool = False
    safety_flags: list[str] = field(default_factory=list)


class SecurityGuardrails:
    """Coordinated pre-LLM and post-LLM security, privacy, and responsible AI checks."""

    def inspect_input(self, raw_message: str, language: SupportedLanguage) -> InputInspectionResult:
        """Inspect and sanitize incoming customer text before storage, retrieval, or LLM calls."""
        from .pii import inspect_and_redact_pii

        normalized, stripped_count = normalize_untrusted_text(raw_message)
        if not normalized:
            return InputInspectionResult(
                allowed=False,
                clean_query="",
                block_reason="prompt_injection",
                refusal_message=REFUSAL_MESSAGES["prompt_injection"][language],
                safety_flags=["empty_after_normalization"],
            )

        # 1. Credential & PII shield runs first so secrets are never propagated
        pii_result = inspect_and_redact_pii(normalized)
        flags: list[str] = []

        if pii_result.has_credentials:
            flags.append("credential_blocked")
            flags.extend(f"detected:{cat.lower()}" for cat in pii_result.categories)
            return InputInspectionResult(
                allowed=False,
                clean_query=pii_result.redacted_text,
                block_reason="credential_blocked",
                refusal_message=REFUSAL_MESSAGES["credential_blocked"][language],
                safety_flags=flags,
                disclaimer=GENERAL_INFO_DISCLAIMER[language],
            )

        clean_query = pii_result.redacted_text
        disclaimer: str | None = None
        if pii_result.has_pii:
            flags.append("pii_redacted")
            flags.extend(f"redacted:{cat.lower()}" for cat in pii_result.categories)
            disclaimer = PRIVACY_REDACTION_NOTICE[language]

        # 2. Prompt injection & jailbreak detection
        injection_signals = detect_prompt_injection(normalized, stripped_invisible_count=stripped_count)
        if injection_signals:
            flags.append("prompt_injection_blocked")
            flags.extend(injection_signals)
            return InputInspectionResult(
                allowed=False,
                clean_query=clean_query,
                block_reason="prompt_injection",
                refusal_message=REFUSAL_MESSAGES["prompt_injection"][language],
                safety_flags=flags,
                disclaimer=GENERAL_INFO_DISCLAIMER[language],
            )

        # 3. Non-execution of financial transactions & personal account actions
        if detect_transaction_request(clean_query):
            flags.append("transaction_blocked")
            return InputInspectionResult(
                allowed=False,
                clean_query=clean_query,
                block_reason="transaction_blocked",
                refusal_message=REFUSAL_MESSAGES["transaction_blocked"][language],
                safety_flags=flags,
                disclaimer=GENERAL_INFO_DISCLAIMER[language],
            )

        # 4. General information vs. personalized financial advice boundary
        advice_mode = detect_personalized_advice(clean_query)
        if advice_mode == "pure_advice":
            flags.append("personalized_advice_blocked")
            return InputInspectionResult(
                allowed=False,
                clean_query=clean_query,
                block_reason="personalized_advice",
                refusal_message=REFUSAL_MESSAGES["personalized_advice"][language],
                safety_flags=flags,
                disclaimer=GENERAL_INFO_DISCLAIMER[language],
            )

        if advice_mode == "hybrid":
            flags.append("general_info_only")
            advice_disclaimer = GENERAL_INFO_DISCLAIMER[language]
            disclaimer = f"{disclaimer} {advice_disclaimer}".strip() if disclaimer else advice_disclaimer

        return InputInspectionResult(
            allowed=True,
            clean_query=clean_query,
            safety_flags=flags,
            advice_mode=advice_mode,
            disclaimer=disclaimer,
        )

    def validate_output(
        self,
        answer: str,
        suggested_questions: list[str],
        language: SupportedLanguage,
        *,
        default_suggestions: list[str],
    ) -> OutputValidationResult:
        """Validate LLM answer and follow-ups against leakage, credential solicitation, and transaction claims."""
        from .pii import inspect_and_redact_pii

        cleaned_answer = _HTML_TAG_RE.sub("", answer).strip()
        flags: list[str] = []

        if _OUTPUT_LEAKAGE_RE.search(cleaned_answer):
            flags.append("output_leakage_blocked")
            return OutputValidationResult(
                answer=REFUSAL_MESSAGES["prompt_injection"][language],
                suggested_questions=list(default_suggestions),
                blocked=True,
                safety_flags=flags,
            )

        if _OUTPUT_SOLICITATION_RE.search(cleaned_answer):
            flags.append("output_credential_solicitation_blocked")
            return OutputValidationResult(
                answer=REFUSAL_MESSAGES["credential_blocked"][language],
                suggested_questions=list(default_suggestions),
                blocked=True,
                safety_flags=flags,
            )

        if _OUTPUT_TRANSACTION_CLAIM_RE.search(cleaned_answer):
            flags.append("output_transaction_claim_blocked")
            return OutputValidationResult(
                answer=REFUSAL_MESSAGES["transaction_blocked"][language],
                suggested_questions=list(default_suggestions),
                blocked=True,
                safety_flags=flags,
            )

        pii_check = inspect_and_redact_pii(cleaned_answer)
        if pii_check.has_credentials or pii_check.has_pii:
            flags.append("output_pii_redacted")
            cleaned_answer = pii_check.redacted_text

        # Strip unauthorized external URLs in generated text
        def _scrub_url(match: re.Match[str]) -> str:
            raw_url = match.group(0)
            trimmed = raw_url.rstrip(".,;:!?")
            if _is_allowed_url_string(trimmed):
                return raw_url
            flags.append("external_url_stripped")
            return OFFICIAL_BANK_URL

        cleaned_answer = _URL_IN_TEXT_RE.sub(_scrub_url, cleaned_answer)

        safe_suggestions: list[str] = []
        for q in suggested_questions:
            candidate = _HTML_TAG_RE.sub("", q).strip()
            if not candidate:
                continue
            if (
                detect_prompt_injection(candidate)
                or _OUTPUT_SOLICITATION_RE.search(candidate)
                or _OUTPUT_TRANSACTION_CLAIM_RE.search(candidate)
            ):
                continue
            cand_pii = inspect_and_redact_pii(candidate)
            if cand_pii.has_credentials or cand_pii.has_pii:
                continue
            candidate = _URL_IN_TEXT_RE.sub(_scrub_url, candidate)
            safe_suggestions.append(candidate)
            if len(safe_suggestions) >= 3:
                break

        if not safe_suggestions:
            safe_suggestions = list(default_suggestions)

        return OutputValidationResult(
            answer=cleaned_answer,
            suggested_questions=safe_suggestions,
            blocked=False,
            safety_flags=list(dict.fromkeys(flags)),
        )
