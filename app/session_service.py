"""Session lifecycle primitives; HTTP cookie handling is intentionally absent."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from app.config import AUTH_SESSION_ABSOLUTE_HOURS, AUTH_SESSION_IDLE_MINUTES
from app import session_repository
from app.session_repository import SessionContext, SessionPrincipalUnavailable
from app.session_tokens import generate_tokens, token_hash, token_matches_hash


@dataclass(frozen=True)
class IssuedSession:
    """Creation result; raw tokens are private-to-repr and returned once."""

    context: SessionContext
    session_token: str = field(repr=False)
    csrf_token: str = field(repr=False)


def _now_utc(now: datetime | None) -> datetime:
    value = now or datetime.now(timezone.utc)
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Session times must be timezone-aware.")
    return value.astimezone(timezone.utc)


def create_session(user_id: str, membership_id: str, *, now: datetime | None = None) -> IssuedSession:
    """Create a session only for an enabled user and that user's enabled membership.

    Company and employee identity are read from the membership row; callers
    cannot supply or override them.
    """
    created_at = _now_utc(now)
    absolute_expiry = created_at + timedelta(hours=AUTH_SESSION_ABSOLUTE_HOURS)
    idle_expiry = min(
        created_at + timedelta(minutes=AUTH_SESSION_IDLE_MINUTES), absolute_expiry
    )
    tokens = generate_tokens()
    context = session_repository.create_session_record(
        user_id=user_id,
        membership_id=membership_id,
        session_id=None,
        session_token_hash=token_hash(tokens.session_token),
        csrf_token_hash=token_hash(tokens.csrf_token),
        now=created_at,
        idle_expires_at=idle_expiry,
        absolute_expires_at=absolute_expiry,
    )
    return IssuedSession(context, tokens.session_token, tokens.csrf_token)


def validate_session(raw_session_token: str, *, now: datetime | None = None) -> SessionContext | None:
    """Return current membership context, touching idle expiry if still valid."""
    try:
        digest = token_hash(raw_session_token)
    except ValueError:
        return None
    return session_repository.find_and_touch_session(
        digest, _now_utc(now), AUTH_SESSION_IDLE_MINUTES
    )


def validate_csrf_token(
    context: SessionContext, raw_csrf_token: str, *, now: datetime | None = None
) -> bool:
    """Validate CSRF secret only while the associated session remains active."""
    if not isinstance(context, SessionContext):
        return False
    expected_hash = session_repository.get_active_csrf_hash(context.session_id, _now_utc(now))
    return expected_hash is not None and token_matches_hash(raw_csrf_token, expected_hash)


def revoke_session(raw_session_token: str, *, now: datetime | None = None) -> bool:
    """Revoke the session represented by a valid raw token."""
    try:
        digest = token_hash(raw_session_token)
    except ValueError:
        return False
    return session_repository.revoke_by_token_hash(digest, _now_utc(now))


def revoke_all_user_sessions(user_id: str, *, now: datetime | None = None) -> int:
    """Revoke all active sessions for a user, for password/security changes."""
    return session_repository.revoke_all_for_user(user_id, _now_utc(now))


def revoke_disabled_membership_sessions(membership_id: str, *, now: datetime | None = None) -> int:
    """Revoke sessions only when the referenced membership is disabled."""
    return session_repository.revoke_for_disabled_membership(membership_id, _now_utc(now))


__all__ = [
    "IssuedSession", "SessionContext", "SessionPrincipalUnavailable", "create_session",
    "revoke_all_user_sessions", "revoke_disabled_membership_sessions", "revoke_session",
    "validate_csrf_token", "validate_session",
]
