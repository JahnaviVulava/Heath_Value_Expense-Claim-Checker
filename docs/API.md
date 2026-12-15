# API

Interactive OpenAPI documentation is available at `/docs` when the API is running.

| Method/path | Access | Behavior |
|---|---|---|
| `GET /health` | Public | Process reachability only; does not check database health. |
| `GET /version` | Public | App version, available Git SHA, configured Ollama and embedding model identifiers, AI enabled flag. SHA is `null` when Git metadata is unavailable. |
| `POST /claims/check` | Local/development/test only | Legacy nonpersistent B0–B8 benchmark evaluation. Returns 404 in staging/production. |
| `POST /auth/login` | When `AUTH_ENABLED=true` | Generic credential verification; sets HttpOnly session and readable CSRF cookies. |
| `POST /auth/activate` | When `AUTH_ENABLED=true` | Consumes a one-use operator-issued activation token and sets the password. |
| `GET /auth/me` | Authenticated | Returns server-derived user/membership and current database roles. |
| `POST /auth/logout` | Authenticated, CSRF/origin checked | Revokes the current session and clears matching cookies. |
| `POST /claims` | Authenticated EMPLOYEE role, CSRF checked | Evaluates B0–B8 plus operational B9–B11, then atomically stores claim, receipt, and immutable result. |
| `GET /claims` | Authenticated reader | Lists claims within the current company; employee rows are owner-scoped. |
| `GET /claims/{claim_id}` | Authenticated reader | Company-scoped detail; employees see their own records. |
| `GET /claims/{claim_id}/ai-explanation` | Authenticated reader | Advisory RAG/LLM explanation for a saved result; cannot change its decision. |
| `/admin/employees`, `/admin/memberships` | Authenticated company admin; mutations require CSRF | Company-scoped directory and restricted EMPLOYEE/FINANCE role operations. No API grants ADMIN. |

Claim input rejects unknown fields. The authenticated submission endpoint accepts `bill_text`, optional receipt metadata, and operational `manager_approval_reference`/`train_class`; it never accepts a path. User/company/employee identity is derived from session and membership, not trusted from the browser. Monetary amounts accept at most two decimal places and persist as integer paise. Errors are sanitized and do not include database credentials.

No finance review, payment, approval-verification, or dashboard-statistics endpoint exists. Manager approval references are metadata and are not validated against a manager approval service.
