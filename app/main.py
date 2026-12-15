import sqlite3
import hmac
import re
import subprocess
from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from app.config import (
    APP_DATABASE_BACKEND, APP_ENV, AUTH_ALLOWED_ORIGINS, AUTH_COOKIE_NAME, AUTH_COOKIE_SAMESITE,
    AUTH_COOKIE_SECURE, AUTH_CSRF_HEADER_NAME, AUTH_ENABLED, AI_EXPLANATIONS_ENABLED,
    OLLAMA_MODEL, RAG_EMBEDDING_MODEL, ROOT,
    AUTH_SESSION_ABSOLUTE_HOURS, CORS_ORIGINS,
)
from app.schemas import (
    AccountActivationInput, AccountActivationResponse, AuthMeResponse, ClaimInput, LoginInput, LoginResponse,
    PersistentClaimInput, PersistentClaimResult, AuthenticatedClaimInput,
    ClaimListItem, ClaimDetailResponse, ClaimAIExplanationResponse, AdminEmployeeCreateInput,
    AdminEmployeeUpdateInput, AdminEmployeeView, AdminMembershipView,
)
from app.service import evaluate_claim
from app.claim_repository import CompanyNotFound, IdempotencyConflict, SubmissionAuthorizationFailed
from app.claim_submission import submit_claim
from app import auth_repository
from app.account_provisioning import activate_account
from app.auth_service import AuthenticationFailed, LoginThrottled, authenticate
from app.session_service import (
    revoke_session, validate_csrf_token, validate_session,
)
from app import authorization, admin_repository, claim_repository
from app.operational_db import operational_connection
from app.rag.explanation import explain_claim
from app.admin_repository import AdminAccessDenied, AdminConflict, AdminResourceNotFound

try:
    import psycopg
    POSTGRES_DATABASE_ERRORS = (psycopg.Error,)
except ImportError:
    # Keep the SQLite-only application importable without the optional driver.
    POSTGRES_DATABASE_ERRORS = ()

app = FastAPI(title="Expense Claim Checker", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(CORS_ORIGINS),
    # Origin configuration rejects the wildcard, so credentialed cookie CORS
    # remains constrained to exact configured frontend origins.
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", AUTH_CSRF_HEADER_NAME],
)


@app.exception_handler(RequestValidationError)
async def sanitize_auth_validation_errors(request: Request, exc: RequestValidationError):
    """Avoid reflecting login secrets while preserving other route behavior."""
    if request.url.path not in {"/auth/login", "/auth/activate"}:
        return await request_validation_exception_handler(request, exc)

    messages = {
        "missing": "Field is required.",
        "string_type": "Value must be text.",
        "too_long": "Value exceeds the maximum allowed length.",
        "too_short": "Value is shorter than the minimum allowed length.",
        "extra_forbidden": "Unexpected field.",
        "json_invalid": "Request body is malformed.",
    }
    detail = []
    for error in exc.errors():
        location = error.get("loc", ())
        field = location[1] if len(location) > 1 and location[1] in {
            "email", "password", "activation_token"
        } else "request"
        error_type = error.get("type", "")
        detail.append({
            "loc": ["body", field],
            "msg": messages.get(error_type, "Invalid login request."),
            "type": error_type if error_type in messages else "value_error",
        })
    return JSONResponse(status_code=422, content={"detail": detail})

CSRF_COOKIE_NAME = f"{AUTH_COOKIE_NAME}_csrf"
AUTH_FAILURE_DETAIL = "Authentication failed."


def _require_auth_enabled() -> None:
    if not AUTH_ENABLED:
        raise HTTPException(status_code=404, detail="Not found.")


def _require_allowed_auth_origin(request: Request, *, allow_missing: bool = False) -> None:
    origin = request.headers.get("origin")
    if origin is None and allow_missing:
        return
    if origin is None or origin not in AUTH_ALLOWED_ORIGINS:
        raise HTTPException(status_code=403, detail="Request origin is not allowed.")


def _set_auth_cookies(response: Response, session_token: str, csrf_token: str) -> None:
    max_age = AUTH_SESSION_ABSOLUTE_HOURS * 60 * 60
    common = {
        "max_age": max_age,
        "secure": AUTH_COOKIE_SECURE,
        "samesite": AUTH_COOKIE_SAMESITE,
        "path": "/",
    }
    response.set_cookie(
        key=AUTH_COOKIE_NAME, value=session_token, httponly=True, **common,
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME, value=csrf_token, httponly=False, **common,
    )


def _clear_auth_cookies(response: Response) -> None:
    common = {
        "path": "/",
        "secure": AUTH_COOKIE_SECURE,
        "samesite": AUTH_COOKIE_SAMESITE,
    }
    response.delete_cookie(key=AUTH_COOKIE_NAME, httponly=True, **common)
    response.delete_cookie(key=CSRF_COOKIE_NAME, httponly=False, **common)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/version")
def version():
    commit = None
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
            text=True, timeout=1, check=True,
        )
        candidate = result.stdout.strip()
        if re.fullmatch(r"[0-9a-f]{40}", candidate):
            commit = candidate
    except (OSError, subprocess.SubprocessError):
        # Source archives and deployments without .git legitimately have no SHA.
        pass
    return {
        "app_version": app.version,
        "git_commit_sha": commit,
        "model_identifier": OLLAMA_MODEL,
        "embedding_model_identifier": RAG_EMBEDDING_MODEL,
        "ai_explanations_enabled": AI_EXPLANATIONS_ENABLED,
        "model_version": "deterministic-policy-v1",
    }


@app.post("/auth/login", response_model=LoginResponse)
def auth_login(payload: LoginInput, request: Request, response: Response):
    _require_auth_enabled()
    _require_allowed_auth_origin(request)
    source = request.client.host if request.client is not None else "unknown-source"
    try:
        issued = authenticate(payload.email, payload.password.get_secret_value(), source)
    except LoginThrottled:
        raise HTTPException(status_code=429, detail=AUTH_FAILURE_DETAIL) from None
    except AuthenticationFailed:
        raise HTTPException(status_code=401, detail=AUTH_FAILURE_DETAIL) from None
    except (sqlite3.Error, OSError, RuntimeError):
        raise HTTPException(status_code=503, detail="Authentication service unavailable.") from None
    except POSTGRES_DATABASE_ERRORS:
        raise HTTPException(status_code=503, detail="Authentication service unavailable.") from None

    _set_auth_cookies(response, issued.session_token, issued.csrf_token)
    return LoginResponse()


@app.post("/auth/activate", response_model=AccountActivationResponse)
def auth_activate(payload: AccountActivationInput, request: Request):
    _require_auth_enabled()
    _require_allowed_auth_origin(request)
    try:
        activated = activate_account(
            payload.activation_token.get_secret_value(), payload.password.get_secret_value()
        )
    except ValueError:
        raise HTTPException(status_code=422, detail="Password does not meet setup requirements.") from None
    except (sqlite3.Error, OSError, RuntimeError):
        raise HTTPException(status_code=503, detail="Account activation service unavailable.") from None
    except POSTGRES_DATABASE_ERRORS:
        raise HTTPException(status_code=503, detail="Account activation service unavailable.") from None
    if not activated:
        raise HTTPException(status_code=400, detail="Activation failed.")
    return AccountActivationResponse()


@app.get("/auth/me", response_model=AuthMeResponse)
def auth_me(request: Request):
    _require_auth_enabled()
    _require_allowed_auth_origin(request, allow_missing=True)
    raw_token = request.cookies.get(AUTH_COOKIE_NAME)
    if not raw_token:
        raise HTTPException(status_code=401, detail=AUTH_FAILURE_DETAIL)
    try:
        context = validate_session(raw_token)
        if context is None:
            raise HTTPException(status_code=401, detail=AUTH_FAILURE_DETAIL)
        profile = auth_repository.current_user_profile(context)
        if profile is None:
            raise HTTPException(status_code=401, detail=AUTH_FAILURE_DETAIL)
        return profile
    except HTTPException:
        raise
    except (sqlite3.Error, OSError, RuntimeError):
        raise HTTPException(status_code=503, detail="Authentication service unavailable.") from None
    except POSTGRES_DATABASE_ERRORS:
        raise HTTPException(status_code=503, detail="Authentication service unavailable.") from None


@app.get("/claims", response_model=list[ClaimListItem])
def list_claims_endpoint(request: Request, limit: int = 50, offset: int = 0):
    principal = authorization.require_reader(request)
    if not 1 <= limit <= 100 or offset < 0:
        raise HTTPException(422, "Invalid pagination values.")
    employee_scope = principal.employee_id if not principal.roles.intersection({"FINANCE", "ADMIN"}) else None
    try:
        return claim_repository.list_claims(principal.company_id, employee_scope, limit, offset)
    except Exception:
        raise HTTPException(503, "Claim service unavailable.") from None


@app.get("/claims/{claim_id}", response_model=ClaimDetailResponse)
def get_claim_endpoint(claim_id: str, request: Request):
    principal = authorization.require_reader(request)
    employee_scope = principal.employee_id if not principal.roles.intersection({"FINANCE", "ADMIN"}) else None
    try:
        result = claim_repository.get_claim(principal.company_id, claim_id, employee_scope)
    except Exception:
        raise HTTPException(503, "Claim service unavailable.") from None
    if result is None:
        raise HTTPException(404, "Claim not found.")
    return result


@app.get("/claims/{claim_id}/ai-explanation", response_model=ClaimAIExplanationResponse)
def get_claim_ai_explanation_endpoint(claim_id: str, request: Request):
    """Explain an already saved decision; this read path never evaluates or persists a claim."""
    principal = authorization.require_reader(request)
    employee_scope = principal.employee_id if not principal.roles.intersection({"FINANCE", "ADMIN"}) else None
    try:
        saved_claim = claim_repository.get_claim(principal.company_id, claim_id, employee_scope)
    except Exception:
        raise HTTPException(503, "Claim service unavailable.") from None
    if saved_claim is None:
        raise HTTPException(404, "Claim not found.")
    try:
        with operational_connection() as connection:
            return explain_claim(connection, backend=APP_DATABASE_BACKEND,
                                 company_id=principal.company_id, claim=saved_claim)
    except Exception:
        # AI is optional; a transient retrieval failure does not mutate the saved decision.
        return {
            "deterministic_decision": saved_claim["decision"],
            "deterministic_explanation": saved_claim["explanation"],
            "ai_status": "unavailable", "ai_generated": False,
            "plain_language_explanation": "AI explanation is unavailable. The saved deterministic result remains authoritative.",
            "detected_issues": saved_claim.get("detected_issues") or [],
            "applicable_sections": [], "findings": [],
            "missing_information": saved_claim.get("detected_issues") if saved_claim["decision"] == "NEEDS_INFO" else [],
            "corrective_actions": [], "advisory_observations": [], "sources": [],
        }


@app.get("/admin/employees", response_model=list[AdminEmployeeView])
def admin_list_employees(request: Request):
    principal = authorization.require_admin(request)
    try: return admin_repository.list_employees(principal)
    except AdminAccessDenied: raise HTTPException(403, "Insufficient permissions.") from None
    except Exception: raise HTTPException(503, "Administration service unavailable.") from None


@app.post("/admin/employees", response_model=AdminEmployeeView, status_code=201)
def admin_create_employee(payload: AdminEmployeeCreateInput, request: Request):
    principal = authorization.require_admin(request)
    authorization.require_csrf(request, principal)
    try:
        return admin_repository.create_employee(principal, payload.employee_id, payload.department_id, payload.grade)
    except AdminResourceNotFound: raise HTTPException(404, "Company resource not found.") from None
    except AdminConflict: raise HTTPException(409, "Employee already exists or conflicts with company data.") from None
    except AdminAccessDenied: raise HTTPException(403, "Insufficient permissions.") from None
    except Exception: raise HTTPException(503, "Administration service unavailable.") from None


@app.patch("/admin/employees/{employee_id}", response_model=AdminEmployeeView)
def admin_update_employee(employee_id: str, payload: AdminEmployeeUpdateInput, request: Request):
    principal = authorization.require_admin(request)
    authorization.require_csrf(request, principal)
    try: return admin_repository.update_employee(principal, employee_id, payload.department_id, payload.grade)
    except AdminResourceNotFound: raise HTTPException(404, "Company resource not found.") from None
    except AdminAccessDenied: raise HTTPException(403, "Insufficient permissions.") from None
    except Exception: raise HTTPException(503, "Administration service unavailable.") from None


@app.get("/admin/memberships", response_model=list[AdminMembershipView])
def admin_list_memberships(request: Request):
    principal = authorization.require_membership_admin(request)
    try: return admin_repository.list_memberships(principal)
    except AdminAccessDenied: raise HTTPException(403, "Insufficient permissions.") from None
    except Exception: raise HTTPException(503, "Administration service unavailable.") from None


@app.put("/admin/memberships/{membership_id}/roles/{role}")
def admin_assign_role(membership_id: str, role: str, request: Request):
    principal = authorization.require_membership_admin(request)
    authorization.require_csrf(request, principal)
    if role not in {"EMPLOYEE", "FINANCE"}: raise HTTPException(403, "Administrator role changes are prohibited.")
    try: return {"membership_id": membership_id, "roles": admin_repository.change_role(principal, membership_id, role, assign=True)}
    except AdminResourceNotFound: raise HTTPException(404, "Membership not found.") from None
    except ValueError as exc: raise HTTPException(422, str(exc)) from None
    except Exception: raise HTTPException(503, "Administration service unavailable.") from None


@app.delete("/admin/memberships/{membership_id}/roles/{role}")
def admin_revoke_role(membership_id: str, role: str, request: Request):
    principal = authorization.require_membership_admin(request)
    authorization.require_csrf(request, principal)
    if role not in {"EMPLOYEE", "FINANCE"}: raise HTTPException(403, "Administrator role changes are prohibited.")
    try: return {"membership_id": membership_id, "roles": admin_repository.change_role(principal, membership_id, role, assign=False)}
    except AdminResourceNotFound: raise HTTPException(404, "Membership not found.") from None
    except ValueError as exc: raise HTTPException(422, str(exc)) from None
    except Exception: raise HTTPException(503, "Administration service unavailable.") from None
@app.post("/auth/logout", status_code=204)
def auth_logout(request: Request, response: Response):
    _require_auth_enabled()
    _require_allowed_auth_origin(request)
    response.status_code = 204
    raw_token = request.cookies.get(AUTH_COOKIE_NAME)
    if not raw_token:
        _clear_auth_cookies(response)
        return response

    try:
        context = validate_session(raw_token)
        if context is None:
            # Idempotent no-op for a stale cookie, while expiring it client-side.
            _clear_auth_cookies(response)
            return response
        csrf_header = request.headers.get(AUTH_CSRF_HEADER_NAME)
        csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME)
        csrf_matches = (
            isinstance(csrf_header, str)
            and isinstance(csrf_cookie, str)
            and hmac.compare_digest(csrf_header, csrf_cookie)
            and validate_csrf_token(context, csrf_header)
        )
        if not csrf_matches:
            raise HTTPException(status_code=403, detail="CSRF validation failed.")
        revoke_session(raw_token)
        _clear_auth_cookies(response)
        return response
    except HTTPException:
        raise
    except (sqlite3.Error, OSError, RuntimeError):
        raise HTTPException(status_code=503, detail="Authentication service unavailable.") from None
    except POSTGRES_DATABASE_ERRORS:
        raise HTTPException(status_code=503, detail="Authentication service unavailable.") from None


@app.post("/claims/check")
def check_claim_endpoint(claim: ClaimInput):
    # The legacy evaluator remains usable in local development and testing, but
    # it has no authorization layer and must not be exposed in production.
    if APP_ENV not in {"local", "development", "test"}:
        raise HTTPException(status_code=404, detail="Not found.")
    try:
        return evaluate_claim(claim.model_dump(mode="json"))
    except (sqlite3.Error, OSError):
        # Do not expose local paths, SQL details, or driver diagnostics.
        raise HTTPException(status_code=503, detail="Expense data service unavailable.") from None
    except POSTGRES_DATABASE_ERRORS:
        raise HTTPException(status_code=503, detail="Expense data service unavailable.") from None


@app.post("/claims", response_model=PersistentClaimResult)
def submit_claim_endpoint(
    claim: AuthenticatedClaimInput,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    principal = authorization.require_employee(request)
    authorization.require_csrf(request, principal)
    if claim.company_id is not None and claim.company_id != principal.company_id:
        raise HTTPException(403, "Claim identity does not match the authenticated membership.")
    if claim.employee_id is not None and claim.employee_id != principal.employee_id:
        raise HTTPException(403, "Claim identity does not match the authenticated membership.")
    if idempotency_key is not None:
        idempotency_key = idempotency_key.strip()
        if not idempotency_key or len(idempotency_key) > 128:
            raise HTTPException(status_code=422, detail="Idempotency-Key must contain 1 to 128 characters.")
    try:
        grade = claim_repository.get_employee_grade(principal.company_id, principal.employee_id)
        if grade is None:
            raise HTTPException(403, "Authenticated employee is not provisioned.")
        data = claim.model_dump(mode="json")
        data["company_id"] = principal.company_id
        data["employee_id"] = principal.employee_id
        data["employee_grade"] = grade
        return submit_claim(data, idempotency_key, auth_context=principal.context)
    except CompanyNotFound:
        raise HTTPException(status_code=404, detail="Company is not provisioned in operational storage.") from None
    except IdempotencyConflict:
        raise HTTPException(status_code=409, detail="Submission key was already used for different claim data.") from None
    except SubmissionAuthorizationFailed:
        raise HTTPException(status_code=403, detail="Authenticated employee is no longer authorized to submit claims.") from None
    except HTTPException:
        raise
    except (sqlite3.Error, OSError, RuntimeError):
        raise HTTPException(status_code=503, detail="Operational claim service unavailable.") from None
    except POSTGRES_DATABASE_ERRORS:
        raise HTTPException(status_code=503, detail="Operational claim service unavailable.") from None
