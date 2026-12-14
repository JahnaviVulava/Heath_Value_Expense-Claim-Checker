# Track A — Expense Claim Checker

A deterministic FastAPI and browser application that checks submitted expense claims against bill text and available expense records using transparent rules. SQLite remains the local default; PostgreSQL is explicitly optional. The policy is a synthetic benchmark, not official company policy.

## Architecture

- `app/schemas.py`: strict request validation (invalid bodies receive HTTP 422).
- `app/service.py`: bill loading/parsing, backend-specific duplicate/daily spend queries, orchestration.
- `app/policy.py`: decision rules and human-readable rule references.
- `app/db.py`: read-only SQLite and PostgreSQL application connections. There is no API startup migration or write path.
- `frontend/`: responsive React/Vite interface, browser-based OCR, API client, and browser-local claim history/profile photo.
- `scripts/`: read-only data audit, disposable-copy query-plan measurement, optional labeled evaluation.

## Frontend development

From the repository root, run the API and frontend in separate PowerShell sessions. The API reads process environment variables and does not load `.env` automatically; SQLite remains the default when `DATABASE_BACKEND` is omitted.

```powershell
# API session, from repository root
$env:DATABASE_BACKEND = "sqlite"
$env:CORS_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"
uvicorn app.main:app --reload

# Frontend session, from frontend/
npm ci
$env:VITE_API_BASE_URL = "http://127.0.0.1:8000"
npm run dev
```

The frontend supports TXT, JPG, JPEG and PNG receipts. TXT content is read locally. Image OCR runs in the browser with Tesseract.js; the image is not sent to the API, but the reviewed extracted bill text is included in the `/claims/check` request. Tesseract.js downloads its worker and English language data in the browser, so OCR requires browser internet access. OCR is only text extraction and does not make claim decisions.

Successful API results and minimal claim details are stored in the current browser's local history, and dashboard counts use those saved results. The backend does not persist claim decisions or offer a history/statistics endpoint. The optional profile photo is stored locally in IndexedDB. Neither feature syncs between browsers or users. Avoid shared browsers for sensitive claim work and clear local history when appropriate.

Frontend checks and production build:

```powershell
cd frontend
npm test
npx playwright install chromium # one-time local browser setup
npm run test:e2e
npm run build
```

The Playwright suite starts the API with a temporary SQLite database and a local Vite server, then removes the test database during teardown. Its image OCR check uses a generated synthetic receipt and requires network access to Tesseract.js worker/language assets.

## Render deployment

See [the Render deployment guide](docs/render_deployment.md) and the reviewed [Render Blueprint](render.yaml). The API requires an explicitly configured PostgreSQL backend; deployment does not import synthetic benchmark records. Apply the PostgreSQL schema manually to a fresh production database before starting the API. The frontend Static Site requires `VITE_API_BASE_URL` at build time, and the API requires `CORS_ORIGINS` set to the exact frontend origin. The API responds to Render's `/health` check; that endpoint confirms process reachability and does not verify database health.

## Setup (Windows PowerShell)

Run these commands from the project directory (the folder containing `app`):

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
uvicorn app.main:app --reload
```

The checked-in SQLite database is the default when `DATABASE_BACKEND` is unset. `app/config.py` reads process environment variables directly; it does not load `.env` files. To configure SQLite explicitly in the current PowerShell session, set:

```powershell
$env:DATABASE_BACKEND = "sqlite"
# Optional: point to another existing SQLite database. Omit to use the supplied default.
$env:DATABASE_PATH = "data/expense_claims.db"
uvicorn app.main:app --reload
```

For a deployment platform, add `DATABASE_BACKEND` and, when needed, `DATABASE_PATH` in that platform's environment-variable settings. Leave `DATABASE_BACKEND` unset or set it to `sqlite` to use SQLite. PostgreSQL deployments must explicitly set `DATABASE_BACKEND=postgresql` and a valid `DATABASE_URL`; the application does not fall back to SQLite if PostgreSQL configuration is invalid. Do not run `scripts/generate_data.py` or `scripts/load_data.py` against the supplied files; those starter scripts create/replace data and are intentionally not part of the normal setup.

Open `http://127.0.0.1:8000/docs`. Endpoints: `GET /health`, `GET /version`, `POST /claims/check`.

Example request:

```json
{
  "claim_id": "CLM-DEMO", "employee_id": "EMP-001", "employee_grade": "standard",
  "trip_purpose": "Business meeting", "travel_start": "2026-01-10", "travel_end": "2026-01-10",
  "vendor": "Green Cafe", "bill_date": "2026-01-10", "invoice_number": "INV-DEMO",
  "amount": 450, "category": "meal",
  "bill_text": "VENDOR: Green Cafe\nDATE: 2026-01-10\nINVOICE: INV-DEMO\nAMOUNT: 450.00\nCATEGORY: meal"
}
```

The response includes `claim_id`, `decision` (`APPROVE`, `REJECT`, `NEEDS_INFO`), `detected_issues`, `policy_rules`, and `explanation`. Alternatively provide `bill_text_path` relative to `data/`; paths outside that directory are rejected. No missing bill values are inferred.

## Policy and limitations

The starter provides illustrative limits only: meals 1,200/day, hotels 5,000/claim, and cabs 1,500/claim. They are not official company policy and must be confirmed before operational use. Required fields, supported categories, duplicate invoices, business purpose, bill consistency, and available travel dates are checked with rule IDs in each response. A duplicate invoice or configured limit violation is `REJECT`; missing or inconsistent information is `NEEDS_INFO`.

Duplicate-key normalization trims ASCII whitespace and folds ASCII `A`–`Z` to lowercase consistently across the current Python, SQLite, and PostgreSQL paths. Full Unicode case-folding equivalence is outside the benchmark's scope; the synthetic benchmark identifiers are ASCII, and non-ASCII case behavior is not guaranteed to match across database backends.

Historical duplicate checks compare vendor (case-insensitive) and invoice. Daily meal aggregation uses history rows for employee and date. The submitted API decision is not persisted: the supplied database and its records remain read-only. Consequently, a submission does not become part of later aggregates. Bill extraction supports the supplied `LABEL: value` plain text format only; PDFs, OCR, currency conversion, manager approvals, per-grade policies, and official policy confirmation are outside this implementation.

## Data and SQL

See [DATA.md](DATA.md) and the read-only [dataset audit](docs/dataset_audit.md). The database already contains claims and expense history. The app uses parameterized SQL `SELECT` statements for duplicate invoices and daily meal totals; it does not import the CSV at request time. Existing indexes include employee/date and vendor/invoice. The benchmark also groups history and claim rows by employee, with optional employee/category totals and transaction counts. SQLite query plans and timings can be reproduced on a temporary database copy:

```powershell
python scripts/db_performance.py
```

The script benchmarks the normalized duplicate lookup, combined history-and-claims meal aggregation, and employee aggregation. The batch duplicate benchmark measures the SQL lookup only; it does not include the service's Python date validation or duplicate tie-breaking. Employee/category aggregation groups by the stored raw category value, so different casing or surrounding whitespace produces separate groups. It records `EXPLAIN QUERY PLAN` before and after applying `scripts/migrations/001_query_indexes.sql` only to a disposable database copy. Timing includes five warm-ups and nine samples of ten executions; the report shows median and sample range. The temporary copy is deleted on exit, and the migration is never run against the protected database.

In one SQLite run, the historical duplicate lookup had a 99.4% lower median time after indexing; the batch duplicate lookup had a 9.9% higher median; combined daily meals was effectively unchanged (+0.5%); employee totals had a 3.4% higher median; and employee/category totals had a 6.8% lower median. These are results from one machine-dependent run, not guaranteed performance improvements.

### Optional PostgreSQL benchmark

SQLite remains the default. PostgreSQL is an optional backend intended for the synthetic benchmark database, not a production deployment. Install the declared dependencies with `python -m pip install -r requirements.txt`; the PostgreSQL driver is `psycopg` 3.

The checked-in Compose service uses a generic database name (`expenses`). For this benchmark, create a temporary override that selects the exact disposable database name and binds PostgreSQL only to localhost on a separate port. Inspect the `expense-task5b` project resources before starting it; do not reuse or remove resources belonging to another project.

```powershell
$composeOverride = Join-Path $env:TEMP ("expense-task5b-" + [guid]::NewGuid().ToString("N") + ".yml")
@'
services:
  db:
    environment:
      POSTGRES_DB: expense_task5b_benchmark
    ports: !override
      - "127.0.0.1:55432:5432"
'@ | Set-Content -LiteralPath $composeOverride

docker compose -p expense-task5b -f docker-compose.yml -f $composeOverride ps -a
docker compose -p expense-task5b -f docker-compose.yml -f $composeOverride up -d db
docker compose -p expense-task5b -f docker-compose.yml -f $composeOverride exec -T db pg_isready -U expenses_user -d expense_task5b_benchmark
```

Confirm the database name and that it is empty before applying the migration. The migration was verified against a fresh PostgreSQL 16 database and creates `public.claims`, `public.expense_history`, and five secondary indexes:

```powershell
docker compose -p expense-task5b -f docker-compose.yml -f $composeOverride exec -T db psql -U expenses_user -d expense_task5b_benchmark -Atc "SELECT current_database(); SELECT count(*) FROM information_schema.tables WHERE table_schema NOT IN ('pg_catalog','information_schema');"
$migrationSql = Get-Content -LiteralPath scripts/migrations/postgresql/001_schema_indexes.sql -Raw
$migrationSql | docker compose -p expense-task5b -f docker-compose.yml -f $composeOverride exec -T db psql -U expenses_user -d expense_task5b_benchmark -v ON_ERROR_STOP=1
```

The loader reads the existing synthetic claims JSON and history CSV to load the benchmark tables. It does not use SQLite, labels, or split manifests. Set the backend and URL in the current PowerShell session; replace the password placeholder with the local Compose password without committing it:

```powershell
$env:DATABASE_BACKEND = "postgresql"
$env:DATABASE_URL = "postgresql://expenses_user:<local-compose-password>@127.0.0.1:55432/expense_task5b_benchmark"
python scripts/load_postgres_benchmark.py --confirm-target expense_task5b_benchmark
```

The application uses read-only PostgreSQL transactions. Use the same environment variables before starting `uvicorn`. The loader refuses any other database name and refuses repeat loads unless its explicit reset option is used. Do not reset unless the target database is the disposable benchmark database.

Run the PostgreSQL performance comparison against that exact target:

```powershell
python scripts/db_performance_postgres.py --confirm-target expense_task5b_benchmark
```

The benchmark copies the public benchmark tables into two temporary schemas, applies the PostgreSQL migration only to the after-index schema, and removes both schemas after the run. Each measured statement is a read-only `SELECT` under `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)`. Timing uses five warm-ups followed by nine samples of ten executions; results are machine-dependent.

The live verification run used Docker Engine 28.3.2 and PostgreSQL 16 with 100 claims and 50,000 history records. All claim IDs and history IDs were unique, with two null claim purposes; amounts retained two-decimal `NUMERIC` scale. Live checks covered the original and later duplicate, historical invoice matching, blank keys, invalid dates, meal aggregation from history and same-day claims, matching-invoice and current-claim exclusion, employee totals, employee/category totals, and the API path. Public employee aggregation returned 50,100 transactions and matched the exact `NUMERIC` database sum. A protected SQLite comparison was not performed; equivalent synthetic edge cases were compared against an in-memory SQLite fixture.

Verification results: the PostgreSQL-focused and live integration test command passed 65 tests. The complete suite with PostgreSQL environment variables unset passed 148 tests with two opt-in integration tests skipped. Both runs had one existing Starlette deprecation warning.

Observed PostgreSQL benchmark medians from one local run:

| Query | Before | After | Median change | Index selected after |
| --- | ---: | ---: | ---: | --- |
| Historical duplicate lookup | 0.9108 ms | 0.8712 ms | -4.3% | `idx_history_vendor_invoice_norm` |
| Claim-batch duplicate lookup | 2.0616 ms | 1.4104 ms | -31.6% | None; sequential scan remained |
| Combined daily meal aggregation | 9.0045 ms | 1.0876 ms | -87.9% | `idx_history_employee_expense_date_category_norm` for history; claims remained a sequential scan |
| Employee totals | 21.8499 ms | 18.3927 ms | -15.8% | None; sequential scans remained |
| Employee/category totals | 26.3259 ms | 26.1040 ms | -0.8% | None; sequential scans remained |

These are observations from one machine-dependent run, not guaranteed improvements. Lower medians do not establish an index benefit where PostgreSQL selected no index. The benchmark reported planning/execution times, shared buffer hits/reads, actual row counts, estimates, and scan types. The after-index schema selected an index for the historical lookup and the history side of the daily meal query; it did not select an index for the batch lookup or either employee-wide aggregation.

Stop only the dedicated Compose project and remove its disposable volume when finished. Do not use a different project name or run this command against another project:

```powershell
docker compose -p expense-task5b -f docker-compose.yml -f $composeOverride down --volumes
Remove-Item -LiteralPath $composeOverride
```

The documented runtime run completed this cleanup and verified that its container, network, and volume were gone. Other Docker projects were left untouched.

## Tests and evaluation

```powershell
pytest -q
python scripts/dataset_audit.py
```

Tests use synthetic/in-memory SQLite fixtures and do not write to the dataset database. `claims.json` contains no decision labels, so model metrics cannot be calculated from the provided data. To evaluate a separately labeled development or final set, provide CSV or JSON rows containing `ground_truth` and `predicted` columns/keys:

```powershell
python scripts/evaluate.py path\to\labeled_dev.csv
```

This reports accuracy, per-class precision/recall/F1, confusion matrix, and errors. Keep any sealed evaluation labels separate and do not use them for rule tuning.
