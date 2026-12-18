# AUra Architecture

Visual overview of the **AUra** system, request flow, and ingestion pipeline. For the interactive pan/zoom view, open [architecture_diagram.html](architecture_diagram.html).

---

## 1. End-to-End System Map

```mermaid
flowchart TB
  classDef client fill:#1e293b,stroke:#60a5fa,color:#e2e8f0,stroke-width:1.5px
  classDef api fill:#1f2937,stroke:#f97316,color:#ffedd5,stroke-width:2px
  classDef svc fill:#172554,stroke:#38bdf8,color:#e0f2fe,stroke-width:1.2px
  classDef db fill:#064e3b,stroke:#34d399,color:#d1fae5,stroke-width:1.8px
  classDef ext fill:#3b0764,stroke:#c084fc,color:#f3e8ff,stroke-width:1.5px
  classDef ops fill:#3f2e17,stroke:#fbbf24,color:#fef3c7,stroke-width:1.5px

  subgraph Clients["Frontend (frontend/ | Vite :5173)"]
    user["Customer Browser / Host Site"]:::client
    fe_app["App.jsx / aura-assistant Widget"]:::client
    fe_svc["useChat.js -> chatService.js -> api.js"]:::client
  end

  subgraph CICD["CI/CD & Container Hosting"]
    gh_img[".github/workflows/backend-image.yml"]:::ops
    aca["Azure Container Apps: aura-backend (:7860)"]:::ops
    gh_ingest[".github/workflows/auto_ingest.yml (02:00 UTC)"]:::ops
  end

  subgraph RetServer["Retrieval API (backend/retrieval/api.py)"]
    ep_chat["POST /api/chat"]:::api
    ep_fb["POST /api/feedback"]:::api
    ep_sess["POST /api/session"]:::api
    ep_health["GET /health"]:::api
    ret_rl["SlidingWindowRateLimiter"]:::svc
    orch["RagOrchestrator + InMemorySessionStore"]:::svc
    guard["SecurityGuardrails + pii.py"]:::svc
    retr["HybridRetriever (BM25 + k-NN RRF)"]:::svc
    gen["GroundedGenerator (LiteLLM)"]:::svc
  end

  subgraph AdminServer["Standalone Admin API (backend/app/admin.py :8001)"]
    adm_auth["require_admin_key (X-Admin-Key)"]:::svc
    adm_ep["/api/admin/{crawl-status, refresh, failures, jobs, conflicts, feedback, urls, pdfs}"]:::api
    rj["refresh_job.py (refresh_lock + BackgroundTasks)"]:::svc
  end

  subgraph IngPkg["Ingestion Pipeline (backend/ingestion/)"]
    ing_run["runner.py: run_ingestion()"]:::svc
    ing_crawl["crawler/: policy, sitemap, fetcher, html_parser, pdf_extractor"]:::svc
    ing_pipe["pipeline/: url_planner, batch_runner, dedup, minhash_lsh, conflict_detector, stale_cleanup"]:::svc
    ing_idx["indexing/: chunker, table_chunker, opensearch_store, uploader, cleanup"]:::svc
    ing_trk["tracking/: freshness, link_state, pdf_state, crawl_history, alerter"]:::svc
  end

  subgraph Storages["Databases & Storage (backend/db/)"]
    os_db[("OpenSearch: website-documents")]:::db
    sql_db[("SQL DB: Postgres (DATABASE_URL) or SQLite (aura.db)")]:::db
    hf_cache[("HuggingFace Cache (EmbeddingNandi-450M)")]:::db
    disk_data[("Local Disk: ingestion/data/sitemaps/*.xml")]:::db
  end

  subgraph External["External Services"]
    ext_llm["LiteLLM Provider (Gemini / Groq)"]:::ext
    ext_au["AU Bank Website (au.bank.in)"]:::ext
    ext_hook["Alert Webhook (ALERT_WEBHOOK_URL)"]:::ext
  end

  user --> fe_app --> fe_svc
  fe_svc -->|"POST /api/chat"| ep_chat
  fe_svc -->|"POST /api/feedback"| ep_fb
  fe_svc -.->|"POST /api/session"| ep_sess

  gh_img -->|"GHCR -> az containerapp update"| aca
  aca --> RetServer
  gh_img -->|"Poll /health"| ep_health
  gh_ingest -->|"python ingest_urls.py"| ing_run

  ep_chat --> ret_rl
  ep_fb --> ret_rl
  ep_sess --> ret_rl
  ep_chat --> orch
  ep_fb -->|"record_chat_feedback()"| sql_db
  ep_health -->|"ping()"| retr
  orch --> guard
  orch --> retr
  orch --> gen
  gen --> guard
  retr -->|"BM25 + Lucene k-NN"| os_db
  retr --> hf_cache
  gen -->|"Structured JSON"| ext_llm

  adm_auth --> adm_ep --> rj
  rj -->|"admin_jobs + queries"| sql_db
  rj -->|"BackgroundTasks"| ing_run

  ing_run --> ing_crawl
  ing_run --> ing_pipe
  ing_run --> ing_idx
  ing_run --> ing_trk
  ing_crawl -->|"robots.txt, sitemaps, HTML, PDFs"| ext_au
  ing_crawl <-->|"XML"| disk_data
  ing_idx -->|"Bulk vectors + deactivate"| os_db
  ing_idx --> hf_cache
  ing_trk -->|"tracked_urls, tracked_pdfs, crawl_runs"| sql_db
  ing_trk -->|"POST alerts"| ext_hook
```

---

## 2. User Request Flow (`POST /api/chat` & `/api/feedback`)

```mermaid
sequenceDiagram
  autonumber
  actor U as Customer
  participant FE as Frontend (useChat -> chatService -> api.js)
  participant API as retrieval/api.py
  participant RL as SlidingWindowRateLimiter
  participant Orch as RagOrchestrator
  participant Guard as SecurityGuardrails + pii.py
  participant Ret as HybridRetriever
  participant OS as OpenSearch (website-documents)
  participant Gen as GroundedGenerator
  participant LLM as LiteLLM (Gemini / Groq)
  participant DB as SQL DB (db/repositories.py)

  U->>FE: Submit message + language
  FE->>API: POST /api/chat (ChatRequest JSON)
  API->>RL: _enforce_rate_limit("chat", limit)
  alt Rate limit exceeded
    RL-->>API: allowed=false
    API-->>FE: 429 Too Many Requests
  else Allowed
    API->>Orch: handle_chat(ChatRequest)
    Orch->>Guard: inspect_input() (NFKC, PII/cred shield, injection, tx, advice)
    alt Blocked input
      Guard-->>Orch: allowed=false + refusal_message
      Orch-->>API: ChatResponse(status="blocked")
      API-->>FE: 200 OK
    else Allowed
      Orch->>Orch: _contextualize_query() + InMemorySessionStore
      Orch->>Ret: aretrieve(query)
      par Concurrent Hybrid Search
        Ret->>OS: BM25 multi_match (excludes is_active=false)
      and Dense Vector Search
        Ret->>OS: Lucene k-NN (EmbeddingNandi-450M)
      end
      OS-->>Ret: Top RETRIEVAL_K hits per leg
      Ret-->>Orch: RRF (c=60) + optional CrossEncoder -> Top FINAL_TOP_K
      Orch->>Gen: agenerate_checked(docs, history)
      Gen->>LLM: litellm.acompletion(GroundedAnswer)
      LLM-->>Gen: Structured JSON draft
      Gen->>Guard: validate_output() + resolve_citations(au.bank.in)
      Gen-->>Orch: answer, sources, suggestions
      Orch-->>API: ChatResponse(status="success"|"abstained")
      API-->>FE: 200 OK + security headers
    end
  end

  opt Thumbs up / down
    U->>FE: setFeedback(messageId, rating)
    FE->>API: POST /api/feedback
    API->>DB: record_chat_feedback() -> INSERT chat_feedback
    API-->>FE: 200 OK
  end
```

---

## 3. Admin & Ingestion Pipeline Flow

```mermaid
flowchart LR
  classDef trig fill:#3f2e17,stroke:#fbbf24,color:#fef3c7,stroke-width:1.6px
  classDef api fill:#1f2937,stroke:#f97316,color:#ffedd5,stroke-width:1.8px
  classDef fn fill:#172554,stroke:#38bdf8,color:#e0f2fe,stroke-width:1.2px
  classDef db fill:#064e3b,stroke:#34d399,color:#d1fae5,stroke-width:1.8px
  classDef ext fill:#3b0764,stroke:#c084fc,color:#f3e8ff,stroke-width:1.5px

  cron["auto_ingest.yml (02:00 UTC)"] --> run["runner.py: run_ingestion()"]:::fn
  adm["POST /api/admin/refresh (X-Admin-Key)"]:::api --> rj["refresh_job.py (refresh_lock)"]:::fn
  rj -->|"BackgroundTasks"| run
  rj <-->|"admin_jobs"| sql[("SQL DB (Postgres / aura.db)")]:::db

  run --> prep["policy.py + sitemap.py + freshness.py"]:::fn
  prep <-->|"GET robots.txt & sitemaps"| au["AU Bank (au.bank.in)"]:::ext
  prep --> t1["Task 1: HTML Crawl, Dedup, MinHash LSH, Conflicts"]:::fn
  t1 -->|"404/410/dups/disappeared"| clean["cleanup.py (is_active=false)"]:::fn
  t1 -->|"changed_docs"| idx["chunker + EmbeddingNandi + uploader.py"]:::fn

  run --> t2["Task 2: Probe PDFs -> Sort by page_count -> pymupdf4llm"]:::fn
  t2 --> idx

  idx -->|"Bulk vectors"| os[("OpenSearch: website-documents")]:::db
  clean --> os
  t1 -->|"tracked_urls, tracked_pdfs"| sql
  t2 -->|"tracked_urls, tracked_pdfs"| sql
  run --> ch["crawl_history.py + alerter.py"]:::fn
  ch -->|"crawl_runs, errors, conflicts"| sql
  ch -->|"POST JSON alerts"| hook["ALERT_WEBHOOK_URL"]:::ext
```
