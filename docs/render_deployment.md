# Render deployment

`render.yaml` defines a Render Static Site for the Vite frontend, a FastAPI web service, and a separate PostgreSQL database. It does not load benchmark data, create services, or apply migrations by itself; services are created only if you choose to deploy the Blueprint in Render.

## Before creating the Blueprint

1. Push the reviewed repository to GitHub.
2. In Render, create a Blueprint from the intended GitHub repository and inspect every resource and plan before confirming. The database plan in the Blueprint is paid; review current pricing and the database's backup/retention settings before creation. Do not substitute the temporary free database for durable application storage.
3. Create the PostgreSQL database in the same region as the API service. The API uses the private connection string supplied by the Blueprint.
4. After the Static Site URL is known, set `CORS_ORIGINS` on the API service to that exact origin, for example `https://expense-claim-checker-frontend.onrender.com`. Do not include a trailing slash, path, wildcard, or the API URL. Local development defaults remain `http://localhost:5173,http://127.0.0.1:5173`.
5. Set `VITE_API_BASE_URL` on the frontend Static Site to the public API origin, for example `https://expense-claim-checker-api.onrender.com`. Static-site environment values are incorporated at build time, so save and rebuild after changing this value.

## Database initialization

The API deliberately does not create or migrate tables at startup. Before the API is used, connect to the newly created `expense_claims` database using Render's authorized connection method and apply the PostgreSQL schema once:

```powershell
psql "<Render external PostgreSQL URL>" -v ON_ERROR_STOP=1 -f scripts/migrations/postgresql/001_schema_indexes.sql
```

The URL is a secret; do not paste it into source control, frontend settings, screenshots, or logs. For a new Render database, confirm the selected database name before running the migration. Do not apply the benchmark loader or the PostgreSQL benchmark scripts to this production database. This migration creates empty `claims` and `expense_history` tables and their indexes; it does not import benchmark data.

The application makes read-only database connections. There is currently no production claim-write endpoint or claim-history API. Submitted results are evaluated by the API but are not persisted there. The dashboard counts and claim history are saved in each user's browser. Without an approved production data-ingestion workflow, the database's benchmark tables remain empty and historical duplicate/meal checks have no imported production records.

## Environment variables

| Service | Variable | Value |
| --- | --- | --- |
| API | `DATABASE_BACKEND` | `postgresql` (explicit in Blueprint) |
| API | `DATABASE_URL` | Render-managed connection string (wired by `fromDatabase`) |
| API | `CORS_ORIGINS` | Exact deployed frontend origin, set after its URL is assigned |
| Frontend build | `VITE_API_BASE_URL` | Public API origin, set before the frontend build |

`DATABASE_PATH` is for local SQLite configuration; do not point a Render service at the repository's SQLite benchmark database. SQLite remains the local default when `DATABASE_BACKEND` is unset. The frontend has no API credentials and receives only the public API origin.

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
