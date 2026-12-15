# Track A — Expense Claim Checker

A deterministic FastAPI and browser application that checks submitted expense claims against bill text and available expense records using transparent rules. SQLite remains the local default; PostgreSQL is explicitly optional. The policy is a synthetic benchmark, not official company policy.

## Architecture

- `app/schemas.py`: strict request validation (invalid bodies receive HTTP 422).
- `app/service.py`: bill loading/parsing, backend-specific duplicate/daily spend queries, orchestration.
- `app/policy.py`: decision rules and human-readable rule references.
- `app/db.py`: read-only benchmark SQLite and PostgreSQL connections.
- `app/operational_db.py`: separate operational SQLite/PostgreSQL storage for authenticated application records; migrations are explicit.
- `frontend/`: responsive React/Vite interface, browser-based OCR, cookie-authenticated API client, and membership-scoped browser-local history/profile photo.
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

The frontend supports TXT, JPG, JPEG and PNG receipts. TXT content is read locally. Image OCR runs in the browser with Tesseract.js; the image is not sent to the API, but reviewed `bill_text` is submitted to authenticated `POST /claims`. The API does not receive a client filesystem path. Tesseract.js downloads its worker and English language data in the browser, so OCR requires browser internet access. OCR is only text extraction and does not make claim decisions.

The operational API persists authenticated claims and their original policy decisions when enabled and configured. The frontend also keeps a minimal browser-local history summary scoped by the server-issued membership ID; it never stores bill text or authentication tokens in this history. Browser history and profile photos do not sync between browsers. The dashboard uses only the current employee's local history; persistent server-backed dashboard statistics are not available. Avoid shared browsers for sensitive work and sign out when finished.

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

Open `http://127.0.0.1:8000/docs`. Endpoints include `GET /health`, `GET /version`, the development/test-only `POST /claims/check`, and authenticated routes when enabled. Employee submissions use `POST /claims` after authentication and operational provisioning.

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

The response includes `claim_id`, `decision` (`APPROVE`, `REJECT`, `NEEDS_INFO`), `detected_issues`, `policy_rules`, and `explanation`. The legacy development/test endpoint can accept a `bill_text_path` relative to `data/`; authenticated `POST /claims` rejects paths and accepts reviewed `bill_text` only. No missing bill values are inferred.

## Phase 1 operational claim storage

Operational submissions use a separate database setting and separate `app_*` tables. The supplied benchmark database remains read-only and is not the operational store. The `POST /claims` endpoint persists a submission, its employee-supplied receipt text/metadata, and the original B0–B8 result in one transaction. It requires a provisioned company, employee, and authenticated employee membership. Workflow status (`SUBMITTED`) is stored separately from the immutable policy result.

The route requires `AUTH_ENABLED=true`, a valid server-side employee session, and CSRF validation for submission. Authentication is disabled by default, so the endpoint fails closed until explicitly configured. The authenticated frontend submits claims to `/claims` and preserves browser-local personal history; server-backed history remains a later task.

Configure and migrate the separate operational SQLite database explicitly from PowerShell at the repository root:

```powershell
$env:APP_ENV = "local"
$env:APP_DATABASE_BACKEND = "sqlite"
$env:APP_DATABASE_PATH = "instance/expense_app.sqlite3"
python scripts/migrate_operational.py
```

The migration is never run during API startup. Before calling `POST /claims`, provision the company row and optional department/employee directory using the operator-only CLI below. This phase adds no unauthenticated HTTP provisioning endpoint. The new route evaluates B6 duplicate and B8 daily meal context from prior operational submissions only; benchmark history is deliberately not imported or queried.

After the migration, create an operator-only manifest (keep it outside source control) and provision SQLite from PowerShell:

```powershell
$manifestPath = Join-Path $env:TEMP "expense-company.json"
@'
{
  "company": {"company_id": "acme", "name": "Acme Example"},
  "departments": [{"department_id": "finance", "name": "Finance"}],
  "employees": [{"employee_id": "EMP-001", "department_id": "finance", "grade": "standard"}]
}
'@ | Set-Content -LiteralPath $manifestPath -Encoding utf8
$target = (Resolve-Path -LiteralPath $env:APP_DATABASE_PATH).Path
python scripts/provision_operational.py --manifest $manifestPath --confirm-target $target
```

The CLI validates required fields, duplicate IDs, and department references; it inserts the company and directory in one transaction and refuses an existing company ID. It prints only inserted row counts. For PostgreSQL, set the separate operational URL in the current PowerShell session, then explicitly migrate and provision the same exact database:

```powershell
$env:APP_DATABASE_BACKEND = "postgresql"
$env:APP_DATABASE_URL = "postgresql://app_user:<password>@db-host:5432/expense_app"
python scripts/migrate_operational.py --confirm-target expense_app
python scripts/provision_operational.py --manifest $manifestPath --confirm-target expense_app
```

Operational PostgreSQL connections verify `current_database()` on connect and refuse `expense_task5b_benchmark` and the configured benchmark database name, including when URL host aliases differ.

Operational duplicate handling is sequential: any previously stored same-company vendor/invoice match makes the new submission a B6 duplicate. It does not pretend to recalculate the benchmark's whole-batch earliest-date/claim-ID winner. If the incoming claim would sort before an existing claim under that batch order, the new claim is rejected as a sequential duplicate and both affected records receive a `B6_ORDERING_REVIEW` flag. The prior saved decision and explanation are not rewritten. Review flags are metadata, separate from decisions.

B8 aggregation sums prior submitted operational meal claims for that company, employee, and date. It includes claims whose saved decision is `REJECT` or `NEEDS_INFO`, because this phase has no payment ledger and B8 operates on submitted claim exposure. These amounts are not represented as reimbursed expenses. Payment status and workflow eligibility remain unimplemented and separate from policy decisions.

For PostgreSQL, set `APP_DATABASE_BACKEND=postgresql` and a separate `APP_DATABASE_URL`. Then run `python scripts/migrate_operational.py --confirm-target <exact-database-name>`; the migration runner checks the connected database name before applying DDL. Do not point this operational URL at the benchmark database. `DATABASE_BACKEND`/`DATABASE_URL` continue to configure the existing read-only benchmark query path and are not reused for operational writes.

`POST /claims` accepts claim fields, reviewed `bill_text`, and optional receipt filename/content type. Filesystem paths are rejected; the employee must supply receipt text. `company_id` and `employee_id` may be omitted; if supplied, they must match the authenticated membership. The server derives identity and grade from operational storage. An optional `Idempotency-Key` is supported for trusted clients; the browser uses the documented `claim_id` fallback because the cross-origin API does not permit that custom header. Replaying an identical request returns the original result; reusing a key or claim ID with different data returns HTTP 409. Amounts must have at most two decimal places and are stored as integer paise. The legacy `/claims/check` request model and response behavior are unchanged.

The browser stores only the pending claim ID, scoped to the authenticated membership, so an uncertain submission can be retried after reload. It does not persist the receipt text or authentication data. After reload, re-enter the same claim and receipt to retry; a changed request with a reused ID receives HTTP 409. Use **Reset form** to explicitly abandon the pending attempt and start a new claim ID.

## Phase 2 Task 3: authentication endpoints and sessions

`POST /auth/login`, `GET /auth/me`, and `POST /auth/logout` are available only when `AUTH_ENABLED=true`. They use Argon2id password verification and server-side sessions; login requires exactly one enabled company membership. Employee account provisioning and the single initial administrator bootstrap remain operator-only CLI workflows; there is no public registration or administrator role-grant endpoint. The legacy `/claims/check` endpoint remains limited to local, development, and test environments and returns 404 in staging and production. This guard is independent of `AUTH_ENABLED`; enabling login does not authorize access to `/claims/check`.

The explicit operational migration runner includes `003_auth_schema`, `004_login_attempt_retention`, and `005_account_provisioning` for SQLite and PostgreSQL. Migration 005 links setup tokens to memberships and adds the one-time bootstrap guard. Apply pending migrations manually, after configuring the separate operational database; application startup never runs migrations:

```powershell
$env:APP_ENV = "local"
$env:APP_DATABASE_BACKEND = "sqlite"
$env:APP_DATABASE_PATH = "instance/expense_app.sqlite3"
python scripts/migrate_operational.py
```

For PostgreSQL, configure `APP_DATABASE_BACKEND=postgresql` and `APP_DATABASE_URL`, then pass the exact database name to `--confirm-target`. The migration runner verifies the connected database identity and refuses the benchmark database. It does not create a database or automatically migrate at startup.

After the company directory is provisioned and migration 005 is applied, use the operator CLI. PowerShell examples for SQLite:

```powershell
$target = (Resolve-Path -LiteralPath $env:APP_DATABASE_PATH).Path
python scripts/provision_accounts.py employee --email employee@example.com --company-id acme --employee-id EMP-001 --confirm-target $target
python scripts/provision_accounts.py bootstrap-admin --email admin@example.com --company-id acme --confirm-target $target --authorize "AUTHORIZE INITIAL ADMIN BOOTSTRAP"
```

The CLI prints the raw 72-hour activation token once for out-of-band delivery; do not copy it to logs or tickets. When `AUTH_ENABLED=true`, the recipient sets a password with `POST /auth/activate`. Activation checks that the exact user and membership remain enabled, hashes the password with Argon2id, and consumes the token in the same transaction. No email service is included.

The authentication tables are:

- `app_users`: normalized unique email, optional password hash, enabled state, and account timestamps. Argon2id password hashing, verification, and parameter-upgrade support are implemented; activation tokens are delivered by an operator out of band.
- `app_user_memberships`: company-scoped user membership with an optional employee relationship; a user's membership is unique per company, and an employee can be linked once per company.
- `app_membership_roles`: company-scoped `EMPLOYEE`, `FINANCE`, or `ADMIN` role assignments, unique per membership and role. Company administrators can manage `EMPLOYEE` and `FINANCE` roles; the API cannot grant or revoke `ADMIN`.
- `app_sessions`: membership-bound session records with unique token hashes, CSRF token hashes, idle/absolute expiry, and revocation timestamps. Raw tokens are not stored; login, current-user lookup, logout, CSRF checks, expiry, and revocation are implemented.
- `app_login_attempts`: HMAC-keyed account/source counters; account buckets are scoped to an account and source pair, and source buckets apply across account identifiers. Raw passwords, emails, and source addresses are not stored.
- `app_password_setup_tokens`: one-time activation token hashes linked to the exact membership, with expiry and consumption state.
- `app_admin_bootstrap`: singleton database guard for the initial administrator bootstrap.
- `app_audit_events`: company, actor, target, event type, JSON metadata, and timestamp. Callers must not put passwords, session/CSRF tokens, or receipt contents into metadata.

Configuration is read from process environment variables; the application does not load `.env` files. `AUTH_ENABLED=false`, session limits, cookie settings, CSRF header, exact allowed origins, and the required `AUTH_RATE_LIMIT_KEY` are documented in `.env.example`. Production must explicitly configure a distinct operational database using `APP_DATABASE_BACKEND=postgresql` and `APP_DATABASE_URL`, apply operational migrations manually, provision the company and accounts, set `AUTH_ENABLED=true`, and provide a unique random rate-limit HMAC key of at least 32 bytes. Keep these values in deployment environment settings; never commit credentials. The operational URL must not be the benchmark `DATABASE_URL`. Production requires secure cookies and the `__Host-` cookie prefix. Exact HTTPS origins must appear in both `CORS_ORIGINS` and `AUTH_ALLOWED_ORIGINS`; wildcards are rejected. The frontend build defaults to the production cookie name `__Host-expense_session` and CSRF header `X-CSRF-Token`; only set `VITE_AUTH_COOKIE_NAME` or `VITE_AUTH_CSRF_HEADER_NAME` when matching a deliberate backend override. Behind a reverse proxy, configure trusted-proxy handling so `request.client.host` is verified; the app does not trust arbitrary `X-Forwarded-For`. Finance and Admin currently see only Dashboard and About; no finance review, payment, or Admin management UI exists. Backend authorization remains authoritative.

## Phase 2 Task 5: role-based access and claim access

When `AUTH_ENABLED=true`, `POST /claims` requires an authenticated `EMPLOYEE` membership and CSRF validation. The server derives company, employee, and grade from that membership and operational employee record; conflicting client identity fields are rejected. `GET /claims` and `GET /claims/{claim_id}` are company scoped. Employees see their own claims, while `FINANCE` and `ADMIN` memberships can read claims for their company. Cross-company and employee-owned detail misses return the same 404 response. `POST /claims/check` remains development/test-only and continues to use the read-only benchmark evaluator.

Company administrators can use `GET/POST /admin/employees`, `PATCH /admin/employees/{employee_id}`, and `GET /admin/memberships`. They can assign or revoke only `EMPLOYEE` and `FINANCE` using the role routes. Every mutating route requires CSRF validation and records an audit event. Administrators cannot alter an administrator membership or grant/revoke `ADMIN`. Finance review endpoints are not provided because this application has no separate finance review workflow yet. The original B0–B8 decision remains unchanged and is distinct from workflow/payment states.

## Policy and limitations

The starter provides illustrative limits only: meals 1,200/day, hotels 5,000/claim, and cabs 1,500/claim. They are not official company policy and must be confirmed before operational use. Required fields, supported categories, duplicate invoices, business purpose, bill consistency, and available travel dates are checked with rule IDs in each response. A duplicate invoice or configured limit violation is `REJECT`; missing or inconsistent information is `NEEDS_INFO`.

Duplicate-key normalization trims ASCII whitespace and folds ASCII `A`–`Z` to lowercase consistently across the current Python, SQLite, and PostgreSQL paths. Full Unicode case-folding equivalence is outside the benchmark's scope; the synthetic benchmark identifiers are ASCII, and non-ASCII case behavior is not guaranteed to match across database backends.

The legacy `/claims/check` endpoint compares historical invoices and meal totals against the read-only benchmark store and does not persist decisions. It is available only in local, development, and test environments; staging and production receive 404. Authenticated `POST /claims` persists submissions separately in the operational `app_*` schema and uses only prior operational claims for its B6/B8 context. Bill extraction supports the supplied `LABEL: value` plain text format; PDFs, OCR on the backend, currency conversion, manager approvals, per-grade policies, and official policy confirmation are outside this implementation.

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

## Phase 3: optional policy RAG and local explanations

The deterministic B0–B8 result remains authoritative. Company policy documents can be managed by an operator CLI and retrieved within the authenticated company's scope. Optional local AI explanations are read after a saved claim and cannot change or block its decision. The feature is disabled by default and requires explicit optional dependencies, local embedding weights, and Ollama setup. See [the policy RAG guide](docs/policy_rag.md) for migrations, company-scoped ingestion, configuration, security boundaries, and the synthetic-only retrieval evaluation command.
