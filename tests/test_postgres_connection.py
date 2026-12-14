import sqlite3
import sys
import types
from unittest.mock import MagicMock

import pytest

import app.db as db


def fake_psycopg(monkeypatch, connect):
    class FakePostgresError(Exception):
        pass

    psycopg = types.ModuleType("psycopg")
    psycopg.Error = FakePostgresError
    psycopg.connect = connect
    rows = types.ModuleType("psycopg.rows")
    rows.dict_row = object()
    monkeypatch.setitem(sys.modules, "psycopg", psycopg)
    monkeypatch.setitem(sys.modules, "psycopg.rows", rows)
    return psycopg, rows, FakePostgresError


def test_sqlite_connect_keeps_existing_readonly_behavior(monkeypatch, tmp_path):
    path = tmp_path / "sqlite-readonly.db"
    setup = sqlite3.connect(path)
    setup.execute("CREATE TABLE sample (value TEXT)")
    setup.commit()
    setup.close()
    monkeypatch.setattr(db, "DATABASE_PATH", path)

    connection = db.connect()
    try:
        assert connection.row_factory is sqlite3.Row
        assert connection.execute("PRAGMA query_only").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError):
            connection.execute("INSERT INTO sample VALUES ('blocked')")
    finally:
        connection.close()


def test_postgres_connection_uses_configured_url_mapping_rows_and_readonly_option(monkeypatch):
    url = "postgresql://user:password@localhost:5432/example"
    connection = MagicMock()
    connect = MagicMock(return_value=connection)
    _, rows, _ = fake_psycopg(monkeypatch, connect)
    monkeypatch.setattr(db, "DATABASE_BACKEND", "postgresql")
    monkeypatch.setattr(db, "DATABASE_URL", url)

    with db.connect_postgres() as returned:
        assert returned is connection

    connect.assert_called_once_with(
        url,
        row_factory=rows.dict_row,
        options="-c default_transaction_read_only=on",
    )
    connection.close.assert_called_once_with()


def test_postgres_connection_closes_if_caller_raises(monkeypatch):
    connection = MagicMock()
    fake_psycopg(monkeypatch, MagicMock(return_value=connection))
    monkeypatch.setattr(db, "DATABASE_BACKEND", "postgresql")
    monkeypatch.setattr(db, "DATABASE_URL", "postgresql://localhost:5432/example")

    with pytest.raises(ValueError, match="caller failure"):
        with db.connect_postgres():
            raise ValueError("caller failure")

    connection.close.assert_called_once_with()


def test_postgres_connection_fails_clearly_when_backend_is_not_selected(monkeypatch):
    monkeypatch.setattr(db, "DATABASE_BACKEND", "sqlite")
    monkeypatch.setattr(db, "DATABASE_URL", None)

    with pytest.raises(RuntimeError, match="PostgreSQL backend is not selected"):
        with db.connect_postgres():
            pass


def test_postgres_connection_fails_clearly_when_url_is_missing(monkeypatch):
    monkeypatch.setattr(db, "DATABASE_BACKEND", "postgresql")
    monkeypatch.setattr(db, "DATABASE_URL", None)

    with pytest.raises(RuntimeError, match="DATABASE_URL is required"):
        with db.connect_postgres():
            pass


def test_postgres_connection_errors_do_not_expose_credentials(monkeypatch):
    secret_url = "postgresql://secret-user:secret-password@localhost:5432/example"

    def fail_connect(*args, **kwargs):
        raise fake_error(f"connection failed for {secret_url}")

    _, _, fake_error = fake_psycopg(monkeypatch, fail_connect)
    monkeypatch.setattr(db, "DATABASE_BACKEND", "postgresql")
    monkeypatch.setattr(db, "DATABASE_URL", secret_url)

    with pytest.raises(ConnectionError) as error:
        with db.connect_postgres():
            pass

    assert str(error.value) == "PostgreSQL connection failed."
    assert "secret-user" not in str(error.value)
    assert "secret-password" not in str(error.value)
