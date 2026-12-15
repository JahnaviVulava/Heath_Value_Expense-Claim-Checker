# Local runbook (Windows PowerShell)

## Backend and frontend

From the repository root:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:APP_ENV = "local"
$env:DATABASE_BACKEND = "sqlite"
$env:APP_DATABASE_BACKEND = "sqlite"
$env:APP_DATABASE_PATH = "instance/expense_app.sqlite3"
python -m scripts.migrate_operational
uvicorn app.main:app --reload
```

In a second shell:

```powershell
cd frontend
npm ci
$env:VITE_API_BASE_URL = "http://127.0.0.1:8000"
npm run dev
```

Authentication is disabled by default. Provision a company/employee and accounts with the documented operator CLIs before enabling it. Do not use an operational URL/path that points to benchmark storage.

## Optional local operational PostgreSQL

Compose is configured for a new `expense_app_local_dev` database and a separate named volume. Set a local-only password without writing it to tracked files:

```powershell
$env:APP_POSTGRES_PASSWORD = Read-Host "Local PostgreSQL password"
docker compose up -d db
docker compose ps
$env:APP_DATABASE_BACKEND = "postgresql"
$env:APP_DATABASE_URL = "postgresql://expense_app:$([uri]::EscapeDataString($env:APP_POSTGRES_PASSWORD))@127.0.0.1:5433/expense_app_local_dev"
python -m scripts.migrate_operational --confirm-target expense_app_local_dev
```

Do not set `DATABASE_BACKEND` to PostgreSQL for this workflow unless deliberately testing the separate read-only benchmark backend. The command above migrates only the new operational DB after connected-name verification. The earlier operational-storage task verified migrations 001–007 and a one-claim smoke test in `expense_app_local_dev`. This task used a separate fresh `expense_task5b_benchmark` DB for the 100/50,000 synthetic load and query-plan benchmark.

## Checks

```powershell
python -m pytest -q
cd frontend
npm test
npm run build
npm run test:e2e
```

The ordinary backend suite uses disposable fixtures and was run with benchmark environment variables unset. The opt-in live PostgreSQL benchmark integration tests are skipped unless explicitly enabled and configured; do not enable them without authorization for the separate benchmark database. Playwright's browser must be installed separately; do not claim browser verification from a test listing.

## Isolated synthetic benchmark dataset

Use the separate generator and database workflow in [README.md](../README.md#optional-postgresql-benchmark). The generator writes only beneath the ignored `data/synthetic_hackathon/` path. It creates 100 claims, a 70/30 split, and 50,000 history rows with fixed seeds. It does not use pre-existing datasets, labels, splits, bills, or SQLite. The generated test labels are accessible and not blind; only the explicit final evaluator reads them after frozen predictions exist.

## Optional AI

Install `requirements-ai.txt`, cache the documented embedding model explicitly, install Ollama separately, pull the configured small model as an operator action, apply operational migrations, and ingest only authorized company policies using `scripts/manage_policy_documents.py`. See [policy RAG](policy_rag.md). AI explanations are disabled by default.
