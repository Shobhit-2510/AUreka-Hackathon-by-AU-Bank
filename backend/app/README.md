# Backend Admin API (`backend/app/`)

Standalone FastAPI service exposing operational endpoints for inspecting ingestion freshness/conflicts and triggering background delta refreshes.

> [!NOTE]
> `backend/app/admin.py` is a **separate** FastAPI application from `backend/retrieval/api.py` and is **not** started by `backend/Dockerfile`.

## Module Map

| File | Responsibility |
|---|---|
| `admin.py` | Initializes `app = FastAPI(title="AUra Ingestion Admin API")`, adds security response headers & sanitized error handling, mounts `routes.admin.router`, exposes `GET /health` |
| `routes/admin.py` | Defines `router` (`prefix="/api/admin"`) protected by `Depends(require_admin_key)` for refresh triggers, crawl status, failures, conflicts, and job history |
| `core/schemas.py` | Pydantic models (`RefreshRequest`, `RefreshTriggerResponse`, `JobListResponse`, `FailureListResponse`, `ConflictListResponse`) |
| `core/security.py` | `require_admin_key` validating `X-Admin-Key` header against `ADMIN_API_KEY` via `hmac.compare_digest` (fail-closed by default) |
| `services/refresh_job.py` | Single-flight `threading.Lock` (`refresh_lock`), FastAPI `BackgroundTasks` runner (`run_refresh_job`), persistent `admin_jobs.json` audit history (last `50` jobs), and status/failure/conflict snapshots |

## Running Locally

From `backend/`:

```powershell
uvicorn app.admin:app --host 0.0.0.0 --port 8001 --reload
```

## Endpoints

| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/health` | None | Returns `{"status": "ok"}` |
| `GET` | `/api/admin/crawl-status` | `X-Admin-Key` | Returns `is_running`, `active_job`, `last_successful_at`, `last_successful_run`, `last_attempted_at`, `last_failed_at`, `consecutive_failures`, `is_stale`, HTML & PDF (`pdf_stats`) counts, `latest_failure_summary`, `active_conflicts`, `recent_runs`, and `alerts` (`?include_errors=true` includes raw error array on `latest_run`) |
| `POST` | `/api/admin/refresh` | `X-Admin-Key` | Enqueues background `run_ingestion()` (`202 Accepted`) with optional `X-Admin-Actor` & `reason`; returns `status` (`"started"` or `"already_running"`), `job_id`, `started_at`, `parameters`, and `active_job` |
| `GET` | `/api/admin/failures` | `X-Admin-Key` | Returns grouped `failure_breakdown` by reason, `last_failed_at`, `consecutive_failures`, and paginated failed URLs (`run_index`, `reason`, `limit`, `offset`) |
| `GET` | `/api/admin/jobs` | `X-Admin-Key` | Lists recent administrator-triggered refresh jobs (`limit`, up to `50`) and any active job |
| `GET` | `/api/admin/jobs/{job_id}` | `X-Admin-Key` | Returns execution status, duration, parameters, and summary/error for a specific refresh job |
| `GET` | `/api/admin/conflicts` | `X-Admin-Key` | Lists active cross-page rate/fee conflicts from the latest crawl run |

### Authentication Behavior
`require_admin_key` reads `ADMIN_API_KEY` from `backend/.env` and **fails closed** (`503 Service Unavailable`) when `ADMIN_API_KEY` is unset or empty unless `ALLOW_UNAUTHENTICATED_ADMIN=true` is explicitly set for local development. When `ADMIN_API_KEY` is set, missing or mismatched `X-Admin-Key` headers return `401 Unauthorized` via constant-time `hmac.compare_digest`.

### Example Request

```powershell
Invoke-RestMethod -Uri "http://localhost:8001/api/admin/refresh" `
  -Method Post `
  -Headers @{ "X-Admin-Key" = "your-admin-key" } `
  -ContentType "application/json" `
  -Body '{"refresh_sitemaps": true, "delta_refresh": true, "max_urls": 10}'
```
