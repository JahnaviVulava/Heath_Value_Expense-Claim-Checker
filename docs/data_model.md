# Data model

## Benchmark schema

The read-only benchmark database contains `claims` and `expense_history`; it is separate from all application persistence. Its migration is `scripts/migrations/001_query_indexes.sql` for SQLite and `scripts/migrations/postgresql/001_schema_indexes.sql` for PostgreSQL.

## Operational schema

Operational migrations live under `scripts/migrations/operational/{sqlite,postgresql}` and are applied only with `scripts/migrate_operational.py`.

| Table | Purpose |
|---|---|
| `app_companies`, `app_departments`, `app_employees` | Tenant and employee directory. |
| `app_claims` | One row per submitted claim, with company/employee scope, request hash, workflow state, category, exact `amount_paise`, and timestamps. |
| `app_claim_decisions` | One immutable original policy result per claim. |
| `app_receipts` | Reviewed text and receipt metadata, separate from the decision. |
| `app_users`, `app_user_memberships`, `app_membership_roles` | Authentication identity and company-scoped membership/roles. |
| `app_sessions`, `app_login_attempts`, `app_password_setup_tokens`, `app_admin_bootstrap` | Hashed session/CSRF tokens, throttling, one-use activation, and bootstrap guard. |
| `app_audit_events` | Account and administration audit events; no credentials or raw tokens. |
| `app_policy_documents`, `app_policy_chunks` | Company-scoped source metadata, chunks, and model-versioned vectors. |

Migration 007 adds nullable `manager_approval_reference` and `train_class` to `app_claims`. The existing `created_at` field is the server timestamp used by B10; old rows remain readable and nullable new fields do not invalidate them. Currency is stored as integer paise in operational claims. PostgreSQL uses `BIGINT`; SQLite uses `INTEGER`.

SQLite and PostgreSQL column types differ where required by their dialects (`TEXT` ISO dates versus `DATE`, timestamp storage, and byte array/BLOB vectors). SQL dialects are isolated in the database and query modules. Runtime equivalence still requires live PostgreSQL testing.
