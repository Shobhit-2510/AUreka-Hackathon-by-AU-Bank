# System Architecture & Design Decisions

This document captures the end-to-end architecture of **AUra**, why specific libraries and infrastructure choices were made, and where future extensions plug in.

## End-to-End Architecture

```mermaid
flowchart LR
    User["Customer / Host Website"] --> Widget["Frontend / &lt;aura-assistant&gt; (Shadow DOM)"]
    Widget -->|"POST /api/chat, /api/session, /api/feedback"| API["FastAPI Retrieval API (backend/retrieval/api.py)"]
    API --> Orch["RagOrchestrator (Session + Contextualizer + Pre-check Hook)"]
    Orch --> Ret["HybridRetriever (BM25 + Dense k-NN + RRF + Optional Reranker)"]
    Ret --> OS[("OpenSearch: website-documents")]
    Orch --> Gen["GroundedGenerator (LiteLLM + GroundedAnswer Schema)"]

    Ingest["Ingestion Pipeline (backend/ingestion/ingest_urls.py)"] -->|"Crawl + HTML/Table/PDF + Dedup"| OS
    Ingest --> Track["Tracking JSONs (vectorized_links.json, crawl_history.json)"]
    Admin["Admin API (backend/app/admin.py)"] -->|"X-Admin-Key + Single-Flight Lock"| Ingest
```

## Core Subsystems

### 1. Retrieval & Grounded Generation (`backend/retrieval/`)
- **Hybrid Search (`retriever.py`):** Combines a BM25 `multi_match` leg (`langchain_opensearch.OpenSearchRetriever` boosting `metadata.title^2`, `text`, and `metadata.description`) with a dense k-NN leg (`OpenSearchVectorSearch`, `engine="lucene"`) using LangChain's `EnsembleRetriever(weights=[0.5, 0.5], c=60)` for Reciprocal Rank Fusion (RRF). Both legs exclude deactivated chunks via `{"bool": {"must_not": [{"term": {"metadata.is_active": False}}]}}`.
- **Why Client-Side RRF:** Using `EnsembleRetriever` instead of an OpenSearch server-side `search_pipeline` runs both legs concurrently via `ainvoke()`, deduplicates by `page_content`, and allows independent query strings per leg in future iterations.
- **Optional Cross-Encoder Reranking:** Setting `RERANKER_MODEL` (e.g., `BAAI/bge-reranker-base`) wraps `EnsembleRetriever` with `ContextualCompressionRetriever` + `CrossEncoderReranker`. It defaults to `""` (disabled) to avoid ~0.8–2s+ CPU latency and extra model downloads.
- **Grounded LLM & Safety (`generator.py`):** Uses `litellm.acompletion(..., response_format=GroundedAnswer)` directly (avoiding deprecated `ChatLiteLLM` tool-binding issues) with `tenacity` retries and markdown code-fence stripping.
  - Enforces strict abstention (`cannot_answer=True`) when evidence is missing or account-specific, and forbids collecting sensitive credentials (PIN, OTP, CVV, password, account number, Aadhaar, PAN).
  - `resolve_citations()` maps `cited_evidence_ids` (`E1..Ek`) strictly back to retrieved documents, deduplicates `(title, url)`, and enforces `is_allowed_au_url()` (`au.bank.in` and subdomains over `http`/`https`).
  - **UI Link Contract:** `frontend/src/components/RichTextRenderer.jsx` renders paragraphs, `**bold**`, nested lists, and tables, but does **not** parse `[label](url)` Markdown links. Therefore, abstention messages use plain URLs (`https://www.au.bank.in/`), while clickable links are passed in `ChatResponse.sources` and rendered by `SourceCitations.jsx`.

### 2. Ingestion & Freshness Pipeline (`backend/ingestion/`)
- **Crawling & Extraction (`crawler/`):** Recursively parses `sitemap.xml` and `blog-sitemap.xml` (up to depth 5), enforces `robots.txt` and `au.bank.in` domain rules, and fetches concurrently with `ThreadPoolExecutor` + thread-local `requests.Session` (chosen over `WebBaseLoader` async, which triggered Cloudflare `"Just a moment..."` challenges).
  - Strips boilerplate (`script`, `style`, `noscript`, `svg`, `header`, `footer`, `nav`) and converts leaf HTML `<table>` elements to Markdown tables.
  - Extracts linked same-domain `.pdf` files using `pymupdf` + `pymupdf4llm` (`to_markdown`) with a `10 MiB` streaming cap (`MAX_PDF_BYTES`), preserving tables and multi-column reading order.
- **Deduplication & Conflict Detection (`pipeline/`):**
  1. Canonical URL deduplication (trailing-slash normalized).
  2. Exact `content_sha256` deduplication across active pages/PDFs.
  3. Near-duplicate detection using `datasketch` MinHash LSH (`128` permutations, `scheme="affine32"`, 3-word shingles, Jaccard threshold `0.90`).
  4. Numeric claim extraction (`%` rates and INR amounts) to flag active pages sharing a normalized title with conflicting values (`conflicting_rates_or_fees`).
- **Table-Aware Chunking & Indexing (`indexing/`):** Separates prose and Markdown table blocks, keeps tables intact up to `2000` chars (repeating header rows when splitting oversized tables), chunks prose at `800` chars (`150` overlap), prepends page `title`, and assigns deterministic SHA-256 IDs (`sha256(f"{source_url}#{idx}")`).
- **Delta Refresh & Stale Cleanup (`tracking/`):** Tracks per-URL state in `backend/ingestion/data/vectorized_links.json` and run history (last `30` runs) in `crawl_history.json`. Delta refreshes skip unchanged `content_sha256` hashes without loading `EmbeddingNandi-450M` and soft-deactivate (`is_active=False`) `404`/`410`/blocked or disappeared HTML URLs.

### 3. Embeddings & Memory Footprint
- Both ingestion and retrieval use `FrontiersMind/EmbeddingNandi-450M` (`1024`-dim, `trust_remote_code=True`), forced to `torch.float32` on CPU (`batch_size=8`) to avoid slow `bfloat16` emulation.
- Loading PyTorch + `EmbeddingNandi-450M` requires **~2.5–3+ GB RAM**. Consequently, 512 MB free hosting tiers (Render/Koyeb/Fly) OOM on startup, and Hugging Face ZeroGPU Spaces reject standalone `uvicorn` apps without `@spaces.GPU`.

### 4. Frontend & Embeddable Widget (`frontend/`)
- React 19 + Vite 6 standalone app plus an embeddable Shadow DOM Web Component (`<aura-assistant>` in `frontend/src/webcomponent/AuraAssistantElement.js`).
- Strict API behavior (`frontend/src/services/api.js`, `chatService.js`): never fabricates fallback answers when the backend is unreachable.
- Composer supports Web Speech STT; live bidirectional voice UI (`VoiceCall.jsx` -> `/ws/voice`, `/api/voice/offer`) is dormant on the frontend and not yet implemented in `backend/retrieval/api.py`.

## Deferred Infrastructure & Extension Hooks

To keep v1 lean and zero-dependency outside the core Python stack, **Redis** and **PostgreSQL** were intentionally deferred while preserving clean swap points:

| Capability | Current v1 Implementation | Planned Upgrade & Plug-In Point |
|---|---|---|
| **Session Memory** | `InMemorySessionStore` (`OrderedDict` capped at `1000` sessions) in `backend/retrieval/orchestrator.py` | Swap to `RedisChatMessageHistory` (`langchain_community` for standard Redis 7 / ElastiCache, or `langchain_redis` for Redis Stack / RediSearch). |
| **Response Cache & Rate Limiting** | Comment hook in `RagOrchestrator.handle_chat()` | `fastapi-cache2` (`RedisBackend`) + `slowapi` (`moving-window`, `swallow_errors=True` for fail-open). Semantic caching without Redis Stack can use `OpenSearchSemanticCache`. |
| **Pre-LLM & Post-LLM Guardrails** | Pure-Python `SecurityGuardrails` + `SlidingWindowRateLimiter` (`backend/retrieval/security/`) + hardened `SYSTEM_PROMPT` (see [SECURITY.md](SECURITY.md)) | Optionally plug in `presidio-analyzer`/`presidio-anonymizer` or `llm-guard` if container RAM exceeds 4 GiB, and Redis `slowapi` for multi-replica rate limits. |
| **Crawl Metadata & Versioning** | Atomic local JSONs (`vectorized_links.json`, `crawl_history.json`) + `threading.Lock` in `backend/app/services/refresh_job.py` | Swap `backend/ingestion/tracking/` to PostgreSQL (`tracked_urls`, `url_versions`, `crawl_runs`, `query_logs`, `pg_try_advisory_lock`) when scaling to full 3,300+ URLs or multi-worker deployments to avoid ~1+ GB/crawl JSON rewrite amplification and `O(N^2)` conflict scans. |

## CI/CD & Cloud Topology

- **Backend Container & Azure Hosting:**
  - [backend/Dockerfile](backend/Dockerfile) (`python:3.11-slim`, CPU-only PyTorch wheel, non-root `user`, port `7860`, serves `retrieval.api:app` only).
  - [.github/workflows/backend-image.yml](.github/workflows/backend-image.yml) builds and pushes both `:latest` and `:${{ github.sha }}` to `ghcr.io/<owner>/aura-backend` on pushes to `main`, then logs into Azure with `secrets.AZURE_CREDENTIALS` and runs `az containerapp update` using the immutable commit-SHA tag so Azure always rolls out a new revision (preserving existing env vars and scaling settings).
  - **Azure Container Apps** (`2.0` CPU, `4.0 GiB` RAM, `min-replicas 1`) pulls from GHCR—chosen because Azure for Students blocks ACR Tasks (`TasksOperationsNotAllowed`) and restricts regions.
- **Frontend Hosting:** Deployed on **Vercel** with `VITE_API_BASE_URL` pointing to the Azure Container App.
- **24h Auto-Ingestion:** [.github/workflows/auto_ingest.yml](.github/workflows/auto_ingest.yml) runs daily at `02:00 UTC` (`cron: '0 2 * * *'`) and supports `workflow_dispatch`. Changes to `backend/ingestion/data/vectorized_links.json` and `sitemaps/` are committed to `chore/auto-ingest` and auto-merged via PR (because `main` is branch-protected).
  - **Cloudflare Datacenter IP Caveat:** `www.au.bank.in` sits behind Cloudflare, which may return `HTTP 403` to GitHub Actions (`ubuntu-latest`) or cloud VM IPs while succeeding from residential/local IPs. For reliable scheduled cloud crawls, use a `self-hosted` runner or an allowlisted static IP.
- **AWS Sandbox Guardrails (if deployed to AWS):** Stay within the USD 100 cap in `ap-south-1`, use IAM Identity Center + MFA (no long-lived IAM keys), and avoid OpenSearch Serverless, NAT Gateways, EKS, SageMaker endpoints, or idle ALBs/RDS.
