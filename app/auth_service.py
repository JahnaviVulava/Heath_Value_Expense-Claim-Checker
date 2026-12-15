"""Authentication orchestration with generic outcomes and server-side throttling."""

from datetime import datetime, timezone
import secrets

from app import auth_repository
from app.password_security import hash_password, verify_password_and_update
from app.session_service import IssuedSession, SessionPrincipalUnavailable, create_session, revoke_session


class AuthenticationFailed(Exception):
    """Generic credential, account, membership, or setup failure."""


class LoginThrottled(Exception):
    """The account or source has exceeded the login attempt limit."""


# One per process, generated with a fresh salt, and used only to equalize the
# Argon2 work for unknown/pending accounts. It is never stored or returned.
_DUMMY_PASSWORD_HASH = hash_password(secrets.token_urlsafe(32))


def authenticate(email: str, password: str, source: str) -> IssuedSession:
    """Authenticate one unambiguous active membership and create its session."""
    normalized_email = auth_repository.normalize_email(email)
    source_key = source if isinstance(source, str) and source else "unknown-source"
    now = datetime.now(timezone.utc)

    if not auth_repository.admit_login_attempt(normalized_email, source_key, now):
        raise LoginThrottled("Authentication failed.")

    account = auth_repository.get_login_account(normalized_email)
    stored_hash = account.password_hash if account and account.password_hash else _DUMMY_PASSWORD_HASH
    password_valid, upgraded_hash = verify_password_and_update(password, stored_hash)

    # Verify before testing account flags so disabled/unknown accounts share
    # the same generic failure path and receive comparable Argon2 work.
    if (
        account is None
        or not account.is_enabled
        or not password_valid
        or len(account.memberships) != 1
    ):
        raise AuthenticationFailed("Authentication failed.")

    if upgraded_hash is not None and not auth_repository.update_password_hash_if_unchanged(
        account.user_id, stored_hash, upgraded_hash
    ):
        raise AuthenticationFailed("Authentication failed.")

    membership = account.memberships[0]
    try:
        issued = create_session(account.user_id, membership.membership_id)
    except SessionPrincipalUnavailable:
        raise AuthenticationFailed("Authentication failed.") from None

    try:
        marked = auth_repository.mark_login_success(
            account.user_id, membership.membership_id, datetime.now(timezone.utc)
        )
        if not marked:
            revoke_session(issued.session_token)
            raise AuthenticationFailed("Authentication failed.")
        auth_repository.reset_login_attempts(normalized_email, source_key)
    except Exception:
        # No cookies are returned if success bookkeeping fails. Revoke the
        # otherwise unreachable session on a best-effort basis.
        try:
            revoke_session(issued.session_token)
        except Exception:
            pass
        raise
    return issued
