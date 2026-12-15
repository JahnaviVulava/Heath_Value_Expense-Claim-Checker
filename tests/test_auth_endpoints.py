from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from http.cookies import SimpleCookie
import sqlite3

from fastapi.testclient import TestClient
import pytest

from app import auth_repository, main, operational_db
from app.password_security import hash_password
from app.session_service import create_session, revoke_session
from scripts.migrate_operational import apply_sqlite


ORIGIN = "http://localhost:5173"
SESSION_COOKIE = "__Host-test_session"
CSRF_COOKIE = f"{SESSION_COOKIE}_csrf"
CSRF_HEADER = "X-CSRF-Token"
RATE_KEY = "test-only-rate-key-with-32-bytes-minimum"


def _check(condition, message):
    if not condition:
        pytest.fail(message)


@pytest.fixture
def auth_client(tmp_path, monkeypatch):
    path = tmp_path / "auth-endpoints.sqlite3"
    assert apply_sqlite(path) is True
    now = datetime.now(timezone.utc).isoformat()
    password_hash = hash_password("valid-test-password-123")
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute(
        "INSERT INTO app_companies(company_id, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
        ("company-auth", "Auth Test Company", now, now),
    )
    connection.executemany(
        "INSERT INTO app_users(id, normalized_email, password_hash, is_enabled, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [("user-active", "alice@example.test", password_hash, 1, now, now),
         ("user-disabled", "disabled@example.test", password_hash, 0, now, now),
         ("user-no-membership", "nomembership@example.test", password_hash, 1, now, now)],
    )
    connection.executemany(
        "INSERT INTO app_user_memberships(id, user_id, company_id, employee_id, is_enabled, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [("membership-active", "user-active", "company-auth", None, 1, now, now),
         ("membership-disabled", "user-disabled", "company-auth", None, 1, now, now),
         ("membership-disabled-only", "user-no-membership", "company-auth", None, 0, now, now)],
    )
    connection.commit()
    connection.close()

    monkeypatch.setattr(operational_db, "APP_DATABASE_BACKEND", "sqlite")
    monkeypatch.setattr(operational_db, "APP_DATABASE_PATH", path)
    monkeypatch.setattr(auth_repository, "AUTH_RATE_LIMIT_KEY", RATE_KEY)
    monkeypatch.setattr(main, "AUTH_ENABLED", True)
    monkeypatch.setattr(main, "AUTH_COOKIE_NAME", SESSION_COOKIE)
    monkeypatch.setattr(main, "CSRF_COOKIE_NAME", CSRF_COOKIE)
    monkeypatch.setattr(main, "AUTH_COOKIE_SECURE", True)
    monkeypatch.setattr(main, "AUTH_COOKIE_SAMESITE", "lax")
    monkeypatch.setattr(main, "AUTH_ALLOWED_ORIGINS", (ORIGIN,))
    return TestClient(main.app, base_url="https://testserver"), path


def _login(client, email="alice@example.test", password="valid-test-password-123"):
    return client.post(
        "/auth/login",
        headers={"Origin": ORIGIN},
        json={"email": email, "password": password},
    )


@pytest.mark.parametrize("request_kind", ["oversized", "wrong_type", "malformed_json"])
def test_login_validation_errors_never_echo_password_input(auth_client, request_kind):
    client, _path = auth_client
    secret = "sensitive-login-probe-" * 60
    if request_kind == "oversized":
        response = client.post(
            "/auth/login", headers={"Origin": ORIGIN},
            json={"email": "alice@example.test", "password": secret},
        )
    elif request_kind == "wrong_type":
        response = client.post(
            "/auth/login", headers={"Origin": ORIGIN},
            json={"email": "alice@example.test", "password": {"value": secret}},
        )
    else:
        response = client.post(
            "/auth/login", headers={"Origin": ORIGIN, "Content-Type": "application/json"},
            content=f'{{"email":"alice@example.test","password":"{secret}",broken}}',
        )

    assert response.status_code == 422
    assert secret not in response.text
    assert "input" not in response.text
    assert response.json()["detail"]


def test_valid_login_sets_session_and_csrf_cookies_without_returning_tokens(auth_client):
    client, path = auth_client
    response = _login(client)

    assert response.status_code == 200
    assert response.json() == {"authenticated": True}
    set_cookies = response.headers.get_list("set-cookie")
    parsed = SimpleCookie()
    for value in set_cookies:
        parsed.load(value)
    session = parsed[SESSION_COOKIE]
    csrf = parsed[CSRF_COOKIE]
    _check(session["httponly"] and session["secure"] and csrf["secure"],
           "Cookie HttpOnly/Secure attributes were not set as configured.")
    _check(session["samesite"] == csrf["samesite"] == "lax", "Cookie SameSite attributes were incorrect.")
    _check(session["path"] == csrf["path"] == "/", "Cookie paths were incorrect.")
    _check(csrf["httponly"] == "", "CSRF cookie must be readable by the frontend.")
    _check(session["max-age"] == csrf["max-age"] == "43200", "Cookie max-age did not use the absolute lifetime.")
    _check(not session["domain"] and not csrf["domain"],
           "Host-scoped authentication cookies must not set Domain.")
    _check(session.value not in response.text and csrf.value not in response.text,
           "Raw authentication token appeared in login JSON.")
    assert response.headers.get("access-control-allow-origin") == ORIGIN
    assert response.headers.get("access-control-allow-credentials") == "true"

    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        row = connection.execute(
            "SELECT session_token_hash, csrf_token_hash FROM app_sessions"
        ).fetchone()
        assert row is not None
        _check(row["session_token_hash"] != session.value and row["csrf_token_hash"] != csrf.value,
               "Raw token was persisted instead of a digest.")
    finally:
        connection.close()


def test_login_failures_are_generic_for_wrong_unknown_disabled_and_unavailable_membership(auth_client):
    client, _ = auth_client
    responses = [
        _login(client, password="wrong-password-value"),
        _login(client, email="unknown@example.test"),
        _login(client, email="disabled@example.test"),
        _login(client, email="nomembership@example.test"),
    ]
    assert [response.status_code for response in responses] == [401, 401, 401, 401]
    assert [response.json() for response in responses] == [
        {"detail": "Authentication failed."}
    ] * len(responses)


def test_login_throttles_repeated_failures_with_same_generic_detail(auth_client):
    client, _ = auth_client
    failures = [_login(client, password="incorrect-password-value") for _ in range(5)]
    blocked = _login(client, password="valid-test-password-123")

    assert [response.status_code for response in failures] == [401] * 5
    assert blocked.status_code == 429
    assert blocked.json() == failures[-1].json() == {"detail": "Authentication failed."}


def test_account_throttle_is_scoped_to_account_and_source(auth_client):
    _client, _path = auth_client
    now = datetime.now(timezone.utc)
    for _ in range(auth_repository.ACCOUNT_ATTEMPT_LIMIT):
        assert auth_repository.admit_login_attempt("victim@example.test", "attacker-source", now)
    assert not auth_repository.admit_login_attempt("victim@example.test", "attacker-source", now)
    # Attempts from one source cannot impose an account-wide lockout on another.
    assert auth_repository.admit_login_attempt("victim@example.test", "user-source", now)


def test_source_rate_limit_spans_different_account_identifiers(auth_client):
    _client, _path = auth_client
    now = datetime.now(timezone.utc)
    admitted = [
        auth_repository.admit_login_attempt(f"person-{index}@example.test", "single-source", now)
        for index in range(auth_repository.SOURCE_ATTEMPT_LIMIT)
    ]
    blocked = auth_repository.admit_login_attempt("another@example.test", "single-source", now)
    assert all(admitted)
    assert not blocked


def test_concurrent_login_attempts_are_serialized_by_sqlite_rate_limit(auth_client):
    _client, _path = auth_client

    def attempt(_):
        with TestClient(main.app, base_url="https://testserver") as client:
            return _login(client, password="incorrect-password-value").status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(attempt, range(8)))
    assert statuses.count(401) == 5
    assert statuses.count(429) == 3


def test_successful_login_resets_rate_limit_state(auth_client):
    client, path = auth_client
    for _ in range(4):
        assert _login(client, password="incorrect-password-value").status_code == 401
    assert _login(client).status_code == 200

    connection = sqlite3.connect(path)
    try:
        account = connection.execute(
            "SELECT failure_count, blocked_until FROM app_login_attempts WHERE key_type='account'"
        ).fetchone()
    finally:
        connection.close()
    assert account == (0, None)


def test_login_attempt_storage_uses_hmac_digests_not_email_or_source(auth_client):
    client, path = auth_client
    assert _login(client, password="incorrect-password-value").status_code == 401
    connection = sqlite3.connect(path)
    try:
        rows = connection.execute(
            "SELECT key_type, key_hash FROM app_login_attempts ORDER BY key_type"
        ).fetchall()
    finally:
        connection.close()
    assert [row[0] for row in rows] == ["account", "source"]
    _check(all(len(row[1]) == 64 for row in rows), "Rate-limit keys were not stored as digests.")
    _check(all("alice@example.test" not in row[1] and "testclient" not in row[1] for row in rows),
           "Raw account or source identifier was stored in the rate-limit table.")


def test_old_login_attempt_rows_are_pruned(auth_client):
    _client, path = auth_client
    connection = sqlite3.connect(path)
    connection.execute(
        "INSERT INTO app_login_attempts(id,key_type,key_hash,failure_count,window_started_at,updated_at) "
        "VALUES('stale-attempt','account',?,1,'2000-01-01T00:00:00+00:00','2000-01-01T00:00:00+00:00')",
        ("f" * 64,),
    )
    connection.commit()
    connection.close()
    assert auth_repository.admit_login_attempt(
        "fresh@example.test", "testclient", datetime.now(timezone.utc)
    )
    connection = sqlite3.connect(path)
    try:
        assert connection.execute(
            "SELECT count(*) FROM app_login_attempts WHERE id='stale-attempt'"
        ).fetchone()[0] == 0
    finally:
        connection.close()


def test_login_rejects_missing_or_unapproved_origin_before_authentication(auth_client):
    client, path = auth_client
    response = client.post("/auth/login", json={"email": "alice@example.test", "password": "bad-password"})
    assert response.status_code == 403
    assert response.json() == {"detail": "Request origin is not allowed."}
    connection = sqlite3.connect(path)
    try:
        assert connection.execute("SELECT count(*) FROM app_login_attempts").fetchone()[0] == 0
    finally:
        connection.close()


def test_csrf_header_is_allowed_by_credentialed_cors_preflight(auth_client):
    client, _ = auth_client
    response = client.options(
        "/auth/logout",
        headers={
            "Origin": ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": f"content-type,{CSRF_HEADER.lower()}",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == ORIGIN
    assert response.headers.get("access-control-allow-credentials") == "true"
    assert CSRF_HEADER.lower() in response.headers.get("access-control-allow-headers", "").lower()


def test_auth_me_returns_only_server_derived_profile_and_membership(auth_client):
    client, _ = auth_client
    assert _login(client).status_code == 200
    response = client.get("/auth/me")

    assert response.status_code == 200
    body = response.json()
    assert body == {
        "user": {"id": "user-active", "email": "alice@example.test"},
        "membership": {
            "id": "membership-active", "company_id": "company-auth",
            "company_name": "Auth Test Company", "employee_id": None, "roles": [],
        },
    }
    assert "password_hash" not in response.text
    assert "session_token_hash" not in response.text
    assert body["membership"]["roles"] == [] and "permissions" not in body


def test_auth_me_rejects_an_origin_outside_auth_allowed_origins(auth_client):
    client, _ = auth_client
    assert _login(client).status_code == 200
    response = client.get("/auth/me", headers={"Origin": "https://untrusted.example"})
    assert response.status_code == 403
    assert response.json() == {"detail": "Request origin is not allowed."}


@pytest.mark.parametrize("mode", ["expired", "revoked"])
def test_auth_me_rejects_expired_and_revoked_sessions(auth_client, mode):
    client, _ = auth_client
    now = datetime.now(timezone.utc)
    issued = create_session(
        "user-active", "membership-active",
        now=now - timedelta(minutes=31) if mode == "expired" else now,
    )
    if mode == "revoked":
        assert revoke_session(issued.session_token)
    client.cookies.set(SESSION_COOKIE, issued.session_token, domain="testserver.local", path="/")
    response = client.get("/auth/me")
    assert response.status_code == 401
    assert response.json() == {"detail": "Authentication failed."}


@pytest.mark.parametrize("csrf_mode", ["missing", "invalid"])
def test_logout_requires_valid_csrf_and_preserves_session_on_failure(auth_client, csrf_mode):
    client, _ = auth_client
    assert _login(client).status_code == 200
    headers = {"Origin": ORIGIN}
    if csrf_mode == "invalid":
        headers[CSRF_HEADER] = "A" * 43
    response = client.post("/auth/logout", headers=headers)

    assert response.status_code == 403
    assert response.json() == {"detail": "CSRF validation failed."}
    assert client.get("/auth/me").status_code == 200


def test_logout_revokes_session_clears_cookies_and_is_idempotent(auth_client):
    client, _ = auth_client
    assert _login(client).status_code == 200
    csrf_value = client.cookies.get(CSRF_COOKIE)
    response = client.post(
        "/auth/logout", headers={"Origin": ORIGIN, CSRF_HEADER: csrf_value}
    )
    assert response.status_code == 204
    deleted = response.headers.get_list("set-cookie")
    assert len(deleted) == 2
    assert all("Max-Age=0" in value for value in deleted)
    assert all("Path=/" in value and "Secure" in value and "SameSite=lax" in value for value in deleted)
    assert any(SESSION_COOKIE in value and "HttpOnly" in value for value in deleted)
    assert not any(CSRF_COOKIE in value and "HttpOnly" in value for value in deleted)
    assert client.post("/auth/logout", headers={"Origin": ORIGIN}).status_code == 204
    assert client.get("/auth/me").status_code == 401


def test_auth_routes_are_hidden_when_authentication_is_disabled(auth_client, monkeypatch):
    client, _ = auth_client
    monkeypatch.setattr(main, "AUTH_ENABLED", False)
    assert _login(client).status_code == 404
    assert client.get("/auth/me").status_code == 404
    assert client.post("/auth/logout", headers={"Origin": ORIGIN}).status_code == 404


@pytest.mark.parametrize("environment", ["development", "test"])
def test_claim_check_remains_available_in_development_and_testing(auth_client, monkeypatch, environment):
    client, _path = auth_client
    monkeypatch.setattr(main, "APP_ENV", environment)
    monkeypatch.setattr(main, "evaluate_claim", lambda claim: {"decision": "NEEDS_INFO"})

    response = client.post("/claims/check", json={"claim_id": "C-1", "employee_id": "E-1"})

    assert response.status_code == 200
    assert response.json() == {"decision": "NEEDS_INFO"}


def test_claim_check_is_hidden_in_production_even_when_authentication_is_enabled(auth_client, monkeypatch):
    client, _path = auth_client
    monkeypatch.setattr(main, "APP_ENV", "production")
    monkeypatch.setattr(main, "AUTH_ENABLED", True)
    monkeypatch.setattr(main, "evaluate_claim", lambda _claim: pytest.fail("claim evaluator must not run"))

    response = client.post("/claims/check", json={"claim_id": "C-1", "employee_id": "E-1"})

    assert response.status_code == 404
    assert response.json() == {"detail": "Not found."}
