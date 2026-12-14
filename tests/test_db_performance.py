import hashlib
import sqlite3

import pytest

from scripts import db_performance


def aggregation_db():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.executescript(
        """
        CREATE TABLE expense_history (
            history_id INTEGER PRIMARY KEY, employee_id TEXT, expense_date TEXT,
            vendor TEXT, invoice_number TEXT, amount REAL, category TEXT
        );
        CREATE TABLE claims (
            claim_id TEXT PRIMARY KEY, employee_id TEXT, bill_date TEXT,
            vendor TEXT, invoice_number TEXT, amount REAL, category TEXT
        );
        INSERT INTO expense_history VALUES
            (1, 'E1', '2026-01-01', 'Cafe', 'H-1', 10, 'meal'),
            (2, 'E1', '2026-01-01', 'Cab Co', 'H-2', 20, 'cab'),
            (3, 'E2', '2026-01-01', 'Cafe', 'H-3', 5, 'meal');
        INSERT INTO claims VALUES
            ('C-1', 'E1', '2026-01-01', 'Cafe', 'C-1', 30, 'meal'),
            ('C-2', 'E2', '2026-01-02', 'Hotel', 'C-2', 15, 'hotel');
        """
    )
    return connection


def test_employee_total_aggregation_reports_amount_and_transaction_count():
    connection = aggregation_db()
    try:
        rows = connection.execute(db_performance.employee_aggregation_sql()).fetchall()

        assert [(row["employee_id"], row["total_amount"], row["transaction_count"]) for row in rows] == [
            ("E1", 60, 3), ("E2", 20, 2),
        ]
    finally:
        connection.close()


def test_employee_category_aggregation_groups_amount_and_count():
    connection = aggregation_db()
    try:
        rows = connection.execute(db_performance.employee_aggregation_sql(by_category=True)).fetchall()

        actual = {
            (row["employee_id"], row["category"]): (row["total_amount"], row["transaction_count"])
            for row in rows
        }
        assert actual == {
            ("E1", "cab"): (20, 1),
            ("E1", "meal"): (40, 2),
            ("E2", "hotel"): (15, 1),
            ("E2", "meal"): (5, 1),
        }
    finally:
        connection.close()


def test_employee_aggregation_sums_currency_in_integer_paise():
    connection = aggregation_db()
    try:
        connection.execute(
            "INSERT INTO expense_history VALUES (4, 'E3', '2026-01-01', 'Cafe', 'H-4', 0.10, 'meal')"
        )
        connection.execute(
            "INSERT INTO claims VALUES ('C-3', 'E3', '2026-01-01', 'Cafe', 'C-3', 0.20, 'meal')"
        )

        row = connection.execute(
            "SELECT total_amount, transaction_count FROM (" + db_performance.employee_aggregation_sql()
            + ") WHERE employee_id = 'E3'"
        ).fetchone()

        assert row["total_amount"] == pytest.approx(0.30)
        assert row["transaction_count"] == 2
    finally:
        connection.close()


def test_daily_query_excludes_matching_history_invoice_when_key_is_nonblank():
    connection = aggregation_db()
    try:
        connection.execute(
            "INSERT INTO expense_history VALUES (4, 'E1', '2026-01-01', 'Cafe', 'C-1', 5, 'meal')"
        )
        query = next(case for case in db_performance.build_query_cases(connection) if case.name == "daily_meals_combined")
        row = connection.execute(query.sql, query.params).fetchone()
        # The matching history row is excluded, as is the current batch claim.
        assert row[0] == 1000
        assert "AND NOT (" in query.sql
    finally:
        connection.close()


@pytest.mark.parametrize(
    "vendor,invoice,history_vendor,history_invoice",
    [("   ", "C-1", "  ", "C-1"), ("Cafe", " \t", "Cafe", "  ")],
)
def test_daily_query_keeps_history_invoice_when_either_key_part_is_blank(
    vendor, invoice, history_vendor, history_invoice,
):
    connection = aggregation_db()
    try:
        connection.execute("UPDATE claims SET vendor = ?, invoice_number = ? WHERE claim_id = 'C-1'", (vendor, invoice))
        connection.execute(
            "INSERT INTO expense_history VALUES (4, 'E1', '2026-01-01', ?, ?, 5, 'meal')",
            (history_vendor, history_invoice),
        )
        query = next(case for case in db_performance.build_query_cases(connection) if case.name == "daily_meals_combined")
        row = connection.execute(query.sql, query.params).fetchone()

        assert "AND NOT (" not in query.sql
        assert len(query.params) == 5
        # Both history rows are included because the service has no complete duplicate key.
        assert row[0] == 1500
    finally:
        connection.close()


def test_migration_applies_only_to_isolated_copy_and_expected_index_is_planned(tmp_path):
    source = tmp_path / "source.db"
    source_conn = sqlite3.connect(source)
    source_conn.executescript(
        """
        CREATE TABLE expense_history (
            history_id INTEGER PRIMARY KEY, employee_id TEXT, expense_date TEXT,
            vendor TEXT, invoice_number TEXT, amount REAL, category TEXT
        );
        CREATE TABLE claims (
            claim_id TEXT PRIMARY KEY, employee_id TEXT, bill_date TEXT,
            vendor TEXT, invoice_number TEXT, amount REAL, category TEXT
        );
        """
    )
    source_conn.executemany(
        "INSERT INTO expense_history VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(i, f"E{i % 17}", "2026-01-01", f"Vendor {i}", f"H-{i}", float(i), "meal") for i in range(1, 4001)],
    )
    source_conn.executemany(
        "INSERT INTO claims VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(f"C-{i:04}", f"E{i % 17}", "2026-01-01", f"Vendor {i}", f"INV-{i}", float(i), "meal") for i in range(1, 1201)],
    )
    source_conn.commit()
    source_conn.close()
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()

    copy_path = tmp_path / "benchmark-copy.db"
    db_performance.create_disposable_copy(source, copy_path)
    connection = sqlite3.connect(copy_path)
    connection.row_factory = sqlite3.Row
    try:
        query = next(case for case in db_performance.build_query_cases(connection) if case.name == "duplicate_history")
        before = db_performance.query_plan(connection, query)
        db_performance.apply_migration(connection)
        connection.execute("ANALYZE")
        after = db_performance.query_plan(connection, query)

        assert any("idx_history_vendor_invoice_norm" in line for line in after)
        assert not any("idx_history_vendor_invoice_norm" in line for line in before)
        assert connection.execute(query.sql, query.params).fetchone() is None
        names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        assert "idx_claims_employee_date_category_norm" in names
        assert "idx_history_employee_date_category_norm" in names
    finally:
        connection.close()

    assert hashlib.sha256(source.read_bytes()).hexdigest() == source_hash


def test_readonly_source_connection_rejects_writes(tmp_path):
    source = tmp_path / "readonly.db"
    connection = sqlite3.connect(source)
    connection.execute("CREATE TABLE sample (value TEXT)")
    connection.execute("INSERT INTO sample VALUES ('unchanged')")
    connection.commit()
    connection.close()
    original_hash = hashlib.sha256(source.read_bytes()).hexdigest()

    readonly = db_performance.open_readonly(source)
    try:
        with pytest.raises(sqlite3.OperationalError):
            readonly.execute("INSERT INTO sample VALUES ('should fail')")
        assert readonly.execute("SELECT value FROM sample").fetchone()[0] == "unchanged"
    finally:
        readonly.close()
    assert hashlib.sha256(source.read_bytes()).hexdigest() == original_hash


def test_copy_refuses_source_as_destination(tmp_path):
    source = tmp_path / "source.db"
    sqlite3.connect(source).close()

    with pytest.raises(ValueError, match="over its source"):
        db_performance.create_disposable_copy(source, source)
