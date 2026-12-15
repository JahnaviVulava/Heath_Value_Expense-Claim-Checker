"""Apply only the benchmark PostgreSQL schema to a verified fresh database."""

import argparse
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "scripts" / "migrations" / "postgresql" / "001_schema_indexes.sql"
TARGET_DATABASE = "expense_task5b_benchmark"
EXPECTED_INDEXES = {
    "idx_history_invoice_vendor",
    "idx_history_vendor_invoice_norm",
    "idx_claims_vendor_invoice_norm",
    "idx_history_employee_expense_date_category_norm",
    "idx_claims_employee_bill_date_category_norm",
}


class MigrationSafetyError(RuntimeError):
    pass


def _validate_config(backend, url, confirmation):
    if backend != "postgresql":
        raise MigrationSafetyError("DATABASE_BACKEND must be postgresql.")
    if not url:
        raise MigrationSafetyError("DATABASE_URL is required.")
    try:
        parsed = urlsplit(url)
        parsed.port
        name = unquote(parsed.path.lstrip("/"))
        valid = parsed.scheme.lower() in {"postgres", "postgresql"} and parsed.hostname and name
    except ValueError:
        valid, name = False, ""
    if not valid or name != TARGET_DATABASE:
        raise MigrationSafetyError(f"Refusing target; DATABASE_URL must name {TARGET_DATABASE}.")
    if confirmation != TARGET_DATABASE:
        raise MigrationSafetyError(f"Pass --confirm-target {TARGET_DATABASE}.")


def _strip_sql_comments(sql_text):
    return "\n".join(re.sub(r"--[^\n]*", "", line) for line in sql_text.splitlines())


def apply_migration(connection, migration_sql):
    """Verify connected identity and a fresh public schema before any DDL."""
    with connection.transaction():
        actual = connection.execute("SELECT current_database() AS name").fetchone()["name"]
        if actual != TARGET_DATABASE:
            raise MigrationSafetyError("Connected PostgreSQL database identity did not match the confirmed target.")
        existing = connection.execute(
            "SELECT count(*) AS n FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
        ).fetchone()["n"]
        if int(existing) != 0:
            raise MigrationSafetyError("Refusing migration: public schema is not empty.")
        for statement in _strip_sql_comments(migration_sql).split(";"):
            if statement.strip():
                connection.execute(statement)
        found = {
            row["indexname"] for row in connection.execute(
                "SELECT indexname FROM pg_indexes WHERE schemaname = 'public'"
            ).fetchall()
        }
        missing = EXPECTED_INDEXES - found
        if missing:
            raise MigrationSafetyError("Migration did not create all required benchmark indexes; transaction rolled back.")
        tables = {
            row["table_name"] for row in connection.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
            ).fetchall()
        }
        if not {"claims", "expense_history"}.issubset(tables):
            raise MigrationSafetyError("Migration did not create both required benchmark tables; transaction rolled back.")
    return {"database": TARGET_DATABASE, "tables": sorted(tables), "indexes": sorted(EXPECTED_INDEXES)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-target", required=True)
    args = parser.parse_args(argv)
    try:
        from app.config import DATABASE_BACKEND, DATABASE_URL
        _validate_config(DATABASE_BACKEND, DATABASE_URL, args.confirm_target)
        import psycopg
        from psycopg.rows import dict_row
        with psycopg.connect(DATABASE_URL, row_factory=dict_row) as connection:
            result = apply_migration(connection, MIGRATION.read_text(encoding="utf-8"))
    except MigrationSafetyError as exc:
        raise SystemExit(str(exc)) from None
    except Exception:
        raise SystemExit("PostgreSQL migration failed; connection details were not displayed.") from None
    print(f"Applied benchmark migration to verified database {result['database']}.")
    print(f"Tables verified: {', '.join(result['tables'])}.")
    print(f"Secondary indexes verified: {len(result['indexes'])}.")


if __name__ == "__main__":
    main()
