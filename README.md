# Track A — Expense Claim Checker

A local, deterministic FastAPI application that compares employee claim fields with a plain text bill, applies explainable practice rules, and checks the supplied SQLite history using SQL. It does not call paid services.

## Architecture

- `app/schemas.py`: strict request validation (invalid bodies receive HTTP 422).
- `app/service.py`: bill loading/parsing, SQLite duplicate/daily spend queries, orchestration.
- `app/policy.py`: decision rules and human-readable rule references.
- `app/db.py`: read-only SQLite connections. There is no API startup migration or write path.
- `scripts/`: read-only data audit, disposable-copy query-plan measurement, optional labeled evaluation.

## Setup (Windows PowerShell)

Run these commands from the project directory (the folder containing `app`):

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
uvicorn app.main:app --reload
```

The checked-in SQLite database is the default. `DATABASE_PATH` in `.env` can point to another existing SQLite database. Do not run `scripts/generate_data.py` or `scripts/load_data.py` against the supplied files; those starter scripts create/replace data and are intentionally not part of the normal setup.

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

Historical duplicate checks compare vendor (case-insensitive) and invoice. Daily meal aggregation uses history rows for employee and date. The submitted API decision is not persisted: the supplied database and its records remain read-only. Consequently, a submission does not become part of later aggregates. Bill extraction supports the supplied `LABEL: value` plain text format only; PDFs, OCR, currency conversion, manager approvals, per-grade policies, and official policy confirmation are outside this implementation.

## Data and SQL

See [DATA.md](DATA.md) and the read-only [dataset audit](docs/dataset_audit.md). The database already contains claims and expense history. The app uses parameterized SQL `SELECT` statements for duplicate invoices and daily meal totals; it does not import the CSV at request time. Existing indexes include employee/date and vendor/invoice. The benchmark also groups history and claim rows by employee, with optional employee/category totals and transaction counts. SQLite query plans and timings can be reproduced on a temporary database copy:

```powershell
python scripts/db_performance.py
```

The script benchmarks the normalized duplicate lookup, combined history-and-claims meal aggregation, and employee aggregation. The batch duplicate benchmark measures the SQL lookup only; it does not include the service's Python date validation or duplicate tie-breaking. Employee/category aggregation groups by the stored raw category value, so different casing or surrounding whitespace produces separate groups. It records `EXPLAIN QUERY PLAN` before and after applying `scripts/migrations/001_query_indexes.sql` only to a disposable database copy. Timing includes five warm-ups and nine samples of ten executions; the report shows median and sample range. The temporary copy is deleted on exit, and the migration is never run against the protected database.

In one recorded run, the historical duplicate lookup had a 99.4% lower median time after indexing; the batch duplicate lookup had a 9.9% higher median; combined daily meals was effectively unchanged (+0.5%); employee totals had a 3.4% higher median; and employee/category totals had a 6.8% lower median. These are results from one machine-dependent run, not guaranteed performance improvements. No PostgreSQL migration is included; the checked-in Docker Compose service is optional scaffold only.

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
