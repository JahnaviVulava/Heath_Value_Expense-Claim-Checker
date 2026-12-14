import csv
import json
from contextlib import contextmanager
from decimal import Decimal

import pytest

from scripts import load_postgres_benchmark as loader


def _claims_file(path):
    records = [
        {
            "claim_id": "C1", "employee_id": "E1", "employee_grade": "G1",
            "trip_purpose": None, "travel_start": "2026-03-01",
            "travel_end": "2026-03-02", "vendor": "Vendor",
            "bill_date": "2026-03-01", "invoice_number": "",
            "amount": 123.45, "category": "meals", "bill_text_path": None,
        },
        {
            "claim_id": "C2", "employee_id": "E2", "employee_grade": "G2",
            "trip_purpose": "Travel", "travel_start": None,
            "travel_end": None, "vendor": None, "bill_date": None,
            "invoice_number": "I-2", "amount": 0.1, "category": None,
            "bill_text_path": "data/bills/c2.txt",
        },
    ]
    path.write_text(json.dumps(records), encoding="utf-8")
    return records


def _history_file(path):
    rows = [
        {"history_id": "1", "employee_id": "E1", "expense_date": "2026-03-01",
         "vendor": "Vendor", "invoice_number": "I-1", "amount": "10.20", "category": "meals"},
        {"history_id": "2", "employee_id": "E2", "expense_date": "2026-03-02",
         "vendor": "", "invoice_number": "", "amount": "0.01", "category": "travel"},
    ]
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=loader.HISTORY_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return rows


def test_loads_json_and_csv_preserving_nulls_dates_and_exact_currency(tmp_path):
    claims_path = tmp_path / "claims.json"
    history_path = tmp_path / "history.csv"
    _claims_file(claims_path)
    _history_file(history_path)

    claims, history, summary = loader.load_source_records(
        claims_path, history_path, expected_claims=2, expected_history=2
    )

    assert claims[0][3] is None
    assert claims[0][4].isoformat() == "2026-03-01"
    assert claims[0][9] == Decimal("123.45")
    assert claims[0][8] == ""
    assert claims[1][4] is None and claims[1][6] is None and claims[1][9] == Decimal("0.10")
    assert history[0][2].isoformat() == "2026-03-01"
    assert history[0][5] == Decimal("10.20")
    assert history[1][3] == "" and history[1][4] == ""
    assert summary == {"null_trip_purpose": 1, "blank_invoice_number": 1}


@pytest.mark.parametrize("value", ["NaN", "Infinity", "1.001"])
def test_rejects_nonfinite_or_inexact_currency(value):
    with pytest.raises(loader.LoaderError):
        loader._parse_decimal(value, "amount", "C1")


@pytest.mark.parametrize(
    "backend,url,confirmation",
    [
        ("sqlite", "postgresql://u:p@localhost/expense_task5b_benchmark", loader.TARGET_DATABASE_NAME),
        ("postgresql", None, loader.TARGET_DATABASE_NAME),
        ("postgresql", "postgresql://u:p@localhost/other", loader.TARGET_DATABASE_NAME),
        ("postgresql", "postgresql://u:secret@localhost/expense_task5b_benchmark", ""),
    ],
)
def test_target_safety_rejections_do_not_expose_credentials(backend, url, confirmation):
    with pytest.raises(loader.LoaderError) as error:
        loader.validate_target(backend, url, confirmation)
    assert "secret" not in str(error.value)
    assert "u:p" not in str(error.value)


def test_target_requires_fixed_postgres_database_and_confirmation():
    assert loader.validate_target(
        "postgresql", "postgresql://user:password@localhost/expense_task5b_benchmark",
        "expense_task5b_benchmark",
    ) == loader.TARGET_DATABASE_NAME


class FakeResult:
    def __init__(self, rows=()):
        self.rows = list(rows)

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0]


class FakeCursor:
    def __init__(self, connection):
        self.connection = connection

    def executemany(self, sql, rows):
        self.connection.calls.append((sql, list(rows)))
        if self.connection.fail_insert:
            raise RuntimeError("insert error")
        if "INTO public.claims" in sql:
            self.connection.claim_count += len(rows)
        elif "INTO public.expense_history" in sql:
            self.connection.history_count += len(rows)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class FakeConnection:
    def __init__(self, tables=("claims", "expense_history"), fail_insert=False):
        self.tables = tables
        self.fail_insert = fail_insert
        self.calls = []
        self.closed = False
        self.rolled_back = False
        self.claim_count = 0
        self.history_count = 0

    @contextmanager
    def transaction(self):
        try:
            yield
        except Exception:
            self.rolled_back = True
            raise

    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        if "information_schema.tables" in sql:
            return FakeResult({"table_name": name} for name in self.tables)
        if "COUNT(*)" in sql:
            table = "claims" if ".claims" in sql else "expense_history"
            count = self.claim_count if table == "claims" else self.history_count
            return FakeResult([{"row_count": count}])
        return FakeResult()

    def cursor(self):
        return FakeCursor(self)

    def close(self):
        self.closed = True


def _small_source(tmp_path):
    claims_path = tmp_path / "claims.json"
    history_path = tmp_path / "history.csv"
    _claims_file(claims_path)
    _history_file(history_path)
    return claims_path, history_path


def _load(connection, tmp_path, **kwargs):
    claims_path, history_path = _small_source(tmp_path)
    return loader.load_postgres_benchmark(
        "postgresql", "postgresql://u:p@localhost/expense_task5b_benchmark",
        loader.TARGET_DATABASE_NAME, claims_path=claims_path, history_path=history_path,
        expected_claims=2, expected_history=2, connector=lambda _: connection, **kwargs,
    )


def test_load_reports_source_and_insert_counts(tmp_path):
    connection = FakeConnection()
    result = _load(connection, tmp_path)
    assert result["claims_inserted"] == 2
    assert result["history_inserted"] == 2
    assert result["source_rows_validated"] is True
    assert connection.closed
    insert_sql = [call[0] for call in connection.calls if call[0].startswith("INSERT")]
    assert len(insert_sql) == 2
    assert all("decision" not in sql and "reason" not in sql for sql in insert_sql)


def test_failed_insert_rolls_back_and_closes_connection(tmp_path):
    connection = FakeConnection(fail_insert=True)
    with pytest.raises(loader.LoaderError, match="rolled back"):
        _load(connection, tmp_path)
    assert connection.rolled_back
    assert connection.closed


def test_missing_schema_refuses_load_and_closes_connection(tmp_path):
    connection = FakeConnection(tables=("claims",))
    with pytest.raises(loader.LoaderError, match="migration"):
        _load(connection, tmp_path)
    assert connection.closed
    assert not any(sql.startswith("INSERT") for sql, _ in connection.calls)


def test_nonempty_tables_refuse_repeat_load_unless_reset(tmp_path):
    connection = FakeConnection()
    connection.claim_count = 1
    with pytest.raises(loader.LoaderError, match="--reset"):
        _load(connection, tmp_path)
    assert connection.closed
    assert not any(sql.startswith("INSERT") for sql, _ in connection.calls)


def test_reset_is_only_possible_after_explicit_target_confirmation(tmp_path):
    connection = FakeConnection()
    connection.claim_count = 1
    claims_path, history_path = _small_source(tmp_path)
    with pytest.raises(loader.LoaderError, match="confirm"):
        loader.load_postgres_benchmark(
            "postgresql", "postgresql://u:p@localhost/expense_task5b_benchmark", "wrong",
            reset=True, claims_path=claims_path, history_path=history_path,
            expected_claims=2, expected_history=2, connector=lambda _: connection,
        )
    assert not connection.calls


def test_loader_does_not_use_sqlite_or_open_unapproved_source_paths(monkeypatch, tmp_path):
    claims_path, history_path = _small_source(tmp_path)
    opened = []
    original_open = open

    def tracking_open(file, *args, **kwargs):
        path = str(file).replace("\\", "/")
        opened.append(path)
        assert "sealed_test_labels" not in path
        assert "/labels/" not in path and "/splits/" not in path
        assert not path.endswith(".db")
        return original_open(file, *args, **kwargs)

    monkeypatch.setattr("builtins.open", tracking_open)
    # Path.open is used by the loader, so monitor it directly too.
    original_path_open = type(claims_path).open

    def tracking_path_open(path, *args, **kwargs):
        normalized = str(path).replace("\\", "/")
        opened.append(normalized)
        assert "sealed_test_labels" not in normalized
        assert "/labels/" not in normalized and "/splits/" not in normalized
        assert not normalized.endswith(".db")
        return original_path_open(path, *args, **kwargs)

    monkeypatch.setattr(type(claims_path), "open", tracking_path_open)
    claims, history, _ = loader.load_source_records(claims_path, history_path, 2, 2)
    assert len(claims) == len(history) == 2
    assert set(opened) == {
        str(claims_path).replace("\\", "/"), str(history_path).replace("\\", "/")
    }


def test_reset_deletes_only_benchmark_table_rows_when_enabled(tmp_path):
    connection = FakeConnection()
    connection.claim_count = 1
    connection.history_count = 1
    original_execute = connection.execute

    def execute(sql, params=None):
        if sql.startswith("DELETE"):
            connection.claim_count = connection.history_count = 0
        return original_execute(sql, params)

    connection.execute = execute
    result = _load(connection, tmp_path, reset=True)
    deletes = [sql for sql, _ in connection.calls if sql.startswith("DELETE")]
    assert deletes == ["DELETE FROM public.claims", "DELETE FROM public.expense_history"]
    assert result["claims_inserted"] == result["history_inserted"] == 2
