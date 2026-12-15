"""Provision an initial company directory in the isolated operational store.

This is an operator CLI; it does not expose an HTTP provisioning endpoint.
"""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import uuid

from app.config import APP_DATABASE_BACKEND, APP_DATABASE_PATH
from app.operational_db import operational_connection, verify_sqlite_operational_path


def _required_text(value, label: str, maximum: int = 200) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise ValueError(f"{label} must be nonblank text of at most {maximum} characters.")
    return value.strip()


def validate_manifest(manifest: dict) -> dict:
    if not isinstance(manifest, dict) or set(manifest) != {"company", "departments", "employees"}:
        raise ValueError("Manifest must contain exactly company, departments, and employees.")
    company = manifest["company"]
    if not isinstance(company, dict) or set(company) != {"company_id", "name"}:
        raise ValueError("company must contain company_id and name.")
    company = {
        "company_id": _required_text(company["company_id"], "company_id", 100),
        "name": _required_text(company["name"], "company name"),
    }

    raw_departments = manifest["departments"]
    raw_employees = manifest["employees"]
    if not isinstance(raw_departments, list) or not isinstance(raw_employees, list):
        raise ValueError("departments and employees must be arrays.")
    departments = []
    department_ids = set()
    department_names = set()
    for item in raw_departments:
        if not isinstance(item, dict) or set(item) != {"department_id", "name"}:
            raise ValueError("Each department must contain department_id and name only.")
        department = {
            "department_id": _required_text(item["department_id"], "department_id", 100),
            "name": _required_text(item["name"], "department name"),
        }
        if department["department_id"] in department_ids or department["name"].casefold() in department_names:
            raise ValueError("Department IDs and names must be unique within the company.")
        department_ids.add(department["department_id"])
        department_names.add(department["name"].casefold())
        departments.append(department)

    employees = []
    employee_ids = set()
    for item in raw_employees:
        if not isinstance(item, dict) or set(item) - {"employee_id", "department_id", "grade"}:
            raise ValueError("Each employee may contain employee_id, department_id, and grade only.")
        employee_id = _required_text(item.get("employee_id"), "employee_id", 100)
        if employee_id in employee_ids:
            raise ValueError("Employee IDs must be unique within the company.")
        employee_ids.add(employee_id)
        department_id = item.get("department_id")
        if department_id is not None:
            department_id = _required_text(department_id, "employee department_id", 100)
            if department_id not in department_ids:
                raise ValueError(f"Employee {employee_id} references a department outside this manifest.")
        grade = _required_text(item.get("grade", "standard"), "employee grade", 100)
        employees.append({"employee_id": employee_id, "department_id": department_id, "grade": grade})
    return {"company": company, "departments": departments, "employees": employees}


def _placeholder() -> str:
    return "%s" if APP_DATABASE_BACKEND == "postgresql" else "?"


def provision(manifest: dict, confirm_target: str) -> tuple[int, int]:
    """Insert one company and its directory atomically; refuse existing IDs."""
    data = validate_manifest(manifest)
    p = _placeholder()
    with operational_connection(write=True) as connection:
        if APP_DATABASE_BACKEND == "sqlite":
            target = verify_sqlite_operational_path(APP_DATABASE_PATH)
            if confirm_target != str(target):
                raise ValueError("--confirm-target must exactly match the resolved operational SQLite path.")
        else:
            row = connection.execute("SELECT current_database() AS database_name").fetchone()
            target = row["database_name"] if row else None
            if not target or confirm_target != target:
                raise ValueError("--confirm-target must exactly match the verified operational PostgreSQL database name.")

        company_id = data["company"]["company_id"]
        exists = connection.execute(
            f"SELECT 1 FROM app_companies WHERE company_id = {p}", (company_id,)
        ).fetchone()
        if exists:
            raise ValueError("That company_id is already provisioned; no records were changed.")

        now = datetime.now(timezone.utc)
        stamp = now if APP_DATABASE_BACKEND == "postgresql" else now.isoformat()
        connection.execute(
            f"INSERT INTO app_companies(company_id,name,currency_code,created_at,updated_at) VALUES ({p},{p},{p},{p},{p})",
            (company_id, data["company"]["name"], "INR", stamp, stamp),
        )
        for department in data["departments"]:
            connection.execute(
                f"INSERT INTO app_departments(department_id,company_id,name,created_at,updated_at) VALUES ({p},{p},{p},{p},{p})",
                (department["department_id"], company_id, department["name"], stamp, stamp),
            )
        for employee in data["employees"]:
            connection.execute(
                f"INSERT INTO app_employees(employee_pk,company_id,employee_id,department_id,grade,created_at,updated_at) "
                f"VALUES ({p},{p},{p},{p},{p},{p},{p})",
                (str(uuid.uuid4()), company_id, employee["employee_id"], employee["department_id"], employee["grade"], stamp, stamp),
            )
    return len(data["departments"]), len(data["employees"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path, help="Operator-created JSON company directory manifest.")
    parser.add_argument("--confirm-target", required=True, help="Resolved SQLite path or exact verified PostgreSQL database name.")
    args = parser.parse_args()
    try:
        with args.manifest.open("r", encoding="utf-8-sig") as stream:
            manifest = json.load(stream)
        departments, employees = provision(manifest, args.confirm_target)
    except ValueError as exc:
        # Validation and confirmation messages are intentionally credential-free.
        raise SystemExit(str(exc)) from None
    except Exception:
        # Never echo raw database diagnostics, connection URLs, or manifest data.
        raise SystemExit("Provisioning failed; database details were suppressed.") from None
    print(f"Provisioned one company, {departments} departments, and {employees} employees.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
