"""Opt-in live checks for the disposable PostgreSQL benchmark database.

Run with DATABASE_BACKEND=postgresql and DATABASE_URL naming only the
expense_task5b_benchmark database. Tests only read public source tables; the
synthetic edge-case fixture uses a uniquely named schema and removes it.
"""

import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import date
from decimal import Decimal

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row

from app.config import DATABASE_BACKEND, DATABASE_URL
from app.db import connect_postgres
from app import postgres_queries
import app.service as service
from app.main import app
from app.policy import check_claim
from fastapi.testclient import TestClient


pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_POSTGRES_INTEGRATION") != "1"
    or DATABASE_BACKEND != "postgresql"
    or not DATABASE_URL,
    reason="live PostgreSQL integration requires explicit RUN_POSTGRES_INTEGRATION=1 and PostgreSQL config",
)

DATABASE_NAME = "expense_task5b_benchmark"
RULE_B6 = "B6 One reimbursement per invoice"
RULE_B8 = "B8 Daily meal ceiling"


def _assert(condition, message):
    if not condition:
        pytest.fail(message)


def _record_payload(row):
    result = {key: row[key] for key in (
        "claim_id", "employee_id", "employee_grade", "trip_purpose", "travel_start",
        "travel_end", "vendor", "bill_date", "invoice_number", "amount", "category",
        "bill_text_path",
    )}
    for key in ("travel_start", "travel_end", "bill_date"):
        if isinstance(result[key], date):
            result[key] = result[key].isoformat()
    return result


def _selected_claims(connection):
    return connection.execute(
        "SELECT claim_id, employee_id, employee_grade, trip_purpose, travel_start, travel_end, "
        "vendor, bill_date, invoice_number, amount, category, bill_text_path "
        "FROM public.claims ORDER BY claim_id"
    ).fetchall()


def test_live_public_database_identity_counts_readonly_and_claim_batch_duplicate_behavior():
    with connect_postgres() as connection:
        state = connection.execute(
            "SELECT current_database() AS database_name, current_setting('transaction_read_only') AS readonly"
        ).fetchone()
        _assert(state["database_name"] == DATABASE_NAME, "Connected to the wrong PostgreSQL database.")
        _assert(state["readonly"] == "on", "Application PostgreSQL connection is not read-only.")
        counts = connection.execute(
            "SELECT (SELECT count(*) FROM public.claims) AS claims, "
            "(SELECT count(*) FROM public.expense_history) AS history"
        ).fetchone()
        _assert(counts["claims"] == 100 and counts["history"] == 50_000,
                "Benchmark source table counts are unexpected.")

        original_row = connection.execute(
            "SELECT claim_id, employee_id, employee_grade, trip_purpose, travel_start, travel_end, "
            "vendor, bill_date, invoice_number, amount, category, bill_text_path "
            "FROM public.claims WHERE claim_id = %s", ("CLM-0001",)
        ).fetchone()
        later_row = connection.execute(
            "SELECT claim_id, employee_id, employee_grade, trip_purpose, travel_start, travel_end, "
            "vendor, bill_date, invoice_number, amount, category, bill_text_path "
            "FROM public.claims WHERE claim_id = %s", ("CLM-0042",)
        ).fetchone()
        _assert(original_row is not None and later_row is not None,
                "Expected duplicate-pair claims are absent from benchmark tables.")
        original = _record_payload(original_row)
        later = _record_payload(later_row)
        _assert(not postgres_queries.is_duplicate(connection, original),
                "The earlier original claim was classified as a duplicate.")
        _assert(postgres_queries.is_duplicate(connection, later),
                "The later claim-batch duplicate was not classified as a duplicate.")

    original_result = service.evaluate_claim(original)
    later_result = service.evaluate_claim(later)
    _assert(RULE_B6 not in original_result["policy_rules"],
            "The original claim unexpectedly received B6.")
    _assert(later_result["decision"] == "REJECT" and RULE_B6 in later_result["policy_rules"],
            "The later duplicate did not receive the expected B6 rejection.")

    api_payload = dict(original)
    api_payload["amount"] = float(api_payload["amount"])
    api_response = TestClient(app).post("/claims/check", json=api_payload)
    _assert(api_response.status_code == 200, "The API did not complete a PostgreSQL-backed claim check.")
    _assert(api_response.json()["decision"] == original_result["decision"],
            "The API response differed from the actual PostgreSQL service result.")

    with connect_postgres() as connection:
        meal_row = next((row for row in _selected_claims(connection) if row["category"] and
                         str(row["category"]).strip().lower() == "meal"), None)
        if meal_row is not None:
            meal_payload = _record_payload(meal_row)
            public_meals = postgres_queries.same_day_meals(connection, meal_payload)
            _assert(isinstance(public_meals, Decimal) and public_meals >= 0,
                    "Public daily meal aggregation returned an invalid monetary result.")
        public_totals = postgres_queries.employee_totals(connection)
        public_categories = postgres_queries.employee_category_totals(connection)
        counts_from_totals = sum(row["transaction_count"] for row in public_totals)
        counts_from_categories = sum(row["transaction_count"] for row in public_categories)
        expected_amount = connection.execute(
            "SELECT COALESCE(SUM(amount), 0) AS total FROM public.claims "
            "UNION ALL SELECT COALESCE(SUM(amount), 0) AS total FROM public.expense_history"
        ).fetchall()
        expected_total = sum((row["total"] for row in expected_amount), Decimal("0"))
        actual_total = sum((row["total_amount"] or Decimal("0") for row in public_totals), Decimal("0"))
        _assert(counts_from_totals == counts_from_categories == 50_100,
                "Public employee aggregations returned incorrect transaction counts.")
        _assert(actual_total == expected_total,
                "Public employee aggregation did not preserve exact NUMERIC currency totals.")

        # Verify at least one genuinely clean public claim through the actual service.
        clean_result = None
        for row in _selected_claims(connection):
            payload = _record_payload(row)
            if postgres_queries.is_duplicate(connection, payload):
                continue
            result = service.evaluate_claim(payload)
            if result["decision"] == "APPROVE" and RULE_B6 not in result["policy_rules"]:
                clean_result = result
                break
    _assert(clean_result is not None, "No clean public claim passed the PostgreSQL service checks.")


def _fixture_claim(claim_id, employee_id, vendor, invoice, bill_date, amount, category):
    return {
        "claim_id": claim_id,
        "employee_id": employee_id,
        "employee_grade": "standard",
        "trip_purpose": "Benchmark integration case",
        "travel_start": "2026-04-01",
        "travel_end": "2026-04-30",
        "vendor": vendor,
        "bill_date": bill_date,
        "invoice_number": invoice,
        "amount": Decimal(amount),
        "category": category,
        "bill_text": (
            f"VENDOR: {vendor}\nDATE: {bill_date}\nINVOICE: {invoice}\n"
            f"AMOUNT: {Decimal(amount):.2f}\nCATEGORY: {category}\n"
        ),
    }


@contextmanager
def _connect_schema_readonly(schema_name):
    connection = psycopg.connect(
        DATABASE_URL, row_factory=dict_row,
        options="-c default_transaction_read_only=on",
    )
    try:
        connection.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema_name)))
        yield connection
    finally:
        connection.close()


@contextmanager
def _synthetic_schema(monkeypatch):
    if DATABASE_BACKEND != "postgresql" or not DATABASE_URL:
        pytest.skip("PostgreSQL config is required")
    schema_name = "task5b_live_" + uuid.uuid4().hex
    created = False
    setup = psycopg.connect(DATABASE_URL, row_factory=dict_row)
    try:
        db_name = setup.execute("SELECT current_database() AS name").fetchone()["name"]
        _assert(db_name == DATABASE_NAME, "Refusing to create test schema outside benchmark database.")
        setup.commit()
        with setup.transaction():
            setup.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema_name)))
            created = True
            setup.execute(sql.SQL(
                "CREATE TABLE {}.claims (claim_id TEXT PRIMARY KEY, employee_id TEXT NOT NULL, "
                "employee_grade TEXT NOT NULL, trip_purpose TEXT, travel_start DATE, travel_end DATE, "
                "vendor TEXT, bill_date DATE, invoice_number TEXT, amount NUMERIC(14,2), "
                "category TEXT, bill_text_path TEXT, decision TEXT, reason TEXT)"
            ).format(sql.Identifier(schema_name)))
            setup.execute(sql.SQL(
                "CREATE TABLE {}.expense_history (history_id BIGINT PRIMARY KEY, employee_id TEXT NOT NULL, "
                "expense_date DATE NOT NULL, vendor TEXT, invoice_number TEXT, amount NUMERIC(14,2), category TEXT)"
            ).format(sql.Identifier(schema_name)))
            claim_rows = [
                ("C-ORIGINAL", "EMP-P", "Pair Vendor", "PAIR-1", date(2026, 4, 1), Decimal("100.00"), "hotel"),
                ("C-LATER", "EMP-P", "Pair Vendor", "PAIR-1", date(2026, 4, 5), Decimal("100.00"), "hotel"),
                ("C-HIST", "EMP-H", "History Vendor", "HIST-1", date(2026, 4, 3), Decimal("100.00"), "hotel"),
                ("M-CURRENT", "EMP-M", "Meal Vendor", "M-CUR", date(2026, 4, 10), Decimal("700.00"), "meal"),
                ("M-OTHER", "EMP-M", "Other Vendor", "M-OTHER", date(2026, 4, 10), Decimal("400.00"), "meal"),
            ]
            for claim_id, employee, vendor, invoice, expense_date, amount, category in claim_rows:
                setup.execute(
                    sql.SQL("INSERT INTO {}.claims "
                            "(claim_id,employee_id,employee_grade,trip_purpose,travel_start,travel_end,"
                            "vendor,bill_date,invoice_number,amount,category) "
                            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)").format(sql.Identifier(schema_name)),
                    (claim_id, employee, "standard", "Benchmark integration case", date(2026, 4, 1),
                     date(2026, 4, 30), vendor, expense_date, invoice, amount, category),
                )
            history_rows = [
                (1, "EMP-H", date(2026, 4, 3), "History Vendor", "HIST-1", Decimal("50.00"), "hotel"),
                (2, "EMP-M", date(2026, 4, 10), "Meal Vendor", "M-CUR", Decimal("999.00"), "meal"),
                (3, "EMP-M", date(2026, 4, 10), "Cafe", "H-MEAL", Decimal("200.00"), "meal"),
                (4, "EMP-OTHER", date(2026, 4, 10), "Cafe", "H-OTHER", Decimal("800.00"), "meal"),
                (5, "EMP-M", date(2026, 4, 11), "Cafe", "H-NEXT", Decimal("1200.00"), "meal"),
            ]
            setup.cursor().executemany(
                sql.SQL("INSERT INTO {}.expense_history "
                        "(history_id,employee_id,expense_date,vendor,invoice_number,amount,category) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s)").format(sql.Identifier(schema_name)), history_rows
            )
        setup.close()

        @contextmanager
        def read_only_app_connection():
            with _connect_schema_readonly(schema_name) as connection:
                yield connection

        monkeypatch.setattr(service, "DATABASE_BACKEND", "postgresql")
        monkeypatch.setattr(service, "connect_postgres", read_only_app_connection)
        yield schema_name
    finally:
        if not setup.closed:
            setup.close()
        if created:
            cleanup = psycopg.connect(DATABASE_URL, row_factory=dict_row)
            try:
                cleanup.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema_name)))
                cleanup.commit()
            finally:
                cleanup.close()


def test_live_service_duplicate_edges_and_meal_aggregation_in_task_schema(monkeypatch):
    with _synthetic_schema(monkeypatch) as schema_name:
        with _connect_schema_readonly(schema_name) as connection:
            original = _fixture_claim("C-ORIGINAL", "EMP-P", "Pair Vendor", "PAIR-1", "2026-04-01", "100.00", "hotel")
            later = _fixture_claim("C-LATER", "EMP-P", "Pair Vendor", "PAIR-1", "2026-04-05", "100.00", "hotel")
            invalid = dict(later, bill_date="not-a-date", bill_text=(
                "VENDOR: Pair Vendor\nDATE: not-a-date\nINVOICE: PAIR-1\nAMOUNT: 100.00\nCATEGORY: hotel"
            ))
            blank = dict(original, vendor="  ", invoice_number="\t", bill_text=(
                "VENDOR: \nDATE: 2026-04-01\nINVOICE: \nAMOUNT: 100.00\nCATEGORY: hotel"
            ))
            _assert(not postgres_queries.is_duplicate(connection, original),
                    "A later peer incorrectly rejected the earliest original.")
            _assert(postgres_queries.is_duplicate(connection, later),
                    "A later batch claim was not detected as a duplicate.")
            _assert(not postgres_queries.is_duplicate(connection, invalid),
                    "An invalid bill date was used to invent duplicate ordering.")
            _assert(not postgres_queries.is_duplicate(connection, blank),
                    "A blank vendor/invoice key created a duplicate.")
            other_meals = postgres_queries.same_day_meals(connection, {
                "claim_id": "M-CURRENT", "employee_id": "EMP-M", "bill_date": "2026-04-10",
                "vendor": "Meal Vendor", "invoice_number": "M-CUR", "category": "meal",
            })
            _assert(other_meals == Decimal("600.00"),
                    "Meal aggregation failed to exclude the matching invoice/current claim or include same-day claims.")

        original_result = service.evaluate_claim(original)
        later_result = service.evaluate_claim(later)
        invalid_result = service.evaluate_claim(invalid)
        blank_result = service.evaluate_claim(blank)
        history_duplicate = _fixture_claim(
            "H-DUPLICATE", "EMP-H", "History Vendor", "HIST-1", "2026-04-03", "100.00", "hotel"
        )
        history_result = service.evaluate_claim(history_duplicate)
        meal = _fixture_claim("M-CURRENT", "EMP-M", "Meal Vendor", "M-CUR", "2026-04-10", "700.00", "meal")
        meal_result = service.evaluate_claim(meal)

        _assert(original_result["decision"] == "APPROVE" and RULE_B6 not in original_result["policy_rules"],
                "The duplicate original did not remain valid.")
        _assert(later_result["decision"] == "REJECT" and RULE_B6 in later_result["policy_rules"],
                "The later duplicate did not receive B6.")
        _assert(invalid_result["decision"] == "NEEDS_INFO" and "B5 Valid dates" in invalid_result["policy_rules"]
                and RULE_B6 not in invalid_result["policy_rules"],
                "Invalid date handling did not preserve B5 without inventing B6 ordering.")
        _assert(RULE_B6 not in blank_result["policy_rules"], "A blank key received B6.")
        _assert(history_result["decision"] == "REJECT" and RULE_B6 in history_result["policy_rules"],
                "Historical invoice match was not rejected under B6.")
        _assert(meal_result["decision"] == "REJECT" and RULE_B6 in meal_result["policy_rules"]
                and RULE_B8 in meal_result["policy_rules"]
                and "₹1300.00" in meal_result["explanation"],
                "B8 did not include same-day claims/history and add the current claim exactly once.")

        with _connect_schema_readonly(schema_name) as connection:
            totals = postgres_queries.employee_totals(connection)
            categories = postgres_queries.employee_category_totals(connection)
            _assert(sum(row["transaction_count"] for row in totals) == 10,
                    "Synthetic-schema employee total count is incorrect.")
            _assert(sum(row["transaction_count"] for row in categories) == 10,
                    "Synthetic-schema employee/category count is incorrect.")
            _assert(any(row["employee_id"] == "EMP-M" and row["total_amount"] == Decimal("3499.00")
                        for row in totals),
                    "Employee totals did not preserve exact currency totals.")
            _assert(any(row["employee_id"] == "EMP-M" and row["category"] == "meal"
                        and row["transaction_count"] == 5 for row in categories),
                    "Employee/category totals have incorrect grouping or counts.")

        # Compare the same artificial edge fixture with SQLite in memory only;
        # the protected SQLite dataset is never opened.
        sqlite = sqlite3.connect(":memory:")
        sqlite.row_factory = sqlite3.Row
        try:
            sqlite.executescript(
                "CREATE TABLE claims (claim_id TEXT PRIMARY KEY, employee_id TEXT, employee_grade TEXT, "
                "trip_purpose TEXT, travel_start TEXT, travel_end TEXT, vendor TEXT, bill_date TEXT, "
                "invoice_number TEXT, amount REAL, category TEXT, bill_text_path TEXT, decision TEXT, reason TEXT);"
                "CREATE TABLE expense_history (history_id INTEGER PRIMARY KEY, employee_id TEXT, "
                "expense_date TEXT, vendor TEXT, invoice_number TEXT, amount REAL, category TEXT);"
            )
            sqlite.executemany("INSERT INTO claims (claim_id,employee_id,employee_grade,trip_purpose,"
                               "travel_start,travel_end,vendor,bill_date,invoice_number,amount,category) "
                               "VALUES (?,?,?,?,?,?,?,?,?,?,?)", [
                ("C-ORIGINAL", "EMP-P", "standard", "Benchmark integration case", "2026-04-01", "2026-04-30", "Pair Vendor", "2026-04-01", "PAIR-1", 100, "hotel"),
                ("C-LATER", "EMP-P", "standard", "Benchmark integration case", "2026-04-01", "2026-04-30", "Pair Vendor", "2026-04-05", "PAIR-1", 100, "hotel"),
                ("C-HIST", "EMP-H", "standard", "Benchmark integration case", "2026-04-01", "2026-04-30", "History Vendor", "2026-04-03", "HIST-1", 100, "hotel"),
                ("M-CURRENT", "EMP-M", "standard", "Benchmark integration case", "2026-04-01", "2026-04-30", "Meal Vendor", "2026-04-10", "M-CUR", 700, "meal"),
                ("M-OTHER", "EMP-M", "standard", "Benchmark integration case", "2026-04-01", "2026-04-30", "Other Vendor", "2026-04-10", "M-OTHER", 400, "meal"),
            ])
            sqlite.executemany("INSERT INTO expense_history VALUES (?,?,?,?,?,?,?)", [
                (1, "EMP-H", "2026-04-03", "History Vendor", "HIST-1", 50, "hotel"),
                (2, "EMP-M", "2026-04-10", "Meal Vendor", "M-CUR", 999, "meal"),
                (3, "EMP-M", "2026-04-10", "Cafe", "H-MEAL", 200, "meal"),
                (4, "EMP-OTHER", "2026-04-10", "Cafe", "H-OTHER", 800, "meal"),
                (5, "EMP-M", "2026-04-11", "Cafe", "H-NEXT", 1200, "meal"),
            ])
            sqlite_duplicate = service._is_duplicate(sqlite, later)
            sqlite_meal_duplicate = service._is_duplicate(sqlite, meal)
            sqlite_meals = service._same_day_meals(sqlite, meal)
            sqlite_result = check_claim(meal, sqlite_meal_duplicate, sqlite_meals, {
                "vendor": "Meal Vendor", "bill_date": "2026-04-10", "invoice_number": "M-CUR",
                "amount": 700.0, "category": "meal",
            })
            with _connect_schema_readonly(schema_name) as connection:
                postgres_later_duplicate = postgres_queries.is_duplicate(connection, later)
            _assert(sqlite_duplicate == postgres_later_duplicate,
                    "SQLite and PostgreSQL duplicate results differ on equivalent synthetic data.")
            _assert(sqlite_meals == other_meals, "SQLite and PostgreSQL meal totals differ on equivalent data.")
            _assert(sqlite_result.decision == meal_result["decision"]
                    and sqlite_result.policy_rules == meal_result["policy_rules"],
                    "SQLite and PostgreSQL policy results differ on equivalent synthetic data.")
        finally:
            sqlite.close()
