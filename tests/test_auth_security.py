from datetime import datetime, timedelta, timezone
import hashlib
import sqlite3

import pytest
from argon2 import PasswordHasher, Type

from app import operational_db
from app.password_security import (
    hash_password, password_hash_needs_upgrade, verify_password,
    verify_password_and_update,
)
from app.session_service import (
    SessionPrincipalUnavailable, create_session, revoke_all_user_sessions,
    revoke_disabled_membership_sessions, revoke_session, validate_csrf_token,
    validate_session,
)
from app.session_repository import create_session_record
from app.session_tokens import generate_tokens, token_hash, token_matches_hash
from scripts.migrate_operational import apply_sqlite


NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


def _check_security(condition, message):
    """Fail without rendering password hashes or raw tokens in assertion output."""
    if not condition:
        pytest.fail(message)


@pytest.fixture
def auth_store(tmp_path, monkeypatch):
    path = tmp_path / "session-operational.sqlite3"
    assert apply_sqlite(path) is True
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executemany(
        "INSERT INTO app_companies(company_id, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
        [("company-a", "Company A", "t0", "t0"), ("company-b", "Company B", "t0", "t0")],
    )
    connection.executemany(
        "INSERT INTO app_employees(employee_pk, company_id, employee_id, grade, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [("employee-a", "company-a", "EMP-A", "standard", "t0", "t0"),
         ("employee-b", "company-b", "EMP-B", "standard", "t0", "t0")],
    )
    connection.executemany(
        "INSERT INTO app_users(id, normalized_email, is_enabled, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
        [("user-a", "a@example.test", 1, "t0", "t0"),
         ("user-b", "b@example.test", 1, "t0", "t0"),
         ("user-disabled", "disabled@example.test", 1, "t0", "t0")],
    )
    connection.executemany(
        "INSERT INTO app_user_memberships(id, user_id, company_id, employee_id, is_enabled, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [("membership-a", "user-a", "company-a", "EMP-A", 1, "t0", "t0"),
         ("membership-b", "user-a", "company-b", "EMP-B", 1, "t0", "t0"),
         ("membership-user-b", "user-b", "company-a", None, 1, "t0", "t0"),
         ("membership-disabled", "user-disabled", "company-a", None, 1, "t0", "t0")],
    )
    connection.commit()
    connection.close()
    monkeypatch.setattr(operational_db, "APP_DATABASE_BACKEND", "sqlite")
    monkeypatch.setattr(operational_db, "APP_DATABASE_PATH", path)
    return path


def _read(path, sql, params=()):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        return connection.execute(sql, params).fetchall()
    finally:
        connection.close()


def test_password_hashing_verifies_and_uses_independent_salts():
    password = "correct horse battery staple"
    first = hash_password(password)
    second = hash_password(password)

    _check_security(first != second, "Argon2 salts must produce distinct encoded hashes.")
    _check_security(first.startswith("$argon2id$"), "Password hashes must use Argon2id encoding.")
    _check_security(verify_password(password, first), "The correct password did not verify.")
    _check_security(not verify_password("incorrect horse battery staple", first), "An incorrect password verified.")
    _check_security(password not in first, "A password was present in its encoded hash.")


@pytest.mark.parametrize("bad_hash", ["", "not-an-argon2-hash", "$argon2id$v=19$broken"])
def test_malformed_password_hash_fails_safely(bad_hash):
    _check_security(not verify_password("some valid password", bad_hash), "Malformed password hash was accepted.")
    _check_security(not password_hash_needs_upgrade(bad_hash), "Malformed hash was marked upgradeable.")


@pytest.mark.parametrize("password", ["", "short", "é" * 513])
def test_empty_short_and_excessively_long_passwords_are_rejected(password):
    with pytest.raises(ValueError):
        hash_password(password)
    _check_security(not verify_password(password, "$argon2id$v=19$malformed"), "Malformed hash unexpectedly verified.")


def test_hash_upgrade_is_detected_and_verification_can_return_replacement():
    old_hasher = PasswordHasher(time_cost=1, memory_cost=8_192, parallelism=1, type=Type.ID)
    old_hash = old_hasher.hash("upgrade this password")

    _check_security(password_hash_needs_upgrade(old_hash), "Older Argon2 parameters were not flagged for upgrade.")
    valid, upgraded = verify_password_and_update("upgrade this password", old_hash)
    _check_security(valid and upgraded is not None and upgraded != old_hash, "Valid legacy hash was not upgraded.")
    _check_security(verify_password("upgrade this password", upgraded), "Upgraded hash did not verify.")
    _check_security(verify_password_and_update("wrong password", old_hash) == (False, None),
                    "Wrong password produced an upgrade.")


def test_tokens_have_256_bit_size_independent_values_and_sha256_hashes():
    pairs = [generate_tokens() for _ in range(100)]
    sessions = {pair.session_token for pair in pairs}
    csrf = {pair.csrf_token for pair in pairs}
    assert len(sessions) == len(csrf) == 100
    for pair in pairs:
        _check_security(len(pair.session_token) == 43 and len(pair.csrf_token) == 43,
                        "Tokens did not have the expected 256-bit URL-safe encoding length.")
        _check_security(pair.session_token != pair.csrf_token, "Session and CSRF tokens must be independent.")
        _check_security(token_hash(pair.session_token) == hashlib.sha256(pair.session_token.encode("ascii")).hexdigest(),
                        "Token digest was not SHA-256.")
        _check_security(token_matches_hash(pair.csrf_token, token_hash(pair.csrf_token)),
                        "Generated token did not match its digest.")
        _check_security(pair.session_token not in repr(pair) and pair.csrf_token not in repr(pair),
                        "Raw token appeared in token-object representation.")


def test_malformed_tokens_are_rejected_without_hashing_or_comparison():
    with pytest.raises(ValueError):
        token_hash("short")
    assert not token_matches_hash("short", "a" * 64)
    assert not token_matches_hash("A" * 43, "not-a-digest")


@pytest.mark.parametrize("digest", ["raw-session-token-value", "a" * 63, "g" * 64, "Z" * 64])
def test_session_repository_rejects_values_that_are_not_sha256_hex(digest):
    with pytest.raises(ValueError, match="64-character SHA-256"):
        create_session_record(
            user_id="user-a", membership_id="membership-a", session_id="session-id",
            session_token_hash=digest, csrf_token_hash="b" * 64,
            now=NOW, idle_expires_at=NOW + timedelta(minutes=30),
            absolute_expires_at=NOW + timedelta(hours=12),
        )
    with pytest.raises(ValueError, match="64-character SHA-256"):
        create_session_record(
            user_id="user-a", membership_id="membership-a", session_id="session-id",
            session_token_hash="a" * 64, csrf_token_hash=digest,
            now=NOW, idle_expires_at=NOW + timedelta(minutes=30),
            absolute_expires_at=NOW + timedelta(hours=12),
        )


def test_session_repository_accepts_and_canonicalizes_valid_uppercase_sha256(auth_store):
    context = create_session_record(
        user_id="user-a", membership_id="membership-a", session_id="uppercase-digest-session",
        session_token_hash="A" * 64, csrf_token_hash="B" * 64,
        now=NOW, idle_expires_at=NOW + timedelta(minutes=30),
        absolute_expires_at=NOW + timedelta(hours=12),
    )
    rows = _read(auth_store,
                 "SELECT session_token_hash, csrf_token_hash FROM app_sessions WHERE id=?",
                 (context.session_id,))
    assert rows[0]["session_token_hash"] == "a" * 64
    assert rows[0]["csrf_token_hash"] == "b" * 64


def test_create_session_persists_only_hashes_and_derives_company_context(auth_store):
    issued = create_session("user-a", "membership-a", now=NOW)
    assert issued.context.user_id == "user-a"
    assert issued.context.membership_id == "membership-a"
    assert issued.context.company_id == "company-a"
    assert issued.context.employee_id == "EMP-A"
    assert issued.context.idle_expires_at == NOW + timedelta(minutes=30)
    assert issued.context.absolute_expires_at == NOW + timedelta(hours=12)
    _check_security(issued.session_token not in repr(issued) and issued.csrf_token not in repr(issued),
                    "Raw token appeared in issued-session representation.")

    rows = _read(auth_store,
                 "SELECT session_token_hash, csrf_token_hash FROM app_sessions WHERE id=?",
                 (issued.context.session_id,))
    assert len(rows) == 1
    _check_security(rows[0]["session_token_hash"] == token_hash(issued.session_token),
                    "Session table did not persist the token digest.")
    _check_security(rows[0]["csrf_token_hash"] == token_hash(issued.csrf_token),
                    "Session table did not persist the CSRF digest.")
    _check_security(issued.session_token not in rows[0]["session_token_hash"] and
                    issued.csrf_token not in rows[0]["csrf_token_hash"],
                    "Raw token appeared in persisted authentication data.")


def test_session_creation_requires_enabled_matching_user_and_membership(auth_store):
    with pytest.raises(SessionPrincipalUnavailable):
        create_session("user-b", "membership-a", now=NOW)
    with pytest.raises(SessionPrincipalUnavailable):
        create_session("missing-user", "missing-membership", now=NOW)

    connection = sqlite3.connect(auth_store)
    connection.execute("UPDATE app_users SET is_enabled=0 WHERE id='user-a'")
    connection.commit()
    connection.close()
    with pytest.raises(SessionPrincipalUnavailable):
        create_session("user-a", "membership-a", now=NOW)


def test_session_lookup_checks_status_updates_idle_and_keeps_absolute_limit(auth_store):
    issued = create_session("user-a", "membership-a", now=NOW)
    validated = None
    for interval in range(1, 25):
        touched_at = NOW + timedelta(minutes=29 * interval)
        validated = validate_session(issued.session_token, now=touched_at)

    assert validated is not None
    assert validated.company_id == "company-a"
    assert validated.last_seen_at == touched_at
    assert validated.idle_expires_at == issued.context.absolute_expires_at
    assert validated.idle_expires_at <= validated.absolute_expires_at
    _check_security(validate_session(issued.session_token, now=NOW + timedelta(hours=12)) is None,
                    "An absolutely expired session was accepted.")
    _check_security(validate_session("malformed", now=NOW) is None, "A malformed session token was accepted.")


@pytest.mark.parametrize("disable_sql", [
    "UPDATE app_users SET is_enabled=0 WHERE id='user-a'",
    "UPDATE app_user_memberships SET is_enabled=0 WHERE id='membership-a'",
])
def test_disabled_user_or_membership_cannot_continue_session(auth_store, disable_sql):
    issued = create_session("user-a", "membership-a", now=NOW)
    connection = sqlite3.connect(auth_store)
    connection.execute(disable_sql)
    connection.commit()
    connection.close()

    _check_security(validate_session(issued.session_token, now=NOW + timedelta(minutes=1)) is None,
                    "A disabled principal's session remained valid.")


def test_idle_expiry_rejects_session_without_recent_activity(auth_store):
    issued = create_session("user-a", "membership-a", now=NOW)
    _check_security(validate_session(issued.session_token, now=NOW + timedelta(minutes=30)) is None,
                    "An idle-expired session remained valid.")


def test_csrf_validation_uses_independent_hash_and_requires_active_session(auth_store):
    issued = create_session("user-a", "membership-a", now=NOW)
    context = validate_session(issued.session_token, now=NOW + timedelta(minutes=1))
    assert context is not None
    _check_security(validate_csrf_token(context, issued.csrf_token, now=NOW + timedelta(minutes=1)),
                    "The correct CSRF token did not verify.")
    _check_security(not validate_csrf_token(context, issued.session_token, now=NOW + timedelta(minutes=1)),
                    "A session token was accepted as a CSRF token.")
    _check_security(not validate_csrf_token(context, "malformed", now=NOW + timedelta(minutes=1)),
                    "A malformed CSRF token was accepted.")
    _check_security(revoke_session(issued.session_token, now=NOW + timedelta(minutes=2)),
                    "Active session could not be revoked.")
    _check_security(not validate_csrf_token(context, issued.csrf_token, now=NOW + timedelta(minutes=2)),
                    "CSRF token remained valid after session revocation.")


def test_revoke_one_user_and_disabled_membership_sessions(auth_store):
    first = create_session("user-a", "membership-a", now=NOW)
    second = create_session("user-a", "membership-b", now=NOW)
    _check_security(revoke_session(first.session_token, now=NOW + timedelta(minutes=1)),
                    "Active session could not be revoked.")
    _check_security(not revoke_session(first.session_token, now=NOW + timedelta(minutes=1)),
                    "Repeated session revocation unexpectedly succeeded.")
    _check_security(validate_session(first.session_token, now=NOW + timedelta(minutes=1)) is None,
                    "Revoked session remained valid.")
    _check_security(validate_session(second.session_token, now=NOW + timedelta(minutes=1)) is not None,
                    "Independent session was unexpectedly revoked.")

    connection = sqlite3.connect(auth_store)
    connection.execute("UPDATE app_user_memberships SET is_enabled=0 WHERE id='membership-b'")
    connection.commit()
    connection.close()
    assert revoke_disabled_membership_sessions("membership-b", now=NOW + timedelta(minutes=2)) == 1
    _check_security(validate_session(second.session_token, now=NOW + timedelta(minutes=2)) is None,
                    "Disabled-membership session remained valid.")

    third = create_session("user-a", "membership-a", now=NOW)
    fourth = create_session("user-a", "membership-a", now=NOW)
    assert revoke_all_user_sessions("user-a", now=NOW + timedelta(minutes=3)) == 2
    _check_security(validate_session(third.session_token, now=NOW + timedelta(minutes=3)) is None,
                    "User-wide revocation left a session active.")
    _check_security(validate_session(fourth.session_token, now=NOW + timedelta(minutes=3)) is None,
                    "User-wide revocation left a session active.")


def test_membership_company_isolation_comes_from_database(auth_store):
    issued = create_session("user-a", "membership-b", now=NOW)
    assert issued.context.company_id == "company-b"
    assert issued.context.employee_id == "EMP-B"
    with pytest.raises(TypeError):
        create_session("user-a", "membership-a", company_id="company-b", now=NOW)


def test_session_insert_failure_rolls_back_and_closes_operational_connection(auth_store, monkeypatch):
    setup = sqlite3.connect(auth_store)
    setup.execute(
        "CREATE TRIGGER abort_auth_session BEFORE INSERT ON app_sessions "
        "BEGIN SELECT RAISE(ABORT, 'injected test failure'); END"
    )
    setup.commit()
    setup.close()

    original_connect = sqlite3.connect
    observed = []

    class TrackedConnection(sqlite3.Connection):
        def close(self):
            observed.append("closed")
            return super().close()

    def tracked_connect(*args, **kwargs):
        kwargs["factory"] = TrackedConnection
        return original_connect(*args, **kwargs)

    monkeypatch.setattr(operational_db.sqlite3, "connect", tracked_connect)
    with pytest.raises(sqlite3.IntegrityError, match="injected test failure"):
        create_session("user-a", "membership-a", now=NOW)
    assert observed == ["closed"]
    assert _read(auth_store, "SELECT id FROM app_sessions") == []


def test_successful_session_operation_closes_operational_connection(auth_store, monkeypatch):
    original_connect = sqlite3.connect
    observed = []

    class TrackedConnection(sqlite3.Connection):
        def close(self):
            observed.append("closed")
            return super().close()

    def tracked_connect(*args, **kwargs):
        kwargs["factory"] = TrackedConnection
        return original_connect(*args, **kwargs)

    monkeypatch.setattr(operational_db.sqlite3, "connect", tracked_connect)
    create_session("user-a", "membership-a", now=NOW)
    assert observed == ["closed"]
