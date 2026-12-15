# Render deployment

`render.yaml` defines a Render Static Site for the Vite frontend, a FastAPI web service, and a separate PostgreSQL database. It does not load benchmark data, create services, or apply migrations by itself; services are created only if you choose to deploy the Blueprint in Render.

## Before creating the Blueprint

1. Push the reviewed repository to GitHub.
2. In Render, create a Blueprint from the intended GitHub repository and inspect every resource and plan before confirming. The database plan in the Blueprint is paid; review current pricing and the database's backup/retention settings before creation. Do not substitute the temporary free database for durable application storage.
3. Create the PostgreSQL database in the same region as the API service. The API uses the private connection string supplied by the Blueprint.
4. After the Static Site URL is known, set both `CORS_ORIGINS` and (when authentication is enabled) `AUTH_ALLOWED_ORIGINS` on the API service to the exact frontend origin, for example `https://expense-claim-checker-frontend.onrender.com`. Do not include a trailing slash, path, wildcard, or the API URL. Local development defaults remain `http://localhost:5173,http://127.0.0.1:5173`.
5. Set `VITE_API_BASE_URL` on the frontend Static Site to the public API origin, for example `https://expense-claim-checker-api.onrender.com`. Static-site environment values are incorporated at build time, so save and rebuild after changing this value.

## Database initialization

The API deliberately does not create or migrate tables at startup. `DATABASE_URL` in the Blueprint is reserved for the read-only benchmark query layer. The authenticated operational claim store uses separate `APP_DATABASE_BACKEND` and `APP_DATABASE_URL` settings; do not point them at `DATABASE_URL` or import benchmark records. Create a separate operational PostgreSQL database and configure its URL manually in the API service settings. Keep `AUTH_ENABLED=false` until that database is initialized and an operator has provisioned the company, employees, memberships, and initial administrator.

The benchmark schema migration below is only for a dedicated benchmark database and is not the operational migration. Never apply it to the operational database. For the operational database, apply the matching SQLite or PostgreSQL operational migrations manually in order with `scripts/migrate_operational.py` after verifying the exact target. Do not run migrations during deployment startup.

If separately setting up the read-only benchmark database, its benchmark schema migration is:

```powershell
psql "<Render external PostgreSQL URL>" -v ON_ERROR_STOP=1 -f scripts/migrations/postgresql/001_schema_indexes.sql
```

The URL is a secret; do not paste it into source control, frontend settings, screenshots, or logs. For a new Render database, confirm the selected database name before running the migration. Do not apply the benchmark loader or the PostgreSQL benchmark scripts to this production database. This migration creates empty `claims` and `expense_history` tables and their indexes; it does not import benchmark data.

Benchmark connections remain read-only. Operational `POST /claims` writes only to the separate `app_*` schema after authentication and employee authorization. It persists the original B0–B8 plus operational B9–B11 result and receipt text atomically with the claim; it does not write to benchmark tables. B9–B11 are synthetic assumptions and need policy-owner review before real use. The employee frontend also retains minimal personal history locally, scoped by server-issued membership ID. Server-backed aggregate dashboard statistics are not implemented.

## Environment variables

| Service | Variable | Value |
| --- | --- | --- |
| API | `DATABASE_BACKEND` | `postgresql` (explicit in Blueprint) |
| API | `DATABASE_URL` | Render-managed connection string (wired by `fromDatabase`) |
| API | `CORS_ORIGINS` | Exact deployed frontend origin, set after its URL is assigned |
| API | `APP_DATABASE_BACKEND` | Manually set to `postgresql` only after creating the separate operational database |
| API | `APP_DATABASE_URL` | Secret URL for that separate operational database; never reuse `DATABASE_URL` |
| API | `AUTH_ENABLED` | Keep false until operational schema and operator provisioning are complete; then explicitly enable |
| API | `AUTH_RATE_LIMIT_KEY` | Random secret of at least 32 bytes, set only in Render environment settings |
| API | `AUTH_ALLOWED_ORIGINS` | Exact deployed frontend origin; must be a subset of `CORS_ORIGINS` |
| Frontend build | `VITE_API_BASE_URL` | Public API origin, set before the frontend build |
| Frontend build | `VITE_AUTH_COOKIE_NAME` | Optional; match API `AUTH_COOKIE_NAME`, normally `__Host-expense_session` in production |
| Frontend build | `VITE_AUTH_CSRF_HEADER_NAME` | Optional; match API `AUTH_CSRF_HEADER_NAME`, default `X-CSRF-Token` |

`DATABASE_PATH` is for local benchmark SQLite configuration; do not point a Render service at the repository's SQLite benchmark database. SQLite remains the local benchmark default when `DATABASE_BACKEND` is unset. The operational store has its own `APP_DATABASE_*` configuration and cannot silently share the benchmark database. Authentication is disabled unless explicitly enabled. The Render Blueprint declares manual settings but does not create or supply a second operational database, generate secrets, run migrations, or provision accounts. The frontend receives only the public API origin and cookie/header names, never credentials.

The optional RAG/LLM explanation feature is disabled by default. This Blueprint does not install/cache embedding weights or run Ollama. Leave `AI_EXPLANATIONS_ENABLED=false` unless a trusted local model service is deliberately provisioned and the configured embedding model is available locally and persistently to every API instance. Do not point Ollama at an untrusted public endpoint or forward employee receipt data to an external model service. See [the RAG setup guide](policy_rag.md) for local setup and the synthetic evaluation command.

## Local production build check

From `frontend/` in PowerShell:

```powershell
npm ci
$env:VITE_API_BASE_URL = "http://127.0.0.1:8000"
npm run build
npm run preview
```

For local backend development, use a separate PowerShell session from the repository root:

```powershell
$env:DATABASE_BACKEND = "sqlite"
$env:CORS_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"
uvicorn app.main:app --reload
```

The Python application reads process environment variables; it does not load a `.env` file automatically. Tesseract.js downloads its OCR worker and English recognition data in the browser, so image OCR requires browser internet access. TXT extraction and policy decisions use the API as described in About.
