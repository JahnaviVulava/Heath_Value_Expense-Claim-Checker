"""Writable connections for operational application data only.

The benchmark connections in :mod:`app.db` remain read-only and are not
redirected through this module.
"""

from contextlib import contextmanager
import sqlite3
from pathlib import Path
from urllib.parse import unquote, urlsplit

from app.config import (
    APP_DATABASE_BACKEND, APP_DATABASE_PATH, APP_DATABASE_URL,
    DATABASE_BACKEND, DATABASE_PATH, DATABASE_URL,
)

BENCHMARK_DATABASE_NAME = "expense_task5b_benchmark"


def verify_sqlite_operational_path(path: Path) -> Path:
    """Reject an operational path that aliases the configured benchmark file."""
    operational_path = Path(path).expanduser().resolve()
    benchmark_path = Path(DATABASE_PATH).expanduser().resolve()
    same_file = operational_path == benchmark_path
    try:
        same_file = same_file or (
            operational_path.exists() and benchmark_path.exists()
            and operational_path.samefile(benchmark_path)
        )
    except OSError:
        raise RuntimeError("Could not verify operational SQLite database identity.") from None
    if same_file:
        raise RuntimeError("Operational SQLite database must be separate from the benchmark database.")
    return operational_path


def verify_postgres_operational_identity(connection) -> str:
    """Verify actual connected DB name without connecting to benchmark DB.

    The known benchmark name is always refused. If benchmark PostgreSQL
    configuration is present, its configured database name is also refused;
    host aliases therefore cannot bypass the comparison.
    """
    try:
        row = connection.execute("SELECT current_database() AS database_name").fetchone()
        database_name = row["database_name"] if row is not None else None
    except Exception:
        raise RuntimeError("Could not verify operational PostgreSQL database identity.") from None
    if not isinstance(database_name, str) or not database_name.strip():
        raise RuntimeError("Could not verify operational PostgreSQL database identity.")
    database_name = database_name.strip()
    if database_name.casefold() == BENCHMARK_DATABASE_NAME.casefold():
        raise RuntimeError("The benchmark database cannot be used for operational storage.")
    expected_operational_name = unquote(urlsplit(APP_DATABASE_URL or "").path.lstrip("/"))
    if not expected_operational_name or expected_operational_name.casefold() != database_name.casefold():
        raise RuntimeError("Connected PostgreSQL database does not match the operational database URL.")
    if DATABASE_BACKEND == "postgresql" and DATABASE_URL:
        configured_name = unquote(urlsplit(DATABASE_URL).path.lstrip("/"))
        if configured_name and configured_name.casefold() == database_name.casefold():
            raise RuntimeError("Operational PostgreSQL target matches the configured benchmark database.")
    return database_name


@contextmanager
def operational_connection(write: bool = False):
    """Yield one transaction-scoped operational connection and always close it."""
    connection = None
    try:
        if APP_DATABASE_BACKEND == "sqlite":
            safe_path = verify_sqlite_operational_path(APP_DATABASE_PATH)
            if not safe_path.is_file():
                raise FileNotFoundError("Operational SQLite database is not initialized; apply its migration first.")
            uri = safe_path.as_uri() + "?mode=rw"
            connection = sqlite3.connect(uri, uri=True, timeout=10)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA busy_timeout = 10000")
            if write:
                connection.execute("BEGIN IMMEDIATE")
        elif APP_DATABASE_BACKEND == "postgresql":
            if not APP_DATABASE_URL:
                raise RuntimeError("APP_DATABASE_URL is required for operational PostgreSQL storage.")
            try:
                import psycopg
                from psycopg.rows import dict_row
            except ImportError:
                raise RuntimeError("Operational PostgreSQL storage requires psycopg 3.") from None
            try:
                connection = psycopg.connect(APP_DATABASE_URL, row_factory=dict_row)
            except psycopg.Error:
                raise ConnectionError("Operational PostgreSQL connection failed.") from None
            verify_postgres_operational_identity(connection)
        else:
            raise RuntimeError("Unsupported operational database backend.")

        yield connection
        connection.commit()
    except Exception:
        if connection is not None:
            try:
                connection.rollback()
            except Exception:
                pass
        raise
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass
