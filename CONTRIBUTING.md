# Contributing to AUra

Welcome! This guide covers our Git workflow, local development setup, pre-PR verification checklist, and known gotchas discovered during development.

## Git & Branch Workflow

- **`main` is protected:** Direct pushes to `main` are blocked by repository rules.
- **Feature branches:** Create a separate branch for all changes:
  ```powershell
  git checkout -b feat/<feature-name>
  # or
  git checkout -b fix/<issue>
  ```
- **Pull Requests:** Push your branch (`git push -u origin <branch-name>`) and open a Pull Request into `main`. Required approvals are set to `0`, so you can merge your own PR once tests pass.
- **Clean up stale remote-tracking branches:**
  ```powershell
  git fetch --prune
  ```
- **Automated `chore/auto-ingest` PRs:** [.github/workflows/auto_ingest.yml](.github/workflows/auto_ingest.yml) cannot push directly to `main`. It commits updated `backend/ingestion/data/vectorized_links.json` and `sitemaps/` to `chore/auto-ingest`, opens a PR, and runs `gh pr merge --auto --squash`. For this to auto-merge, ensure GitHub **Settings → General → Pull Requests → Allow auto-merge** and **Settings → Actions → General → Allow GitHub Actions to create and approve pull requests** are enabled with `0` required approvals.
- **Backend CI/CD & `AZURE_CREDENTIALS`:** [.github/workflows/backend-image.yml](.github/workflows/backend-image.yml) builds and pushes `ghcr.io/<owner>/aura-backend` on pushes to `main` (ignoring `backend/**/*.md`) and deploys the immutable commit-SHA tag to Azure Container Apps (`aura-backend` in `aura-rg-uae` by default, overridable via `AZURE_CONTAINER_APP` / `AZURE_RESOURCE_GROUP` repository variables) using the `AZURE_CREDENTIALS` repository secret.

## Developer Setup

### Prerequisites
- **Python 3.10+** (tested on **Python 3.13**; Docker image uses **Python 3.11**)
- **Node.js & npm**
- **OpenSearch** endpoint + credentials and an LLM API key (`GEMINI_API_KEY` or `GROQ_API_KEY`) for live backend runs

### Optional / Dev Packages Not in `backend/requirements.txt`
`backend/requirements.txt` keeps the production container image lean. Install these locally when running tests or extracting PDFs:
- **Tests:** `pip install pytest pytest-asyncio httpx`
- **Layout-aware PDF extraction:** `pip install pymupdf pymupdf4llm` (optional fallback in `backend/ingestion/crawler/pdf_extractor.py`)

### Frontend Lockfile Hygiene
Do not commit accidental dependency bumps in `frontend/package.json` or `frontend/package-lock.json` (for example, `vitest` version changes). Note that adding tracked files to `.gitignore` does not ignore already-tracked files—use `git checkout -- frontend/package.json frontend/package-lock.json` to discard unintended edits.

## Pre-PR Verification Checklist

Run all three test suites and syntax checks before opening a PR:

```powershell
# 1. Backend ingestion & admin tests
python -m pytest backend/tests -v

# 2. Backend retrieval & FastAPI contract tests
python -m pytest backend/retrieval/tests -v

# 3. Python syntax check across retrieval & ingestion
python -m py_compile backend\retrieval\__init__.py backend\retrieval\config.py backend\retrieval\schemas.py backend\retrieval\retriever.py backend\retrieval\generator.py backend\retrieval\orchestrator.py backend\retrieval\api.py

# 4. Frontend unit & component tests (from frontend/)
cd frontend
npm test
```

## Known Gotchas & Troubleshooting

1. **`OPENSEARCH_PASSWORD` starting with `#`:**
   - Environment loaders in `backend/retrieval/config.py` and `backend/ingestion/config.py` strip inline `#` comments on most fields, which previously truncated `#`-prefixed passwords to `""` and caused OpenSearch `401` errors (appearing in browsers as CORS + `500` errors).
   - **Status:** Fixed—`opensearch_password` uses raw `str` / `StrippedStr`. Keep this in mind if adding new secret fields to `BaseSettings`.

2. **Stale `VECTORIZED_LINKS_FILE` path in `backend/.env`:**
   - Tracking files live under `backend/ingestion/data/vectorized_links.json`.
   - If `VECTORIZED_LINKS_FILE` in `backend/.env` points to an old path (e.g., `/backend/ingestion/vectorized_links.json`), `IngestConfig` sees `0` valid records (`has_valid_records=False`) and `prepare_vectorstore()` **deletes and recreates** the OpenSearch `website-documents` index.
   - **Fix:** Either unset `VECTORIZED_LINKS_FILE` (to use `DEFAULT_RECORD_FILE`) or set it to `/backend/ingestion/data/vectorized_links.json`.

3. **`langchain-opensearch==0.0.2` `OpenSearchRetriever` quirk:**
   - Passing `document_mapper` while `content_field=None` raises `ValueError: content_field must be a string or a mapping`.
   - `backend/retrieval/retriever.py` works around this by passing `content_field="text"` and piping results through `RunnableLambda(_normalize_bm25_docs)` to unwrap `_source.metadata`.

4. **`datasketch>=2.0.0` MinHash reconstruction:**
   - Reconstructing a `MinHash` from stored `hashvalues` in `backend/ingestion/pipeline/minhash_lsh.py` requires passing `scheme="affine32"` explicitly.

5. **Cloudflare `HTTP 403` on Datacenter IPs & Colab/Kaggle Versions:**
   - `www.au.bank.in` sits behind Cloudflare. Local/residential IPs succeed with `USER_AGENT=AUrekaHackathon/1.0`, whereas GitHub Actions (`ubuntu-latest`) and some cloud VMs may hit `HTTP 403`.
   - On Google Colab or Kaggle, pre-installed `sentence-transformers` / `transformers` / `huggingface_hub` versions can conflict with `FrontiersMind/EmbeddingNandi-450M` (`trust_remote_code=True`); upgrade them and restart the runtime before running ingestion.

6. **PowerShell `$env:...` Persistence:**
   - In Windows PowerShell, `$env:VAR='value'` persists for the entire terminal session. Clear temporary overrides (e.g., `Remove-Item Env:INGEST_MAX_URLS`, `Env:INGEST_RESET_INDEX`, `Env:INGEST_FORCE_REINDEX`) before running a normal command.

7. **Frontend `npm test` with deployed `frontend/.env`:**
   - `frontend/src/test/voiceAndWebComponent.test.jsx` (`preserves AuraVoiceClient backend service module for future reconnection`) asserts that the default resolved `voiceWsUrl` equals `ws://localhost:8000/ws/voice`. If your local `frontend/.env` overrides `VITE_API_BASE_URL` or `VITE_VOICE_WS_URL` with a deployed Azure URL, that single test will fail while the other `23` pass.
