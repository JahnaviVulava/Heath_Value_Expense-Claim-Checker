from app.service import extract_bill
from decimal import Decimal
import sqlite3
from decimal import Decimal

import pytest

import app.service as service


def test_empty_invoice_does_not_capture_following_amount():
    result = extract_bill(
        "VENDOR: Cafe\nDATE: 2026-01-01\nINVOICE: \nAMOUNT: 450.00\nCATEGORY: meal\n"
    )

    assert result["invoice_number"] == ""
    assert result["amount"] == 450.0


def test_empty_vendor_is_preserved_and_date_is_extracted():
    result = extract_bill("VENDOR: \nDATE: 2026-01-01\nAMOUNT: 50.00\n")

    assert result["vendor"] == ""
    assert result["bill_date"] == "2026-01-01"


def test_empty_amount_is_not_invented_or_taken_from_next_field():
    result = extract_bill("VENDOR: Cafe\nAMOUNT: \nCATEGORY: meal\n")

    assert "amount" not in result
    assert result["category"] == "meal"


def test_missing_fields_are_omitted():
    result = extract_bill("VENDOR: Cafe\nAMOUNT: 25.00\n")

    assert result == {"vendor": "Cafe", "amount": 25.0}


def test_extra_horizontal_whitespace_and_crlf_are_handled():
    result = extract_bill(
        "  vendor \t: \t Green Cafe  \t\r\n"
        "DATE : 2026-01-01\r\n"
        "AMOUNT:\t1,234.50 \t\r\n"
    )

    assert result == {
        "vendor": "Green Cafe",
        "bill_date": "2026-01-01",
        "amount": 1234.5,
    }


def test_malformed_amount_is_omitted_without_affecting_other_fields():
    result = extract_bill("VENDOR: Cafe\nAMOUNT: 1O0.00\nCATEGORY: meal\n")

    assert "amount" not in result
    assert result["vendor"] == "Cafe"
    assert result["category"] == "meal"


def test_malformed_unlabeled_line_does_not_create_a_field():
    result = extract_bill("VENDOR Cafe\nDATE: 2026-01-01\n")

    assert "vendor" not in result
    assert result["bill_date"] == "2026-01-01"


@pytest.mark.parametrize("total_line", [
    "Total: ₹43.20", "Grand Total ₹43.20", "Total 43.20", "Total: $43.20",
])
def test_receipt_payable_total_is_extracted_without_using_subtotal_or_tax(total_line):
    result = extract_bill(
        "VENDOR: Riverside Café\nINVOICE: GLC-2026-1042\nDATE: 2026-12-14\n"
        f"Subtotal: 40.00\nTax: 3.20\n{total_line}\n"
    )

    assert result["vendor"] == "Riverside Café"
    assert result["invoice_number"] == "GLC-2026-1042"
    assert result["bill_date"] == "2026-12-14"
    assert result["amount"] == Decimal("43.20")


def test_receipt_without_total_does_not_infer_amount_from_subtotal_and_tax():
    result = extract_bill("Subtotal: 40.00\nTax: 3.20\n")

    assert "amount" not in result


@pytest.mark.parametrize(("raw", "expected"), [
    ("43.20", Decimal("43.20")),
    ("0.01", Decimal("0.01")),
    ("1,200.00", Decimal("1200.00")),
])
def test_receipt_amounts_are_decimal_exact(raw, expected):
    result = extract_bill(f"VENDOR: Cafe\nDATE: 2026-01-01\nINVOICE: I-1\nTOTAL: ₹{raw}")
    assert result["amount"] == expected
    assert isinstance(result["amount"], Decimal)


@pytest.mark.parametrize("raw", ["43.201", "NaN", "Infinity", "-Infinity"])
def test_malformed_or_nonfinite_receipt_amount_is_not_extracted(raw):
    result = extract_bill(f"AMOUNT: {raw}")
    assert "amount" not in result


@pytest.fixture
def memory_db(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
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
    monkeypatch.setattr(service, "connect", lambda: conn)
    return conn


def make_payload(**updates):
    payload = {
        "claim_id": "NEW-1",
        "employee_id": "EMP-1",
        "trip_purpose": "Business meeting",
        "travel_start": "2026-01-10",
        "travel_end": "2026-01-10",
        "vendor": "Example Cafe",
        "bill_date": "2026-01-10",
        "invoice_number": "INV-NEW",
        "amount": 100.0,
        "category": "other",
    }
    payload.update(updates)
    payload["bill_text"] = (
        f"VENDOR: {payload.get('vendor') or ''}\n"
        f"DATE: {payload.get('bill_date') or ''}\n"
        f"INVOICE: {payload.get('invoice_number') or ''}\n"
        f"AMOUNT: {payload.get('amount') if payload.get('amount') is not None else ''}\n"
        f"CATEGORY: {payload.get('category') or ''}\n"
    )
    return payload


def add_claim(conn, claim_id, employee="EMP-1", expense_date="2026-01-10",
              vendor="Example Cafe", invoice="INV-NEW", amount=100.0, category="other"):
    conn.execute(
        "INSERT INTO claims(claim_id,employee_id,bill_date,vendor,invoice_number,amount,category) "
        "VALUES(?,?,?,?,?,?,?)",
        (claim_id, employee, expense_date, vendor, invoice, amount, category),
    )


def add_history(conn, employee="EMP-1", expense_date="2026-01-10",
                vendor="Example Cafe", invoice="HIST-1", amount=100.0,
                category="other", history_id=None):
    conn.execute(
        "INSERT INTO expense_history(history_id,employee_id,expense_date,vendor,invoice_number,amount,category) "
        "VALUES(?,?,?,?,?,?,?)",
        (history_id, employee, expense_date, vendor, invoice, amount, category),
    )


def test_original_claim_survives_later_duplicate(memory_db):
    add_claim(memory_db, "CLM-0001", expense_date="2026-03-07", vendor="Metro Cabs",
              invoice="INV-00001", amount=677.15)
    add_claim(memory_db, "CLM-0042", employee="EMP-2", expense_date="2026-03-27",
              vendor="Metro Cabs", invoice="INV-00001", amount=1016.0)

    result = service.evaluate_claim(make_payload(
        claim_id="CLM-0001", employee_id="EMP-8", bill_date="2026-03-07",
        travel_start="2026-03-07", travel_end="2026-03-07", vendor="Metro Cabs",
        invoice_number="INV-00001", amount=677.15,
    ))

    assert result["decision"] == "APPROVE"
    assert "B6 One reimbursement per invoice" not in result["policy_rules"]


def test_later_duplicate_is_rejected_under_b6(memory_db):
    add_claim(memory_db, "CLM-0001", expense_date="2026-03-07", vendor="Metro Cabs",
              invoice="INV-00001", amount=677.15)
    add_claim(memory_db, "CLM-0042", employee="EMP-2", expense_date="2026-03-27",
              vendor="Metro Cabs", invoice="INV-00001", amount=1016.0)

    result = service.evaluate_claim(make_payload(
        claim_id="CLM-0042", employee_id="EMP-2", bill_date="2026-03-27",
        travel_start="2026-03-27", travel_end="2026-03-27", vendor="Metro Cabs",
        invoice_number="INV-00001", amount=1016.0,
    ))

    assert result["decision"] == "REJECT"
    assert "B6 One reimbursement per invoice" in result["policy_rules"]
    assert "B6" in result["explanation"]


def test_vendor_comparison_is_case_insensitive(memory_db):
    add_claim(memory_db, "OLDER", expense_date="2026-01-09", vendor=" \tgreen cafe \r ", invoice="INV-CASE")

    result = service.evaluate_claim(make_payload(
        vendor="GREEN CAFE", invoice_number="INV-CASE", bill_date="2026-01-10",
        travel_start="2026-01-10", travel_end="2026-01-10",
    ))

    assert result["decision"] == "REJECT"
    assert "B6 One reimbursement per invoice" in result["policy_rules"]


def test_invoice_comparison_trims_surrounding_whitespace(memory_db):
    add_claim(memory_db, "OLDER", expense_date="2026-01-09", vendor="Example Cafe", invoice=" \tinv-space \r\n")

    result = service.evaluate_claim(make_payload(
        invoice_number="INV-SPACE", bill_date="2026-01-10",
        travel_start="2026-01-10", travel_end="2026-01-10",
    ))
    assert result["decision"] == "REJECT"
    assert "B6 One reimbursement per invoice" in result["policy_rules"]


@pytest.mark.parametrize("field,value", [("vendor", "  "), ("invoice_number", "\t")])
def test_missing_vendor_or_invoice_does_not_match_a_peer(memory_db, field, value):
    add_claim(memory_db, "OLDER", expense_date="2026-01-09")
    result = service.evaluate_claim(make_payload(**{field: value}))

    assert result["decision"] == "NEEDS_INFO"
    assert "B6 One reimbursement per invoice" not in result["policy_rules"]


def test_same_invoice_from_different_vendors_is_not_duplicate(memory_db):
    add_claim(memory_db, "OLDER", expense_date="2026-01-09", vendor="Different Cafe", invoice="INV-NEW")

    result = service.evaluate_claim(make_payload())

    assert result["decision"] == "APPROVE"
    assert "B6 One reimbursement per invoice" not in result["policy_rules"]


def test_matching_historical_invoice_is_duplicate(memory_db):
    add_history(memory_db, vendor="  EXAMPLE CAFE ", invoice=" inv-new ", history_id=1)

    result = service.evaluate_claim(make_payload())

    assert result["decision"] == "REJECT"
    assert "B6 One reimbursement per invoice" in result["policy_rules"]


def test_historical_invoice_match_is_duplicate_even_with_invalid_bill_date(memory_db):
    add_history(memory_db, vendor="Example Cafe", invoice="INV-NEW", history_id=1)

    result = service.evaluate_claim(make_payload(bill_date="bad-date"))

    assert result["decision"] == "REJECT"
    assert "B6 One reimbursement per invoice" in result["policy_rules"]
    assert "B5 Valid dates" in result["policy_rules"]


def test_invalid_peer_date_does_not_invent_duplicate_ordering(memory_db):
    add_claim(memory_db, "BAD-DATE", expense_date="not-a-date", vendor="Example Cafe", invoice="INV-NEW")

    result = service.evaluate_claim(make_payload())

    assert result["decision"] == "APPROVE"
    assert "B6 One reimbursement per invoice" not in result["policy_rules"]


def test_invalid_candidate_date_needs_info_without_batch_duplicate_order(memory_db):
    add_claim(memory_db, "OLDER", expense_date="2026-01-09", vendor="Example Cafe", invoice="INV-NEW")

    result = service.evaluate_claim(make_payload(bill_date="not-a-date"))

    assert result["decision"] == "NEEDS_INFO"
    assert "B5 Valid dates" in result["policy_rules"]
    assert "B6 One reimbursement per invoice" not in result["policy_rules"]


def test_same_date_tie_break_uses_claim_id(memory_db):
    add_claim(memory_db, "CLAIM-A", expense_date="2026-01-10", invoice="INV-NEW")
    add_claim(memory_db, "CLAIM-B", expense_date="2026-01-10", invoice="INV-NEW")
    original = service.evaluate_claim(make_payload(claim_id="CLAIM-A"))
    later = service.evaluate_claim(make_payload(claim_id="CLAIM-B"))

    assert original["decision"] == "APPROVE"
    assert "B6 One reimbursement per invoice" not in original["policy_rules"]
    assert later["decision"] == "REJECT"
    assert "B6 One reimbursement per invoice" in later["policy_rules"]


def test_same_day_multiple_claims_and_history_exactly_1200_pass(memory_db):
    add_history(memory_db, amount=300.0, category="meal", history_id=1)
    add_claim(memory_db, "OTHER-1", invoice="MEAL-1", amount=500.0, category="meal")
    add_claim(memory_db, "OTHER-2", invoice="MEAL-2", amount=200.0, category=" MEAL ")
    add_claim(memory_db, "CURRENT", invoice="CURRENT-MEAL", amount=200.0, category="meal")

    result = service.evaluate_claim(make_payload(
        claim_id="CURRENT", amount=200.0, category="meal",
    ))

    assert result["decision"] == "APPROVE"
    assert "B8 Daily meal ceiling" not in result["policy_rules"]


def test_same_day_total_of_1200_01_is_rejected(memory_db):
    add_history(memory_db, amount=300.01, category="meal", history_id=1)
    add_claim(memory_db, "OTHER-1", invoice="MEAL-1", amount=500.0, category="meal")
    add_claim(memory_db, "OTHER-2", invoice="MEAL-2", amount=200.0, category="meal")
    add_claim(memory_db, "CURRENT", invoice="CURRENT-MEAL", amount=200.0, category="meal")

    result = service.evaluate_claim(make_payload(claim_id="CURRENT", amount=200.0, category="meal"))

    assert result["decision"] == "REJECT"
    assert "B8 Daily meal ceiling" in result["policy_rules"]
    assert "₹1200.01" in result["explanation"]


def test_other_employees_are_not_included_in_meal_total(memory_db):
    add_history(memory_db, employee="EMP-OTHER", amount=5000, category="meal", history_id=1)
    add_claim(memory_db, "OTHER-EMPLOYEE", employee="EMP-OTHER", invoice="OTHER-EMP-MEAL", amount=5000, category="meal")
    add_history(memory_db, employee="EMP-1", amount=100, category="meal", history_id=2)

    result = service.evaluate_claim(make_payload(amount=200, category="meal"))

    assert result["decision"] == "APPROVE"
    assert "B8 Daily meal ceiling" not in result["policy_rules"]


def test_other_dates_are_not_included_in_meal_total(memory_db):
    add_history(memory_db, expense_date="2026-01-09", amount=5000, category="meal", history_id=1)
    add_claim(memory_db, "OTHER-DATE", expense_date="2026-01-09", invoice="OLD-DATE-MEAL", amount=5000, category="meal")

    result = service.evaluate_claim(make_payload(amount=200, category="meal"))

    assert result["decision"] == "APPROVE"
    assert "B8 Daily meal ceiling" not in result["policy_rules"]


def test_nonmeal_categories_are_not_included_in_daily_meals(memory_db):
    add_history(memory_db, amount=10000, category="hotel", history_id=1)
    add_claim(memory_db, "CAB-OTHER", invoice="CAB-INV", amount=10000, category="cab")
    add_claim(memory_db, "OTHER-MEAL", invoice="OTHER-MEAL-INV", amount=100, category="meal")

    result = service.evaluate_claim(make_payload(amount=200, category="meal"))

    assert result["decision"] == "APPROVE"
    assert "B8 Daily meal ceiling" not in result["policy_rules"]


def test_current_claim_is_excluded_from_claim_sum_then_added_once(memory_db):
    add_history(memory_db, amount=300, category="meal", history_id=1)
    add_claim(memory_db, "OTHER", invoice="OTHER-MEAL", amount=600, category="meal")
    add_claim(memory_db, "CURRENT", amount=300, category="meal")

    result = service.evaluate_claim(make_payload(claim_id="CURRENT", amount=300, category="meal"))

    assert result["decision"] == "APPROVE"
    assert "B8 Daily meal ceiling" not in result["policy_rules"]


def test_matching_history_row_is_not_counted_again_in_meal_sum(memory_db):
    add_history(memory_db, vendor="Example Cafe", invoice="INV-NEW", amount=300,
                category="meal", history_id=1)
    add_history(memory_db, vendor="Another Cafe", invoice="HIST-2", amount=600,
                category="meal", history_id=2)
    payload = make_payload(amount=300, category="meal")

    assert service._same_day_meals(memory_db, payload) == Decimal("600")
