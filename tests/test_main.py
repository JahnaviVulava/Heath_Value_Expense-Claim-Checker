import sqlite3
from pathlib import Path
import pytest

import psycopg
from fastapi.testclient import TestClient

import app.main as main


def request_payload():
    return {
        "claim_id": "API-1", "employee_id": "EMP-1", "employee_grade": "standard",
        "trip_purpose": "Business meeting", "travel_start": "2026-01-10",
        "travel_end": "2026-01-10", "vendor": "Cafe", "bill_date": "2026-01-10",
        "invoice_number": "INV-1", "amount": 100, "category": "meal",
        "bill_text": "VENDOR: Cafe\nDATE: 2026-01-10\nINVOICE: INV-1\nAMOUNT: 100\nCATEGORY: meal",
    }


@pytest.fixture
def isolated_api_db(monkeypatch):
    import app.service as service

    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE claims (
            claim_id TEXT PRIMARY KEY, employee_id TEXT, bill_date TEXT,
            vendor TEXT, invoice_number TEXT, amount NUMERIC, category TEXT
        );
        CREATE TABLE expense_history (
            history_id INTEGER PRIMARY KEY, employee_id TEXT, expense_date TEXT,
            vendor TEXT, invoice_number TEXT, amount NUMERIC, category TEXT
        );
        """
    )
    monkeypatch.setattr(service, "connect", lambda: conn)
    monkeypatch.setattr(service, "DATABASE_BACKEND", "sqlite")
    yield conn
    conn.close()


def post_actual_check(payload):
    from app.main import app
    from fastapi.testclient import TestClient

    return TestClient(app).post("/claims/check", json=payload)


def test_api_accepts_explicit_receipt_total_and_employee_category_without_printed_category(isolated_api_db):
    payload = request_payload()
    payload.update(amount=43.20, category="meal", vendor="Riverside Caf\u00e9",
                   invoice_number="GLC-2026-1042", bill_date="2026-12-14",
                   travel_start="2026-12-14", travel_end="2026-12-14",
                   bill_text=("VENDOR: Riverside Caf\u00e9\nINVOICE: GLC-2026-1042\n"
                              "DATE: 2026-12-14\nSubtotal: 40.00\nTax: 3.20\nTotal: $43.20"))

    response = post_actual_check(payload)

    assert response.status_code == 200
    assert response.json()["decision"] == "APPROVE"
    assert response.json()["policy_rules"] == ["B0 No benchmark violation"]


@pytest.mark.parametrize(
    "bill_text, expected_rule",
    [
        ("VENDOR: Riverside Caf\u00e9\nINVOICE: GLC-2026-1042\nDATE: 2026-12-14\nSubtotal: 40.00\nTax: 3.20", "B3"),
        ("INVOICE: GLC-2026-1042\nDATE: 2026-12-14\nAMOUNT: 43.20", "B3"),
        ("VENDOR: Riverside Caf\u00e9\nDATE: 2026-12-14\nAMOUNT: 43.20", "B3"),
        ("VENDOR: Riverside Caf\u00e9\nINVOICE: GLC-2026-1042\nDATE: 2026-12-14\nAMOUNT: 43.18", "B4"),
    ],
)
def test_api_reports_missing_receipt_fields_and_amount_mismatch(isolated_api_db, bill_text, expected_rule):
    payload = request_payload()
    payload.update(amount=43.20, category="meal", vendor="Riverside Caf\u00e9",
                   invoice_number="GLC-2026-1042", bill_date="2026-12-14",
                   travel_start="2026-12-14", travel_end="2026-12-14", bill_text=bill_text)

    response = post_actual_check(payload)

    assert response.status_code == 200
    result = response.json()
    assert result["decision"] == "NEEDS_INFO"
    assert expected_rule in " ".join(result["policy_rules"])


def test_api_reports_genuinely_missing_receipt(isolated_api_db):
    payload = request_payload()
    payload["bill_text"] = None

    response = post_actual_check(payload)

    assert response.status_code == 200
    assert response.json()["decision"] == "NEEDS_INFO"
    assert "B3 Receipt required" in response.json()["policy_rules"]


@pytest.mark.parametrize("missing_field", ["vendor", "invoice_number"])
def test_api_reports_missing_claim_vendor_or_invoice_as_b1(isolated_api_db, missing_field):
    payload = request_payload()
    payload[missing_field] = None

    response = post_actual_check(payload)

    assert response.status_code == 200
    result = response.json()
    assert result["decision"] == "NEEDS_INFO"
    assert "B1 Required claim information" in result["policy_rules"]
    assert not any("B6" in rule for rule in result["policy_rules"])


@pytest.mark.parametrize("claim_amount,expected", [(500.01, "APPROVE"), (500.02, "NEEDS_INFO")])
def test_api_honors_one_paisa_amount_tolerance(isolated_api_db, claim_amount, expected):
    payload = request_payload()
    payload.update(amount=claim_amount, bill_text="VENDOR: Cafe\nDATE: 2026-01-10\nINVOICE: INV-1\nAMOUNT: 500.00\nCATEGORY: meal")

    response = post_actual_check(payload)

    assert response.status_code == 200
    assert response.json()["decision"] == expected
    if expected == "NEEDS_INFO":
        assert "B4 Claim agrees with receipt" in response.json()["policy_rules"]


def test_api_rejects_1300_meal_under_b8(isolated_api_db):
    payload = request_payload()
    payload.update(amount=1300, bill_text="VENDOR: Cafe\nDATE: 2026-01-10\nINVOICE: INV-1\nAMOUNT: 1300.00\nCATEGORY: meal")

    response = post_actual_check(payload)

    assert response.status_code == 200
    assert response.json()["decision"] == "REJECT"
    assert "B8 Daily meal ceiling" in response.json()["policy_rules"]


@pytest.mark.parametrize("amount,expected", [(700, "APPROVE"), (701, "REJECT")])
def test_api_daily_meal_aggregation_uses_same_day_records_and_excludes_current_claim(isolated_api_db, amount, expected):
    conn = isolated_api_db
    conn.execute(
        "INSERT INTO claims(claim_id,employee_id,bill_date,vendor,invoice_number,amount,category) VALUES(?,?,?,?,?,?,?)",
        ("API-1", "EMP-1", "2026-01-10", "Cafe", "INV-1", 700, "meal"),
    )
    conn.execute(
        "INSERT INTO claims(claim_id,employee_id,bill_date,vendor,invoice_number,amount,category) VALUES(?,?,?,?,?,?,?)",
        ("OTHER-1", "EMP-1", "2026-01-10", "Other Cafe", "OTHER-INV", 500, "meal"),
    )
    conn.execute(
        "INSERT INTO expense_history(employee_id,expense_date,vendor,invoice_number,amount,category) VALUES(?,?,?,?,?,?)",
        ("EMP-OTHER", "2026-01-10", "Cafe", "OTHER-EMP", 5000, "meal"),
    )
    conn.execute(
        "INSERT INTO expense_history(employee_id,expense_date,vendor,invoice_number,amount,category) VALUES(?,?,?,?,?,?)",
        ("EMP-1", "2026-01-09", "Cafe", "OTHER-DATE", 5000, "meal"),
    )
    payload = request_payload()
    payload.update(amount=amount, bill_text=f"VENDOR: Cafe\nDATE: 2026-01-10\nINVOICE: INV-1\nAMOUNT: {amount:.2f}\nCATEGORY: meal")

    response = post_actual_check(payload)

    assert response.status_code == 200
    assert response.json()["decision"] == expected
    if expected == "REJECT":
        assert "B8 Daily meal ceiling" in response.json()["policy_rules"]
    else:
        assert "B8 Daily meal ceiling" not in response.json()["policy_rules"]


@pytest.mark.parametrize("missing_key", ["vendor", "invoice_number"])
def test_api_duplicate_blank_key_does_not_create_b6(isolated_api_db, missing_key):
    conn = isolated_api_db
    conn.execute(
        "INSERT INTO expense_history(employee_id,expense_date,vendor,invoice_number,amount,category) VALUES(?,?,?,?,?,?)",
        ("EMP-1", "2026-01-10", "Cafe", "INV-1", 100, "meal"),
    )
    payload = request_payload()
    payload[missing_key] = " "

    response = post_actual_check(payload)

    assert response.status_code == 200
    result = response.json()
    assert result["decision"] == "NEEDS_INFO"
    assert "B1 Required claim information" in result["policy_rules"]
    assert "B6 One reimbursement per invoice" not in result["policy_rules"]


def test_api_excludes_matching_historical_invoice_from_b8_sum(isolated_api_db):
    conn = isolated_api_db
    conn.executemany(
        "INSERT INTO expense_history(employee_id,expense_date,vendor,invoice_number,amount,category) VALUES(?,?,?,?,?,?)",
        [
            ("EMP-1", "2026-01-10", "Cafe", "INV-1", 500, "meal"),
            ("EMP-1", "2026-01-10", "Other Cafe", "OTHER-INV", 500, "meal"),
        ],
    )
    payload = request_payload()
    payload.update(amount=300, bill_text="VENDOR: Cafe\nDATE: 2026-01-10\nINVOICE: INV-1\nAMOUNT: 300.00\nCATEGORY: meal")

    response = post_actual_check(payload)

    assert response.status_code == 200
    result = response.json()
    assert result["decision"] == "REJECT"
    assert "B6 One reimbursement per invoice" in result["policy_rules"]
    assert "B8 Daily meal ceiling" not in result["policy_rules"]


def test_api_rejects_a_verified_historical_invoice_in_disposable_db(isolated_api_db):
    """Read one valid key from the benchmark DB, then test against a temp copy.

    The source connection is opened read-only and the selected key is never
    printed. Only a matching row is inserted into this test's in-memory DB.
    """
    import app.config as config

    source_path = Path(config.DATABASE_PATH)
    if not source_path.is_file():
        pytest.skip("Benchmark history database is unavailable for the historical-key integration test.")
    source = sqlite3.connect(source_path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        source.execute("PRAGMA query_only = ON")
        historical = source.execute(
            "SELECT vendor, invoice_number FROM expense_history "
            "WHERE vendor IS NOT NULL AND trim(vendor) <> '' "
            "AND invoice_number IS NOT NULL AND trim(invoice_number) <> '' LIMIT 1"
        ).fetchone()
    finally:
        source.close()
    if not historical:
        pytest.skip("Benchmark history has no nonblank vendor/invoice key.")

    vendor, invoice = historical
    isolated_api_db.execute(
        "INSERT INTO expense_history(employee_id,expense_date,vendor,invoice_number,amount,category) VALUES(?,?,?,?,?,?)",
        ("HIST-EMP", "2026-01-10", vendor, invoice, 100, "other"),
    )
    payload = request_payload()
    payload.update(vendor=vendor, invoice_number=invoice)
    payload["bill_text"] = (
        f"VENDOR: {vendor}\nDATE: 2026-01-10\nINVOICE: {invoice}\n"
        "AMOUNT: 100.00\nCATEGORY: meal"
    )

    response = post_actual_check(payload)

    assert response.status_code == 200
    assert response.json()["decision"] == "REJECT"
    assert "B6 One reimbursement per invoice" in response.json()["policy_rules"]


def test_postgres_database_error_returns_sanitized_503(monkeypatch):
    secret_message = "connection failed for postgresql://private-user:private-pass@host/db"

    def fail(_payload):
        raise psycopg.OperationalError(secret_message)

    monkeypatch.setattr(main, "evaluate_claim", fail)
    response = TestClient(main.app).post("/claims/check", json=request_payload())

    assert response.status_code == 503
    assert response.json() == {"detail": "Expense data service unavailable."}
    assert "private-user" not in response.text and "private-pass" not in response.text
    assert "postgresql://" not in response.text


def test_sqlite_error_response_is_sanitized(monkeypatch):
    def fail(_payload):
        raise sqlite3.OperationalError("no such table: claims")

    monkeypatch.setattr(main, "evaluate_claim", fail)
    response = TestClient(main.app).post("/claims/check", json=request_payload())

    assert response.status_code == 503
    assert response.json() == {"detail": "Expense data service unavailable."}
    assert "claims" not in response.text


def test_development_origin_can_call_api_with_cors_preflight():
    response = TestClient(main.app).options(
        "/claims/check",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "POST" in response.headers["access-control-allow-methods"]


def test_unlisted_origin_is_not_allowed_by_cors():
    response = TestClient(main.app).options(
        "/claims/check",
        headers={
            "Origin": "https://untrusted.example",
            "Access-Control-Request-Method": "POST",
        },
    )

    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers
