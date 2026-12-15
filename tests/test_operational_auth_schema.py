import sqlite3

import pytest

from scripts.migrate_operational import apply_sqlite


@pytest.fixture
def auth_db(tmp_path):
    path = tmp_path / "auth-operational.sqlite3"
    assert apply_sqlite(path) is True
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute(
        "INSERT INTO app_companies(company_id, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
        ("co-a", "Example Co", "t0", "t0"),
    )
    connection.execute(
        "INSERT INTO app_departments(department_id, company_id, name, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?)", ("dept-a", "co-a", "Finance", "t0", "t0"),
    )
    connection.execute(
        "INSERT INTO app_employees(employee_pk, company_id, employee_id, department_id, grade, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)", ("emp-pk-a", "co-a", "emp-a", "dept-a", "standard", "t0", "t0"),
    )
    connection.execute(
        "INSERT INTO app_users(id, normalized_email, created_at, updated_at) VALUES (?, ?, ?, ?)",
        ("user-a", "person@example.com", "t0", "t0"),
    )
    connection.execute(
        "INSERT INTO app_user_memberships(id, user_id, company_id, employee_id, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?)", ("membership-a", "user-a", "co-a", "emp-a", "t0", "t0"),
    )
    connection.commit()
    try:
        yield connection, path
    finally:
        connection.close()


def test_auth_migration_creates_tables_indexes_and_tracks_repeat_invocation(auth_db):
    connection, path = auth_db
    expected = {
        "app_users", "app_user_memberships", "app_membership_roles", "app_sessions",
        "app_login_attempts", "app_password_setup_tokens", "app_audit_events",
    }
    actual = {
        row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'app_%'"
        )
    }
    assert expected <= actual
    assert connection.execute(
        "SELECT 1 FROM app_schema_migrations WHERE version='003_auth_schema'"
    ).fetchone()
    indexes = {
        row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name LIKE 'idx_app_%'"
        )
    }
    assert "idx_app_sessions_expiry" in indexes
    assert "idx_app_audit_company_created" in indexes
    assert "idx_app_login_attempts_updated" in indexes
    assert apply_sqlite(path) is False


def test_membership_company_employee_and_duplicate_constraints(auth_db):
    connection, _ = auth_db
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO app_user_memberships(id, user_id, company_id, employee_id, created_at, updated_at) "
            "VALUES ('membership-b', 'user-a', 'co-a', 'emp-a', 't0', 't0')"
        )
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO app_user_memberships(id, user_id, company_id, employee_id, created_at, updated_at) "
            "VALUES ('membership-c', 'user-a', 'co-a', 'unknown-employee', 't0', 't0')"
        )
    connection.execute(
        "INSERT INTO app_companies(company_id, name, created_at, updated_at) VALUES ('co-b', 'Other Co', 't0', 't0')"
    )
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO app_user_memberships(id, user_id, company_id, employee_id, created_at, updated_at) "
            "VALUES ('membership-d', 'user-a', 'co-b', 'emp-a', 't0', 't0')"
        )


def test_roles_are_scoped_validated_and_unique_per_membership(auth_db):
    connection, _ = auth_db
    role = (
        "INSERT INTO app_membership_roles(id, membership_id, company_id, role, assigned_at) "
        "VALUES (?, ?, ?, ?, ?)"
    )
    connection.execute(role, ("role-a", "membership-a", "co-a", "EMPLOYEE", "t0"))
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(role, ("role-b", "membership-a", "co-a", "EMPLOYEE", "t0"))
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(role, ("role-c", "membership-a", "co-a", "ROOT", "t0"))
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(role, ("role-d", "membership-a", "co-other", "FINANCE", "t0"))


def test_session_hashes_are_unique_membership_bound_and_have_expiry_order(auth_db):
    connection, _ = auth_db
    session_sql = (
        "INSERT INTO app_sessions(id, user_id, membership_id, session_token_hash, csrf_token_hash, "
        "created_at, last_seen_at, idle_expires_at, absolute_expires_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
    )
    values = ("session-a", "user-a", "membership-a", "session-hash-a", "csrf-hash-a", "t0", "t0", "t1", "t2")
    connection.execute(session_sql, values)
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(session_sql, ("session-b", "user-a", "membership-a", "session-hash-a", "csrf-hash-b", "t0", "t0", "t1", "t2"))
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(session_sql, ("session-c", "user-a", "membership-a", "session-hash-c", "csrf-hash-c", "t0", "t0", "t3", "t2"))
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(session_sql, ("session-d", "user-other", "membership-a", "session-hash-d", "csrf-hash-d", "t0", "t0", "t1", "t2"))


def test_activation_token_hash_is_unique_and_login_attempts_store_safe_keys(auth_db):
    connection, _ = auth_db
    token_sql = (
        "INSERT INTO app_password_setup_tokens(id, user_id, token_hash, created_at, expires_at) "
        "VALUES (?, ?, ?, ?, ?)"
    )
    connection.execute(token_sql, ("token-a", "user-a", "digest-a", "t0", "t1"))
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(token_sql, ("token-b", "user-a", "digest-a", "t0", "t1"))

    connection.execute(
        "INSERT INTO app_login_attempts(id, key_type, key_hash, failure_count, window_started_at, updated_at) "
        "VALUES ('attempt-a', 'account', 'safe-digest', 1, 't0', 't0')"
    )
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO app_login_attempts(id, key_type, key_hash, failure_count, window_started_at, updated_at) "
            "VALUES ('attempt-b', 'password', 'other', 1, 't0', 't0')"
        )


def test_auth_migration_is_last_explicit_version_and_postgresql_syntax_is_separate():
    from scripts.migrate_operational import MIGRATIONS

    auth_migration = next(migration for migration in MIGRATIONS if migration[0] == "003_auth_schema")
    assert auth_migration[1]["sqlite"].name == "003_auth_schema.sql"
    assert auth_migration[1]["postgresql"].name == "003_auth_schema.sql"
    auth_pg_sql = auth_migration[1]["postgresql"].read_text(encoding="utf-8")
    assert "TIMESTAMPTZ" in auth_pg_sql
    assert "BOOLEAN" in auth_pg_sql
    assert "PRAGMA" not in auth_pg_sql
    assert "DROP TABLE" not in auth_pg_sql.upper()
    assert MIGRATIONS[-4][0] == "004_login_attempt_retention"
    assert MIGRATIONS[-3][0] == "005_account_provisioning"
    assert MIGRATIONS[-2][0] == "006_policy_rag"
    assert MIGRATIONS[-1][0] == "007_kickoff_policy"
    sqlite_sql = MIGRATIONS[-3][1]["sqlite"].read_text(encoding="utf-8")
    pg_sql = MIGRATIONS[-3][1]["postgresql"].read_text(encoding="utf-8")
    for sql in (sqlite_sql, pg_sql):
        assert "membership_id" in sql
        assert "app_admin_bootstrap" in sql
        assert "FOREIGN KEY (membership_id, user_id)" in sql
        assert "DROP TABLE" not in sql.upper()
    assert "TIMESTAMPTZ" in pg_sql
