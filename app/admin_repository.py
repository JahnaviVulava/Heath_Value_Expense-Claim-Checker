"""Company-scoped employee and non-administrator role management."""
from datetime import datetime, timezone
import json
import uuid

from app import operational_db
from app.session_repository import _db_timestamp


class AdminResourceNotFound(Exception): pass
class AdminConflict(Exception): pass
class AdminAccessDenied(Exception): pass


def _p():
    return "%s" if operational_db.APP_DATABASE_BACKEND == "postgresql" else "?"


def _assert_admin(connection, principal):
    p = _p()
    row = connection.execute(
        "SELECT 1 FROM app_users u JOIN app_user_memberships m ON m.user_id=u.id "
        "JOIN app_membership_roles r ON r.membership_id=m.id AND r.company_id=m.company_id "
        f"WHERE u.id={p} AND m.id={p} AND m.company_id={p} AND u.is_enabled=TRUE "
        f"AND m.is_enabled=TRUE AND r.role='ADMIN'",
        (principal.user_id, principal.membership_id, principal.company_id),
    ).fetchone()
    if row is None:
        raise AdminAccessDenied()


def _audit(connection, principal, event: str, target: str | None, metadata: dict):
    p = _p()
    connection.execute(
        "INSERT INTO app_audit_events(id,company_id,actor_user_id,event_type,target_user_id,metadata_json,created_at) "
        f"VALUES ({','.join([p] * 7)})",
        (str(uuid.uuid4()), principal.company_id, principal.user_id, event, target,
         json.dumps(metadata, sort_keys=True), _db_timestamp(datetime.now(timezone.utc))),
    )


def list_employees(principal):
    p = _p()
    with operational_db.operational_connection() as conn:
        _assert_admin(conn, principal)
        rows = conn.execute(
            f"SELECT employee_id,department_id,grade FROM app_employees WHERE company_id={p} ORDER BY employee_id",
            (principal.company_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def create_employee(principal, employee_id: str, department_id: str | None, grade: str):
    p = _p(); now = _db_timestamp(datetime.now(timezone.utc))
    try:
        with operational_db.operational_connection(write=True) as conn:
            _assert_admin(conn, principal)
            if department_id is not None and conn.execute(
                f"SELECT 1 FROM app_departments WHERE company_id={p} AND department_id={p}",
                (principal.company_id, department_id),
            ).fetchone() is None:
                raise AdminResourceNotFound()
            conn.execute(
                "INSERT INTO app_employees(employee_pk,company_id,employee_id,department_id,grade,created_at,updated_at) "
                f"VALUES ({','.join([p] * 7)})",
                (str(uuid.uuid4()), principal.company_id, employee_id, department_id, grade, now, now),
            )
            _audit(conn, principal, "EMPLOYEE_CREATED", None,
                   {"employee_id": employee_id, "department_id": department_id})
    except AdminResourceNotFound:
        raise
    except Exception as exc:
        if exc.__class__.__name__ == "IntegrityError": raise AdminConflict() from None
        raise
    return {"employee_id": employee_id, "department_id": department_id, "grade": grade}


def update_employee(principal, employee_id: str, department_id, grade):
    p = _p(); now = _db_timestamp(datetime.now(timezone.utc))
    with operational_db.operational_connection(write=True) as conn:
        _assert_admin(conn, principal)
        row = conn.execute(
            f"SELECT department_id,grade FROM app_employees WHERE company_id={p} AND employee_id={p}",
            (principal.company_id, employee_id),
        ).fetchone()
        if row is None: raise AdminResourceNotFound()
        next_department = department_id if department_id is not None else row["department_id"]
        if next_department is not None and conn.execute(
            f"SELECT 1 FROM app_departments WHERE company_id={p} AND department_id={p}",
            (principal.company_id, next_department),
        ).fetchone() is None: raise AdminResourceNotFound()
        next_grade = grade if grade is not None else row["grade"]
        conn.execute(
            f"UPDATE app_employees SET department_id={p},grade={p},updated_at={p} WHERE company_id={p} AND employee_id={p}",
            (next_department, next_grade, now, principal.company_id, employee_id),
        )
        _audit(conn, principal, "EMPLOYEE_UPDATED", None,
               {"employee_id": employee_id, "department_id": next_department, "grade": next_grade})
    return {"employee_id": employee_id, "department_id": next_department, "grade": next_grade}


def list_memberships(principal):
    p = _p()
    with operational_db.operational_connection() as conn:
        _assert_admin(conn, principal)
        rows = conn.execute(
            "SELECT m.id AS membership_id,m.user_id,u.normalized_email AS email,m.employee_id,m.is_enabled AS enabled,r.role "
            "FROM app_user_memberships m JOIN app_users u ON u.id=m.user_id "
            "LEFT JOIN app_membership_roles r ON r.membership_id=m.id AND r.company_id=m.company_id "
            f"WHERE m.company_id={p} ORDER BY m.id,r.role", (principal.company_id,),
        ).fetchall()
    grouped = {}
    for row in rows:
        item = grouped.setdefault(row["membership_id"], {
            "membership_id": row["membership_id"], "user_id": row["user_id"], "email": row["email"],
            "employee_id": row["employee_id"], "enabled": bool(row["enabled"]), "roles": [],
        })
        if row["role"]: item["roles"].append(row["role"])
    return list(grouped.values())


def change_role(principal, membership_id: str, role: str, *, assign: bool):
    if role not in {"EMPLOYEE", "FINANCE"}: raise ValueError("Role is not administratively assignable.")
    p = _p(); now = _db_timestamp(datetime.now(timezone.utc))
    with operational_db.operational_connection(write=True) as conn:
        _assert_admin(conn, principal)
        target_sql = (
            "SELECT m.user_id,m.employee_id FROM app_user_memberships m JOIN app_users u ON u.id=m.user_id "
            f"WHERE m.id={p} AND m.company_id={p} AND m.is_enabled=TRUE AND u.is_enabled=TRUE"
        )
        target_params = (membership_id, principal.company_id)
        if operational_db.APP_DATABASE_BACKEND == "postgresql":
            target_sql += " FOR UPDATE OF m, u"
        target = conn.execute(target_sql, target_params).fetchone()
        if target is None: raise AdminResourceNotFound()
        roles = conn.execute(
            f"SELECT role FROM app_membership_roles WHERE membership_id={p} AND company_id={p}",
            (membership_id, principal.company_id),
        ).fetchall()
        current = {row["role"] for row in roles}
        if "ADMIN" in current: raise ValueError("Administrator memberships cannot be modified.")
        changed = False
        if assign and role not in current:
            if role == "EMPLOYEE" and not target["employee_id"]: raise ValueError("Employee role requires an employee association.")
            cursor = conn.execute(
                "INSERT INTO app_membership_roles(id,membership_id,company_id,role,assigned_at,assigned_by) "
                f"VALUES ({','.join([p] * 6)}) ON CONFLICT (membership_id,role) DO NOTHING",
                (str(uuid.uuid4()), membership_id, principal.company_id, role, now, principal.user_id),
            )
            # Unique constraint and conflict-safe insert keep parallel retries
            # idempotent across SQLite and PostgreSQL.
            changed = cursor.rowcount == 1
        elif not assign and role in current:
            conn.execute(
                f"DELETE FROM app_membership_roles WHERE membership_id={p} AND company_id={p} AND role={p}",
                (membership_id, principal.company_id, role),
            )
            changed = True
        if changed:
            _audit(conn, principal, "MEMBERSHIP_ROLE_ASSIGNED" if assign else "MEMBERSHIP_ROLE_REVOKED",
                   target["user_id"], {"membership_id": membership_id, "role": role})
        return sorted((current | {role}) if assign else (current - {role}))
