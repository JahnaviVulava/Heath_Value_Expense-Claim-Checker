"""Central, deny-by-default authorization for operational routes."""
from dataclasses import dataclass
from enum import StrEnum
import hmac

from fastapi import HTTPException, Request

from app import auth_repository
from app.config import AUTH_ALLOWED_ORIGINS, AUTH_COOKIE_NAME, AUTH_CSRF_HEADER_NAME, AUTH_ENABLED
from app.session_service import SessionContext, validate_csrf_token, validate_session


@dataclass(frozen=True)
class Principal:
    context: SessionContext
    roles: frozenset[str]

    @property
    def user_id(self): return self.context.user_id
    @property
    def membership_id(self): return self.context.membership_id
    @property
    def company_id(self): return self.context.company_id
    @property
    def employee_id(self): return self.context.employee_id


class Permission(StrEnum):
    CLAIM_SUBMIT = "claim:submit"
    CLAIM_READ = "claim:read"
    EMPLOYEE_MANAGE = "employee:manage"
    MEMBERSHIP_MANAGE = "membership:manage"


ROLE_PERMISSIONS = {
    "EMPLOYEE": frozenset({Permission.CLAIM_SUBMIT, Permission.CLAIM_READ}),
    "FINANCE": frozenset({Permission.CLAIM_READ}),
    "ADMIN": frozenset({Permission.CLAIM_READ, Permission.EMPLOYEE_MANAGE, Permission.MEMBERSHIP_MANAGE}),
}


def has_permission(principal: Principal, permission: Permission) -> bool:
    return any(permission in ROLE_PERMISSIONS.get(role, ()) for role in principal.roles)


def principal_for(request: Request) -> Principal:
    if not AUTH_ENABLED:
        raise HTTPException(404, "Not found.")
    raw = request.cookies.get(AUTH_COOKIE_NAME)
    if not raw:
        raise HTTPException(401, "Authentication failed.")
    try:
        context = validate_session(raw)
        if context is None:
            raise HTTPException(401, "Authentication failed.")
        roles = auth_repository.get_membership_roles(context)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "Authorization service unavailable.") from None
    if roles is None:
        raise HTTPException(401, "Authentication failed.")
    return Principal(context, frozenset(roles))


def require_roles(request: Request, allowed: set[str]) -> Principal:
    principal = principal_for(request)
    if not principal.roles.intersection(allowed):
        raise HTTPException(403, "Insufficient permissions.")
    return principal


def require_employee(request: Request) -> Principal:
    principal = principal_for(request)
    if not has_permission(principal, Permission.CLAIM_SUBMIT):
        raise HTTPException(403, "Insufficient permissions.")
    if not principal.employee_id:
        raise HTTPException(403, "Insufficient permissions.")
    return principal


def require_reader(request: Request) -> Principal:
    principal = principal_for(request)
    if not has_permission(principal, Permission.CLAIM_READ):
        raise HTTPException(403, "Insufficient permissions.")
    return principal


def require_admin(request: Request) -> Principal:
    principal = principal_for(request)
    if not has_permission(principal, Permission.EMPLOYEE_MANAGE):
        raise HTTPException(403, "Insufficient permissions.")
    return principal


def require_membership_admin(request: Request) -> Principal:
    principal = principal_for(request)
    if not has_permission(principal, Permission.MEMBERSHIP_MANAGE):
        raise HTTPException(403, "Insufficient permissions.")
    return principal


def require_csrf(request: Request, principal: Principal) -> None:
    origin = request.headers.get("origin")
    header = request.headers.get(AUTH_CSRF_HEADER_NAME)
    cookie = request.cookies.get(f"{AUTH_COOKIE_NAME}_csrf")
    if (origin not in AUTH_ALLOWED_ORIGINS or not header or not cookie
            or not hmac.compare_digest(header, cookie)
            or not validate_csrf_token(principal.context, header)):
        raise HTTPException(403, "CSRF validation failed.")
