# Backend Retrieval & Chat API (`backend/retrieval/`)

The Hybrid RAG + FastAPI service powering AUra's `/api/chat`, `/api/session`, `/api/feedback`, and `/health` endpoints.

## Module Map

| File | Responsibility |
|---|---|
| `config.py` | `RetrievalConfig` (`pydantic-settings`) loading `backend/.env`; sets `LITELLM_LOCAL_MODEL_COST_MAP=True` to skip remote cost-map fetches |
| `schemas.py` | Request/response Pydantic models (`ChatRequest`, `ChatResponse`, `SessionCreateResponse`, `FeedbackRequest`, `GroundedAnswer`) and `normalize_language()` (`en`/`hi`/`hinglish` -> `English`/`Hindi`/`Hinglish`) |
| `retriever.py` | `HybridRetriever`: `EmbeddingNandi-450M` (`float32` CPU), OpenSearch BM25 (`OpenSearchRetriever`) + Dense k-NN (`OpenSearchVectorSearch`) fused via `EnsembleRetriever` RRF (`c=60`), optional `CrossEncoderReranker`, and `tenacity` retries |
| `generator.py` | `GroundedGenerator`: `litellm.acompletion(..., response_format=GroundedAnswer)`, safety/abstention rules, `au.bank.in` citation allowlist (`resolve_citations`) |
| `orchestrator.py` | `RagOrchestrator` & `InMemorySessionStore` (`OrderedDict` capped at `1000` sessions), short-query contextualizer (`<= 10` words), `SecurityGuardrails` integration & Redis extension hooks |
| `security/` | Layered `pii.py` (Luhn/Verhoeff credential & PII shield), `guardrails.py` (injection/jailbreak/transaction/advice & output validation), and `rate_limiter.py` (bounded sliding-window `429` limiter) |
| `api.py` | `create_app()` & `router` (`prefix="/api"`), FastAPI `lifespan` warmup, `CORSMiddleware`, security headers, sanitized `/health` & error handlers, and rate limiting |

## Request Flow

1. `POST /api/chat` validates `ChatRequest` (`message` 1–2000 chars, `session_id`, `language`).
2. `RagOrchestrator.handle_chat()` runs optional `pre_check` (hook for future PII/prompt-injection guardrails), loads up to `CHAT_HISTORY_WINDOW` messages from `InMemorySessionStore`, and contextualizes follow-up queries (`<= 10` words) using the previous user turn.
3. `HybridRetriever.aretrieve()` runs BM25 (`multi_match` on `text`, `metadata.title^2`, `metadata.description`) and Dense k-NN (`engine="lucene"`) concurrently, excluding chunks where `metadata.is_active == False`, and fuses them with RRF (plus optional `CrossEncoderReranker` if `RERANKER_MODEL` is set).
4. `GroundedGenerator.agenerate()` prompts LiteLLM with `<evidence id="E1" ...>` blocks and enforces `GroundedAnswer` JSON output. If evidence is missing or account-specific, it abstains in the requested language (`English`, `Hindi`, or `Hinglish`) and returns `status="abstained"`.
5. `resolve_citations()` maps `cited_evidence_ids` back to retrieved documents, deduplicates `(title, url)`, and filters out any non-`au.bank.in` URLs.

> [!NOTE]
> **Frontend Contract Notes:**
> - `frontend/src/components/RichTextRenderer.jsx` does not parse `[label](url)` Markdown links—clickable links are rendered from `ChatResponse.sources` by `SourceCitations.jsx`.
> - Live voice endpoints (`/ws/voice`, `/api/voice/offer`) referenced in `frontend/.env.example` are not implemented in `retrieval/api.py` yet.

## Running Locally

From `backend/`:

```powershell
uvicorn retrieval.api:app --host 0.0.0.0 --port 8000 --reload
```

### Smoke Test

```powershell
# Health check
curl.exe -s http://localhost:8000/health

# Chat request
Invoke-RestMethod -Uri "http://localhost:8000/api/chat" `
  -Method Post `
  -ContentType "application/json" `
  -Body '{"message": "What is the minimum balance for an AU savings account?", "language": "en"}'
```

## Testing

```powershell
# Offline unit & FastAPI contract tests (mocked OpenSearch & LiteLLM)
python -m pytest backend/retrieval/tests -v

# Syntax check
python -m py_compile backend\retrieval\__init__.py backend\retrieval\config.py backend\retrieval\schemas.py backend\retrieval\retriever.py backend\retrieval\generator.py backend\retrieval\orchestrator.py backend\retrieval\api.py
```
