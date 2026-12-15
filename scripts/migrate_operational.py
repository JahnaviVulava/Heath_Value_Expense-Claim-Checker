"""Apply the operational schema explicitly; application startup never migrates."""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from app.config import APP_DATABASE_BACKEND, APP_DATABASE_PATH, APP_DATABASE_URL, ROOT
from app.operational_db import verify_postgres_operational_identity, verify_sqlite_operational_path

MIGRATIONS = (
    ("001_initial", {
        "sqlite": ROOT / "scripts" / "migrations" / "operational" / "sqlite" / "001_initial.sql",
        "postgresql": ROOT / "scripts" / "migrations" / "operational" / "postgresql" / "001_initial.sql",
    }),
    ("002_review_flags", {
        "sqlite": ROOT / "scripts" / "migrations" / "operational" / "sqlite" / "002_review_flags.sql",
        "postgresql": ROOT / "scripts" / "migrations" / "operational" / "postgresql" / "002_review_flags.sql",
    }),
    ("003_auth_schema", {
        "sqlite": ROOT / "scripts" / "migrations" / "operational" / "sqlite" / "003_auth_schema.sql",
        "postgresql": ROOT / "scripts" / "migrations" / "operational" / "postgresql" / "003_auth_schema.sql",
    }),
    ("004_login_attempt_retention", {
        "sqlite": ROOT / "scripts" / "migrations" / "operational" / "sqlite" / "004_login_attempt_retention.sql",
        "postgresql": ROOT / "scripts" / "migrations" / "operational" / "postgresql" / "004_login_attempt_retention.sql",
    }),
    ("005_account_provisioning", {
        "sqlite": ROOT / "scripts" / "migrations" / "operational" / "sqlite" / "005_account_provisioning.sql",
        "postgresql": ROOT / "scripts" / "migrations" / "operational" / "postgresql" / "005_account_provisioning.sql",
    }),
    ("006_policy_rag", {
        "sqlite": ROOT / "scripts" / "migrations" / "operational" / "sqlite" / "006_policy_rag.sql",
        "postgresql": ROOT / "scripts" / "migrations" / "operational" / "postgresql" / "006_policy_rag.sql",
    }),
    ("007_kickoff_policy", {
        "sqlite": ROOT / "scripts" / "migrations" / "operational" / "sqlite" / "007_kickoff_policy.sql",
        "postgresql": ROOT / "scripts" / "migrations" / "operational" / "postgresql" / "007_kickoff_policy.sql",
    }),
)


def apply_sqlite(path: Path = APP_DATABASE_PATH) -> bool:
    """Apply the SQLite migration to the separately configured app database."""
    path = verify_sqlite_operational_path(Path(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        changed = False
        for version, paths in MIGRATIONS:
            exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='app_schema_migrations'"
            ).fetchone()
            if exists and connection.execute(
                "SELECT 1 FROM app_schema_migrations WHERE version=?", (version,)
            ).fetchone():
                continue

            migration = paths["sqlite"].read_text(encoding="utf-8")
            applied_at = datetime.now(timezone.utc).isoformat()
            script = (
                "BEGIN IMMEDIATE;\n" + migration +
                "\nINSERT INTO app_schema_migrations(version, applied_at) VALUES ("
                f"'{version}', '{applied_at}');\nCOMMIT;"
            )
            try:
                connection.executescript(script)
            except Exception:
                if connection.in_transaction:
                    connection.rollback()
                raise
            changed = True
        return changed
    finally:
        connection.close()


def apply_postgresql(url: str, confirm_target: str) -> bool:
    """Apply the PostgreSQL migration only after matching the connected DB name."""
    if not url:
        raise ValueError("APP_DATABASE_URL is required for PostgreSQL migrations.")
    if not confirm_target:
        raise ValueError("Pass --confirm-target with the exact PostgreSQL database name.")
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError:
        raise RuntimeError("PostgreSQL migrations require psycopg 3.") from None

    try:
        connection = psycopg.connect(url, row_factory=dict_row)
    except psycopg.Error:
        raise ConnectionError("Could not connect to the operational PostgreSQL database.") from None
    try:
        changed = False
        for version, paths in MIGRATIONS:
            with connection.transaction():
                current = verify_postgres_operational_identity(connection)
                if current != confirm_target:
                    raise ValueError("Connected database name does not match --confirm-target.")
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS app_schema_migrations "
                    "(version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL)"
                )
                applied = connection.execute(
                    "SELECT 1 FROM app_schema_migrations WHERE version = %s", (version,)
                ).fetchone()
                if applied:
                    continue
                migration = paths["postgresql"].read_text(encoding="utf-8")
                connection.execute(migration, prepare=False)
                connection.execute(
                    "INSERT INTO app_schema_migrations(version, applied_at) VALUES (%s, %s)",
                    (version, datetime.now(timezone.utc)),
                )
                changed = True
        return changed
    except psycopg.Error:
        raise RuntimeError("Operational PostgreSQL migration failed; database diagnostics were suppressed.") from None
    finally:
        connection.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-target", help="Exact PostgreSQL database name; required for PostgreSQL.")
    args = parser.parse_args()
    if APP_DATABASE_BACKEND == "sqlite":
        changed = apply_sqlite()
    elif APP_DATABASE_BACKEND == "postgresql":
        changed = apply_postgresql(APP_DATABASE_URL or "", args.confirm_target or "")
    else:
        raise ValueError("Unsupported operational database backend.")
    print("Operational schema migration applied." if changed else "Operational schema is already current.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
