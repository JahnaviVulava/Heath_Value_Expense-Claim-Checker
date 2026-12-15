"""Operational authentication lookups and server-side login throttling."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import uuid

from app import operational_db
from app.config import AUTH_RATE_LIMIT_KEY
from app.session_repository import SessionContext, _aware_utc, _db_timestamp, _read_timestamp


LOGIN_WINDOW_MINUTES = 15
ACCOUNT_ATTEMPT_LIMIT = 5
SOURCE_ATTEMPT_LIMIT = 30
LOGIN_ATTEMPT_RETENTION_HOURS = 1


@dataclass(frozen=True)
class LoginMembership:
    membership_id: str
    company_id: str
    employee_id: str | None


@dataclass(frozen=True)
class LoginAccount:
    user_id: str
    normalized_email: str
    password_hash: str | None = field(repr=False)
    is_enabled: bool
    memberships: tuple[LoginMembership, ...]


def _placeholder() -> str:
    return "%s" if operational_db.APP_DATABASE_BACKEND == "postgresql" else "?"


def normalize_email(value: str) -> str:
    return value.strip().casefold()


def _rate_key_hash(key_type: str, identifier: str) -> str:
    if not AUTH_RATE_LIMIT_KEY:
        raise RuntimeError("Authentication rate-limit key is unavailable.")
    material = f"expense-auth:{key_type}\0{identifier}".encode("utf-8")
    return hmac.digest(AUTH_RATE_LIMIT_KEY.encode("utf-8"), material, "sha256").hex()


def get_login_account(normalized_email: str) -> LoginAccount | None:
    """Fetch account authentication data and all currently enabled memberships."""
    p = _placeholder()
    with operational_db.operational_connection() as connection:
        user = connection.execute(
            f"SELECT id, normalized_email, password_hash, is_enabled FROM app_users "
            f"WHERE normalized_email = {p}", (normalized_email,),
        ).fetchone()
        if user is None:
            return None
        rows = connection.execute(
            f"SELECT id, company_id, employee_id FROM app_user_memberships "
            f"WHERE user_id = {p} AND is_enabled = TRUE ORDER BY created_at, id",
            (user["id"],),
        ).fetchall()
        memberships = tuple(
            LoginMembership(str(row["id"]), str(row["company_id"]), row["employee_id"])
            for row in rows
        )
        return LoginAccount(
            user_id=str(user["id"]),
            normalized_email=str(user["normalized_email"]),
            password_hash=user["password_hash"],
            is_enabled=bool(user["is_enabled"]),
            memberships=memberships,
        )


def current_user_profile(context: SessionContext) -> dict | None:
    """Load only permitted profile and membership fields for an active session."""
    p = _placeholder()
    with operational_db.operational_connection() as connection:
        row = connection.execute(
            "SELECT u.id AS user_id, u.normalized_email, m.id AS membership_id, "
            "m.company_id, c.name AS company_name, m.employee_id "
            "FROM app_users AS u JOIN app_user_memberships AS m ON m.user_id = u.id "
            "JOIN app_companies AS c ON c.company_id = m.company_id "
            f"WHERE u.id = {p} AND m.id = {p} AND m.user_id = {p} "
            "AND u.is_enabled = TRUE AND m.is_enabled = TRUE",
            (context.user_id, context.membership_id, context.user_id),
        ).fetchone()
        if row is None:
            return None
        roles = connection.execute(
            "SELECT role FROM app_membership_roles "
            f"WHERE membership_id = {p} AND company_id = {p} ORDER BY role",
            (context.membership_id, context.company_id),
        ).fetchall()
        return {
            "user": {"id": str(row["user_id"]), "email": str(row["normalized_email"])},
            "membership": {
                "id": str(row["membership_id"]),
                "company_id": str(row["company_id"]),
                "company_name": str(row["company_name"]),
                "employee_id": row["employee_id"],
                "roles": [str(role["role"]) for role in roles],
            },
        }


def get_membership_roles(context: SessionContext) -> tuple[str, ...] | None:
    """Reload current enabled membership roles for each authorization check."""
    p = _placeholder()
    with operational_db.operational_connection() as connection:
        membership = connection.execute(
            "SELECT 1 FROM app_user_memberships AS m JOIN app_users AS u ON u.id = m.user_id "
            f"WHERE m.id = {p} AND m.user_id = {p} AND m.company_id = {p} "
            "AND m.is_enabled = TRUE AND u.is_enabled = TRUE",
            (context.membership_id, context.user_id, context.company_id),
        ).fetchone()
        if membership is None:
            return None
        rows = connection.execute(
            "SELECT role FROM app_membership_roles "
            f"WHERE membership_id = {p} AND company_id = {p} ORDER BY role",
            (context.membership_id, context.company_id),
        ).fetchall()
        return tuple(str(row["role"]) for row in rows)


def update_password_hash_if_unchanged(user_id: str, old_hash: str, new_hash: str) -> bool:
    """Install an Argon2 upgrade only if the account hash has not changed."""
    p = _placeholder()
    with operational_db.operational_connection(write=True) as connection:
        cursor = connection.execute(
            f"UPDATE app_users SET password_hash = {p}, updated_at = {p} "
            f"WHERE id = {p} AND password_hash = {p} AND is_enabled = TRUE",
            (new_hash, _db_timestamp(datetime.now(timezone.utc)), user_id, old_hash),
        )
        return cursor.rowcount == 1


def mark_login_success(user_id: str, membership_id: str, at: datetime) -> bool:
    """Record the successful authentication timestamp."""
    p = _placeholder()
    with operational_db.operational_connection(write=True) as connection:
        cursor = connection.execute(
            f"UPDATE app_users SET last_login_at = {p}, updated_at = {p} "
            f"WHERE id = {p} AND is_enabled = TRUE AND EXISTS ("
            f"SELECT 1 FROM app_user_memberships WHERE id = {p} AND user_id = {p} AND is_enabled = TRUE)",
            (_db_timestamp(at), _db_timestamp(at), user_id, membership_id, user_id),
        )
        return cursor.rowcount == 1


def _get_attempt_state(connection, key_type: str, key_hash: str, now: datetime):
    p = _placeholder()
    connection.execute(
        "INSERT INTO app_login_attempts "
        "(id, key_type, key_hash, failure_count, window_started_at, updated_at) "
        f"VALUES ({', '.join([p] * 6)}) "
        "ON CONFLICT (key_type, key_hash) DO NOTHING",
        (str(uuid.uuid4()), key_type, key_hash, 0, _db_timestamp(now), _db_timestamp(now)),
    )
    sql = (
        "SELECT failure_count, window_started_at, blocked_until FROM app_login_attempts "
        f"WHERE key_type = {p} AND key_hash = {p}"
    )
    if operational_db.APP_DATABASE_BACKEND == "postgresql":
        sql += " FOR UPDATE"
    row = connection.execute(sql, (key_type, key_hash)).fetchone()
    window_started = _read_timestamp(row["window_started_at"])
    blocked_until = _read_timestamp(row["blocked_until"]) if row["blocked_until"] else None
    count = int(row["failure_count"])
    cutoff = now - timedelta(minutes=LOGIN_WINDOW_MINUTES)
    if window_started <= cutoff:
        count, window_started, blocked_until = 0, now, None
        connection.execute(
            f"UPDATE app_login_attempts SET failure_count=0, window_started_at={p}, "
            f"blocked_until=NULL, updated_at={p} WHERE key_type={p} AND key_hash={p}",
            (_db_timestamp(now), _db_timestamp(now), key_type, key_hash),
        )
    return count, window_started, blocked_until


def _reserve_attempt(connection, key_type: str, key_hash: str, count: int, now: datetime) -> None:
    p = _placeholder()
    next_count = count + 1
    limit = ACCOUNT_ATTEMPT_LIMIT if key_type == "account" else SOURCE_ATTEMPT_LIMIT
    blocked_until = now + timedelta(minutes=LOGIN_WINDOW_MINUTES) if next_count >= limit else None
    connection.execute(
        f"UPDATE app_login_attempts SET failure_count={p}, blocked_until={p}, updated_at={p} "
        f"WHERE key_type={p} AND key_hash={p}",
        (next_count, _db_timestamp(blocked_until) if blocked_until else None,
         _db_timestamp(now), key_type, key_hash),
    )


def admit_login_attempt(normalized_email: str, source: str, now: datetime) -> bool:
    """Atomically reserve one account and source attempt within the rate window.

    The schema's failure_count holds reserved attempts until a successful login
    resets the buckets. This reservation closes the concurrent-attempt gap.
    Only keyed HMAC digests are stored; identifiers are never persisted.
    """
    now = _aware_utc(now)
    # Scope account throttling to this source as well as the account. This
    # preserves a per-account/source retry ceiling without allowing someone
    # who only knows an email address to lock that account out for everyone.
    account_identifier = f"{normalized_email}\0{source}"
    account_key = ("account", _rate_key_hash("account", account_identifier))
    source_key = ("source", _rate_key_hash("source", source))
    p = _placeholder()

    with operational_db.operational_connection(write=True) as connection:
        # Keep the throttle table bounded; the indexed retention window is
        # much longer than the 15-minute block/window but short enough to
        # remove abandoned identifiers promptly.
        connection.execute(
            f"DELETE FROM app_login_attempts WHERE updated_at < {p}",
            (_db_timestamp(now - timedelta(hours=LOGIN_ATTEMPT_RETENTION_HOURS)),),
        )
        # Lock the source bucket first. A source that is already throttled
        # cannot create unbounded account rows by spraying new identifiers.
        source_count, _source_window, source_block = _get_attempt_state(
            connection, source_key[0], source_key[1], now
        )
        if (source_block is not None and source_block > now) or source_count >= SOURCE_ATTEMPT_LIMIT:
            return False

        account_count, _account_window, account_block = _get_attempt_state(
            connection, account_key[0], account_key[1], now
        )
        if (account_block is not None and account_block > now) or account_count >= ACCOUNT_ATTEMPT_LIMIT:
            return False

        # All rate-limit operations lock source before account to avoid lock
        # inversion under PostgreSQL concurrency.
        _reserve_attempt(connection, source_key[0], source_key[1], source_count, now)
        _reserve_attempt(connection, account_key[0], account_key[1], account_count, now)
        return True


def reset_login_attempts(normalized_email: str, source: str) -> None:
    """Reset account and source counters following a successful login."""
    now = datetime.now(timezone.utc)
    p = _placeholder()
    keys = (
        ("source", _rate_key_hash("source", source)),
        ("account", _rate_key_hash("account", f"{normalized_email}\0{source}")),
    )
    with operational_db.operational_connection(write=True) as connection:
        for key_type, key_hash in keys:
            connection.execute(
                f"UPDATE app_login_attempts SET failure_count = 0, blocked_until = NULL, "
                f"window_started_at = {p}, updated_at = {p} WHERE key_type = {p} AND key_hash = {p}",
                (_db_timestamp(now), _db_timestamp(now), key_type, key_hash),
            )
