from contextlib import contextmanager
from pathlib import Path
import inspect
import sys
import types

import pytest

from scripts import migrate_synthetic_hackathon_postgres as migration
from scripts import load_synthetic_hackathon_postgres as loader
from scripts import evaluate_synthetic_hackathon as evaluation


class Result:
    def __init__(self, row=None, rows=()):
        self.row = row
        self.rows = list(rows)

    def fetchone(self):
        return self.row if self.row is not None else (self.rows[0] if self.rows else None)

    def fetchall(self):
        return self.rows


class MigrationConnection:
    def __init__(self, database="expense_task5b_benchmark"):
        self.database = database
        self.calls = []
        self.ddl = []

    @contextmanager
    def transaction(self):
        yield

    def execute(self, sql, params=()):
        self.calls.append((sql, tuple(params)))
        if "current_database()" in sql:
            return Result({"name": self.database})
        if "count(*) AS n" in sql:
            return Result({"n": 0})
        if "FROM pg_indexes" in sql:
            return Result(rows=[{"indexname": name} for name in migration.EXPECTED_INDEXES])
        if "information_schema.tables" in sql and "table_type" in sql:
            return Result(rows=[{"table_name": "claims"}, {"table_name": "expense_history"}])
        self.ddl.append(sql.strip())
        return Result()


def test_migration_verifies_actual_database_and_fresh_schema_before_ddl():
    connection = MigrationConnection()
    result = migration.apply_migration(connection, "CREATE TABLE claims (claim_id TEXT); CREATE TABLE expense_history (id INT);")
    assert result["database"] == "expense_task5b_benchmark"
    assert {"claims", "expense_history"}.issubset(result["tables"])
    assert len(result["indexes"]) == 5
    assert len(connection.ddl) == 2

    wrong_target = MigrationConnection(database="expense_app_local_dev")
    with pytest.raises(migration.MigrationSafetyError):
        migration.apply_migration(wrong_target, "CREATE TABLE should_not_exist (id INT);")
    assert wrong_target.ddl == []


@pytest.mark.parametrize("module", [migration, loader])
def test_loader_and_migration_require_explicit_exact_database(module):
    with pytest.raises(Exception):
        module.validate_target("sqlite", None, module.TARGET_DATABASE) if module is loader else module._validate_config("sqlite", None, module.TARGET_DATABASE)
    validate = loader.validate_target if module is loader else migration._validate_config
    with pytest.raises(Exception):
        validate("postgresql", "postgresql://user:secret@localhost/other", "other")
    with pytest.raises(Exception):
        validate("postgresql", "postgresql://user:secret@localhost/expense_task5b_benchmark", "")


def test_loader_connector_checks_connected_identity_and_closes_on_mismatch(monkeypatch):
    class FakeConnection:
        closed = False

        def __init__(self, database):
            self.database = database

        def execute(self, _sql):
            return Result({"name": self.database})

        def close(self):
            self.closed = True

        def commit(self):
            self.committed = True

    connections = []
    fake_psycopg = types.ModuleType("psycopg")
    fake_psycopg.connect = lambda *_args, **_kwargs: connections.append(FakeConnection("expense_task5b_benchmark")) or connections[-1]
    fake_rows = types.ModuleType("psycopg.rows")
    fake_rows.dict_row = object()
    monkeypatch.setitem(sys.modules, "psycopg", fake_psycopg)
    monkeypatch.setitem(sys.modules, "psycopg.rows", fake_rows)

    assert loader._verified_connector("postgresql://localhost/expense_task5b_benchmark") is connections[0]
    assert connections[0].committed is True
    connections[0].close()
    fake_psycopg.connect = lambda *_args, **_kwargs: connections.append(FakeConnection("expense_app_local_dev")) or connections[-1]
    with pytest.raises(loader.SyntheticLoadSafetyError):
        loader._verified_connector("postgresql://localhost/expense_task5b_benchmark")
    assert connections[-1].closed


def test_test_prediction_path_does_not_open_test_labels():
    source = inspect.getsource(evaluation.write_frozen_test_predictions)
    assert "TEST_LABELS" not in source
    assert "_read_csv" not in source
    assert "sealed_test_predictions.csv" in str(evaluation.PREDICTIONS)


def test_evaluation_joins_by_id_and_uses_fixed_class_order():
    joined = evaluation._join(
        [{"claim_id": "S2", "decision": "REJECT"}, {"claim_id": "S1", "decision": "APPROVE"}],
        [{"claim_id": "S1", "predicted_decision": "APPROVE", "predicted_rule": "B0"},
         {"claim_id": "S2", "predicted_decision": "NEEDS_INFO", "predicted_rule": "B4"}],
        2,
    )
    metrics = evaluation._metrics([row[1] for row in joined], [row[2] for row in joined])
    assert metrics["confusion_matrix_labels"] == ["APPROVE", "NEEDS_INFO", "REJECT"]
    assert metrics["accuracy"] == 0.5
