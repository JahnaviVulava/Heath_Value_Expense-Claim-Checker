import re
from pathlib import Path

from fastapi.testclient import TestClient

import app.db as db
from app.main import app


ROOT = Path(__file__).resolve().parents[1]
MIGRATION_PATH = ROOT / "scripts" / "migrations" / "postgresql" / "001_schema_indexes.sql"
ASCII_WHITESPACE_POSTGRES = "chr(9) || chr(10) || chr(11) || chr(12) || chr(13) || ' '"


def migration_sql():
    return MIGRATION_PATH.read_text(encoding="utf-8")


def test_migration_defines_both_benchmark_tables_and_required_columns():
    sql = migration_sql()

    claims = re.search(r"CREATE TABLE IF NOT EXISTS claims\s*\((.*?)\n\);", sql, re.IGNORECASE | re.DOTALL)
    history = re.search(r"CREATE TABLE IF NOT EXISTS expense_history\s*\((.*?)\n\);", sql, re.IGNORECASE | re.DOTALL)
    assert claims and history
    for column in (
        "claim_id TEXT PRIMARY KEY", "employee_id TEXT NOT NULL", "employee_grade TEXT NOT NULL",
        "trip_purpose TEXT", "travel_start DATE", "travel_end DATE", "vendor TEXT", "bill_date DATE",
        "invoice_number TEXT", "amount NUMERIC(14, 2)", "category TEXT", "bill_text_path TEXT",
        "decision TEXT", "reason TEXT",
    ):
        assert column in claims.group(1)
    for column in (
        "history_id BIGINT PRIMARY KEY", "employee_id TEXT NOT NULL", "expense_date DATE NOT NULL",
        "vendor TEXT", "invoice_number TEXT", "amount NUMERIC(14, 2)", "category TEXT",
    ):
        assert column in history.group(1)


def test_currency_uses_exact_numeric_representation_and_paise_is_derived_as_bigint():
    sql = migration_sql()

    assert sql.count("amount NUMERIC(14, 2)") == 2
    assert "ROUND(amount * 100)::BIGINT" in sql
    assert "paise BIGINT" not in sql


def test_required_lookup_and_aggregation_indexes_are_declared():
    sql = migration_sql()

    expected_indexes = (
        "idx_history_invoice_vendor",
        "idx_history_vendor_invoice_norm",
        "idx_claims_vendor_invoice_norm",
        "idx_history_employee_expense_date_category_norm",
        "idx_claims_employee_bill_date_category_norm",
    )
    for name in expected_indexes:
        assert f"CREATE {'UNIQUE ' if name == 'idx_history_invoice_vendor' else ''}INDEX IF NOT EXISTS {name}" in sql
    assert "ON expense_history (vendor, invoice_number)" in sql
    assert "ON claims (" in sql
    assert "INCLUDE (claim_id, bill_date)" in sql
    assert "INCLUDE (vendor, invoice_number, amount)" in sql
    assert "INCLUDE (claim_id, amount)" in sql
    assert "dedicated index" in sql


def test_duplicate_and_category_expression_indexes_use_postgres_normalization():
    sql = migration_sql()
    normalized_vendor = f"lower(btrim(vendor, {ASCII_WHITESPACE_POSTGRES}))"
    normalized_invoice = f"lower(btrim(invoice_number, {ASCII_WHITESPACE_POSTGRES}))"
    normalized_category = f"lower(btrim(category, {ASCII_WHITESPACE_POSTGRES}))"

    assert sql.count(normalized_vendor) >= 2
    assert sql.count(normalized_invoice) >= 2
    assert sql.count(normalized_category) >= 2
    assert "Keep query expressions identical to these keys" in sql


def test_migration_contains_no_sqlite_only_syntax():
    sql = migration_sql()

    assert not re.search(r"\bPRAGMA\b|EXPLAIN\s+QUERY\s+PLAN|INSERT\s+OR\s+REPLACE|AUTOINCREMENT", sql, re.IGNORECASE)


def test_application_startup_does_not_apply_schema_migration(monkeypatch):
    def fail_if_called():
        raise AssertionError("Application startup must not run a database migration")

    monkeypatch.setattr(db, "init_db", fail_if_called)
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}
