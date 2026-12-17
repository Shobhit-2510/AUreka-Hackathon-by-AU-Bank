# Backend Admin API (`backend/app/`)

Standalone FastAPI service exposing operational endpoints for inspecting ingestion freshness/conflicts and triggering background delta refreshes.

> [!NOTE]
> `backend/app/admin.py` is a **separate** FastAPI application from `backend/retrieval/api.py` and is **not** started by `backend/Dockerfile`.

## Module Map

| File | Responsibility |
|---|---|
| `admin.py` | Initializes `app = FastAPI(title="AUra Ingestion Admin API")`, mounts `routes.admin.router`, exposes `GET /health` |
| `routes/admin.py` | Defines `router` (`prefix="/api/admin"`) protected by `Depends(require_admin_key)` |
| `core/schemas.py` | `RefreshRequest` Pydantic model (`refresh_sitemaps`, `delta_refresh`, `max_urls`, `force_reindex`) |
| `core/security.py` | `require_admin_key` validating `X-Admin-Key` header against `ADMIN_API_KEY` via `hmac.compare_digest` |
| `services/refresh_job.py` | Single-flight `threading.Lock` (`refresh_lock`), FastAPI `BackgroundTasks` runner (`run_refresh_job`), and status snapshot (`get_status_snapshot`) |

## Running Locally

From `backend/`:

```powershell
uvicorn app.admin:app --host 0.0.0.0 --port 8001 --reload
```

## Endpoints

| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/health` | None | Returns `{"status": "ok"}` |
| `GET` | `/api/admin/crawl-status` | `X-Admin-Key` | Returns `is_running`, `last_successful_at`, `is_stale`, URL counts, `active_conflicts`, `recent_runs`, and `alerts` |
| `POST` | `/api/admin/refresh` | `X-Admin-Key` | Enqueues background `run_ingestion()` (`202 Accepted`); returns `{"status": "started"}` or `{"status": "already_running"}` |

### Authentication Behavior
`require_admin_key` reads `ADMIN_API_KEY` from `backend/.env`. If `ADMIN_API_KEY` is **unset or empty**, requests are permitted without an `X-Admin-Key` header; when set, missing or mismatched headers return `401 Unauthorized`.

### Example Request

```powershell
Invoke-RestMethod -Uri "http://localhost:8001/api/admin/refresh" `
  -Method Post `
  -Headers @{ "X-Admin-Key" = "your-admin-key" } `
  -ContentType "application/json" `
  -Body '{"refresh_sitemaps": true, "delta_refresh": true, "max_urls": 10}'
```
