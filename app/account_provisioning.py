"""Operator-controlled account provisioning and one-time activation."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import json
import re
import secrets
import sqlite3
import uuid

from app import operational_db
from app.password_security import hash_password
from app.session_repository import _aware_utc, _db_timestamp, _read_timestamp
from app.session_tokens import token_hash


INVITATION_TTL_HOURS = 72
ADMIN_BOOTSTRAP_AUTHORIZATION = "AUTHORIZE INITIAL ADMIN BOOTSTRAP"
_EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+\Z")


class ProvisioningRejected(ValueError):
    """A safe-to-report operator workflow rejection code."""

    def __init__(self, reason_code: str, *, audit: bool = True):
        self.reason_code = reason_code
        self.audit = audit
        super().__init__("Account provisioning was rejected.")


@dataclass(frozen=True)
class ProvisionedAccount:
    user_id: str
    membership_id: str
    activation_token: str = field(repr=False)
    expires_at: datetime


def _placeholder() -> str:
    return "%s" if operational_db.APP_DATABASE_BACKEND == "postgresql" else "?"


def _normalize_email(email: str) -> str:
    if not isinstance(email, str):
        raise ProvisioningRejected("invalid_email", audit=False)
    normalized = email.strip().casefold()
    if len(normalized) > 254 or not _EMAIL_PATTERN.fullmatch(normalized):
        raise ProvisioningRejected("invalid_email", audit=False)
    return normalized


def _required_id(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 100:
        raise ProvisioningRejected(f"invalid_{field_name}", audit=False)
    return value.strip()


def _verify_target(connection, confirm_target: str) -> str:
    if not isinstance(confirm_target, str) or not confirm_target:
        raise ProvisioningRejected("target_confirmation_required", audit=False)
    if operational_db.APP_DATABASE_BACKEND == "sqlite":
        target = str(operational_db.verify_sqlite_operational_path(operational_db.APP_DATABASE_PATH))
    elif operational_db.APP_DATABASE_BACKEND == "postgresql":
        row = connection.execute("SELECT current_database() AS database_name").fetchone()
        target = row["database_name"] if row else None
    else:
        target = None
    if not target or confirm_target != target:
        raise ProvisioningRejected("target_confirmation_mismatch", audit=False)
    return target


def _audit_event(
    connection, *, event_type: str, now: datetime, company_id: str | None = None,
    actor_user_id: str | None = None, target_user_id: str | None = None,
    metadata: dict | None = None,
) -> None:
    p = _placeholder()
    connection.execute(
        "INSERT INTO app_audit_events "
        "(id, company_id, actor_user_id, event_type, target_user_id, metadata_json, created_at) "
        f"VALUES ({', '.join([p] * 7)})",
        (str(uuid.uuid4()), company_id, actor_user_id, event_type, target_user_id,
         json.dumps(metadata or {}, sort_keys=True, separators=(",", ":")), _db_timestamp(now)),
    )


def _record_failed_operator_event(event_type: str, reason_code: str) -> None:
    """Best-effort failure audit after a verified-target transaction rolled back."""
    try:
        with operational_db.operational_connection(write=True) as connection:
            _audit_event(
                connection, event_type=event_type, now=datetime.now(timezone.utc),
                metadata={"actor_type": "operator_cli", "reason_code": reason_code},
            )
    except Exception:
        # The failed operation remains rolled back; do not expose DB diagnostics.
        pass


def _new_activation_token(connection, user_id: str, membership_id: str, now: datetime):
    p = _placeholder()
    token = secrets.token_urlsafe(32)
    expires_at = now + timedelta(hours=INVITATION_TTL_HOURS)
    # Re-invitation invalidates any outstanding token for this exact membership.
    connection.execute(
        f"UPDATE app_password_setup_tokens SET consumed_at = {p} "
        f"WHERE user_id = {p} AND membership_id = {p} AND consumed_at IS NULL",
        (_db_timestamp(now), user_id, membership_id),
    )
    connection.execute(
        "INSERT INTO app_password_setup_tokens "
        "(id, user_id, membership_id, token_hash, created_at, expires_at, consumed_at) "
        f"VALUES ({', '.join([p] * 7)})",
        (str(uuid.uuid4()), user_id, membership_id, token_hash(token),
         _db_timestamp(now), _db_timestamp(expires_at), None),
    )
    return token, expires_at


def _insert_principal(connection, *, email: str, company_id: str, employee_id: str | None,
                      role: str, now: datetime):
    p = _placeholder()
    user_id = str(uuid.uuid4())
    membership_id = str(uuid.uuid4())
    stamp = _db_timestamp(now)
    connection.execute(
        "INSERT INTO app_users(id, normalized_email, password_hash, is_enabled, created_at, updated_at) "
        f"VALUES ({', '.join([p] * 6)})",
        (user_id, email, None, True, stamp, stamp),
    )
    connection.execute(
        "INSERT INTO app_user_memberships "
        "(id, user_id, company_id, employee_id, is_enabled, created_at, updated_at) "
        f"VALUES ({', '.join([p] * 7)})",
        (membership_id, user_id, company_id, employee_id, True, stamp, stamp),
    )
    connection.execute(
        "INSERT INTO app_membership_roles "
        "(id, membership_id, company_id, role, assigned_at, assigned_by) "
        f"VALUES ({', '.join([p] * 6)})",
        (str(uuid.uuid4()), membership_id, company_id, role, stamp, None),
    )
    return user_id, membership_id


def provision_employee_account(
    *, email: str, company_id: str, employee_id: str, confirm_target: str,
    now: datetime | None = None,
) -> ProvisionedAccount:
    """Create one employee user, membership, EMPLOYEE role, and invitation atomically."""
    normalized_email = _normalize_email(email)
    company_id = _required_id(company_id, "company_id")
    employee_id = _required_id(employee_id, "employee_id")
    now = _aware_utc(now or datetime.now(timezone.utc))
    p = _placeholder()
    target_verified = False
    try:
        with operational_db.operational_connection(write=True) as connection:
            _verify_target(connection, confirm_target)
            target_verified = True
            company = connection.execute(
                f"SELECT 1 FROM app_companies WHERE company_id = {p}", (company_id,)
            ).fetchone()
            employee = connection.execute(
                f"SELECT 1 FROM app_employees WHERE company_id = {p} AND employee_id = {p}",
                (company_id, employee_id),
            ).fetchone()
            if company is None or employee is None:
                raise ProvisioningRejected("company_or_employee_not_found")
            existing_user = connection.execute(
                f"SELECT 1 FROM app_users WHERE normalized_email = {p}", (normalized_email,)
            ).fetchone()
            existing_membership = connection.execute(
                f"SELECT 1 FROM app_user_memberships WHERE company_id = {p} AND employee_id = {p}",
                (company_id, employee_id),
            ).fetchone()
            if existing_user or existing_membership:
                raise ProvisioningRejected("duplicate_account_association")

            user_id, membership_id = _insert_principal(
                connection, email=normalized_email, company_id=company_id,
                employee_id=employee_id, role="EMPLOYEE", now=now,
            )
            raw_token, expires_at = _new_activation_token(connection, user_id, membership_id, now)
            metadata = {"actor_type": "operator_cli", "membership_id": membership_id}
            _audit_event(
                connection, event_type="EMPLOYEE_ACCOUNT_PROVISIONED", now=now,
                company_id=company_id, target_user_id=user_id, metadata=metadata,
            )
            _audit_event(
                connection, event_type="INVITATION_CREATED", now=now,
                company_id=company_id, target_user_id=user_id,
                metadata={"actor_type": "operator_cli", "membership_id": membership_id,
                          "expires_at": expires_at.isoformat()},
            )
        return ProvisionedAccount(user_id, membership_id, raw_token, expires_at)
    except ProvisioningRejected as exc:
        if target_verified and exc.audit:
            _record_failed_operator_event("EMPLOYEE_PROVISIONING_FAILED", exc.reason_code)
        raise
    except Exception as exc:
        if target_verified:
            _record_failed_operator_event("EMPLOYEE_PROVISIONING_FAILED", "database_conflict")
        if isinstance(exc, sqlite3.IntegrityError) or exc.__class__.__name__ == "IntegrityError":
            raise ProvisioningRejected("duplicate_or_invalid_association", audit=False) from None
        raise


def bootstrap_initial_admin(
    *, email: str, company_id: str, confirm_target: str, authorization: str,
    now: datetime | None = None,
) -> ProvisionedAccount:
    """Bootstrap one initial admin only with exact target and operator confirmation."""
    if authorization != ADMIN_BOOTSTRAP_AUTHORIZATION:
        raise ProvisioningRejected("operator_authorization_required", audit=False)
    normalized_email = _normalize_email(email)
    company_id = _required_id(company_id, "company_id")
    now = _aware_utc(now or datetime.now(timezone.utc))
    p = _placeholder()
    target_verified = False
    try:
        with operational_db.operational_connection(write=True) as connection:
            _verify_target(connection, confirm_target)
            target_verified = True
            company = connection.execute(
                f"SELECT 1 FROM app_companies WHERE company_id = {p}", (company_id,)
            ).fetchone()
            if company is None:
                raise ProvisioningRejected("company_not_found")
            existing_bootstrap = connection.execute(
                "SELECT 1 FROM app_admin_bootstrap WHERE bootstrap_key = 'initial_admin'"
            ).fetchone()
            existing_admin = connection.execute(
                f"SELECT 1 FROM app_membership_roles WHERE role = {p} LIMIT 1", ("ADMIN",)
            ).fetchone()
            existing_user = connection.execute(
                f"SELECT 1 FROM app_users WHERE normalized_email = {p}", (normalized_email,)
            ).fetchone()
            if existing_bootstrap or existing_admin or existing_user:
                raise ProvisioningRejected("bootstrap_already_used_or_account_exists")

            user_id, membership_id = _insert_principal(
                connection, email=normalized_email, company_id=company_id,
                employee_id=None, role="ADMIN", now=now,
            )
            connection.execute(
                "INSERT INTO app_admin_bootstrap(bootstrap_key,user_id,membership_id,completed_at) "
                f"VALUES ({p},{p},{p},{p})",
                ("initial_admin", user_id, membership_id, _db_timestamp(now)),
            )
            raw_token, expires_at = _new_activation_token(connection, user_id, membership_id, now)
            _audit_event(
                connection, event_type="ADMIN_BOOTSTRAP_COMPLETED", now=now,
                company_id=company_id, target_user_id=user_id,
                metadata={"actor_type": "operator_cli", "membership_id": membership_id},
            )
            _audit_event(
                connection, event_type="INVITATION_CREATED", now=now,
                company_id=company_id, target_user_id=user_id,
                metadata={"actor_type": "operator_cli", "membership_id": membership_id,
                          "expires_at": expires_at.isoformat()},
            )
        return ProvisionedAccount(user_id, membership_id, raw_token, expires_at)
    except ProvisioningRejected as exc:
        if target_verified and exc.audit:
            _record_failed_operator_event("ADMIN_BOOTSTRAP_FAILED", exc.reason_code)
        raise
    except Exception as exc:
        if target_verified:
            _record_failed_operator_event("ADMIN_BOOTSTRAP_FAILED", "database_conflict")
        if isinstance(exc, sqlite3.IntegrityError) or exc.__class__.__name__ == "IntegrityError":
            raise ProvisioningRejected("bootstrap_already_used_or_account_exists", audit=False) from None
        raise


def activate_account(raw_token: str, password: str, *, now: datetime | None = None) -> bool:
    """Set a password once for the exact enabled membership named by an invitation."""
    try:
        digest = token_hash(raw_token)
    except ValueError:
        return False
    now = _aware_utc(now or datetime.now(timezone.utc))
    p = _placeholder()
    with operational_db.operational_connection(write=True) as connection:
        sql = (
            "SELECT t.id AS token_id, t.user_id, t.membership_id, t.expires_at, t.consumed_at, "
            "u.is_enabled AS user_enabled, u.password_hash, m.is_enabled AS membership_enabled, "
            "m.company_id "
            "FROM app_password_setup_tokens AS t "
            "JOIN app_users AS u ON u.id = t.user_id "
            "JOIN app_user_memberships AS m ON m.id = t.membership_id AND m.user_id = t.user_id "
            f"WHERE t.token_hash = {p}"
        )
        if operational_db.APP_DATABASE_BACKEND == "postgresql":
            sql += " FOR UPDATE OF t, u, m"
        row = connection.execute(sql, (digest,)).fetchone()
        if row is None:
            # Unknown tokens are not written to the audit table, avoiding a
            # storage-amplification path for unauthenticated random requests.
            return False

        expired = _read_timestamp(row["expires_at"]) <= now
        if row["consumed_at"] is not None or expired or not row["user_enabled"] or not row["membership_enabled"] or row["password_hash"] is not None:
            reason = (
                "expired" if expired else "consumed" if row["consumed_at"] is not None
                else "principal_disabled" if not row["user_enabled"] or not row["membership_enabled"]
                else "already_activated"
            )
            _audit_event(
                connection, event_type="ACCOUNT_ACTIVATION_FAILED", now=now,
                company_id=row["company_id"], target_user_id=row["user_id"],
                metadata={"reason_code": reason},
            )
            return False

        new_hash = hash_password(password)
        cursor = connection.execute(
            f"UPDATE app_password_setup_tokens SET consumed_at = {p} "
            f"WHERE id = {p} AND consumed_at IS NULL AND expires_at > {p}",
            (_db_timestamp(now), row["token_id"], _db_timestamp(now)),
        )
        if cursor.rowcount != 1:
            return False
        cursor = connection.execute(
            f"UPDATE app_users SET password_hash = {p}, updated_at = {p} "
            f"WHERE id = {p} AND is_enabled = TRUE AND password_hash IS NULL",
            (new_hash, _db_timestamp(now), row["user_id"]),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("Activation transaction could not update the account.")
        _audit_event(
            connection, event_type="ACCOUNT_ACTIVATED", now=now,
            company_id=row["company_id"], target_user_id=row["user_id"],
            metadata={"membership_id": row["membership_id"]},
        )
        return True
