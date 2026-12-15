"""Compare PostgreSQL service query plans before and after benchmark indexes.

This script reads the synthetic tables in the explicitly named benchmark DB,
copies them into two temporary schemas, and applies the PostgreSQL migration
only to the after-index schema. Temporary schemas are removed on exit.
"""

import argparse
import json
import platform
import re
import statistics
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.postgres_queries import _employee_aggregate_sql, _normalized_value, normalized_sql

MIGRATION = ROOT / "scripts" / "migrations" / "postgresql" / "001_schema_indexes.sql"
TARGET_DATABASE_NAME = "expense_task5b_benchmark"
WARMUPS = 5
SAMPLES = 9
EXECUTIONS_PER_SAMPLE = 10

CLAIM_COLUMNS = (
    "claim_id", "employee_id", "employee_grade", "trip_purpose", "travel_start",
    "travel_end", "vendor", "bill_date", "invoice_number", "amount", "category",
    "bill_text_path", "decision", "reason",
)
HISTORY_COLUMNS = (
    "history_id", "employee_id", "expense_date", "vendor", "invoice_number", "amount", "category",
)


class BenchmarkError(RuntimeError):
    """Safe, user-facing validation or benchmark failure."""


@dataclass(frozen=True)
class QueryCase:
    name: str
    sql: str
    params: tuple


def validate_target(database_backend, database_url, confirmed_target):
    if database_backend != "postgresql":
        raise BenchmarkError("DATABASE_BACKEND must be 'postgresql' to run this benchmark.")
    if not database_url:
        raise BenchmarkError("DATABASE_URL is required to run this benchmark.")
    try:
        parsed = urlsplit(database_url)
        parsed.port
        database_name = unquote(parsed.path.lstrip("/"))
        valid_url = (
            parsed.scheme.lower() in {"postgres", "postgresql"}
            and parsed.hostname is not None
            and bool(database_name)
        )
    except ValueError:
        valid_url = False
        database_name = ""
    if not valid_url:
        raise BenchmarkError("DATABASE_URL must be a valid PostgreSQL connection URL.")
    if database_name != TARGET_DATABASE_NAME:
        raise BenchmarkError(f"Refusing target; DATABASE_URL must name {TARGET_DATABASE_NAME}.")
    if confirmed_target != TARGET_DATABASE_NAME:
        raise BenchmarkError(f"Explicitly confirm the target with --confirm-target {TARGET_DATABASE_NAME}.")
    return database_name


def _identifier(value):
    """Quote a generated schema identifier after validating its restricted form."""
    if not re.fullmatch(r"task5b_(?:before|after)_[0-9a-f]{32}", value):
        raise BenchmarkError("Refusing an invalid temporary schema identifier.")
    return '"' + value + '"'


def _qualified(schema, table):
    if table not in {"claims", "expense_history"}:
        raise BenchmarkError("Refusing an unexpected benchmark table name.")
    return f"{_identifier(schema)}.{table}"


def _claim_batch_sql(schema):
    return (
        "SELECT claim_id, bill_date FROM " + _qualified(schema, "claims") + " WHERE "
        + normalized_sql("vendor") + " = %s AND " + normalized_sql("invoice_number")
        + " = %s AND claim_id <> %s"
    )


def _history_duplicate_sql(schema):
    return (
        "SELECT 1 FROM " + _qualified(schema, "expense_history") + " WHERE "
        + normalized_sql("vendor") + " = %s AND " + normalized_sql("invoice_number")
        + " = %s LIMIT 1"
    )


def _daily_meal_sql(schema, vendor, invoice, claim_id):
    history_sql = (
        "SELECT ROUND(amount * 100)::BIGINT AS paise FROM "
        + _qualified(schema, "expense_history")
        + " WHERE employee_id = %s AND expense_date = %s AND "
        + normalized_sql("category") + " = 'meal'"
    )
    history_params = []
    if vendor and invoice:
        history_sql += (
            " AND NOT (" + normalized_sql("vendor") + " = %s AND "
            + normalized_sql("invoice_number") + " = %s)"
        )
        history_params.extend((vendor, invoice))
    claims_sql = (
        "SELECT ROUND(amount * 100)::BIGINT AS paise FROM "
        + _qualified(schema, "claims")
        + " WHERE employee_id = %s AND bill_date = %s AND "
        + normalized_sql("category") + " = 'meal' AND claim_id <> %s"
    )
    sql = (
        "SELECT COALESCE(SUM(paise), 0) AS total_paise FROM (" + history_sql
        + " UNION ALL " + claims_sql + ") AS meal_rows"
    )
    return sql, tuple(history_params)


def _service_query_cases(connection, schema):
    """Select real keys from the cloned data, then build service-equivalent SQL."""
    history_row = connection.execute(
        "SELECT vendor, invoice_number FROM " + _qualified(schema, "expense_history")
        + " WHERE vendor IS NOT NULL AND invoice_number IS NOT NULL "
        "AND btrim(vendor) <> '' AND btrim(invoice_number) <> '' LIMIT 1"
    ).fetchone()
    claim_row = connection.execute(
        "SELECT claim_id, vendor, invoice_number FROM " + _qualified(schema, "claims")
        + " WHERE vendor IS NOT NULL AND invoice_number IS NOT NULL "
        "AND btrim(vendor) <> '' AND btrim(invoice_number) <> '' LIMIT 1"
    ).fetchone()
    meal_row = connection.execute(
        "SELECT claim_id, employee_id, bill_date, vendor, invoice_number FROM "
        + _qualified(schema, "claims") + " WHERE " + normalized_sql("category")
        + " = 'meal' AND employee_id IS NOT NULL AND bill_date IS NOT NULL LIMIT 1"
    ).fetchone()
    if history_row is None or claim_row is None or meal_row is None:
        raise BenchmarkError("Benchmark tables lack a nonblank invoice key or meal claim needed for query parameters.")

    history_date_row = connection.execute(
        "SELECT employee_id, expense_date FROM " + _qualified(schema, "expense_history")
        + " WHERE employee_id IS NOT NULL AND expense_date IS NOT NULL LIMIT 1"
    ).fetchone()
    if history_date_row is None:
        raise BenchmarkError("Benchmark history has no employee/date row for date-range lookup.")

    history_vendor = _normalized_value(history_row["vendor"])
    history_invoice = _normalized_value(history_row["invoice_number"])
    claim_vendor = _normalized_value(claim_row["vendor"])
    claim_invoice = _normalized_value(claim_row["invoice_number"])
    meal_vendor = _normalized_value(meal_row["vendor"])
    meal_invoice = _normalized_value(meal_row["invoice_number"])
    meal_sql, history_exclusion_params = _daily_meal_sql(
        schema, meal_vendor, meal_invoice, meal_row["claim_id"]
    )
    meal_params = (
        (meal_row["employee_id"], meal_row["bill_date"], *history_exclusion_params,
         meal_row["employee_id"], meal_row["bill_date"], meal_row["claim_id"])
    )
    return [
        QueryCase(
            "employee_date_range_lookup",
            "SELECT history_id, employee_id, expense_date, amount FROM "
            + _qualified(schema, "expense_history")
            + " WHERE employee_id = %s AND expense_date >= %s AND expense_date <= %s "
              "ORDER BY expense_date, history_id",
            (history_date_row["employee_id"], history_date_row["expense_date"] - timedelta(days=30),
             history_date_row["expense_date"] + timedelta(days=30)),
        ),
        QueryCase("historical_duplicate_lookup", _history_duplicate_sql(schema),
                  (history_vendor, history_invoice)),
        QueryCase("claim_batch_duplicate_lookup", _claim_batch_sql(schema),
                  (claim_vendor, claim_invoice, claim_row["claim_id"])),
        QueryCase("combined_daily_meal_aggregation", meal_sql, meal_params),
        QueryCase("employee_totals", _employee_aggregate_sql(False).replace(
            "FROM expense_history", "FROM " + _qualified(schema, "expense_history")
        ).replace("FROM claims", "FROM " + _qualified(schema, "claims")), ()),
        QueryCase("employee_category_totals", _employee_aggregate_sql(True).replace(
            "FROM expense_history", "FROM " + _qualified(schema, "expense_history")
        ).replace("FROM claims", "FROM " + _qualified(schema, "claims")), ()),
    ]


def _decode_explain_row(row):
    """Extract PostgreSQL's JSON plan from common psycopg row shapes."""
    value = row
    if isinstance(row, dict):
        if "Plan" in row:
            return row
        value = row.get("QUERY PLAN", row.get("query plan", next(iter(row.values()), None)))
    elif isinstance(row, (tuple, list)) and len(row) == 1:
        value = row[0]
    if isinstance(value, str):
        value = json.loads(value)
    if isinstance(value, list):
        if not value:
            raise BenchmarkError("PostgreSQL returned an empty EXPLAIN JSON result.")
        value = value[0]
    if isinstance(value, dict) and "Plan" in value:
        return value
    if isinstance(value, dict) and "QUERY PLAN" in value:
        nested = value["QUERY PLAN"]
        return _decode_explain_row(nested)
    raise BenchmarkError("PostgreSQL returned an unrecognized EXPLAIN JSON result.")


def summarize_plan(explain_result):
    document = _decode_explain_row(explain_result)
    root = document["Plan"]
    indexes, scans = set(), []

    def visit(node):
        node_type = node.get("Node Type", "unknown")
        if node_type in {"Index Scan", "Index Only Scan", "Bitmap Index Scan"}:
            index_name = node.get("Index Name")
            if index_name:
                indexes.add(index_name)
        if node_type in {"Seq Scan", "Index Scan", "Index Only Scan", "Bitmap Heap Scan", "Bitmap Index Scan"}:
            scans.append({
                "node_type": node_type,
                "relation": node.get("Relation Name"),
                "index_name": node.get("Index Name"),
                "plan_rows": node.get("Plan Rows"),
                "actual_rows": node.get("Actual Rows"),
                "loops": node.get("Actual Loops"),
            })
        for child in node.get("Plans", ()):
            visit(child)

    visit(root)
    return {
        "planning_time_ms": document.get("Planning Time"),
        "execution_time_ms": document.get("Execution Time"),
        # Root counters are statement totals; summing child nodes double-counts.
        "shared_hit_blocks": root.get("Shared Hit Blocks", 0),
        "shared_read_blocks": root.get("Shared Read Blocks", 0),
        "indexes_used": sorted(indexes),
        "scans": scans,
    }


def measure_timing(connection, query, warmups=WARMUPS, samples=SAMPLES,
                   executions_per_sample=EXECUTIONS_PER_SAMPLE, clock=time.perf_counter):
    def execute_once():
        cursor = connection.execute(query.sql, query.params)
        cursor.fetchall()

    for _ in range(warmups):
        execute_once()
    durations = []
    for _ in range(samples):
        started = clock()
        for _ in range(executions_per_sample):
            execute_once()
        durations.append((clock() - started) * 1000 / executions_per_sample)
    return {
        "warmups": warmups,
        "samples": samples,
        "executions_per_sample": executions_per_sample,
        "median_ms": statistics.median(durations),
        "min_ms": min(durations),
        "max_ms": max(durations),
        "sample_times_ms": durations,
    }


def _run_case(connection, query):
    explain_sql = "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query.sql
    explain_row = connection.execute(explain_sql, query.params).fetchone()
    document = _decode_explain_row(explain_row)
    plan = summarize_plan(document)
    timing = measure_timing(connection, query)
    return {
        "sql": query.sql,
        "parameters": [str(value) for value in query.params],
        "raw_explain_analyze_json": document,
        "plan_summary": plan,
        "timing": timing,
    }


def _read_only_transaction(connection):
    """Context manager helper kept separate for easy testing of transaction mode."""
    return connection.transaction()


def run_schema_benchmarks(connection, schema, query_builder=_service_query_cases):
    results = {}
    with _read_only_transaction(connection):
        connection.execute("SET TRANSACTION READ ONLY")
        queries = query_builder(connection, schema)
    for query in queries:
        with _read_only_transaction(connection):
            connection.execute("SET TRANSACTION READ ONLY")
            results[query.name] = _run_case(connection, query)
    return results


def _create_copy_schema(connection, schema, created_schemas=None):
    quoted = _identifier(schema)
    connection.execute(f"CREATE SCHEMA {quoted}")
    if created_schemas is not None:
        created_schemas.append(schema)
    for table, columns in (("claims", CLAIM_COLUMNS), ("expense_history", HISTORY_COLUMNS)):
        column_list = ", ".join(columns)
        connection.execute(
            f"CREATE TABLE {quoted}.{table} (LIKE public.{table} INCLUDING DEFAULTS)"
        )
        # Retain the source tables' primary-key constraint in both stages;
        # the migration's secondary query indexes are absent only before.
        primary_key = "claim_id" if table == "claims" else "history_id"
        connection.execute(
            f"ALTER TABLE {quoted}.{table} ADD PRIMARY KEY ({primary_key})"
        )
        connection.execute(
            f"INSERT INTO {quoted}.{table} ({column_list}) "
            f"SELECT {column_list} FROM public.{table}"
        )


def _source_counts(connection):
    return {
        table: int(connection.execute(f"SELECT COUNT(*) AS n FROM public.{table}").fetchone()["n"])
        for table in ("claims", "expense_history")
    }


def _verify_copy_counts(connection, schema, source_counts):
    for table, expected in source_counts.items():
        actual = int(connection.execute(
            f"SELECT COUNT(*) AS n FROM {_qualified(schema, table)}"
        ).fetchone()["n"])
        if actual != expected:
            raise BenchmarkError("Temporary benchmark copy row counts did not match the source tables.")


def _apply_migration(connection, schema, migration_text):
    """Apply statements only while this isolated schema is the transaction search path."""
    with connection.transaction():
        connection.execute(f"SET LOCAL search_path TO {_identifier(schema)}")
        # Do not split semicolons embedded in SQL comments (the migration has
        # a comment containing a semicolon before the daily-meal index).
        uncommented = "\n".join(re.sub(r"--[^\n]*", "", line) for line in migration_text.splitlines())
        for statement in uncommented.split(";"):
            if statement.strip():
                connection.execute(statement)


def create_comparison_schemas(connection, migration_text, token=None, created_schemas=None):
    token = token or uuid.uuid4().hex
    before_schema = f"task5b_before_{token}"
    after_schema = f"task5b_after_{token}"
    _identifier(before_schema)
    _identifier(after_schema)
    with connection.transaction():
        # Refuse before creating anything unless the intended source tables exist.
        found = {r["table_name"] for r in connection.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = %s "
            "AND table_name IN (%s, %s)", ("public", "claims", "expense_history")
        ).fetchall()}
        if found != {"claims", "expense_history"}:
            raise BenchmarkError("Public benchmark source tables are missing; load the synthetic PostgreSQL data first.")
        counts = _source_counts(connection)
        _create_copy_schema(connection, before_schema, created_schemas)
        _create_copy_schema(connection, after_schema, created_schemas)
        _verify_copy_counts(connection, before_schema, counts)
        _verify_copy_counts(connection, after_schema, counts)
    _apply_migration(connection, after_schema, migration_text)
    with connection.transaction():
        for schema in (before_schema, after_schema):
            connection.execute(f"ANALYZE {_qualified(schema, 'claims')}")
            connection.execute(f"ANALYZE {_qualified(schema, 'expense_history')}")
    return before_schema, after_schema, counts


def cleanup_schemas(connection, schemas):
    """Drop only generated schema identifiers, including after failed setup."""
    errors = []
    for schema in schemas:
        try:
            with connection.transaction():
                connection.execute(f"DROP SCHEMA IF EXISTS {_identifier(schema)} CASCADE")
        except Exception:
            errors.append(schema)
    return not errors


def benchmark(connection, migration_text, token=None):
    token = token or uuid.uuid4().hex
    before = f"task5b_before_{token}"
    after = f"task5b_after_{token}"
    owned_schemas = []
    try:
        before, after, counts = create_comparison_schemas(
            connection, migration_text, token, created_schemas=owned_schemas
        )
        before_results = run_schema_benchmarks(connection, before)
        after_results = run_schema_benchmarks(connection, after)
        return {
            "before_schema": before,
            "after_schema": after,
            "source_counts": counts,
            "before": before_results,
            "after": after_results,
        }
    finally:
        if not cleanup_schemas(connection, owned_schemas):
            raise BenchmarkError("Could not clean up one or more temporary benchmark schemas.")


def _print_results(results):
    print("PostgreSQL benchmark; machine-dependent measurements, not guaranteed improvements.")
    print("EXPLAIN ANALYZE executes SELECT statements; each query runs in a read-only transaction.")
    print("Before/after copies use identical rows copied from public benchmark tables.")
    for name in results["before"]:
        for stage in ("before", "after"):
            item = results[stage][name]
            plan, timing = item["plan_summary"], item["timing"]
            print(f"\n{stage.upper()} — {name}")
            print(f"  EXPLAIN planning/execution: {plan['planning_time_ms']} / {plan['execution_time_ms']} ms")
            print(f"  Shared buffers: hits={plan['shared_hit_blocks']}, reads={plan['shared_read_blocks']}")
            print(f"  Indexes selected: {', '.join(plan['indexes_used']) or 'none'}")
            for scan in plan["scans"]:
                print(f"  {scan['node_type']} {scan['relation'] or ''} index={scan['index_name'] or '-'} "
                      f"estimated_rows={scan['plan_rows']} actual_rows={scan['actual_rows']} loops={scan['loops']}")
            print(f"  Timing median: {timing['median_ms']:.4f} ms; range "
                  f"{timing['min_ms']:.4f}–{timing['max_ms']:.4f} ms "
                  f"({WARMUPS} warm-ups, {SAMPLES} samples × {EXECUTIONS_PER_SAMPLE} executions)")
            old = results["before"][name]["timing"]["median_ms"]
            new = results["after"][name]["timing"]["median_ms"]
        if old > 0:
            print(f"  Median change: {(new - old) / old * 100:+.1f}% (negative is faster in this run)")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-target", required=True, metavar="DATABASE",
                        help=f"confirm the exact target database ({TARGET_DATABASE_NAME})")
    parser.add_argument("--output", type=Path,
                        help="write raw plans/results under docs/query_plans (defaults to a unique JSON filename)")
    args = parser.parse_args(argv)
    connection = None
    try:
        from app.config import DATABASE_BACKEND, DATABASE_URL
        validate_target(DATABASE_BACKEND, DATABASE_URL, args.confirm_target)
        migration_text = MIGRATION.read_text(encoding="utf-8")
        try:
            import psycopg
        except ImportError:
            raise BenchmarkError("PostgreSQL benchmarking requires psycopg 3.") from None
        try:
            # Writable connection is needed only to create/drop isolated schemas.
            # All measured statements explicitly run in READ ONLY transactions.
            connection = psycopg.connect(DATABASE_URL, row_factory=psycopg.rows.dict_row)
        except Exception:
            raise BenchmarkError("PostgreSQL benchmark connection failed; credentials were not displayed.") from None
        actual_database = connection.execute("SELECT current_database() AS name").fetchone()["name"]
        if actual_database != TARGET_DATABASE_NAME:
            raise BenchmarkError("Connected database did not match the confirmed synthetic benchmark target.")
        postgres_version = connection.execute("SELECT version() AS version").fetchone()["version"]
        results = benchmark(connection, migration_text)
        output_path = args.output
        if output_path is None:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            output_path = ROOT / "docs" / "query_plans" / f"postgres_synthetic_{stamp}_{uuid.uuid4().hex[:8]}.json"
        elif not output_path.is_absolute():
            output_path = ROOT / output_path
        query_plan_dir = (ROOT / "docs" / "query_plans").resolve()
        output_path = output_path.resolve()
        if not output_path.is_relative_to(query_plan_dir):
            raise BenchmarkError("Output path must stay under docs/query_plans.")
        if output_path.exists():
            raise BenchmarkError("Refusing to overwrite an existing query-plan evidence file.")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        evidence = {
            "database": actual_database,
            "postgresql_version": postgres_version,
            "platform": platform.platform(),
            "timing_methodology": {"warmups": WARMUPS, "samples": SAMPLES,
                                   "executions_per_sample": EXECUTIONS_PER_SAMPLE},
            **results,
        }
        output_path.write_text(json.dumps(evidence, indent=2, default=str) + "\n", encoding="utf-8")
        _print_results(results)
    except BenchmarkError as exc:
        raise SystemExit(str(exc)) from None
    except ValueError:
        raise SystemExit("PostgreSQL configuration is invalid; check backend and URL settings.") from None
    except Exception:
        raise SystemExit("PostgreSQL benchmark failed; no connection details were displayed.") from None
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass
    print("Temporary benchmark schemas were removed; public source tables were not modified.")
    print(f"Raw EXPLAIN JSON and timing results saved to {output_path.relative_to(ROOT)}.")


if __name__ == "__main__":
    main()
