
from datetime import datetime, timedelta, timezone
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
import pytest

from app import main, operational_db
from app.account_provisioning import (
    ADMIN_BOOTSTRAP_AUTHORIZATION,
    ProvisioningRejected,
    activate_account,
    bootstrap_initial_admin,
    provision_employee_account,
)
from app.password_security import verify_password
from app.session_tokens import token_hash
from scripts.migrate_operational import apply_sqlite


ORIGIN = "http://localhost:5173"


@pytest.fixture
def account_store(tmp_path, monkeypatch):
    path = tmp_path / "account-provisioning.sqlite3"
    assert apply_sqlite(path) is True
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA foreign_keys=ON")
    now = datetime.now(timezone.utc).isoformat()
    connection.execute(
        "INSERT INTO app_companies(company_id,name,created_at,updated_at) VALUES(?,?,?,?)",
        ("company-a", "Example Co", now, now),
    )
    connection.execute(
        "INSERT INTO app_employees(employee_pk,company_id,employee_id,department_id,grade,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?)",
        ("employee-pk-a", "company-a", "EMP-A", None, "standard", now, now),
    )
    connection.commit()
    connection.close()
    monkeypatch.setattr(operational_db, "APP_DATABASE_BACKEND", "sqlite")
    monkeypatch.setattr(operational_db, "APP_DATABASE_PATH", path)
    return path, str(path.resolve())


def _rows(path, sql, values=()):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        return connection.execute(sql, values).fetchall()
    finally:
        connection.close()


def test_employee_provisioning_creates_employee_only_role_and_hashed_invitation(account_store):
    path, target = account_store
    result = provision_employee_account(
        email=" Employee@Example.test ",
        company_id="company-a",
        employee_id="EMP-A",
        confirm_target=target,
    )

    assert len(result.activation_token) == 43
    assert result.expires_at > datetime.now(timezone.utc)
    assert result.activation_token not in repr(result)
    user = _rows(path, "SELECT id,normalized_email,password_hash FROM app_users")[0]
    membership = _rows(path, "SELECT id,user_id,company_id,employee_id FROM app_user_memberships")[0]
    role = _rows(path, "SELECT role FROM app_membership_roles")[0]
    token = _rows(path, "SELECT token_hash,membership_id,expires_at FROM app_password_setup_tokens")[0]
    assert user["normalized_email"] == "employee@example.test"
    assert user["password_hash"] is None
    assert membership["user_id"] == user["id"] and membership["employee_id"] == "EMP-A"
    assert role["role"] == "EMPLOYEE"
    assert token["token_hash"] == token_hash(result.activation_token)
    assert token["token_hash"] != result.activation_token
    assert token["membership_id"] == membership["id"]

    events = _rows(path, "SELECT event_type,metadata_json FROM app_audit_events ORDER BY event_type")
    assert {row["event_type"] for row in events} == {
        "EMPLOYEE_ACCOUNT_PROVISIONED",
        "INVITATION_CREATED",
    }
    assert all(result.activation_token not in row["metadata_json"] for row in events)


def test_employee_provisioning_prevents_duplicate_account_associations(account_store):
    path, target = account_store
    provision_employee_account(
        email="person@example.test",
        company_id="company-a",
        employee_id="EMP-A",
        confirm_target=target,
    )
    with pytest.raises(ProvisioningRejected, match="rejected"):
        provision_employee_account(
            email="PERSON@example.test",
            company_id="company-a",
            employee_id="EMP-A",
            confirm_target=target,
        )
    assert len(_rows(path, "SELECT id FROM app_users")) == 1
    assert len(_rows(path, "SELECT id FROM app_user_memberships")) == 1
    assert len(_rows(path, "SELECT id FROM app_membership_roles")) == 1
    assert _rows(path, "SELECT event_type FROM app_audit_events WHERE event_type='EMPLOYEE_PROVISIONING_FAILED'")


@pytest.mark.parametrize(
    "company_id,employee_id",
    [
        ("company-a", "MISSING"),
        ("missing-company", "EMP-A"),
    ],
)
def test_invalid_company_employee_relation_rolls_back_account_creation(
    account_store, company_id, employee_id
):
    path, target = account_store
    with pytest.raises(ProvisioningRejected):
        provision_employee_account(
            email="person@example.test",
            company_id=company_id,
            employee_id=employee_id,
            confirm_target=target,
        )
    for table in (
        "app_users",
        "app_user_memberships",
        "app_membership_roles",
        "app_password_setup_tokens",
    ):
        assert _rows(path, f"SELECT * FROM {table}") == []


def test_employee_provisioning_rolls_back_after_mid_transaction_failure(account_store):
    path, target = account_store
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TRIGGER fail_employee_role BEFORE INSERT ON app_membership_roles "
        "BEGIN SELECT RAISE(ABORT,'injected role failure'); END"
    )
    connection.commit()
    connection.close()

    with pytest.raises(ProvisioningRejected):
        provision_employee_account(
            email="rollback@example.test",
            company_id="company-a",
            employee_id="EMP-A",
            confirm_target=target,
        )
    for table in (
        "app_users",
        "app_user_memberships",
        "app_membership_roles",
        "app_password_setup_tokens",
    ):
        assert _rows(path, f"SELECT * FROM {table}") == []
    failure = _rows(path, "SELECT event_type,metadata_json FROM app_audit_events")
    assert len(failure) == 1
    assert failure[0]["event_type"] == "EMPLOYEE_PROVISIONING_FAILED"
    assert "injected role failure" not in failure[0]["metadata_json"]


@pytest.mark.parametrize(
    "disabled_table,disabled_id",
    [
        ("app_users", "user"),
        ("app_user_memberships", "membership"),
    ],
)
def test_activation_rejects_disabled_principal(account_store, disabled_table, disabled_id):
    path, target = account_store
    now = datetime.now(timezone.utc)
    result = provision_employee_account(
        email=f"{disabled_id}@example.test",
        company_id="company-a",
        employee_id="EMP-A",
        confirm_target=target,
        now=now,
    )
    if disabled_table == "app_users":
        user_id = _rows(path, "SELECT id FROM app_users")[0]["id"]
        query = "UPDATE app_users SET is_enabled=0 WHERE id=?"
        value = user_id
    else:
        membership_id = _rows(path, "SELECT id FROM app_user_memberships")[0]["id"]
        query = "UPDATE app_user_memberships SET is_enabled=0 WHERE id=?"
        value = membership_id
    connection = sqlite3.connect(path)
    connection.execute(query, (value,))
    connection.commit()
    connection.close()

    assert not activate_account(
        result.activation_token,
        "valid-employee-password",
        now=now,
    )
    assert _rows(path, "SELECT password_hash FROM app_users")[0]["password_hash"] is None
    assert _rows(path, "SELECT consumed_at FROM app_password_setup_tokens")[0]["consumed_at"] is None
    assert _rows(path, "SELECT event_type FROM app_audit_events WHERE event_type='ACCOUNT_ACTIVATION_FAILED'")


def test_expired_invitation_is_rejected_and_audited(account_store):
    path, target = account_store
    now = datetime.now(timezone.utc)
    result = provision_employee_account(
        email="expired@example.test",
        company_id="company-a",
        employee_id="EMP-A",
        confirm_target=target,
        now=now,
    )
    assert not activate_account(
        result.activation_token,
        "valid-employee-password",
        now=result.expires_at + timedelta(seconds=1),
    )
    assert _rows(path, "SELECT password_hash FROM app_users")[0]["password_hash"] is None
    event = _rows(
        path,
        "SELECT metadata_json FROM app_audit_events WHERE event_type='ACCOUNT_ACTIVATION_FAILED'",
    )[0]
    assert json.loads(event["metadata_json"]) == {"reason_code": "expired"}
    assert result.activation_token not in event["metadata_json"]


def test_activation_sets_argon2_password_and_is_single_use(account_store):
    path, target = account_store
    now = datetime.now(timezone.utc)
    password = "Correct horse battery 17!"
    result = provision_employee_account(
        email="activate@example.test",
        company_id="company-a",
        employee_id="EMP-A",
        confirm_target=target,
        now=now,
    )
    assert activate_account(result.activation_token, password, now=now + timedelta(minutes=1))
    encoded = _rows(path, "SELECT password_hash FROM app_users")[0]["password_hash"]
    assert encoded.startswith("$argon2id$")
    assert verify_password(password, encoded)
    assert _rows(path, "SELECT consumed_at FROM app_password_setup_tokens")[0]["consumed_at"] is not None
    assert not activate_account(
        result.activation_token,
        password,
        now=now + timedelta(minutes=2),
    )
    assert len(_rows(path, "SELECT id FROM app_audit_events WHERE event_type='ACCOUNT_ACTIVATED'")) == 1
    assert all(
        password not in row["metadata_json"]
        for row in _rows(path, "SELECT metadata_json FROM app_audit_events")
    )


def test_concurrent_activation_consumes_token_once(account_store):
    path, target = account_store
    result = provision_employee_account(
        email="race@example.test",
        company_id="company-a",
        employee_id="EMP-A",
        confirm_target=target,
    )

    def activate(_):
        return activate_account(
            result.activation_token,
            "correct-concurrent-password",
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(activate, range(2)))
    assert sorted(outcomes) == [False, True]
    assert len(_rows(path, "SELECT id FROM app_audit_events WHERE event_type='ACCOUNT_ACTIVATED'")) == 1


def test_activation_failure_rolls_back_password_and_token_consumption(account_store):
    path, target = account_store
    result = provision_employee_account(
        email="rollback@example.test",
        company_id="company-a",
        employee_id="EMP-A",
        confirm_target=target,
    )
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TRIGGER fail_activation_audit BEFORE INSERT ON app_audit_events "
        "WHEN NEW.event_type='ACCOUNT_ACTIVATED' BEGIN SELECT RAISE(ABORT,'test fault'); END"
    )
    connection.commit()
    connection.close()
    with pytest.raises(sqlite3.IntegrityError):
        activate_account(
            result.activation_token,
            "rollback-test-password",
        )
    assert _rows(path, "SELECT password_hash FROM app_users")[0]["password_hash"] is None
    assert _rows(path, "SELECT consumed_at FROM app_password_setup_tokens")[0]["consumed_at"] is None


def test_employee_cannot_receive_admin_role_and_bootstrap_is_explicit_one_time(account_store):
    path, target = account_store
    employee = provision_employee_account(
        email="employee@example.test",
        company_id="company-a",
        employee_id="EMP-A",
        confirm_target=target,
    )
    assert _rows(
        path,
        "SELECT role FROM app_membership_roles WHERE membership_id=?",
        (employee.membership_id,),
    )[0]["role"] == "EMPLOYEE"
    with pytest.raises(ProvisioningRejected):
        bootstrap_initial_admin(
            email="admin@example.test",
            company_id="company-a",
            confirm_target=target,
            authorization="",
        )
    admin = bootstrap_initial_admin(
        email="admin@example.test",
        company_id="company-a",
        confirm_target=target,
        authorization=ADMIN_BOOTSTRAP_AUTHORIZATION,
    )
    assert _rows(
        path,
        "SELECT role FROM app_membership_roles WHERE membership_id=?",
        (admin.membership_id,),
    )[0]["role"] == "ADMIN"
    assert len(_rows(path, "SELECT * FROM app_admin_bootstrap")) == 1
    with pytest.raises(ProvisioningRejected):
        bootstrap_initial_admin(
            email="second-admin@example.test",
            company_id="company-a",
            confirm_target=target,
            authorization=ADMIN_BOOTSTRAP_AUTHORIZATION,
        )
    assert len(_rows(path, "SELECT id FROM app_users")) == 2
    assert len(_rows(path, "SELECT id FROM app_audit_events WHERE event_type='ADMIN_BOOTSTRAP_COMPLETED'")) == 1
    assert len(_rows(path, "SELECT id FROM app_audit_events WHERE event_type='ADMIN_BOOTSTRAP_FAILED'")) == 1


def test_bootstrap_requires_exact_operational_target(account_store):
    _path, target = account_store
    with pytest.raises(ProvisioningRejected):
        bootstrap_initial_admin(
            email="admin@example.test",
            company_id="company-a",
            confirm_target=target + ".other",
            authorization=ADMIN_BOOTSTRAP_AUTHORIZATION,
        )


def test_concurrent_bootstrap_creates_only_one_initial_admin(account_store):
    path, target = account_store

    def bootstrap(email):
        try:
            bootstrap_initial_admin(
                email=email,
                company_id="company-a",
                confirm_target=target,
                authorization=ADMIN_BOOTSTRAP_AUTHORIZATION,
            )
            return "created"
        except ProvisioningRejected:
            return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(
            bootstrap,
            ("first-admin@example.test", "second-admin@example.test"),
        ))
    assert sorted(outcomes) == ["created", "rejected"]
    assert len(_rows(path, "SELECT id FROM app_users")) == 1
    assert len(_rows(path, "SELECT id FROM app_membership_roles WHERE role='ADMIN'")) == 1
    assert len(_rows(path, "SELECT * FROM app_admin_bootstrap")) == 1


def test_activation_endpoint_does_not_return_or_echo_activation_token(account_store, monkeypatch):
    path, target = account_store
    result = provision_employee_account(
        email="api-activation@example.test",
        company_id="company-a",
        employee_id="EMP-A",
        confirm_target=target,
    )
    monkeypatch.setattr(main, "AUTH_ENABLED", True)
    monkeypatch.setattr(main, "AUTH_ALLOWED_ORIGINS", (ORIGIN,))
    client = TestClient(main.app, base_url="https://testserver")
    response = client.post(
        "/auth/activate",
        headers={"Origin": ORIGIN},
        json={
            "activation_token": result.activation_token,
            "password": "valid-api-password",
        },
    )
    assert response.status_code == 200
    assert response.json() == {"activated": True}
    assert result.activation_token not in response.text

    bad_secret = "A" * 43
    failed = client.post(
        "/auth/activate",
        headers={"Origin": ORIGIN},
        json={
            "activation_token": bad_secret,
            "password": "valid-api-password",
        },
    )
    assert failed.status_code == 400
    assert bad_secret not in failed.text


def test_wrong_operational_target_is_rejected_without_mutation(account_store):
    path, target = account_store
    with pytest.raises(ProvisioningRejected):
        provision_employee_account(
            email="person@example.test",
            company_id="company-a",
            employee_id="EMP-A",
            confirm_target=target + ".wrong",
        )
    assert _rows(path, "SELECT id FROM app_users") == []
