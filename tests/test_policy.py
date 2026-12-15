import sqlite3
from decimal import Decimal
import pytest
from app.policy import check_claim
from app.main import app
from fastapi.testclient import TestClient
import app.service as service


def claim(**updates):
    value = {"claim_id":"T-1", "employee_id":"EMP-1", "vendor":"Cafe", "bill_date":"2026-01-01",
             "invoice_number":"INV-1", "amount":300, "category":"meal", "trip_purpose":"Meeting",
             "travel_start":"2026-01-01", "travel_end":"2026-01-02"}
    value.update(updates)
    return value


def test_valid_claim_approved():
    result = check_claim(claim(), bill=claim())
    assert result.decision == "APPROVE"
    assert result.policy_rules == ["B0 No benchmark violation"]
    assert "B0" in result.explanation

def test_amount_above_category_limit():
    assert check_claim(claim(category="cab", amount=1501), bill=claim(category="cab", amount=1501)).decision == "REJECT"

def test_duplicate_invoice_rejected():
    assert check_claim(claim(), duplicate=True).decision == "REJECT"

def test_missing_invoice_needs_info():
    assert check_claim(claim(invoice_number="")).decision == "NEEDS_INFO"

def test_missing_bill_needs_info():
    assert check_claim(claim(), bill_error="Bill attachment is missing").decision == "NEEDS_INFO"

def test_amount_mismatch_needs_info():
    assert check_claim(claim(), bill=claim(amount=301)).decision == "NEEDS_INFO"

def test_vendor_mismatch_needs_info():
    assert check_claim(claim(), bill=claim(vendor="Other Cafe")).decision == "NEEDS_INFO"

def test_daily_meal_cap_violation():
    assert check_claim(claim(), same_day_meals=1000, bill=claim()).decision == "REJECT"

def test_multiple_issues_reported():
    result = check_claim(claim(trip_purpose=None), duplicate=True, bill=claim())
    assert result.decision == "REJECT" and len(result.issues) >= 2 and result.policy_rules

def test_invalid_claim_input_returns_422():
    response = TestClient(app).post("/claims/check", json={"claim_id":""})
    assert response.status_code == 422

def test_endpoint_uses_database_without_writing(monkeypatch):
    testdb = sqlite3.connect(":memory:")
    testdb.row_factory = sqlite3.Row
    testdb.executescript("CREATE TABLE expense_history(employee_id,expense_date,vendor,invoice_number,amount,category); CREATE TABLE claims(claim_id,vendor,invoice_number);")
    monkeypatch.setattr(service, "connect", lambda: testdb)
    monkeypatch.setattr(service, "_bill_text", lambda payload: ("VENDOR: Cafe\nDATE: 2026-01-01\nINVOICE: INV-1\nAMOUNT: 300\nCATEGORY: meal\n", None))
    result = service.evaluate_claim(claim())
    assert result["decision"] == "APPROVE"
    assert testdb.execute("SELECT count(*) FROM claims").fetchone()[0] == 0

def test_project_relative_bill_path_loads_from_isolated_fixture(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    bills_dir = data_dir / "bills"
    bills_dir.mkdir(parents=True)
    (bills_dir / "demo.txt").write_text("VENDOR: Fixture Cafe\n", encoding="utf-8")
    monkeypatch.setattr(service, "DATA_DIR", data_dir)

    text, error = service._bill_text({"bill_text_path": "data/bills/demo.txt"})

    assert error is None and text == "VENDOR: Fixture Cafe\n"


def test_missing_required_purpose_and_travel_dates_use_b1():
    result = check_claim(
        claim(trip_purpose=" ", travel_start=None, travel_end=None),
        bill=claim(),
    )

    assert result.decision == "NEEDS_INFO"
    assert result.policy_rules == ["B1 Required claim information"]
    assert "Business purpose is required" in result.explanation
    assert "Travel start date is required" in result.explanation
    assert "Travel end date is required" in result.explanation


@pytest.mark.parametrize("amount", [0, -1, "not-a-number", float("nan"), float("inf")])
def test_nonpositive_or_nonfinite_amount_uses_b2(amount):
    result = check_claim(claim(amount=amount), bill=claim(amount=amount))

    assert result.decision == "NEEDS_INFO"
    assert "B2 Positive amount" in result.policy_rules


def test_missing_amount_has_b1_and_b2_without_inference():
    result = check_claim(claim(amount=None), bill=claim(amount=300))

    assert result.decision == "NEEDS_INFO"
    assert "B1 Required claim information" in result.policy_rules
    assert "B2 Positive amount" in result.policy_rules
    assert not any("Claim amount" in issue for issue in result.issues)


def test_missing_bill_and_missing_receipt_value_use_b3():
    no_bill = check_claim(claim())
    incomplete_bill = check_claim(claim(), bill={"vendor": "Cafe"})

    assert no_bill.decision == "NEEDS_INFO"
    assert no_bill.policy_rules == ["B3 Receipt required"]
    assert incomplete_bill.decision == "NEEDS_INFO"
    assert "B3 Receipt required" in incomplete_bill.policy_rules


def test_employee_category_is_not_a_required_receipt_field():
    result = check_claim(
        claim(category="meal"),
        bill={"vendor": "Cafe", "invoice_number": "INV-1", "bill_date": "2026-01-01", "amount": 300},
    )

    assert result.decision == "APPROVE"
    assert result.policy_rules == ["B0 No benchmark violation"]


def test_printed_receipt_category_is_checked_when_present():
    result = check_claim(claim(category="meal"), bill=claim(category="hotel"))

    assert result.decision == "NEEDS_INFO"
    assert "B4 Claim agrees with receipt" in result.policy_rules


def test_bill_amount_tolerance_includes_exactly_one_paisa():
    result = check_claim(claim(amount=0.30), bill=claim(amount=0.29))

    assert result.decision == "APPROVE"


@pytest.mark.parametrize(("claimed", "expected"), [
    (Decimal("500.01"), "APPROVE"),
    (Decimal("500.02"), "NEEDS_INFO"),
])
def test_decimal_bill_amount_tolerance_boundary(claimed, expected):
    receipt = claim(amount=Decimal("500.00"))
    result = check_claim(claim(amount=claimed), bill=receipt)
    assert result.decision == expected
    if expected == "APPROVE":
        assert "B4 Claim agrees with receipt" not in result.policy_rules
    else:
        assert "B4 Claim agrees with receipt" in result.policy_rules


def test_bill_mismatch_over_one_paisa_uses_b4():
    result = check_claim(claim(amount=0.30), bill=claim(amount=0.28))

    assert result.decision == "NEEDS_INFO"
    assert "B4 Claim agrees with receipt" in result.policy_rules


@pytest.mark.parametrize(
    "updates, message",
    [
        ({"bill_date": "not-a-date"}, "not a valid ISO date"),
        ({"travel_start": "2026-01-03", "travel_end": "2026-01-02"}, "after travel end"),
        ({"travel_start": "2026-01-03", "travel_end": "2026-01-04"}, "outside the travel period"),
    ],
)
def test_invalid_or_inconsistent_dates_use_b5(updates, message):
    result = check_claim(claim(**updates), bill=claim())

    assert result.decision == "NEEDS_INFO"
    assert "B5 Valid dates" in result.policy_rules
    assert message in result.explanation


def test_duplicate_requires_a_nonblank_vendor_invoice_key_and_uses_b6():
    duplicate = check_claim(claim(), duplicate=True, bill=claim())
    missing_key = check_claim(claim(invoice_number=" "), duplicate=True, bill=claim())

    assert duplicate.decision == "REJECT"
    assert "B6 One reimbursement per invoice" in duplicate.policy_rules
    assert missing_key.decision == "NEEDS_INFO"
    assert "B6 One reimbursement per invoice" not in missing_key.policy_rules


@pytest.mark.parametrize(
    "category,amount,decision",
    [("hotel", 5000, "APPROVE"), ("hotel", 5000.01, "REJECT"),
     ("cab", 1500, "APPROVE"), ("cab", 1500.01, "REJECT")],
)
def test_category_limits_use_exact_b7_thresholds(category, amount, decision):
    result = check_claim(claim(category=category, amount=amount), bill=claim(category=category, amount=amount))

    assert result.decision == decision
    if decision == "REJECT":
        assert "B7 Category amount ceiling" in result.policy_rules


def test_daily_meal_cap_allows_exact_cap_and_rejects_amount_over_cap():
    at_cap = check_claim(claim(amount=300), same_day_meals=900, bill=claim(amount=300))
    over_cap = check_claim(claim(amount=300), same_day_meals=900.01, bill=claim(amount=300))

    assert at_cap.decision == "APPROVE"
    assert over_cap.decision == "REJECT"
    assert "B8 Daily meal ceiling" in over_cap.policy_rules


def test_rejection_precedes_missing_information_and_keeps_both_references():
    result = check_claim(claim(trip_purpose=None), duplicate=True, bill=claim())

    assert result.decision == "REJECT"
    assert "B1 Required claim information" in result.policy_rules
    assert "B6 One reimbursement per invoice" in result.policy_rules
    assert "B1" in result.explanation and "B6" in result.explanation
