import sqlite3

import pytest

from app import operational_db
from scripts import provision_operational
from scripts.migrate_operational import apply_sqlite


@pytest.fixture
def provision_db(tmp_path, monkeypatch):
    path = tmp_path / "operational.sqlite3"
    apply_sqlite(path)
    monkeypatch.setattr(operational_db, "APP_DATABASE_BACKEND", "sqlite")
    monkeypatch.setattr(operational_db, "APP_DATABASE_PATH", path)
    monkeypatch.setattr(provision_operational, "APP_DATABASE_BACKEND", "sqlite")
    monkeypatch.setattr(provision_operational, "APP_DATABASE_PATH", path)
    return path


def manifest():
    return {
        "company": {"company_id": "co-audit", "name": "Audit Company"},
        "departments": [{"department_id": "finance", "name": "Finance"}],
        "employees": [{"employee_id": "EMP-1", "department_id": "finance", "grade": "G5"}],
    }


def test_operator_provisioning_creates_company_department_and_employee_atomically(provision_db):
    departments, employees = provision_operational.provision(manifest(), str(provision_db.resolve()))
    assert (departments, employees) == (1, 1)
    connection = sqlite3.connect(provision_db)
    try:
        assert connection.execute("SELECT count(*) FROM app_companies WHERE company_id='co-audit'").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM app_departments WHERE department_id='finance'").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM app_employees WHERE employee_id='EMP-1'").fetchone()[0] == 1
    finally:
        connection.close()


def test_provisioning_requires_exact_target_confirmation_and_makes_no_changes(provision_db):
    with pytest.raises(ValueError, match="confirm-target"):
        provision_operational.provision(manifest(), "wrong-target")
    connection = sqlite3.connect(provision_db)
    try:
        assert connection.execute("SELECT count(*) FROM app_companies").fetchone()[0] == 0
    finally:
        connection.close()


def test_provisioning_refuses_duplicate_company_without_partial_inserts(provision_db):
    confirmed = str(provision_db.resolve())
    provision_operational.provision(manifest(), confirmed)
    with pytest.raises(ValueError, match="already provisioned"):
        provision_operational.provision(manifest(), confirmed)
    connection = sqlite3.connect(provision_db)
    try:
        assert connection.execute("SELECT count(*) FROM app_companies").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM app_departments").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM app_employees").fetchone()[0] == 1
    finally:
        connection.close()


def test_manifest_rejects_duplicate_employee_ids_and_invalid_department_foreign_key():
    invalid = manifest()
    invalid["employees"].append({"employee_id": "EMP-1", "department_id": "finance", "grade": "G5"})
    with pytest.raises(ValueError, match="Employee IDs must be unique"):
        provision_operational.validate_manifest(invalid)

    invalid = manifest()
    invalid["employees"][0]["department_id"] = "unknown"
    with pytest.raises(ValueError, match="references a department"):
        provision_operational.validate_manifest(invalid)
