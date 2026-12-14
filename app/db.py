"""Read-only access to the supplied SQLite dataset."""
from contextlib import contextmanager
import sqlite3
from app.config import DATABASE_BACKEND, DATABASE_PATH, DATABASE_URL


def connect():
    if not DATABASE_PATH.is_file():
        raise FileNotFoundError(f"SQLite database not found: {DATABASE_PATH}")
    uri = DATABASE_PATH.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


@contextmanager
def connect_postgres():
    """Yield a read-only psycopg connection and always close it on context exit.

    PostgreSQL service queries use this separate connection path when the
    PostgreSQL backend is explicitly selected; SQLite connections remain
    unchanged and are still the default.
    """
    if DATABASE_BACKEND != "postgresql":
        raise RuntimeError("PostgreSQL backend is not selected.")
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL is required for PostgreSQL connections.")

    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError:
        raise RuntimeError("PostgreSQL connections require the psycopg 3 package.") from None

    try:
        connection = psycopg.connect(
            DATABASE_URL,
            row_factory=dict_row,
            options="-c default_transaction_read_only=on",
        )
    except psycopg.Error:
        # Driver diagnostics may include connection details; never echo them.
        raise ConnectionError("PostgreSQL connection failed.") from None

    try:
        yield connection
    finally:
        connection.close()


def init_db():
    """Retained as a compatibility guard; schema changes must be explicit migrations."""
    raise RuntimeError("Automatic database initialization is disabled to protect the supplied dataset.")
