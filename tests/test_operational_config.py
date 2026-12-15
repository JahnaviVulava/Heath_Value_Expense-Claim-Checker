import importlib
from contextlib import contextmanager

import pytest

from app import config
from app import operational_db


@pytest.fixture
def isolated_operational_config(monkeypatch):
    for name in (
        "APP_ENV", "APP_DATABASE_BACKEND", "APP_DATABASE_PATH", "APP_DATABASE_URL",
        "DATABASE_BACKEND", "DATABASE_PATH", "DATABASE_URL",
        "AUTH_ENABLED", "AUTH_SESSION_IDLE_MINUTES", "AUTH_SESSION_ABSOLUTE_HOURS",
        "AUTH_COOKIE_NAME", "AUTH_COOKIE_SECURE", "AUTH_COOKIE_SAMESITE",
        "AUTH_CSRF_HEADER_NAME", "AUTH_ALLOWED_ORIGINS", "AUTH_RATE_LIMIT_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    importlib.reload(config)
    yield config
    monkeypatch.undo()
    importlib.reload(config)


def test_operational_sqlite_is_default_and_separate_from_benchmark(isolated_operational_config):
    assert isolated_operational_config.APP_DATABASE_BACKEND == "sqlite"
    assert isolated_operational_config.APP_DATABASE_PATH == (
        isolated_operational_config.ROOT / "instance" / "expense_app.sqlite3"
    )
    assert isolated_operational_config.APP_DATABASE_PATH != isolated_operational_config.DATABASE_PATH
    assert isolated_operational_config.APP_ENV == "production"


def test_operational_sqlite_path_is_configurable(isolated_operational_config, monkeypatch, tmp_path):
    custom = tmp_path / "isolated-app.sqlite3"
    monkeypatch.setenv("APP_DATABASE_PATH", str(custom))

    loaded = importlib.reload(isolated_operational_config)

    assert loaded.APP_DATABASE_BACKEND == "sqlite"
    assert loaded.APP_DATABASE_PATH == custom


def test_operational_sqlite_rejects_benchmark_path_reuse(isolated_operational_config, monkeypatch, tmp_path):
    benchmark_path = tmp_path / "benchmark.sqlite3"
    monkeypatch.setenv("DATABASE_PATH", str(benchmark_path))
    monkeypatch.setenv("APP_DATABASE_PATH", str(benchmark_path))
    with pytest.raises(ValueError, match="separate from the benchmark"):
        importlib.reload(isolated_operational_config)


def test_operational_postgres_rejects_benchmark_database_reuse(isolated_operational_config, monkeypatch):
    monkeypatch.setenv("DATABASE_BACKEND", "postgresql")
    monkeypatch.setenv("DATABASE_URL", "postgresql://bench-user:bench-pass@localhost:5432/benchmark")
    monkeypatch.setenv("APP_DATABASE_BACKEND", "postgresql")
    monkeypatch.setenv("APP_DATABASE_URL", "postgresql://app-user:app-pass@localhost:5432/benchmark")
    with pytest.raises(ValueError, match="separate from the benchmark") as error:
        importlib.reload(isolated_operational_config)
    assert "bench-pass" not in str(error.value) and "app-pass" not in str(error.value)


def test_runtime_postgres_identity_rejects_database_name_behind_url_aliases(monkeypatch):
    class Result:
        def fetchone(self):
            return {"database_name": "finance_benchmark"}

    class Connection:
        def execute(self, query):
            assert query == "SELECT current_database() AS database_name"
            return Result()

    # Distinct hosts/credentials can still be aliases for the same database.
    monkeypatch.setattr(operational_db, "DATABASE_BACKEND", "postgresql")
    monkeypatch.setattr(operational_db, "DATABASE_URL",
                        "postgresql://benchmark-user:secret@db-internal/finance_benchmark")
    monkeypatch.setattr(operational_db, "APP_DATABASE_URL",
                        "postgresql://app-user:secret@db-alias/finance_benchmark")
    with pytest.raises(RuntimeError, match="matches the configured benchmark"):
        operational_db.verify_postgres_operational_identity(Connection())


def test_runtime_postgres_identity_refuses_known_benchmark_database(monkeypatch):
    class Connection:
        def execute(self, _query):
            return type("Result", (), {"fetchone": lambda _self: {"database_name": "expense_task5b_benchmark"}})()

    monkeypatch.setattr(operational_db, "DATABASE_BACKEND", "sqlite")
    monkeypatch.setattr(operational_db, "DATABASE_URL", None)
    with pytest.raises(RuntimeError, match="benchmark database cannot"):
        operational_db.verify_postgres_operational_identity(Connection())


def test_runtime_postgres_identity_fails_closed_on_unexpected_connected_database(monkeypatch):
    class Connection:
        def execute(self, _query):
            return type("Result", (), {"fetchone": lambda _self: {"database_name": "unexpected_db"}})()

    monkeypatch.setattr(operational_db, "APP_DATABASE_URL", "postgresql://user:secret@host/expense_app")
    monkeypatch.setattr(operational_db, "DATABASE_BACKEND", "sqlite")
    monkeypatch.setattr(operational_db, "DATABASE_URL", None)
    with pytest.raises(RuntimeError, match="does not match the operational database URL"):
        operational_db.verify_postgres_operational_identity(Connection())


def test_runtime_postgres_identity_fails_closed_when_identity_query_fails():
    class Connection:
        def execute(self, _query):
            raise RuntimeError("driver detail containing a secret")

    with pytest.raises(RuntimeError, match="Could not verify") as error:
        operational_db.verify_postgres_operational_identity(Connection())
    assert "secret" not in str(error.value)


def test_postgres_operational_connection_fails_before_yielding_known_benchmark(monkeypatch):
    import psycopg

    class Connection:
        closed = False

        def __init__(self):
            self.statements = []

        def execute(self, sql):
            self.statements.append(sql)
            return type("Result", (), {"fetchone": lambda _self: {"database_name": "expense_task5b_benchmark"}})()

        def rollback(self):
            pass

        def close(self):
            self.closed = True

    fake = Connection()
    monkeypatch.setattr(psycopg, "connect", lambda *args, **kwargs: fake)
    monkeypatch.setattr(operational_db, "APP_DATABASE_BACKEND", "postgresql")
    monkeypatch.setattr(operational_db, "APP_DATABASE_URL", "postgresql://user:secret@alias/expense_task5b_benchmark")
    monkeypatch.setattr(operational_db, "DATABASE_BACKEND", "sqlite")
    monkeypatch.setattr(operational_db, "DATABASE_URL", None)
    with pytest.raises(RuntimeError, match="benchmark database cannot"):
        with operational_db.operational_connection(write=True):
            pytest.fail("unsafe connection must not be yielded")
    assert fake.closed
    assert len(fake.statements) == 1


def test_postgres_migration_checks_connected_identity_before_ddl(monkeypatch):
    import psycopg
    from scripts import migrate_operational

    class Transaction:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    class Connection:
        closed = False

        def __init__(self):
            self.statements = []

        def transaction(self):
            return Transaction()

        def execute(self, sql, *args, **kwargs):
            self.statements.append(sql)
            return type("Result", (), {"fetchone": lambda _self: {"database_name": "expense_task5b_benchmark"}})()

        def close(self):
            self.closed = True

    fake = Connection()
    monkeypatch.setattr(psycopg, "connect", lambda *args, **kwargs: fake)
    with pytest.raises(RuntimeError, match="benchmark database cannot"):
        migrate_operational.apply_postgresql(
            "postgresql://user:secret@different-host/expense_task5b_benchmark",
            "expense_task5b_benchmark",
        )
    assert fake.closed
    assert fake.statements == ["SELECT current_database() AS database_name"]


def test_operational_postgresql_requires_valid_explicit_url(isolated_operational_config, monkeypatch):
    monkeypatch.setenv("APP_DATABASE_BACKEND", "postgresql")

    with pytest.raises(ValueError, match="APP_DATABASE_URL is required"):
        importlib.reload(isolated_operational_config)

    monkeypatch.setenv("APP_DATABASE_URL", "postgresql://app-user:private@localhost:5432/appdb")
    loaded = importlib.reload(isolated_operational_config)
    assert loaded.APP_DATABASE_BACKEND == "postgresql"
    assert loaded.APP_DATABASE_URL.endswith("/appdb")


def test_invalid_operational_backend_and_url_errors_do_not_echo_credentials(isolated_operational_config, monkeypatch):
    monkeypatch.setenv("APP_DATABASE_BACKEND", "mysql://user:secret@host/db")
    with pytest.raises(ValueError) as backend_error:
        importlib.reload(isolated_operational_config)
    assert "secret" not in str(backend_error.value)

    monkeypatch.setenv("APP_DATABASE_BACKEND", "postgresql")
    monkeypatch.setenv("APP_DATABASE_URL", "postgresql://private-user:private-pass@/appdb")
    with pytest.raises(ValueError) as url_error:
        importlib.reload(isolated_operational_config)
    assert "private-user" not in str(url_error.value)
    assert "private-pass" not in str(url_error.value)


@pytest.mark.parametrize("environment", ["local", "development", "test", "staging", "production"])
def test_supported_app_environments(isolated_operational_config, monkeypatch, environment):
    monkeypatch.setenv("APP_ENV", environment)

    loaded = importlib.reload(isolated_operational_config)

    assert loaded.APP_ENV == environment


def test_auth_configuration_defaults_and_session_lifetimes(isolated_operational_config):
    loaded = isolated_operational_config

    assert loaded.AUTH_ENABLED is False
    assert loaded.AUTH_SESSION_IDLE_MINUTES == 30
    assert loaded.AUTH_SESSION_ABSOLUTE_HOURS == 12
    assert loaded.AUTH_COOKIE_SECURE is True  # APP_ENV defaults to production.
    assert loaded.AUTH_COOKIE_NAME == "__Host-expense_session"
    assert loaded.AUTH_COOKIE_SAMESITE == "lax"
    assert loaded.AUTH_CSRF_HEADER_NAME == "X-CSRF-Token"
    assert loaded.AUTH_ALLOWED_ORIGINS == loaded.CORS_ORIGINS


def test_auth_configuration_accepts_explicit_local_settings(isolated_operational_config, monkeypatch):
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setenv("AUTH_RATE_LIMIT_KEY", "test-only-not-production-key-0123456789")
    monkeypatch.setenv("AUTH_SESSION_IDLE_MINUTES", "20")
    monkeypatch.setenv("AUTH_SESSION_ABSOLUTE_HOURS", "4")
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "false")
    monkeypatch.setenv("AUTH_COOKIE_SAMESITE", "strict")
    monkeypatch.setenv("AUTH_ALLOWED_ORIGINS", "http://localhost:5173")
    loaded = importlib.reload(isolated_operational_config)

    assert loaded.AUTH_ENABLED is True
    assert loaded.AUTH_SESSION_IDLE_MINUTES == 20
    assert loaded.AUTH_SESSION_ABSOLUTE_HOURS == 4
    assert loaded.AUTH_COOKIE_SECURE is False
    assert loaded.AUTH_COOKIE_SAMESITE == "strict"
    assert loaded.AUTH_ALLOWED_ORIGINS == ("http://localhost:5173",)


@pytest.mark.parametrize("name,value", [
    ("AUTH_ENABLED", "maybe"),
    ("AUTH_SESSION_IDLE_MINUTES", "0"),
    ("AUTH_SESSION_ABSOLUTE_HOURS", "-2"),
    ("AUTH_COOKIE_SAMESITE", "none-ish"),
    ("AUTH_CSRF_HEADER_NAME", "X Bad Header"),
    ("AUTH_ALLOWED_ORIGINS", "*"),
    ("AUTH_ALLOWED_ORIGINS", "https://example.com/path"),
])
def test_invalid_auth_configuration_fails_without_echoing_values(
    isolated_operational_config, monkeypatch, name, value
):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError) as error:
        importlib.reload(isolated_operational_config)
    assert value not in str(error.value)


def test_production_auth_requires_https_origin_and_secure_cookie(isolated_operational_config, monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setenv("AUTH_RATE_LIMIT_KEY", "test-only-not-production-key-0123456789")
    with pytest.raises(ValueError, match="HTTPS frontend origin"):
        importlib.reload(isolated_operational_config)

    monkeypatch.setenv("CORS_ORIGINS", "https://claims.example.com")
    monkeypatch.setenv("AUTH_ALLOWED_ORIGINS", "https://claims.example.com")
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "false")
    with pytest.raises(ValueError, match="enabled in production"):
        importlib.reload(isolated_operational_config)


def test_production_auth_requires_host_cookie_and_same_site_none_requires_secure(
    isolated_operational_config, monkeypatch
):
    monkeypatch.setenv("AUTH_COOKIE_NAME", "expense_session")
    with pytest.raises(ValueError, match="__Host-"):
        importlib.reload(isolated_operational_config)

    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "false")
    monkeypatch.setenv("AUTH_COOKIE_SAMESITE", "none")
    with pytest.raises(ValueError, match="SameSite is none"):
        importlib.reload(isolated_operational_config)


def test_auth_idle_timeout_must_be_shorter_than_absolute_lifetime(isolated_operational_config, monkeypatch):
    monkeypatch.setenv("AUTH_SESSION_IDLE_MINUTES", "720")
    with pytest.raises(ValueError, match="shorter than the absolute"):
        importlib.reload(isolated_operational_config)


def test_auth_rate_limit_key_is_required_and_never_echoed_when_auth_is_enabled(
    isolated_operational_config, monkeypatch
):
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("AUTH_ENABLED", "true")
    with pytest.raises(ValueError, match="AUTH_RATE_LIMIT_KEY"):
        importlib.reload(isolated_operational_config)

    monkeypatch.setenv("AUTH_RATE_LIMIT_KEY", "short-sensitive-value")
    with pytest.raises(ValueError) as error:
        importlib.reload(isolated_operational_config)
    assert "short-sensitive-value" not in str(error.value)
