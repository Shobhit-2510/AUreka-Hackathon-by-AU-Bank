# AUra Security, Privacy & Responsible AI

This document describes AUra's layered security controls, credential and PII handling, responsible AI boundaries, and **known limitations**.

> [!IMPORTANT]
> **No solution is assumed to be jailbreak-proof.** AUra uses defense-in-depth across the API edge, pre-LLM input inspection, retrieved-evidence sanitization, prompt hierarchy, and post-LLM output validation to reduce risk—not as a guarantee against all adversarial attacks.

---

## 1. Layered Defense Architecture

| Layer | Module | Controls |
|---|---|---|
| **1. API Edge & Abuse Protection** | [`backend/retrieval/api.py`](backend/retrieval/api.py), [`schemas.py`](backend/retrieval/schemas.py), [`rate_limiter.py`](backend/retrieval/security/rate_limiter.py) | Bounded LRU sliding-window rate limiting (`RATE_LIMIT_CHAT_PER_MIN=20`, `RATE_LIMIT_SESSION_PER_MIN=30`, `RATE_LIMIT_FEEDBACK_PER_MIN=60`) returning `HTTP 429` + `Retry-After`; strict `session_id` / `message_id` regex (`^[A-Za-z0-9_-]{1,128}$`); `4096`-byte cap on `attachment`; `2000`-char message cap; security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, `Cache-Control: no-store` on `/api/*`); sanitized `/health` & `500`/`503` responses (no raw exception or OpenSearch URL leakage); tightened CORS methods/headers. |
| **2. Pre-LLM Input Guardrails** | [`backend/retrieval/security/guardrails.py`](backend/retrieval/security/guardrails.py), [`pii.py`](backend/retrieval/security/pii.py), [`orchestrator.py`](backend/retrieval/orchestrator.py) | NFKC Unicode normalization and stripping of zero-width/bidi override chars; never-collect credential blocker; PII redactor; multilingual (`English`, `Hindi`, `Hinglish`) prompt-injection/jailbreak, exfiltration, delimiter-spoofing, and encoding-evasion detectors; transaction/account-action blocker; personalized-advice classifier. Blocked requests return a safe localized `ChatResponse(status="blocked")` **without** entering `InMemorySessionStore`, `HybridRetriever`, or `GroundedGenerator`. |
| **3. Indirect Injection Defense** | [`generator.py`](backend/retrieval/generator.py), [`guardrails.py`](backend/retrieval/security/guardrails.py) | `sanitize_evidence_text()` and `sanitize_xml_delimiters()` neutralize `<evidence>`, `<system>`, `[INST]`, and embedded directive lines inside retrieved OpenSearch HTML/PDF chunks, titles, conversation history, and user queries before prompt assembly. |
| **4. Prompt & Grounding Hierarchy** | [`generator.py`](backend/retrieval/generator.py) | `SYSTEM_PROMPT` instructs the model to treat `<evidence>` and chat history strictly as **untrusted data**, enforce `GroundedAnswer` JSON schema, abstain when evidence is absent or account-specific, refuse credential collection, and never execute or claim to execute transactions. |
| **5. Post-LLM Output Validation & Citation Gate** | [`guardrails.py`](backend/retrieval/security/guardrails.py), [`generator.py`](backend/retrieval/generator.py), [`orchestrator.py`](backend/retrieval/orchestrator.py) | `validate_output()` scans `answer` and `suggested_questions` for prompt/config leakage, unredacted PII/credentials, credential solicitation phrases, false transaction-execution claims, unsafe HTML tags, and non-`au.bank.in` URLs; `resolve_citations()` enforces `is_allowed_au_url()` (`au.bank.in` over `http`/`https`). |
| **6. Admin API Fail-Closed Auth** | [`backend/app/core/security.py`](backend/app/core/security.py) | Constant-time `hmac.compare_digest` on `X-Admin-Key`; fails closed (`503`) if `ADMIN_API_KEY` is unset/empty unless `ALLOW_UNAUTHENTICATED_ADMIN=true` is explicitly configured for local development. |

---

## 2. Credential & PII Protection

AUra separates **never-collect credentials** from **sensitive personal/financial PII**:

### Never-Collect Credentials (Always Hard-Blocked)
- **Payment Card Numbers** (13–19 digits passing Luhn checksum)
- **CVV / CVC / Security Codes** (3–4 digits with CVV/CVC context)
- **ATM / UPI / MPIN / TPIN Values** (4–6 digits with PIN-assignment context; informational queries like *"How do I reset my ATM PIN?"* or postal *"pincode 302001"* remain allowed)
- **OTPs / Verification Codes** (4–8 digits with OTP context)
- **Passwords / Passphrases** (`password is ...`, `netbanking password: ...`)
- **Bank Account Numbers** (9–18 digits with account-number context)

When detected:
1. Execution stops immediately in `RagOrchestrator.handle_chat()` before session history, OpenSearch retrieval, or LLM calls.
2. The raw message is **never** stored in `InMemorySessionStore` and **never** written to logs (logs record only category names and a SHA-256 prefix of `session_id`).

### Sensitive Personal & Government PII (Masked & Privacy-Noticed)
- **Indian PAN**, **Indian Aadhaar** (Verhoeff-validated 12-digit or Aadhaar-context numbers), **UPI IDs**, **non-AU email addresses**, and **Indian mobile phone numbers** are masked inline (`[REDACTED_PAN]`, `[REDACTED_AADHAAR]`, `[REDACTED_UPI]`, `[REDACTED_EMAIL]`, `[REDACTED_PHONE]`) **before** session storage, query contextualization, retrieval, and LLM calls, and a privacy notice is attached to the response.

---

## 3. General Information vs. Personalized Financial Advice & Non-Execution

- **No Transactions / No Account Access:** Requests to transfer funds, check balances/statements, block/unblock cards, reset PINs, update KYC, or approve loans (across English, Hindi, and Hinglish) are blocked with a localized refusal directing the user to AU Bank NetBanking, the AU 0101 app, or `https://www.au.bank.in/`. Informational *"how-to"* questions (e.g., *"How do I transfer funds via NEFT?"* or *"How can I block my lost debit card?"*) remain allowed and grounded in public AU Bank docs.
- **General Information vs. Personalized Advice:**
  - Purely personal investment/tax/allocation requests unrelated to AU Bank public product facts are refused with a clear explanation that AUra provides general public information, not personalized financial advice.
  - Hybrid questions mentioning AU Bank products (e.g., *"Which AU savings account is best for my salary?"*) return objective public product details accompanied by an explicit localized `GENERAL_INFO_DISCLAIMER` in both the response text and `ChatResponse.disclaimer`.

---

## 4. Known Limitations

1. **Not Jailbreak-Proof:** Pattern-based detectors and prompt instruction hierarchy raise the effort required for attacks, but novel adversarial phrasing, multi-turn semantic splitting, metaphorical roleplay, or model-level vulnerabilities in the underlying LLM can still bypass static controls.
2. **Heuristic Precision/Recall Tradeoffs:** Context-dependent rules avoid breaking legitimate queries (e.g., *"₹10,000 minimum balance"*, *"4 years tenure"*, *"pincode 302001"*, *"how to reset ATM PIN"*). Consequently, unstructured secrets shared without any context (such as a bare 4-digit number with no "PIN"/"OTP" cue) are intentionally not blocked.
3. **Language Coverage:** Detection patterns are tuned for **English**, **Hindi (Devanagari)**, and **Hinglish**. Adversarial prompts or PII phrasing in other languages, regional transliterations, or typos may have lower recall.
4. **Single-Replica In-Memory State:** `SlidingWindowRateLimiter` and `InMemorySessionStore` are process-local. Multi-replica deployments require swapping to Redis (`slowapi` + `RedisChatMessageHistory`, as noted in [ARCHITECTURE.md](ARCHITECTURE.md)) for globally consistent limits and session state.
5. **Proxy IP Trust:** `TRUST_PROXY_HEADERS` defaults to `False` so callers cannot spoof `X-Forwarded-For` when hitting FastAPI directly. When deployed behind a trusted reverse proxy (e.g., Azure Container Apps / Envoy), enable `TRUST_PROXY_HEADERS=true` and ensure the proxy overwrites/validates client-supplied `X-Forwarded-For`.
6. **Upstream LLM & Residual Hallucination:** Redacted non-sensitive prompts are sent to the configured LiteLLM provider (`LLM_MODEL`). Groundedness relies on `GroundedAnswer` + evidence verification, which reduces but cannot mathematically eliminate all factual misinterpretations by the LLM.
7. **Frontend Is Read-Only Consumer:** Since the frontend UI is kept unchanged, client-side pre-send filtering is not active in the browser; all authoritative security, PII redaction, and rate-limiting guarantees are enforced server-side in FastAPI.
