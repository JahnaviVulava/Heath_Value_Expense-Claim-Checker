import importlib

import pytest

from app import config


@pytest.fixture
def isolated_config(monkeypatch):
    """Reload config with only environment values explicitly set by each test."""
    for name in ("DATABASE_BACKEND", "DATABASE_PATH", "DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)
    importlib.reload(config)
    yield config
    monkeypatch.undo()
    importlib.reload(config)


def test_sqlite_remains_default_and_keeps_default_database_path(isolated_config):
    assert isolated_config.DATABASE_BACKEND == "sqlite"
    assert isolated_config.DATABASE_PATH == isolated_config.DATA_DIR / "expense_claims.db"
    assert isolated_config.DATABASE_URL is None


def test_existing_database_path_environment_setting_is_preserved(isolated_config, monkeypatch, tmp_path):
    configured_path = tmp_path / "existing.sqlite"
    monkeypatch.setenv("DATABASE_PATH", str(configured_path))

    loaded = importlib.reload(isolated_config)

    assert loaded.DATABASE_BACKEND == "sqlite"
    assert loaded.DATABASE_PATH == configured_path


def test_explicit_sqlite_backend_is_accepted(isolated_config, monkeypatch):
    monkeypatch.setenv("DATABASE_BACKEND", "sqlite")

    loaded = importlib.reload(isolated_config)

    assert loaded.DATABASE_BACKEND == "sqlite"
    assert loaded.DATABASE_URL is None


def test_postgresql_backend_requires_connection_url(isolated_config, monkeypatch):
    monkeypatch.setenv("DATABASE_BACKEND", "postgresql")

    with pytest.raises(ValueError, match="DATABASE_URL is required"):
        importlib.reload(isolated_config)


def test_postgresql_backend_accepts_explicit_connection_url(isolated_config, monkeypatch):
    url = "postgresql://benchmark:sample-password@localhost:5432/expense_benchmark"
    monkeypatch.setenv("DATABASE_BACKEND", "postgresql")
    monkeypatch.setenv("DATABASE_URL", url)

    loaded = importlib.reload(isolated_config)

    assert loaded.DATABASE_BACKEND == "postgresql"
    assert loaded.DATABASE_URL == url
    # DATABASE_PATH remains available for compatibility; backend routing comes later.
    assert loaded.DATABASE_PATH == loaded.DATA_DIR / "expense_claims.db"


def test_unsupported_backend_is_rejected_without_echoing_value(isolated_config, monkeypatch):
    monkeypatch.setenv("DATABASE_BACKEND", "mysql://user:secret@example.invalid/db")

    with pytest.raises(ValueError) as error:
        importlib.reload(isolated_config)

    assert "sqlite" in str(error.value)
    assert "postgresql" in str(error.value)
    assert "secret" not in str(error.value)
    assert "user" not in str(error.value)


def test_invalid_postgresql_url_does_not_expose_credentials(isolated_config, monkeypatch):
    monkeypatch.setenv("DATABASE_BACKEND", "postgresql")
    monkeypatch.setenv("DATABASE_URL", "postgresql://dbuser:top-secret@/expense_benchmark")

    with pytest.raises(ValueError) as error:
        importlib.reload(isolated_config)

    assert "valid PostgreSQL connection URL" in str(error.value)
    assert "dbuser" not in str(error.value)
    assert "top-secret" not in str(error.value)
