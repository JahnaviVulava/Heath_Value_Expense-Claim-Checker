from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from unittest.mock import Mock

import pytest

import app.service as service
from app import postgres_queries


ASCII_WHITESPACE = "chr(9) || chr(10) || chr(11) || chr(12) || chr(13) || ' '"


class FakeCursor:
    def __init__(self, one=None, many=None):
        self.one = one
        self.many = [] if many is None else many

    def fetchone(self):
        return self.one

    def fetchall(self):
        return self.many


class FakeConnection:
    def __init__(self, responses=()):
        self.responses = list(responses)
        self.executed = []

    def execute(self, sql, params=()):
        self.executed.append((sql, tuple(params)))
        response = self.responses.pop(0) if self.responses else None
        if isinstance(response, list):
            return FakeCursor(many=response)
        return FakeCursor(one=response)


def claim(**updates):
    value = {
        "claim_id": "CURRENT",
        "employee_id": "EMP-1",
        "trip_purpose": "Business meeting",
        "travel_start": "2026-01-10",
        "travel_end": "2026-01-10",
        "vendor": "Green Cafe",
        "bill_date": "2026-01-10",
        "invoice_number": "INV-1",
        "amount": 300.0,
        "category": "meal",
        "bill_text": (
            "VENDOR: Green Cafe\nDATE: 2026-01-10\nINVOICE: INV-1\n"
            "AMOUNT: 300.00\nCATEGORY: meal\n"
        ),
    }
    value.update(updates)
    return value


def test_duplicate_queries_match_migration_normalization_and_use_psycopg_placeholders():
    connection = FakeConnection([None, []])

    assert postgres_queries.is_duplicate(connection, claim(vendor=" \tGREEN CAFE\r", invoice_number=" inv-1 ")) is False

    history_sql, history_params = connection.executed[0]
    batch_sql, batch_params = connection.executed[1]
    normalized_vendor = f"lower(btrim(vendor, {ASCII_WHITESPACE}))"
    normalized_invoice = f"lower(btrim(invoice_number, {ASCII_WHITESPACE}))"
    assert normalized_vendor in history_sql and normalized_invoice in history_sql
    assert normalized_vendor in batch_sql and normalized_invoice in batch_sql
    assert history_params == ("green cafe", "inv-1")
    assert batch_params == ("green cafe", "inv-1", "CURRENT")
    assert "?" not in history_sql + batch_sql


@pytest.mark.parametrize("field,value", [("vendor", "  "), ("invoice_number", "\t\r\n")])
def test_blank_or_whitespace_only_invoice_keys_never_query_or_match(field, value):
    connection = FakeConnection()

    assert not postgres_queries.is_duplicate(connection, claim(**{field: value}))
    assert connection.executed == []


def test_historical_invoice_match_is_duplicate_even_if_claim_date_is_invalid():
    connection = FakeConnection([{"matched": 1}])

    assert postgres_queries.is_duplicate(connection, claim(bill_date="not-a-date"))
    assert len(connection.executed) == 1
    assert connection.executed[0][0].startswith("SELECT 1 FROM expense_history")


@pytest.mark.parametrize(
    "peer_id,peer_date,expected",
    [
        ("EARLIER", date(2026, 1, 9), True),
        ("LATER", date(2026, 1, 11), False),
        ("CLAIM-A", date(2026, 1, 10), True),
        ("CLAIM-Z", date(2026, 1, 10), False),
        ("BAD-DATE", "not-a-date", False),
        ("NULL-DATE", None, False),
    ],
)
def test_batch_duplicate_date_ordering_and_claim_id_tie_break(peer_id, peer_date, expected):
    connection = FakeConnection([None, [{"claim_id": peer_id, "bill_date": peer_date}]])

    actual = postgres_queries.is_duplicate(
        connection,
        claim(claim_id="CLAIM-M", bill_date="2026-01-10"),
    )

    assert actual is expected


def test_invalid_candidate_date_does_not_use_batch_peer_ordering():
    connection = FakeConnection([None])

    assert not postgres_queries.is_duplicate(connection, claim(bill_date="invalid"))
    assert len(connection.executed) == 1


def test_daily_meal_query_uses_integer_paise_and_excludes_matching_history_and_current_claim():
    connection = FakeConnection([{"total_paise": Decimal("120001")}])

    total = postgres_queries.same_day_meals(connection, claim())

    sql, params = connection.executed[0]
    assert total == Decimal("1200.01")
    assert sql.count("ROUND(amount * 100)::BIGINT") == 2
    assert "UNION ALL" in sql
    assert "claim_id <> %s" in sql
    assert "AND NOT (" in sql
    assert params == ("EMP-1", "2026-01-10", "green cafe", "inv-1", "EMP-1", "2026-01-10", "CURRENT")
    assert "?" not in sql


@pytest.mark.parametrize(
    "vendor,invoice",
    [("  ", "INV-1"), ("Green Cafe", "\t")],
)
def test_meal_query_does_not_exclude_history_without_complete_invoice_key(vendor, invoice):
    connection = FakeConnection([{"total_paise": 1500}])

    assert postgres_queries.same_day_meals(connection, claim(vendor=vendor, invoice_number=invoice)) == Decimal("15")

    sql, params = connection.executed[0]
    assert "AND NOT (" not in sql
    assert "lower(btrim(vendor" not in sql
    assert len(params) == 5


def test_nonmeal_claim_returns_zero_without_database_query():
    connection = FakeConnection()

    assert postgres_queries.same_day_meals(connection, claim(category="hotel")) == Decimal("0")
    assert connection.executed == []


def test_employee_and_employee_category_queries_group_count_and_sum_paise():
    total_rows = [
        {"employee_id": "EMP-1", "total_amount": Decimal("123.45"), "transaction_count": 3},
    ]
    category_rows = [
        {"employee_id": "EMP-1", "category": "meal", "total_amount": Decimal("23.45"), "transaction_count": 2},
    ]
    connection = FakeConnection([total_rows, category_rows])

    totals = postgres_queries.employee_totals(connection)
    by_category = postgres_queries.employee_category_totals(connection)

    assert totals == [{"employee_id": "EMP-1", "total_amount": Decimal("123.45"), "transaction_count": 3}]
    assert by_category == [{
        "employee_id": "EMP-1", "category": "meal", "total_amount": Decimal("23.45"), "transaction_count": 2,
    }]
    total_sql, total_params = connection.executed[0]
    category_sql, category_params = connection.executed[1]
    for sql in (total_sql, category_sql):
        assert "UNION ALL" in sql
        assert sql.count("ROUND(amount * 100)::BIGINT") == 2
        assert "SUM(paise) / 100.0 AS total_amount" in sql
        assert "COUNT(*) AS transaction_count" in sql
        assert "GROUP BY employee_id" in sql
        assert "?" not in sql
    assert "GROUP BY employee_id, category" not in total_sql
    assert "GROUP BY employee_id, category" in category_sql
    assert total_params == category_params == ()


def test_employee_aggregation_preserves_null_total_if_every_amount_is_null():
    connection = FakeConnection([[{
        "employee_id": "EMP-1", "total_amount": None, "transaction_count": 2,
    }]])

    result = postgres_queries.employee_totals(connection)

    assert result == [{"employee_id": "EMP-1", "total_amount": None, "transaction_count": 2}]


def test_service_routes_postgresql_through_postgres_connection_and_preserves_policy(monkeypatch):
    connection = FakeConnection([None, [], {"total_paise": 90000}])
    connection_context = Mock()

    @contextmanager
    def postgres_connection():
        connection_context()
        yield connection

    sqlite_connect = Mock(side_effect=AssertionError("SQLite must not be used for PostgreSQL backend"))
    monkeypatch.setattr(service, "DATABASE_BACKEND", "postgresql")
    monkeypatch.setattr(service, "connect_postgres", postgres_connection)
    monkeypatch.setattr(service, "connect", sqlite_connect)

    result = service.evaluate_claim(claim())

    assert result["decision"] == "APPROVE"
    assert result["policy_rules"] == ["B0 No benchmark violation"]
    connection_context.assert_called_once_with()
    sqlite_connect.assert_not_called()


def test_service_does_not_fall_back_to_sqlite_after_postgres_connection_failure(monkeypatch):
    sqlite_connect = Mock(side_effect=AssertionError("must not fall back"))
    monkeypatch.setattr(service, "DATABASE_BACKEND", "postgresql")
    monkeypatch.setattr(service, "connect_postgres", Mock(side_effect=ConnectionError("PostgreSQL connection failed.")))
    monkeypatch.setattr(service, "connect", sqlite_connect)

    with pytest.raises(ConnectionError, match="PostgreSQL connection failed"):
        service.evaluate_claim(claim())

    sqlite_connect.assert_not_called()


def test_postgres_database_findings_use_existing_b6_and_b8_policy_rules(monkeypatch):
    duplicate_connection = FakeConnection([{"matched": 1}, {"total_paise": 0}])
    @contextmanager
    def duplicate_postgres_connection():
        yield duplicate_connection

    monkeypatch.setattr(service, "DATABASE_BACKEND", "postgresql")
    monkeypatch.setattr(service, "connect_postgres", duplicate_postgres_connection)
    duplicate = service.evaluate_claim(claim())
    assert duplicate["decision"] == "REJECT"
    assert "B6 One reimbursement per invoice" in duplicate["policy_rules"]

    meal_connection = FakeConnection([None, [], {"total_paise": 90001}])
    @contextmanager
    def meal_postgres_connection():
        yield meal_connection

    monkeypatch.setattr(service, "connect_postgres", meal_postgres_connection)
    over_cap = service.evaluate_claim(claim())
    assert over_cap["decision"] == "REJECT"
    assert "B8 Daily meal ceiling" in over_cap["policy_rules"]


def test_sqlite_backend_still_uses_existing_sqlite_service_functions(monkeypatch):
    connection = FakeConnection()
    sqlite_context = Mock()

    @contextmanager
    def sqlite_connection():
        sqlite_context()
        yield connection

    postgres_connect = Mock(side_effect=AssertionError("PostgreSQL must not be used for SQLite backend"))
    monkeypatch.setattr(service, "DATABASE_BACKEND", "sqlite")
    monkeypatch.setattr(service, "connect", sqlite_connection)
    monkeypatch.setattr(service, "connect_postgres", postgres_connect)
    monkeypatch.setattr(service, "_is_duplicate", lambda conn, payload: False)
    monkeypatch.setattr(service, "_same_day_meals", lambda conn, payload: Decimal("0"))

    result = service.evaluate_claim(claim())

    assert result["decision"] == "APPROVE"
    sqlite_context.assert_called_once_with()
    postgres_connect.assert_not_called()
