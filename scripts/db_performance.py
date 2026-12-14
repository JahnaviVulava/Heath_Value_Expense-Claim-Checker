"""Benchmark service-aligned SQLite queries on a disposable database copy."""

import re
import sqlite3
import statistics
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DB = ROOT / "data" / "expense_claims.db"
MIGRATION = ROOT / "scripts" / "migrations" / "001_query_indexes.sql"
ASCII_WHITESPACE_SQL = "char(9) || char(10) || char(11) || char(12) || char(13) || ' '"
ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
WARMUPS = 5
SAMPLES = 9
ITERATIONS_PER_SAMPLE = 10


@dataclass(frozen=True)
class QueryCase:
    name: str
    sql: str
    params: tuple
    expected_indexes: tuple[str, ...] = ()
    aggregation: bool = False


def normalized_sql(column):
    """Keep this expression byte-for-byte aligned with app.service._normalized_sql."""
    return f"lower(trim({column}, {ASCII_WHITESPACE_SQL}))"


def normalized_value(value):
    """Match app.service._normalized_key_part's SQLite-compatible normalization."""
    return str(value or "").strip(" \t\n\r\v\f").translate(ASCII_LOWER)


def open_readonly(path):
    path = Path(path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"SQLite database not found: {path}")
    connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    return connection


def create_disposable_copy(source_path, destination_path):
    """Back up a database from a read-only source into an explicitly separate path."""
    source = Path(source_path).resolve()
    destination = Path(destination_path).resolve()
    if source == destination:
        raise ValueError("Refusing to create a database copy over its source")
    if not source.is_file():
        raise FileNotFoundError(f"SQLite database not found: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    src = open_readonly(source)
    try:
        out = sqlite3.connect(destination)
        try:
            src.backup(out)
        finally:
            out.close()
    finally:
        src.close()
    return destination


def employee_aggregation_sql(by_category=False):
    """Aggregate the existing history and claim rows; does not infer missing amounts."""
    category_projection = ", category" if by_category else ""
    category_group = ", category" if by_category else ""
    return (
        "SELECT employee_id" + category_projection + ", "
        "SUM(CAST(ROUND(amount * 100.0) AS INTEGER)) / 100.0 AS total_amount, "
        "COUNT(*) AS transaction_count FROM ("
        "SELECT employee_id, category, amount FROM expense_history UNION ALL "
        "SELECT employee_id, category, amount FROM claims"
        ") GROUP BY employee_id" + category_group + " ORDER BY employee_id" + category_group
    )


def build_query_cases(connection):
    """Build exact service predicate queries using a real claim as parameter context."""
    meal = connection.execute(
        "SELECT claim_id, employee_id, bill_date, vendor, invoice_number "
        "FROM claims WHERE lower(trim(category, " + ASCII_WHITESPACE_SQL + ")) = 'meal' "
        "ORDER BY claim_id LIMIT 1"
    ).fetchone()
    if meal is None:
        raise RuntimeError("Cannot benchmark the B8 service query: no meal claim exists in claims table")

    vendor = normalized_value(meal["vendor"])
    invoice = normalized_value(meal["invoice_number"])
    employee_id = meal["employee_id"]
    bill_date = str(meal["bill_date"])
    claim_id = meal["claim_id"]

    history_duplicate = (
        "SELECT 1 FROM expense_history WHERE " + normalized_sql("vendor") + " = ? AND "
        + normalized_sql("invoice_number") + " = ? LIMIT 1"
    )
    batch_duplicate = (
        "SELECT claim_id, bill_date FROM claims WHERE " + normalized_sql("vendor") + " = ? AND "
        + normalized_sql("invoice_number") + " = ? AND claim_id <> ?"
    )

    history_sql = (
        "SELECT CAST(ROUND(amount * 100.0) AS INTEGER) AS paise FROM expense_history "
        "WHERE employee_id = ? AND expense_date = ? AND " + normalized_sql("category") + " = 'meal'"
    )
    history_params = [employee_id, bill_date]
    # Match app.service._has_invoice_key: only suppress a historical row when
    # both normalized key components are present.
    if vendor and invoice:
        history_sql += " AND NOT (" + normalized_sql("vendor") + " = ? AND " + normalized_sql("invoice_number") + " = ?)"
        history_params.extend((vendor, invoice))
    claims_sql = (
        "SELECT CAST(ROUND(amount * 100.0) AS INTEGER) AS paise FROM claims "
        "WHERE employee_id = ? AND bill_date = ? AND " + normalized_sql("category") + " = 'meal' "
        "AND claim_id <> ?"
    )
    combined_meals_sql = (
        "SELECT COALESCE(SUM(paise), 0) FROM (" + history_sql + " UNION ALL " + claims_sql + ")"
    )

    return [
        QueryCase(
            "duplicate_history", history_duplicate, (vendor, invoice),
            ("idx_history_vendor_invoice_norm",),
        ),
        QueryCase(
            "duplicate_claim_batch", batch_duplicate, (vendor, invoice, claim_id),
            ("idx_claims_vendor_invoice_norm",),
        ),
        QueryCase(
            "daily_meals_combined", combined_meals_sql,
            (*history_params, employee_id, bill_date, claim_id),
            ("idx_history_employee_date_category_norm", "idx_claims_employee_date_category_norm"),
        ),
        QueryCase("employee_totals", employee_aggregation_sql(), (), aggregation=True),
        QueryCase("employee_category_totals", employee_aggregation_sql(by_category=True), (), aggregation=True),
    ]


def execute_query(connection, query):
    cursor = connection.execute(query.sql, query.params)
    return cursor.fetchall() if query.aggregation else cursor.fetchone()


def query_plan(connection, query):
    return [row[3] for row in connection.execute("EXPLAIN QUERY PLAN " + query.sql, query.params)]


def indexes_used(plan_lines):
    found = []
    for line in plan_lines:
        match = re.search(r"USING (?:COVERING )?INDEX ([^ ]+)", line)
        if match and match.group(1) not in found:
            found.append(match.group(1))
    return found


def time_query(connection, query, warmups=WARMUPS, samples=SAMPLES, iterations=ITERATIONS_PER_SAMPLE):
    for _ in range(warmups):
        execute_query(connection, query)
    per_execution_ms = []
    for _ in range(samples):
        started = time.perf_counter()
        for _ in range(iterations):
            execute_query(connection, query)
        per_execution_ms.append((time.perf_counter() - started) * 1000 / iterations)
    ordered = sorted(per_execution_ms)
    return {
        "median_ms": statistics.median(ordered),
        "min_ms": ordered[0],
        "max_ms": ordered[-1],
        "samples_ms": ordered,
    }


def measure_set(connection, cases):
    result = {}
    for query in cases:
        plan = query_plan(connection, query)
        timing = time_query(connection, query)
        result[query.name] = {"plan": plan, "indexes": indexes_used(plan), "timing": timing}
    return result


def apply_migration(connection, migration_path=MIGRATION):
    """Apply the optional SQLite migration to the caller-supplied disposable DB only."""
    connection.executescript(Path(migration_path).read_text(encoding="utf-8"))


def _print_measurement(stage, query, result):
    timing = result["timing"]
    print(f"\n{stage} — {query.name}")
    print("  Query plan:")
    for line in result["plan"]:
        print(f"    {line}")
    print("  Indexes used: " + (", ".join(result["indexes"]) or "none reported by SQLite"))
    if query.expected_indexes:
        used_expected = [name for name in query.expected_indexes if name in result["indexes"]]
        missing = [name for name in query.expected_indexes if name not in result["indexes"]]
        print("  Intended migration indexes used: " + (", ".join(used_expected) or "none"))
        if missing:
            print("  Intended migration indexes not selected: " + ", ".join(missing))
    print(
        f"  Median: {timing['median_ms']:.4f} ms; sample range: "
        f"{timing['min_ms']:.4f}–{timing['max_ms']:.4f} ms "
        f"({len(timing['samples_ms'])} samples × {ITERATIONS_PER_SAMPLE} executions; {WARMUPS} warm-ups)"
    )


def _print_aggregation_example(connection, query):
    if query.name != "employee_category_totals":
        return
    rows = execute_query(connection, query)
    print("\nEmployee aggregation example (first 10 employee/category groups)")
    print("  employee_id | category | total_amount | transaction_count")
    for row in rows[:10]:
        print(f"  {row['employee_id']} | {row['category']} | {row['total_amount']} | {row['transaction_count']}")
    print(f"  groups returned: {len(rows)}")


def main():
    if not SOURCE_DB.is_file():
        raise SystemExit(f"Missing source database: {SOURCE_DB}")
    with tempfile.TemporaryDirectory(prefix="expense-query-benchmark-") as temporary_directory:
        copy_path = Path(temporary_directory) / "benchmark-copy.db"
        create_disposable_copy(SOURCE_DB, copy_path)
        connection = sqlite3.connect(copy_path)
        connection.row_factory = sqlite3.Row
        try:
            cases = build_query_cases(connection)
            connection.execute("ANALYZE")
            before = measure_set(connection, cases)
            print("SQLite query benchmark (machine-dependent; no performance claim implied)")
            print(f"Source opened read-only; indexes are changed only on disposable copy: {copy_path.name}")
            for query in cases:
                _print_measurement("BEFORE migration", query, before[query.name])

            apply_migration(connection)
            connection.execute("ANALYZE")
            after = measure_set(connection, cases)
            for query in cases:
                _print_measurement("AFTER migration on disposable copy", query, after[query.name])
                old = before[query.name]["timing"]["median_ms"]
                new = after[query.name]["timing"]["median_ms"]
                if old > 0:
                    change = (new - old) / old * 100
                    print(f"  Median change: {change:+.1f}% (negative is faster in this run)")
            _print_aggregation_example(connection, next(q for q in cases if q.name == "employee_category_totals"))
        finally:
            connection.close()
    print("\nTemporary database copy removed. Protected source database was not modified.")


if __name__ == "__main__":
    main()
