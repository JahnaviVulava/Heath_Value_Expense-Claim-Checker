# Architecture

## Runtime boundary

The application has two data planes. The benchmark evaluator (`app/db.py`, `app/service.py`, `app/postgres_queries.py`) uses the seeded claims/history schema and read-only connections. The operational application (`app/operational_db.py`, `app/claim_repository.py`, `app/auth_repository.py`) uses a separate `APP_DATABASE_*` configuration and `app_*` tables. Operational PostgreSQL connections verify the connected database identity and refuse the protected benchmark database. Startup does not apply migrations.

Authenticated requests pass through session validation and centralized authorization in `app/authorization.py`. Claim submission uses the server-derived company, employee, and current grade, computes the deterministic result, then persists claim, receipt, immutable decision, and audit-relevant state transactionally. The original B0–B8 rules remain the benchmark decision engine. Operational submissions additionally apply B9–B11.

RAG is a separate, optional read path. `scripts/manage_policy_documents.py` ingests company-scoped policy documents; `app/rag/store.py` retrieves only that company's chunks. `GET /claims/{claim_id}/ai-explanation` reads a saved result and never evaluates or mutates it. Ollama is configured as a local service; the model output is validated and displayed as advisory text only.

## Frontend

`frontend/` is a single React/Vite/TypeScript application. Authenticated pages derive identity and roles from `/auth/me`; the API client sends cookies and CSRF headers. Receipt images are OCR-processed in the browser. The service receives reviewed text, not filesystem paths or image files.

## Operational additions B9–B11

- **B9 Weekend manager approval:** an expense dated Saturday or Sunday requires a nonblank manager approval reference; otherwise it is `NEEDS_INFO`.
- **B10 Submission window:** a claim submitted more than 30 calendar days after its bill date is `NEEDS_INFO`. Submission date comes from the server in UTC, never from the client. Existing `created_at` records the submission timestamp.
- **B11 Train class eligibility:** classes `SL`, `CC`, and `3A` are within the defined allowance for `standard` and `senior`; `2A` and `EC` are defined for `senior`; `1A` or a class above the employee grade's allowance requires a manager approval reference. Unknown grade/class combinations require additional information. This synthetic table is an implementation assumption for the kickoff, not an employer policy.

B9–B11 produce `NEEDS_INFO` and cannot override an existing B6–B8 rejection. They apply only to authenticated operational submissions; benchmark labeling and the legacy `/claims/check` evaluator remain B0–B8.

## Verification status

SQLite operational migrations are exercised on temporary databases. Operational PostgreSQL migrations 001–007 were applied to a separate fresh `expense_app_local_dev` database in an earlier task. This task independently applied the benchmark migration and loaded only newly generated records into a fresh `expense_task5b_benchmark` database; it verified 100 claims and 50,000 history rows. PostgreSQL query plans are stored under `docs/query_plans/`. Ollama and embedding model execution require explicit local installation and were not live-verified. See [runbook](runbook.md) and [limitations](limitations.md).
