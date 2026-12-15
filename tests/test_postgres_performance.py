from contextlib import contextmanager
from datetime import date
from pathlib import Path

import pytest

from scripts import db_performance_postgres as benchmark


def test_target_requires_postgresql_valid_url_fixed_name_and_confirmation():
    assert benchmark.validate_target(
        "postgresql", "postgresql://user:password@localhost/expense_task5b_benchmark",
        "expense_task5b_benchmark",
    ) == benchmark.TARGET_DATABASE_NAME
    for backend, url, confirm in [
        ("sqlite", "postgresql://u:p@localhost/expense_task5b_benchmark", benchmark.TARGET_DATABASE_NAME),
        ("postgresql", None, benchmark.TARGET_DATABASE_NAME),
        ("postgresql", "postgresql://u:p@localhost/other", benchmark.TARGET_DATABASE_NAME),
        ("postgresql", "postgresql://u:p@localhost/expense_task5b_benchmark", ""),
        ("postgresql", "not-a-url", benchmark.TARGET_DATABASE_NAME),
    ]:
        with pytest.raises(benchmark.BenchmarkError):
            benchmark.validate_target(backend, url, confirm)


def test_validation_errors_never_echo_database_credentials():
    with pytest.raises(benchmark.BenchmarkError) as error:
        benchmark.validate_target(
            "postgresql", "postgresql://alice:very-secret@localhost/other", "other"
        )
    assert "alice" not in str(error.value)
    assert "very-secret" not in str(error.value)


class Result:
    def __init__(self, rows=(), one=None):
        self.rows = list(rows)
        self.one = one

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.one if self.one is not None else (self.rows[0] if self.rows else None)


class FakeConnection:
    def __init__(self):
        self.calls = []
        self.transaction_count = 0

    @contextmanager
    def transaction(self):
        self.transaction_count += 1
        yield

    def execute(self, sql, params=()):
        self.calls.append((sql, tuple(params)))
        if "FROM \"task5b_before_" in sql and "expense_history" in sql and "vendor, invoice_number" in sql:
            return Result(one={"vendor": "Cafe", "invoice_number": "INV-H"})
        if "FROM \"task5b_before_" in sql and "FROM \"task5b_before_" in sql and "claim_id, vendor" in sql:
            return Result(one={"claim_id": "CLM-1", "vendor": "Cafe", "invoice_number": "INV-C"})
        if "claim_id, employee_id, bill_date" in sql:
            return Result(one={"claim_id": "CLM-2", "employee_id": "EMP-1", "bill_date": "2026-03-10",
                               "vendor": "Cafe", "invoice_number": "INV-M"})
        if "SELECT employee_id, expense_date" in sql:
            return Result(one={"employee_id": "EMP-H", "expense_date": date(2025, 1, 15)})
        if sql.startswith("EXPLAIN"):
            return Result(one={"QUERY PLAN": [{
                "Planning Time": 0.2, "Execution Time": 1.25,
                "Plan": {"Node Type": "Index Scan", "Relation Name": "expense_history",
                         "Index Name": "idx_history_vendor_invoice_norm", "Plan Rows": 3,
                         "Actual Rows": 2, "Actual Loops": 1, "Shared Hit Blocks": 9,
                         "Shared Read Blocks": 1, "Plans": []},
            }]})
        if "information_schema.tables" in sql:
            return Result(rows=[{"table_name": "claims"}, {"table_name": "expense_history"}])
        if "COUNT(*) AS n FROM public." in sql:
            return Result(one={"n": 2})
        if "COUNT(*) AS n FROM \"task5b_" in sql:
            return Result(one={"n": 2})
        return Result(rows=[])


def test_builds_service_equivalent_parameterized_queries():
    connection = FakeConnection()
    cases = benchmark._service_query_cases(connection, "task5b_before_" + "a" * 32)
    by_name = {case.name: case for case in cases}
    assert list(by_name) == [
        "employee_date_range_lookup",
        "historical_duplicate_lookup", "claim_batch_duplicate_lookup",
        "combined_daily_meal_aggregation", "employee_totals", "employee_category_totals",
    ]
    date_range = by_name["employee_date_range_lookup"]
    assert "expense_date >= %s AND expense_date <= %s" in date_range.sql
    assert date_range.params == ("EMP-H", date(2024, 12, 16), date(2025, 2, 14))
    history = by_name["historical_duplicate_lookup"]
    batch = by_name["claim_batch_duplicate_lookup"]
    meals = by_name["combined_daily_meal_aggregation"]
    assert "SELECT 1 FROM \"task5b_before_" in history.sql and "LIMIT 1" in history.sql
    assert history.params == ("cafe", "inv-h")
    assert "claim_id <> %s" in batch.sql and batch.params == ("cafe", "inv-c", "CLM-1")
    assert "UNION ALL" in meals.sql and meals.sql.count("ROUND(amount * 100)::BIGINT") == 2
    assert "claim_id <> %s" in meals.sql and "AND NOT (" in meals.sql
    assert meals.params == ("EMP-1", "2026-03-10", "cafe", "inv-m", "EMP-1", "2026-03-10", "CLM-2")
    for case in cases:
        assert "?" not in case.sql
    assert "GROUP BY employee_id" in by_name["employee_totals"].sql
    assert "GROUP BY employee_id, category" in by_name["employee_category_totals"].sql


def test_meal_query_matches_service_condition_when_invoice_key_is_incomplete():
    sql, history_params = benchmark._daily_meal_sql("task5b_before_" + "b" * 32, "", "inv", "C1")
    assert "AND NOT (" not in sql
    assert "lower(btrim(vendor" not in sql
    assert history_params == ()


def test_json_explain_metrics_include_planning_execution_buffers_scans_and_indexes():
    raw = {"QUERY PLAN": [{
        "Planning Time": 0.38, "Execution Time": 2.75,
        "Plan": {"Node Type": "Aggregate", "Shared Hit Blocks": 21, "Shared Read Blocks": 4,
                 "Plan Rows": 1, "Actual Rows": 1, "Plans": [
                     {"Node Type": "Index Scan", "Relation Name": "claims",
                      "Index Name": "idx_claims_vendor_invoice_norm", "Plan Rows": 7,
                      "Actual Rows": 5, "Actual Loops": 1, "Plans": []},
                     {"Node Type": "Seq Scan", "Relation Name": "expense_history",
                      "Plan Rows": 20, "Actual Rows": 18, "Actual Loops": 1, "Plans": []},
                 ]},
    }]}
    parsed = benchmark.summarize_plan(raw)
    assert parsed["planning_time_ms"] == 0.38
    assert parsed["execution_time_ms"] == 2.75
    assert parsed["shared_hit_blocks"] == 21 and parsed["shared_read_blocks"] == 4
    assert parsed["indexes_used"] == ["idx_claims_vendor_invoice_norm"]
    assert {scan["node_type"] for scan in parsed["scans"]} == {"Index Scan", "Seq Scan"}
    assert parsed["scans"][0]["plan_rows"] == 7 and parsed["scans"][0]["actual_rows"] == 5


def test_timing_uses_five_warmups_nine_samples_and_ten_runs_per_sample():
    connection = FakeConnection()
    ticks = iter(index * 0.01 for index in range(20))
    timing = benchmark.measure_timing(
        connection, benchmark.QueryCase("q", "SELECT 1", ()), clock=lambda: next(ticks)
    )
    assert len(connection.calls) == 5 + 9 * 10
    assert timing["warmups"] == 5
    assert timing["samples"] == 9 and timing["executions_per_sample"] == 10
    assert timing["median_ms"] == pytest.approx(1.0)
    assert timing["min_ms"] == pytest.approx(1.0)
    assert timing["max_ms"] == pytest.approx(1.0)


def test_benchmark_query_runs_in_read_only_transaction():
    connection = FakeConnection()
    queries = lambda _connection, _schema: [benchmark.QueryCase("one", "SELECT 1", ())]
    results = benchmark.run_schema_benchmarks(connection, "task5b_before_" + "c" * 32, queries)
    assert "one" in results
    assert sum(sql == "SET TRANSACTION READ ONLY" for sql, _ in connection.calls) == 2
    assert connection.transaction_count == 2
    assert any(sql.startswith("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT 1") for sql, _ in connection.calls)


def test_comparison_schemas_copy_source_rows_and_migration_is_scoped_to_after_schema():
    connection = FakeConnection()
    before, after, counts = benchmark.create_comparison_schemas(
        connection, "CREATE INDEX sample_idx ON claims (employee_id);", token="d" * 32
    )
    assert before == "task5b_before_" + "d" * 32
    assert after == "task5b_after_" + "d" * 32
    assert counts == {"claims": 2, "expense_history": 2}
    statements = [sql for sql, _ in connection.calls]
    assert f'CREATE SCHEMA "{before}"' in statements
    assert f'CREATE SCHEMA "{after}"' in statements
    assert any(f'INSERT INTO "{before}".claims' in sql and "FROM public.claims" in sql for sql in statements)
    assert any(f'INSERT INTO "{after}".expense_history' in sql and "FROM public.expense_history" in sql for sql in statements)
    set_path = statements.index(f'SET LOCAL search_path TO "{after}"')
    migration_stmt = statements.index("CREATE INDEX sample_idx ON claims (employee_id)")
    assert set_path < migration_stmt
    assert not any(sql.startswith(("UPDATE public", "DELETE FROM public", "DROP TABLE public")) for sql in statements)


def test_migration_parser_does_not_split_semicolons_inside_sql_comments():
    connection = FakeConnection()
    migration = "-- a comment; this remains a comment\nCREATE INDEX safe_idx ON claims (employee_id);"
    benchmark._apply_migration(connection, "task5b_after_" + "f" * 32, migration)
    statements = [sql for sql, _ in connection.calls]
    assert statements[0] == 'SET LOCAL search_path TO "task5b_after_' + "f" * 32 + '"'
    assert statements[1].strip() == "CREATE INDEX safe_idx ON claims (employee_id)"


def test_cleanup_rejects_non_generated_schema_names():
    connection = FakeConnection()
    assert not benchmark.cleanup_schemas(connection, ["public"])
    assert connection.calls == []


def test_benchmark_cleanup_runs_on_success_and_failure(monkeypatch):
    connection = FakeConnection()
    cleaned = []
    def create(_connection, _migration, token=None, created_schemas=None):
        schemas = ("task5b_before_" + "e" * 32, "task5b_after_" + "e" * 32)
        created_schemas.extend(schemas)
        return (*schemas, {"claims": 1, "expense_history": 1})

    monkeypatch.setattr(benchmark, "create_comparison_schemas", create)
    monkeypatch.setattr(benchmark, "run_schema_benchmarks", lambda *_: {})
    monkeypatch.setattr(benchmark, "cleanup_schemas", lambda _conn, schemas: cleaned.extend(schemas) or True)
    benchmark.benchmark(connection, "", token="e" * 32)
    assert cleaned == ["task5b_before_" + "e" * 32, "task5b_after_" + "e" * 32]

    cleaned.clear()
    monkeypatch.setattr(benchmark, "run_schema_benchmarks", lambda *_: (_ for _ in ()).throw(RuntimeError("failure")))
    with pytest.raises(RuntimeError):
        benchmark.benchmark(connection, "", token="e" * 32)
    assert cleaned == ["task5b_before_" + "e" * 32, "task5b_after_" + "e" * 32]


def test_module_never_uses_sqlite_or_label_split_sources():
    source = Path(benchmark.__file__).read_text(encoding="utf-8").lower()
    assert "sqlite3" not in source
    assert "sealed_test_labels" not in source
    assert '"labels"' not in source and '"splits"' not in source
