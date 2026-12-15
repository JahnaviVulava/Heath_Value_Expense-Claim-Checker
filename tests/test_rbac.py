from datetime import datetime, timezone
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import authorization, main, operational_db
from app.session_service import create_session
from scripts.migrate_operational import apply_sqlite


ORIGIN = "https://rbac.test"


@pytest.fixture
def rbac_env(tmp_path, monkeypatch):
    path = tmp_path / "rbac.sqlite3"
    assert apply_sqlite(path)
    now = datetime.now(timezone.utc).isoformat()
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys=ON")
    for company in ("co-a", "co-b"):
        db.execute("INSERT INTO app_companies(company_id,name,created_at,updated_at) VALUES(?,?,?,?)",
                   (company, company, now, now))
    for company, emp, pk in (("co-a", "emp-a", "pk-a"), ("co-a", "emp-b", "pk-b"),
                             ("co-a", "emp-d", "pk-d"), ("co-b", "emp-c", "pk-c")):
        db.execute("INSERT INTO app_employees(employee_pk,company_id,employee_id,grade,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                   (pk, company, emp, "G5", now, now))
    principals = [
        ("u-emp-a", "emp-a@example.test", "co-a", "emp-a", "EMPLOYEE"),
        ("u-emp-b", "emp-b@example.test", "co-a", "emp-b", "EMPLOYEE"),
        ("u-fin", "fin@example.test", "co-a", None, "FINANCE"),
        ("u-admin", "admin@example.test", "co-a", None, "ADMIN"),
        ("u-other", "other@example.test", "co-b", "emp-c", "EMPLOYEE"),
    ]
    for user, email, company, employee, role in principals:
        membership = "m-" + user
        db.execute("INSERT INTO app_users(id,normalized_email,is_enabled,created_at,updated_at) VALUES(?,?,1,?,?)",
                   (user, email, now, now))
        db.execute("INSERT INTO app_user_memberships(id,user_id,company_id,employee_id,is_enabled,created_at,updated_at) VALUES(?,?,?,?,1,?,?)",
                   (membership, user, company, employee, now, now))
        db.execute("INSERT INTO app_membership_roles(id,membership_id,company_id,role,assigned_at) VALUES(?,?,?,?,?)",
                   ("r-" + user, membership, company, role, now))
    db.commit(); db.close()
    monkeypatch.setattr(operational_db, "APP_DATABASE_BACKEND", "sqlite")
    monkeypatch.setattr(operational_db, "APP_DATABASE_PATH", path)
    for module in (authorization, main):
        monkeypatch.setattr(module, "AUTH_ENABLED", True)
        monkeypatch.setattr(module, "AUTH_COOKIE_NAME", "rbac_session")
        monkeypatch.setattr(module, "AUTH_CSRF_HEADER_NAME", "X-CSRF-Token")
        monkeypatch.setattr(module, "AUTH_ALLOWED_ORIGINS", (ORIGIN,))
    monkeypatch.setattr(main, "CSRF_COOKIE_NAME", "rbac_session_csrf")
    return path


def client_for(user_id, rbac_env):
    membership = "m-" + user_id
    issued = create_session(user_id, membership)
    client = TestClient(main.app, base_url=ORIGIN, headers={"Origin": ORIGIN, "X-CSRF-Token": issued.csrf_token})
    client.cookies.set("rbac_session", issued.session_token)
    client.cookies.set("rbac_session_csrf", issued.csrf_token)
    return client


def add_claim(path, claim_id, company, employee):
    now = datetime.now(timezone.utc).isoformat()
    db = sqlite3.connect(path)
    db.execute("""INSERT INTO app_claims(claim_record_id,company_id,employee_id,client_claim_id,idempotency_key,request_hash,
      amount_paise,workflow_status,created_at,updated_at) VALUES(?,?,?,?,?,?,100,'SUBMITTED',?,?)""",
      ("rec-" + claim_id, company, employee, claim_id, "key-" + claim_id, "hash", now, now))
    db.execute("INSERT INTO app_claim_decisions(decision_id,claim_record_id,decision,explanation,detected_issues_json,policy_rules_json,policy_version,created_at) VALUES(?,?,?,?,?,?,?,?)",
      ("dec-" + claim_id, "rec-" + claim_id, "APPROVE", "ok", "[]", "[]", "rules-v1", now))
    db.commit(); db.close()


def test_employee_claim_list_and_detail_are_owner_scoped(rbac_env):
    add_claim(rbac_env, "a-own", "co-a", "emp-a")
    add_claim(rbac_env, "a-other", "co-a", "emp-b")
    add_claim(rbac_env, "b-other", "co-b", "emp-c")
    client = client_for("u-emp-a", rbac_env)
    response = client.get("/claims")
    assert response.status_code == 200
    assert [row["claim_id"] for row in response.json()] == ["a-own"]
    assert client.get("/claims/a-own").status_code == 200
    assert client.get("/claims/a-other").status_code == 404
    assert client.get("/claims/b-other").status_code == 404


def test_finance_reads_company_but_not_other_company(rbac_env):
    add_claim(rbac_env, "a-own", "co-a", "emp-a")
    add_claim(rbac_env, "b-other", "co-b", "emp-c")
    client = client_for("u-fin", rbac_env)
    assert [row["claim_id"] for row in client.get("/claims").json()] == ["a-own"]
    assert client.get("/claims/b-other").status_code == 404


def test_submission_requires_auth_and_derives_employee_company_and_grade(rbac_env):
    payload = {"claim_id": "owned", "amount": "2.00", "category": "meal", "vendor": "Cafe",
               "bill_date": "2026-04-10", "invoice_number": "i-1", "bill_text": "VENDOR: Cafe\nTOTAL: 2.00"}
    assert TestClient(main.app, base_url=ORIGIN).post("/claims", json=payload).status_code == 401
    client = client_for("u-emp-a", rbac_env)
    forged = dict(payload, employee_id="emp-b", company_id="co-b")
    assert client.post("/claims", json=forged).status_code == 403
    assert client.post("/claims", json=payload, headers={"X-CSRF-Token": "invalid"}).status_code == 403
    response = client.post("/claims", json=payload)
    assert response.status_code == 200
    row = sqlite3.connect(rbac_env).execute(
        "SELECT company_id,employee_id,employee_grade FROM app_claims WHERE client_claim_id='owned'"
    ).fetchone()
    assert row == ("co-a", "emp-a", "G5")


@pytest.mark.parametrize("change", ["role", "membership_disabled", "user_disabled", "employee_changed", "company_changed"])
def test_authorization_is_revalidated_inside_submission_transaction(rbac_env, monkeypatch, change):
    client = client_for("u-emp-a", rbac_env)
    payload = {"claim_id": f"race-{change}", "amount": "2.00", "category": "meal", "vendor": "Cafe",
               "bill_date": "2026-04-10", "invoice_number": f"race-{change}",
               "bill_text": "VENDOR: Cafe\nDATE: 2026-04-10\nINVOICE: race\nTOTAL: 2.00"}
    submit = main.submit_claim
    mutated = False

    def change_authority_after_request_check(data, key, *, auth_context):
        nonlocal mutated
        if not mutated:
            db = sqlite3.connect(rbac_env)
            if change == "role":
                db.execute("DELETE FROM app_membership_roles WHERE membership_id='m-u-emp-a' AND role='EMPLOYEE'")
            elif change == "membership_disabled":
                db.execute("UPDATE app_user_memberships SET is_enabled=0 WHERE id='m-u-emp-a'")
            elif change == "user_disabled":
                db.execute("UPDATE app_users SET is_enabled=0 WHERE id='u-emp-a'")
            elif change == "employee_changed":
                db.execute("UPDATE app_user_memberships SET employee_id='emp-d' WHERE id='m-u-emp-a'")
            elif change == "company_changed":
                db.execute("DELETE FROM app_membership_roles WHERE membership_id='m-u-emp-a'")
                db.execute("UPDATE app_user_memberships SET company_id='co-b',employee_id=NULL WHERE id='m-u-emp-a'")
            db.commit(); db.close()
            mutated = True
        return submit(data, key, auth_context=auth_context)

    monkeypatch.setattr(main, "submit_claim", change_authority_after_request_check)
    response = client.post("/claims", json=payload)
    assert mutated
    assert response.status_code == 403
    db = sqlite3.connect(rbac_env)
    assert db.execute("SELECT count(*) FROM app_claims WHERE client_claim_id=?", (payload["claim_id"],)).fetchone()[0] == 0
    db.close()


def test_admin_company_scope_and_role_restrictions_with_audit(rbac_env):
    admin = client_for("u-admin", rbac_env)
    assert admin.post("/admin/employees", json={"employee_id": "new-emp", "grade": "G3"}).status_code == 201
    assert admin.patch("/admin/employees/emp-c", json={"grade": "G3"}).status_code == 404
    assert admin.patch("/admin/employees/new-emp", json={"grade": "G4"}).status_code == 200
    assert admin.put("/admin/memberships/m-u-emp-b/roles/FINANCE").status_code == 200
    assert admin.put("/admin/memberships/m-u-emp-b/roles/FINANCE").status_code == 200
    assert admin.put("/admin/memberships/m-u-other/roles/FINANCE").status_code == 404
    assert admin.put("/admin/memberships/m-u-emp-b/roles/ADMIN").status_code == 403
    assert admin.delete("/admin/memberships/m-u-admin/roles/ADMIN").status_code == 403
    assert admin.delete("/admin/memberships/m-u-emp-b/roles/FINANCE").status_code == 200
    assert admin.delete("/admin/memberships/m-u-emp-b/roles/FINANCE").status_code == 200
    db = sqlite3.connect(rbac_env)
    events = dict(db.execute(
        "SELECT event_type,count(*) FROM app_audit_events WHERE company_id='co-a' GROUP BY event_type"
    ).fetchall())
    assert events["EMPLOYEE_CREATED"] == 1
    assert events["EMPLOYEE_UPDATED"] == 1
    assert events["MEMBERSHIP_ROLE_ASSIGNED"] == 1
    assert events["MEMBERSHIP_ROLE_REVOKED"] == 1
    db.close()


def test_employee_cannot_manage_roles_and_revoked_role_is_live(rbac_env):
    employee = client_for("u-emp-a", rbac_env)
    assert employee.get("/admin/employees").status_code == 403
    assert employee.put("/admin/memberships/m-u-emp-b/roles/FINANCE").status_code == 403
    db = sqlite3.connect(rbac_env)
    db.execute("DELETE FROM app_membership_roles WHERE membership_id='m-u-emp-a' AND role='EMPLOYEE'")
    db.commit(); db.close()
    assert employee.get("/claims").status_code == 403


def test_finance_cannot_grant_admin_and_disabled_principal_loses_access(rbac_env):
    finance = client_for("u-fin", rbac_env)
    assert finance.put("/admin/memberships/m-u-emp-b/roles/ADMIN").status_code == 403
    db = sqlite3.connect(rbac_env)
    db.execute("UPDATE app_users SET is_enabled=0 WHERE id='u-fin'")
    db.commit(); db.close()
    assert finance.get("/claims").status_code == 401


def test_auth_me_roles_are_database_derived_and_live(rbac_env):
    employee = client_for("u-emp-a", rbac_env)
    assert employee.get("/auth/me").json()["membership"]["roles"] == ["EMPLOYEE"]
    db = sqlite3.connect(rbac_env)
    db.execute("INSERT INTO app_membership_roles(id,membership_id,company_id,role,assigned_at) VALUES('new-role','m-u-emp-a','co-a','FINANCE',?)",
               (datetime.now(timezone.utc).isoformat(),))
    db.commit(); db.close()
    assert employee.get("/auth/me").json()["membership"]["roles"] == ["EMPLOYEE", "FINANCE"]


def test_claim_list_requires_session_and_role(rbac_env):
    assert TestClient(main.app, base_url=ORIGIN).get("/claims").status_code == 401
    assert client_for("u-other", rbac_env).get("/claims").status_code == 200
