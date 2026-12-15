"""Operational database repository for server-side authentication sessions."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re
import uuid

from app import operational_db


class SessionPrincipalUnavailable(Exception):
    """The user/membership pair is unavailable for session creation."""


_SHA256_HEX = re.compile(r"[0-9a-fA-F]{64}\Z")


def _validate_token_digest(value: str) -> str:
    if not isinstance(value, str) or not _SHA256_HEX.fullmatch(value):
        raise ValueError("Session token values must be 64-character SHA-256 hexadecimal digests.")
    return value.lower()


@dataclass(frozen=True)
class SessionContext:
    session_id: str
    user_id: str
    membership_id: str
    company_id: str
    employee_id: str | None
    created_at: datetime
    last_seen_at: datetime
    idle_expires_at: datetime
    absolute_expires_at: datetime


def _placeholder() -> str:
    return "%s" if operational_db.APP_DATABASE_BACKEND == "postgresql" else "?"


def _db_timestamp(value: datetime):
    value = _aware_utc(value)
    if operational_db.APP_DATABASE_BACKEND == "postgresql":
        return value
    return value.isoformat(timespec="microseconds")


def _aware_utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Session times must be timezone-aware.")
    return value.astimezone(timezone.utc)


def _read_timestamp(value) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            raise RuntimeError("Stored session timestamp is invalid.") from None
    else:
        raise RuntimeError("Stored session timestamp is invalid.")
    return _aware_utc(parsed)


def _context(row, *, last_seen_at=None, idle_expires_at=None) -> SessionContext:
    return SessionContext(
        session_id=str(row["session_id"]),
        user_id=str(row["user_id"]),
        membership_id=str(row["membership_id"]),
        company_id=str(row["company_id"]),
        employee_id=row["employee_id"],
        created_at=_read_timestamp(row["created_at"]),
        last_seen_at=_read_timestamp(last_seen_at if last_seen_at is not None else row["last_seen_at"]),
        idle_expires_at=_read_timestamp(
            idle_expires_at if idle_expires_at is not None else row["idle_expires_at"]
        ),
        absolute_expires_at=_read_timestamp(row["absolute_expires_at"]),
    )


def create_session_record(
    *, user_id: str, membership_id: str, session_id: str | None,
    session_token_hash: str, csrf_token_hash: str, now: datetime,
    idle_expires_at: datetime, absolute_expires_at: datetime,
) -> SessionContext:
    """Check active principal ownership and insert a single session atomically."""
    now = _aware_utc(now)
    idle_expires_at = _aware_utc(idle_expires_at)
    absolute_expires_at = _aware_utc(absolute_expires_at)
    session_token_hash = _validate_token_digest(session_token_hash)
    csrf_token_hash = _validate_token_digest(csrf_token_hash)
    if not now < idle_expires_at <= absolute_expires_at:
        raise ValueError("Session expiry must be after creation and within its absolute lifetime.")
    session_id = session_id or str(uuid.uuid4())
    p = _placeholder()

    with operational_db.operational_connection(write=True) as connection:
        principal_sql = (
            "SELECT m.id AS membership_id, m.user_id, m.company_id, m.employee_id "
            "FROM app_user_memberships AS m JOIN app_users AS u ON u.id = m.user_id "
            f"WHERE m.id = {p} AND m.user_id = {p} AND m.is_enabled = TRUE AND u.is_enabled = TRUE"
        )
        if operational_db.APP_DATABASE_BACKEND == "postgresql":
            principal_sql += " FOR UPDATE OF m, u"
        principal = connection.execute(principal_sql, (membership_id, user_id)).fetchone()
        if principal is None:
            raise SessionPrincipalUnavailable("User or membership is unavailable.")

        connection.execute(
            "INSERT INTO app_sessions "
            "(id, user_id, membership_id, session_token_hash, csrf_token_hash, created_at, last_seen_at, "
            "idle_expires_at, absolute_expires_at) "
            f"VALUES ({', '.join([p] * 9)})",
            (session_id, user_id, membership_id, session_token_hash, csrf_token_hash,
             _db_timestamp(now), _db_timestamp(now), _db_timestamp(idle_expires_at),
             _db_timestamp(absolute_expires_at)),
        )
        return SessionContext(
            session_id=session_id,
            user_id=str(principal["user_id"]),
            membership_id=str(principal["membership_id"]),
            company_id=str(principal["company_id"]),
            employee_id=principal["employee_id"],
            created_at=now,
            last_seen_at=now,
            idle_expires_at=idle_expires_at,
            absolute_expires_at=absolute_expires_at,
        )


_ACTIVE_SESSION_SELECT = (
    "SELECT s.id AS session_id, s.user_id, s.membership_id, m.company_id, m.employee_id, "
    "s.created_at, s.last_seen_at, s.idle_expires_at, s.absolute_expires_at, s.csrf_token_hash "
    "FROM app_sessions AS s "
    "JOIN app_users AS u ON u.id = s.user_id "
    "JOIN app_user_memberships AS m ON m.id = s.membership_id AND m.user_id = s.user_id "
)


def find_and_touch_session(session_token_hash: str, now: datetime, idle_minutes: int) -> SessionContext | None:
    """Validate and extend idle expiry without exceeding absolute expiry."""
    now = _aware_utc(now)
    session_token_hash = _validate_token_digest(session_token_hash)
    p = _placeholder()
    with operational_db.operational_connection(write=True) as connection:
        sql = (
            _ACTIVE_SESSION_SELECT +
            f"WHERE s.session_token_hash = {p} AND s.revoked_at IS NULL "
            f"AND s.idle_expires_at > {p} AND s.absolute_expires_at > {p} "
            "AND u.is_enabled = TRUE AND m.is_enabled = TRUE"
        )
        if operational_db.APP_DATABASE_BACKEND == "postgresql":
            sql += " FOR UPDATE OF s, u, m"
        row = connection.execute(sql, (session_token_hash, _db_timestamp(now), _db_timestamp(now))).fetchone()
        if row is None:
            return None

        absolute_expiry = _read_timestamp(row["absolute_expires_at"])
        new_idle_expiry = min(now + timedelta(minutes=idle_minutes), absolute_expiry)
        update = (
            f"UPDATE app_sessions SET last_seen_at = {p}, idle_expires_at = {p} "
            f"WHERE id = {p} AND revoked_at IS NULL AND idle_expires_at > {p} AND absolute_expires_at > {p}"
        )
        cursor = connection.execute(
            update,
            (_db_timestamp(now), _db_timestamp(new_idle_expiry), row["session_id"],
             _db_timestamp(now), _db_timestamp(now)),
        )
        if cursor.rowcount != 1:
            return None
        return _context(row, last_seen_at=now, idle_expires_at=new_idle_expiry)


def get_active_csrf_hash(session_id: str, now: datetime) -> str | None:
    """Return the CSRF hash only for a currently active principal/session."""
    now = _aware_utc(now)
    p = _placeholder()
    with operational_db.operational_connection() as connection:
        row = connection.execute(
            _ACTIVE_SESSION_SELECT +
            f"WHERE s.id = {p} AND s.revoked_at IS NULL AND s.idle_expires_at > {p} "
            f"AND s.absolute_expires_at > {p} AND u.is_enabled = TRUE AND m.is_enabled = TRUE",
            (session_id, _db_timestamp(now), _db_timestamp(now)),
        ).fetchone()
        return str(row["csrf_token_hash"]) if row is not None else None


def revoke_by_token_hash(session_token_hash: str, now: datetime) -> bool:
    session_token_hash = _validate_token_digest(session_token_hash)
    p = _placeholder()
    with operational_db.operational_connection(write=True) as connection:
        cursor = connection.execute(
            f"UPDATE app_sessions SET revoked_at = {p} "
            f"WHERE session_token_hash = {p} AND revoked_at IS NULL",
            (_db_timestamp(now), session_token_hash),
        )
        return cursor.rowcount == 1


def revoke_all_for_user(user_id: str, now: datetime) -> int:
    p = _placeholder()
    with operational_db.operational_connection(write=True) as connection:
        cursor = connection.execute(
            f"UPDATE app_sessions SET revoked_at = {p} WHERE user_id = {p} AND revoked_at IS NULL",
            (_db_timestamp(now), user_id),
        )
        return cursor.rowcount


def revoke_for_disabled_membership(membership_id: str, now: datetime) -> int:
    p = _placeholder()
    with operational_db.operational_connection(write=True) as connection:
        cursor = connection.execute(
            f"UPDATE app_sessions SET revoked_at = {p} "
            f"WHERE membership_id = {p} AND revoked_at IS NULL AND EXISTS ("
            f"SELECT 1 FROM app_user_memberships AS m WHERE m.id = {p} AND m.is_enabled = FALSE)",
            (_db_timestamp(now), membership_id, membership_id),
        )
        return cursor.rowcount
