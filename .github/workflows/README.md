# GitHub Actions Workflows (`.github/workflows/`)

Automated CI/CD and scheduled ingestion workflows for AUra.

## Workflows Overview

| Workflow | File | Triggers | Purpose |
|---|---|---|---|
| **Build, Push, and Deploy Backend** | [backend-image.yml](backend-image.yml) | Push to `main` touching `backend/**` (excluding `backend/**/*.md`) or `backend-image.yml`; manual `workflow_dispatch` | Builds `backend/Dockerfile`, pushes `:latest` + `:${{ github.sha }}` to `ghcr.io/<owner>/aura-backend`, updates Azure Container App `aura-backend` (`aura-rg-uae`), and verifies `/health` |
| **Auto 24h Vector Ingestion** | [auto_ingest.yml](auto_ingest.yml) | Daily `cron: '0 2 * * *'` (`02:00 UTC` / `07:30 IST`); manual `workflow_dispatch` (`max_urls`, `refresh_sitemaps`, `delta_refresh`, `force_reindex`) | Runs 24h SHA-256 delta ingestion, commits changed tracking JSON & sitemaps to `chore/auto-ingest`, opens a PR into `main`, and enables auto-merge |

---

## Required Secrets & Variables

Configure under **GitHub Repo → Settings → Secrets and variables → Actions**:

### Secrets
| Secret | Used By | How to Obtain |
|---|---|---|
| `AZURE_CREDENTIALS` | `backend-image.yml` | Output of `MSYS_NO_PATHCONV=1 az ad sp create-for-rbac --name "github-aura-deploy" --role contributor --scopes /subscriptions/<SUBSCRIPTION_ID>/resourceGroups/aura-rg-uae --sdk-auth` |
| `OPENSEARCH_URL` | `auto_ingest.yml` | OpenSearch endpoint URL |
| `OPENSEARCH_USERNAME` | `auto_ingest.yml` | OpenSearch username |
| `OPENSEARCH_PASSWORD` | `auto_ingest.yml` | OpenSearch password |

### Variables (Optional)
| Variable | Default | Used By |
|---|---|---|
| `AZURE_RESOURCE_GROUP` | `aura-rg-uae` | `backend-image.yml` |
| `AZURE_CONTAINER_APP` | `aura-backend` | `backend-image.yml` |

---

## Important Operational Notes

1. **Why `backend-image.yml` uses GHCR + `az containerapp update`:**
   - Azure for Students blocks cloud-side ACR Tasks (`TasksOperationsNotAllowed`). Building in GitHub Actions and pushing to GHCR bypasses ACR completely.
   - Deploying via the immutable `:${{ github.sha }}` tag guarantees Azure Container Apps rolls out a new revision while preserving all existing container environment variables (`OPENSEARCH_*`, `GEMINI_API_KEY`, `CORS_ORIGINS`, etc.).
   - Make sure the `aura-backend` package visibility in GitHub **Packages** is **Public** (or configure GHCR pull credentials on the Container App).

2. **Why `auto_ingest.yml` uses a `chore/auto-ingest` PR:**
   - `main` is branch-protected and blocks direct `git push` from `github-actions[bot]`.
   - For `gh pr merge --auto --squash` to auto-merge, enable:
     - **Settings → General → Pull Requests → Allow auto-merge**
     - **Settings → Actions → General → Allow GitHub Actions to create and approve pull requests**
     - Keep required PR approvals at `0` on `main`.
   - Scheduled `cron` triggers only run from the default branch (`main`).

3. **Cloudflare `HTTP 403` Caveat for `auto_ingest.yml`:**
   - `www.au.bank.in` sits behind Cloudflare and may return `HTTP 403` to GitHub-hosted `ubuntu-latest` datacenter IPs while succeeding from local/residential IPs. Use a `self-hosted` runner or allowlisted IP if full unattended cloud crawls are blocked.
