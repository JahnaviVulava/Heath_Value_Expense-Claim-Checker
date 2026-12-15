from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from app import claim_repository, claim_submission, operational_db
from app.config import ROOT
import app.main as main
from scripts.migrate_operational import apply_sqlite
from app.session_service import create_session
import app.authorization as authorization


POSTGRES_MIGRATION = ROOT / "scripts/migrations/operational/postgresql/001_initial.sql"


def _seed_directory(path: Path):
    connection = sqlite3.connect(path)
    try:
        now = datetime.now(timezone.utc).isoformat()
        connection.execute(
            "INSERT INTO app_companies(company_id,name,currency_code,created_at,updated_at) VALUES(?,?,?,?,?)",
            ("co-test", "Test Company", "INR", now, now),
        )
        connection.execute(
            "INSERT INTO app_departments(department_id,company_id,name,created_at,updated_at) VALUES(?,?,?,?,?)",
            ("dept-test", "co-test", "Finance", now, now),
        )
        connection.execute(
            "INSERT INTO app_employees(employee_pk,company_id,employee_id,department_id,grade,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
            ("employee-pk", "co-test", "EMP-1", "dept-test", "G5", now, now),
        )
        connection.execute(
            "INSERT INTO app_users(id,normalized_email,is_enabled,created_at,updated_at) VALUES(?,?,?,?,?)",
            ("user-test", "employee@test.invalid", 1, now, now),
        )
        connection.execute(
            "INSERT INTO app_user_memberships(id,user_id,company_id,employee_id,is_enabled,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
            ("membership-test", "user-test", "co-test", "EMP-1", 1, now, now),
        )
        connection.execute(
            "INSERT INTO app_membership_roles(id,membership_id,company_id,role,assigned_at) VALUES(?,?,?,?,?)",
            ("role-test", "membership-test", "co-test", "EMPLOYEE", now),
        )
        connection.commit()
    finally:
        connection.close()


@pytest.fixture
def app_db(tmp_path, monkeypatch):
    path = tmp_path / "operational.sqlite3"
    assert apply_sqlite(path) is True
    assert apply_sqlite(path) is False
    _seed_directory(path)
    monkeypatch.setattr(operational_db, "APP_DATABASE_BACKEND", "sqlite")
    monkeypatch.setattr(operational_db, "APP_DATABASE_PATH", path)
    monkeypatch.setattr(claim_repository, "APP_DATABASE_BACKEND", "sqlite")
    monkeypatch.setattr(main, "APP_ENV", "test")
    monkeypatch.setattr(main, "AUTH_ENABLED", True)
    monkeypatch.setattr(main, "AUTH_COOKIE_NAME", "test_session")
    monkeypatch.setattr(main, "CSRF_COOKIE_NAME", "test_session_csrf")
    monkeypatch.setattr(main, "AUTH_CSRF_HEADER_NAME", "X-CSRF-Token")
    monkeypatch.setattr(main, "AUTH_ALLOWED_ORIGINS", ("https://testserver",))
    monkeypatch.setattr(authorization, "AUTH_ENABLED", True)
    monkeypatch.setattr(authorization, "AUTH_COOKIE_NAME", "test_session")
    monkeypatch.setattr(authorization, "AUTH_CSRF_HEADER_NAME", "X-CSRF-Token")
    monkeypatch.setattr(authorization, "AUTH_ALLOWED_ORIGINS", ("https://testserver",))
    return path


def _client():
    issued = create_session("user-test", "membership-test")
    client = TestClient(main.app, base_url="https://testserver", headers={
        "Origin": "https://testserver", "X-CSRF-Token": issued.csrf_token,
    })
    client.cookies.set("test_session", issued.session_token)
    client.cookies.set("test_session_csrf", issued.csrf_token)
    return client


def _payload(**changes):
    today = datetime.now(timezone.utc).date().isoformat()
    data = {
        "company_id": "co-test",
        "claim_id": "CLIENT-1",
        "employee_id": "EMP-1",
        "employee_grade": "G5",
        "trip_purpose": "Business meeting",
        "travel_start": today,
        "travel_end": today,
        "vendor": "Cafe",
        "bill_date": today,
        "invoice_number": "INV-1",
        "amount": "43.21",
        "category": "meal",
        "manager_approval_reference": "TEST-APPROVAL",
        "train_class": "3A",
        "bill_text": f"VENDOR: Cafe\nDATE: {today}\nINVOICE: INV-1\nTOTAL: ₹43.21",
        "receipt_filename": "receipt.txt",
        "receipt_content_type": "text/plain",
    }
    data.update(changes)
    return data


def _policy_result(decision="APPROVE"):
    rules = {"APPROVE": ["B0 No benchmark violation"],
             "REJECT": ["B8 Daily meal ceiling"],
             "NEEDS_INFO": ["B3 Receipt required"]}[decision]
    issues = [] if decision == "APPROVE" else [f"synthetic {decision} issue"]
    return {"claim_id": "CLIENT-1", "decision": decision,
            "detected_issues": issues, "policy_rules": rules,
            "explanation": f"stored {decision} explanation"}


def test_sqlite_operational_migration_has_schema_constraints_and_no_benchmark_tables(app_db):
    connection = sqlite3.connect(app_db)
    try:
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        assert {"app_companies", "app_departments", "app_employees", "app_claims",
                "app_claim_decisions", "app_receipts", "app_schema_migrations"} <= tables
        assert "claims" not in tables and "expense_history" not in tables
        columns = {row[1]: row[2] for row in connection.execute("PRAGMA table_info(app_claims)")}
        assert columns["amount_paise"] == "INTEGER"
        assert columns["review_flags_json"] == "TEXT"
        assert len(connection.execute("PRAGMA foreign_key_list(app_claims)").fetchall()) >= 3
        indexes = {row[1] for row in connection.execute("PRAGMA index_list(app_claims)")}
        assert "idx_app_claims_company_created" in indexes
    finally:
        connection.close()


def test_postgres_migration_defines_equivalent_operational_tables_and_paise_storage():
    sql = POSTGRES_MIGRATION.read_text(encoding="utf-8")
    for table in ("app_companies", "app_departments", "app_employees", "app_claims",
                  "app_claim_decisions", "app_receipts"):
        assert f"CREATE TABLE {table}" in sql
    assert "amount_paise BIGINT" in sql
    assert "REFERENCES app_companies" in sql
    assert "REFERENCES app_employees" in sql
    assert "REFERENCES app_departments" in sql
    assert "idx_app_claims_company_created" in sql
    assert not re.search(r"\bPRAGMA\b|AUTOINCREMENT|EXPLAIN QUERY PLAN", sql, re.I)
    review_migration = (POSTGRES_MIGRATION.parent / "002_review_flags.sql").read_text(encoding="utf-8")
    assert "review_flags_json TEXT NOT NULL DEFAULT '[]'" in review_migration


@pytest.mark.parametrize("decision", ["APPROVE", "REJECT", "NEEDS_INFO"])
def test_endpoint_persists_each_policy_decision_and_receipt_exactly(app_db, monkeypatch, decision):
    monkeypatch.setattr(claim_submission, "evaluate_operational_claim", lambda _payload, _duplicate, _meals: _policy_result(decision))
    response = _client().post("/claims", json=_payload())

    assert response.status_code == 200
    result = response.json()
    assert result["decision"] == decision
    assert result["claim_id"] == "CLIENT-1"
    assert result["workflow_status"] == "SUBMITTED"
    connection = sqlite3.connect(app_db)
    try:
        claim = connection.execute(
            "SELECT company_id,employee_pk,department_id,amount_paise,workflow_status "
            "FROM app_claims WHERE claim_record_id=?", (result["persistent_claim_id"],)
        ).fetchone()
        saved_decision = connection.execute(
            "SELECT decision,explanation,detected_issues_json,policy_rules_json "
            "FROM app_claim_decisions WHERE claim_record_id=?", (result["persistent_claim_id"],)
        ).fetchone()
        receipt = connection.execute(
            "SELECT source_type,original_filename,content_type,receipt_text,text_sha256 "
            "FROM app_receipts WHERE claim_record_id=?", (result["persistent_claim_id"],)
        ).fetchone()
        assert claim == ("co-test", "employee-pk", "dept-test", 4321, "SUBMITTED")
        assert saved_decision[0:2] == (decision, f"stored {decision} explanation")
        assert json.loads(saved_decision[2]) == result["detected_issues"]
        assert json.loads(saved_decision[3]) == result["policy_rules"]
        assert receipt[:4] == ("text", "receipt.txt", "text/plain", _payload()["bill_text"])
        assert receipt[4] is not None and len(receipt[4]) == 64
        assert result["review_flags"] == []
    finally:
        connection.close()


def test_idempotent_retry_returns_original_result_without_second_evaluation(app_db, monkeypatch):
    calls = []
    monkeypatch.setattr(claim_submission, "evaluate_operational_claim", lambda payload, _duplicate, _meals: calls.append(payload) or _policy_result())
    client = _client()
    first = client.post("/claims", json=_payload(), headers={"Idempotency-Key": "retry-123"})
    retry = client.post("/claims", json=_payload(), headers={"Idempotency-Key": "retry-123"})

    assert first.status_code == retry.status_code == 200
    assert first.json() == retry.json()
    assert len(calls) == 1
    connection = sqlite3.connect(app_db)
    try:
        assert connection.execute("SELECT count(*) FROM app_claims").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM app_claim_decisions").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM app_receipts").fetchone()[0] == 1
    finally:
        connection.close()


def test_concurrent_identical_sqlite_submissions_create_one_claim_and_decision(app_db, monkeypatch):
    calls = []
    monkeypatch.setattr(
        claim_submission, "evaluate_operational_claim",
        lambda payload, _duplicate, _meals: calls.append(payload) or _policy_result(),
    )
    original_lookup = claim_repository.find_existing_submission
    both_prechecks = Barrier(2)

    def synchronized_precheck(*args, **kwargs):
        result = original_lookup(*args, **kwargs)
        both_prechecks.wait(timeout=5)
        return result

    monkeypatch.setattr(claim_repository, "find_existing_submission", synchronized_precheck)

    def submit_once():
        with _client() as client:
            return client.post("/claims", json=_payload(), headers={"Idempotency-Key": "parallel-key"})

    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = [future.result(timeout=10) for future in
                         [executor.submit(submit_once), executor.submit(submit_once)]]
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert len(calls) == 1
    connection = sqlite3.connect(app_db)
    try:
        assert connection.execute("SELECT count(*) FROM app_claims").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM app_claim_decisions").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM app_receipts").fetchone()[0] == 1
    finally:
        connection.close()


def test_reusing_idempotency_key_for_different_body_returns_conflict(app_db, monkeypatch):
    monkeypatch.setattr(claim_submission, "evaluate_operational_claim", lambda _payload, _duplicate, _meals: _policy_result())
    client = _client()
    headers = {"Idempotency-Key": "one-key"}
    assert client.post("/claims", json=_payload(), headers=headers).status_code == 200
    changed = client.post("/claims", json=_payload(amount="44.00"), headers=headers)
    assert changed.status_code == 409
    assert changed.json() == {"detail": "Submission key was already used for different claim data."}


def test_claim_decision_failure_rolls_back_claim_and_receipt(app_db, monkeypatch):
    monkeypatch.setattr(claim_submission, "evaluate_operational_claim", lambda _payload, _duplicate, _meals: _policy_result())
    connection = sqlite3.connect(app_db)
    connection.execute(
        "CREATE TRIGGER fail_policy_decision BEFORE INSERT ON app_claim_decisions "
        "BEGIN SELECT RAISE(ABORT, 'injected failure'); END"
    )
    connection.commit()
    connection.close()

    response = _client().post("/claims", json=_payload())

    assert response.status_code == 503
    connection = sqlite3.connect(app_db)
    try:
        assert connection.execute("SELECT count(*) FROM app_claims").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM app_receipts").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM app_claim_decisions").fetchone()[0] == 0
    finally:
        connection.close()


def test_missing_receipt_is_recorded_without_invented_text(app_db, monkeypatch):
    monkeypatch.setattr(claim_submission, "evaluate_operational_claim", lambda _payload, _duplicate, _meals: _policy_result("NEEDS_INFO"))
    result = _client().post("/claims", json=_payload(bill_text=None, receipt_filename=None,
                                                                 receipt_content_type=None)).json()
    connection = sqlite3.connect(app_db)
    try:
        receipt = connection.execute(
            "SELECT source_type,receipt_text,text_sha256 FROM app_receipts WHERE claim_record_id=?",
            (result["persistent_claim_id"],),
        ).fetchone()
        assert receipt == ("none", None, None)
    finally:
        connection.close()


def test_real_operational_policy_path_approves_confirmed_claim_without_benchmark_reads(app_db, monkeypatch):
    # This call uses the actual policy engine and bill parser. The operational
    # migration intentionally has no benchmark claims/history tables.
    response = _client().post("/claims", json=_payload())
    assert response.status_code == 200
    assert response.json()["decision"] == "APPROVE"
    assert response.json()["policy_rules"] == ["B0 No benchmark violation"]


def test_authenticated_claim_rejects_receipt_paths_and_never_calls_filesystem_reader(app_db, monkeypatch):
    from app import service

    monkeypatch.setattr(service, "_bill_text", lambda _payload: pytest.fail("authenticated receipt path attempted a file read"))
    client = _client()
    path_request = _payload()
    path_request.pop("bill_text")
    path_request["bill_text_path"] = "labels/development_labels.csv"
    rejected = client.post("/claims", json=path_request)
    assert rejected.status_code == 422
    assert "bill_text_path" in rejected.text

    accepted = client.post("/claims", json=_payload(claim_id="TEXT-ONLY"))
    assert accepted.status_code == 200
    detail = client.get("/claims/TEXT-ONLY")
    assert detail.status_code == 200
    assert detail.json()["receipt_text"] == _payload()["bill_text"]


@pytest.mark.parametrize(("amount", "expected_paise", "decision"), [
    ("43.20", 4320, "APPROVE"),
    ("0.01", 1, "APPROVE"),
    ("1200.00", 120000, "APPROVE"),
])
def test_persistent_amounts_keep_exact_paise_and_policy_boundaries(app_db, amount, expected_paise, decision):
    today = datetime.now(timezone.utc).date().isoformat()
    bill_text = f"VENDOR: Cafe\nDATE: {today}\nINVOICE: AMOUNT-{amount}\nTOTAL: ₹{amount}"
    payload = _payload(claim_id=f"AMOUNT-{amount}", invoice_number=f"AMOUNT-{amount}",
                       amount=amount, bill_text=bill_text)
    result = _client().post("/claims", json=payload)
    assert result.status_code == 200
    assert result.json()["decision"] == decision
    connection = sqlite3.connect(app_db)
    try:
        stored = connection.execute(
            "SELECT amount_paise FROM app_claims WHERE client_claim_id=?", (payload["claim_id"],)
        ).fetchone()
        assert stored == (expected_paise,)
    finally:
        connection.close()


def test_persistent_api_rejects_more_than_two_decimal_places(app_db):
    response = _client().post("/claims", json=_payload(amount="43.201"))
    assert response.status_code == 422


def test_operational_daily_meals_are_aggregated_and_current_claim_added_once(app_db):
    client = _client()
    today = datetime.now(timezone.utc).date().isoformat()
    first = client.post("/claims", json=_payload(claim_id="MEAL-700", invoice_number="INV-700", amount="700.00",
                                                    bill_text=f"VENDOR: Cafe\nDATE: {today}\nINVOICE: INV-700\nTOTAL: ₹700.00"))
    second = client.post("/claims", json=_payload(claim_id="MEAL-501", amount="501.00",
                                                     invoice_number="INV-501",
                                                     bill_text=f"VENDOR: Cafe\nDATE: {today}\nINVOICE: INV-501\nTOTAL: ₹501.00"))
    assert first.status_code == second.status_code == 200
    assert first.json()["decision"] == "APPROVE"
    assert second.json()["decision"] == "REJECT"
    assert any("Combined daily meal expenditure ₹1201.00" in issue for issue in second.json()["detected_issues"])


@pytest.mark.parametrize("saved_decision", ["REJECT", "NEEDS_INFO"])
def test_b8_counts_prior_submitted_claims_without_treating_them_as_payments(app_db, monkeypatch, saved_decision):
    today = datetime.now(timezone.utc).date().isoformat()
    evaluator = claim_submission.evaluate_operational_claim
    monkeypatch.setattr(claim_submission, "evaluate_operational_claim",
                        lambda _payload, _duplicate, _meals: _policy_result(saved_decision))
    first = _client().post(
        "/claims", json=_payload(claim_id=f"PRIOR-{saved_decision}", invoice_number="INV-PRIOR",
                                  amount="700.00",
                                  bill_text=f"VENDOR: Cafe\nDATE: {today}\nINVOICE: INV-PRIOR\nTOTAL: ₹700.00"),
    )
    assert first.json()["decision"] == saved_decision
    monkeypatch.setattr(claim_submission, "evaluate_operational_claim", evaluator)
    second = _client().post(
        "/claims", json=_payload(claim_id="CURRENT-501", invoice_number="INV-CURRENT",
                                  amount="501.00",
                                  bill_text=f"VENDOR: Cafe\nDATE: {today}\nINVOICE: INV-CURRENT\nTOTAL: ₹501.00"),
    )
    assert second.json()["decision"] == "REJECT"
    assert "B8 Daily meal ceiling" in second.json()["policy_rules"]


def test_operational_duplicate_detection_uses_normalized_keys_and_bill_date_order(app_db):
    client = _client()
    current_date = datetime.now(timezone.utc).date()
    today = current_date.isoformat()
    tomorrow = (current_date + timedelta(days=1)).isoformat()
    later = client.post("/claims", json=_payload(claim_id="DUP-LATER", bill_date=today,
                                                    travel_start=today, travel_end=today,
                                                    bill_text=f"VENDOR: Cafe\nDATE: {today}\nINVOICE: INV-1\nTOTAL: ₹43.21"))
    earlier = client.post("/claims", json=_payload(claim_id="DUP-EARLIER", vendor="  CAFE ",
                                                      invoice_number=" inv-1 "))
    duplicate = client.post("/claims", json=_payload(claim_id="DUP-LAST", vendor="cafe",
                                                        invoice_number="INV-1", bill_date=tomorrow,
                                                        travel_start=tomorrow, travel_end=tomorrow,
                                                        bill_text=f"VENDOR: Cafe\nDATE: {tomorrow}\nINVOICE: INV-1\nTOTAL: ₹43.21"))
    assert later.json()["decision"] == "APPROVE"
    assert earlier.json()["decision"] == "REJECT"
    assert any(flag["code"] == "B6_ORDERING_REVIEW" for flag in earlier.json()["review_flags"])
    assert duplicate.json()["decision"] == "REJECT"
    assert any("B6" in rule for rule in duplicate.json()["policy_rules"])

    connection = sqlite3.connect(app_db)
    try:
        prior = connection.execute(
            "SELECT d.decision,d.explanation,c.review_flags_json FROM app_claims c "
            "JOIN app_claim_decisions d USING(claim_record_id) WHERE c.client_claim_id='DUP-LATER'"
        ).fetchone()
        assert prior[0] == "APPROVE"
        assert prior[1] == later.json()["explanation"]
        assert any(flag["code"] == "B6_ORDERING_REVIEW" for flag in json.loads(prior[2]))
    finally:
        connection.close()


def _ordered_invoice_payload(claim_id, bill_date):
    return _payload(
        claim_id=claim_id, vendor="Cafe", invoice_number="ORDER-1", bill_date=bill_date,
        travel_start=bill_date, travel_end=bill_date,
        bill_text=f"VENDOR: Cafe\nDATE: {bill_date}\nINVOICE: ORDER-1\nTOTAL: ₹43.21",
    )


def test_same_date_reverse_claim_id_submission_flags_conflict_without_rewriting_prior_decision(app_db):
    client = _client()
    today = datetime.now(timezone.utc).date().isoformat()
    first = client.post("/claims", json=_ordered_invoice_payload("Z-CLAIM", today))
    later = client.post("/claims", json=_ordered_invoice_payload("A-CLAIM", today))
    assert first.json()["decision"] == "APPROVE"
    assert later.json()["decision"] == "REJECT"
    assert {flag["code"] for flag in later.json()["review_flags"]} == {
        "B6_DUPLICATE_INVOICE", "B6_ORDERING_REVIEW"
    }

    connection = sqlite3.connect(app_db)
    try:
        saved = connection.execute(
            "SELECT d.decision,d.explanation,c.review_flags_json FROM app_claims c "
            "JOIN app_claim_decisions d USING(claim_record_id) WHERE c.client_claim_id='Z-CLAIM'"
        ).fetchone()
        assert saved[0] == "APPROVE"
        assert saved[1] == first.json()["explanation"]
        assert {flag["code"] for flag in json.loads(saved[2])} == {
            "B6_DUPLICATE_INVOICE", "B6_ORDERING_REVIEW"
        }
    finally:
        connection.close()


def test_earlier_bill_date_submitted_later_is_rejected_and_both_claims_flagged(app_db):
    client = _client()
    today = datetime.now(timezone.utc).date()
    first = client.post("/claims", json=_ordered_invoice_payload("LATER-DATE", (today + timedelta(days=1)).isoformat()))
    earlier = client.post("/claims", json=_ordered_invoice_payload("EARLIER-DATE", today.isoformat()))
    assert first.json()["decision"] == "APPROVE"
    assert earlier.json()["decision"] == "REJECT"
    assert "B6_ORDERING_REVIEW" in {flag["code"] for flag in earlier.json()["review_flags"]}

    connection = sqlite3.connect(app_db)
    try:
        prior = connection.execute(
            "SELECT d.decision,d.explanation,c.review_flags_json FROM app_claims c "
            "JOIN app_claim_decisions d USING(claim_record_id) WHERE c.client_claim_id='LATER-DATE'"
        ).fetchone()
        assert prior[0] == "APPROVE"
        assert prior[1] == first.json()["explanation"]
        assert "B6_ORDERING_REVIEW" in {flag["code"] for flag in json.loads(prior[2])}
    finally:
        connection.close()


def test_blank_vendor_or_invoice_never_causes_operational_duplicate(app_db):
    client = _client()
    original = client.post("/claims", json=_payload(claim_id="BLANK-1", vendor="", invoice_number="INV-1"))
    retry = client.post("/claims", json=_payload(claim_id="BLANK-2", vendor="", invoice_number="INV-1"))
    assert original.json()["decision"] == retry.json()["decision"] == "NEEDS_INFO"
    assert all("B6" not in rule for rule in retry.json()["policy_rules"])


def test_authenticated_operational_submission_is_available_in_production(app_db, monkeypatch):
    monkeypatch.setattr(main, "APP_ENV", "production")
    monkeypatch.setattr(claim_submission, "evaluate_operational_claim", lambda *_: _policy_result())
    response = _client().post("/claims", json=_payload())
    assert response.status_code == 200


def test_application_health_does_not_automatically_create_operational_schema(monkeypatch, tmp_path):
    absent_path = tmp_path / "not-migrated.sqlite3"
    monkeypatch.setattr(operational_db, "APP_DATABASE_PATH", absent_path)
    monkeypatch.setattr(main, "APP_ENV", "test")
    assert TestClient(main.app).get("/health").status_code == 200
    assert not absent_path.exists()


def test_operational_connection_closes_and_rolls_back(app_db):
    with pytest.raises(RuntimeError, match="rollback test"):
        with operational_db.operational_connection() as connection:
            raw_connection = connection
            assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
            connection.execute(
                "INSERT INTO app_companies(company_id,name,currency_code,created_at,updated_at) VALUES(?,?,?,?,?)",
                ("rolled-back", "Temporary", "INR", "now", "now"),
            )
            raise RuntimeError("rollback test")
    with pytest.raises(sqlite3.ProgrammingError):
        raw_connection.execute("SELECT 1")
    connection = sqlite3.connect(app_db)
    try:
        assert connection.execute("SELECT 1 FROM app_companies WHERE company_id='rolled-back'").fetchone() is None
    finally:
        connection.close()


def test_postgres_repository_uses_parameterized_psycopg_sql_and_paise(monkeypatch):
    class Cursor:
        def __init__(self, row=None):
            self.row = row

        def fetchone(self):
            return self.row

        def fetchall(self):
            return []

    class FakeConnection:
        def __init__(self):
            self.statements = []
            self.record_id = "pg-claim-record"
            self.existing_lookups = 0

        def execute(self, sql, params=(), **kwargs):
            statement = str(sql)
            self.statements.append((statement, params))
            if "SELECT current_database()" in statement:
                return Cursor({"database_name": "expense_operational_test"})
            if "SELECT company_id FROM app_companies" in statement:
                return Cursor({"company_id": "co-test"})
            if "SELECT employee_pk, department_id FROM app_employees" in statement:
                return Cursor({"employee_pk": "emp-pk", "department_id": "dept-pk"})
            if statement.startswith("INSERT INTO app_claims"):
                assert "RETURNING claim_record_id" in statement
                return Cursor({"claim_record_id": self.record_id})
            if statement.startswith("SELECT c.claim_record_id"):
                self.existing_lookups += 1
                if self.existing_lookups == 1:
                    return Cursor(None)
                return Cursor({
                    "claim_record_id": self.record_id, "client_claim_id": "PG-1",
                    "request_hash": "hash", "workflow_status": "SUBMITTED", "decision": "APPROVE",
                    "explanation": "ok", "detected_issues_json": "[]",
                    "policy_rules_json": '["B0 No benchmark violation"]',
                    "review_flags_json": "[]",
                })
            if statement.startswith("SELECT COALESCE(SUM(amount_paise)"):
                return Cursor({"total_paise": 0})
            return Cursor()

    fake = FakeConnection()

    @contextmanager
    def fake_transaction(write=False):
        assert write is True
        yield fake

    monkeypatch.setattr(claim_repository, "APP_DATABASE_BACKEND", "postgresql")
    monkeypatch.setattr(claim_repository, "operational_connection", fake_transaction)
    data = _payload(claim_id="PG-1")
    data["amount"] = "43.21"
    digest = claim_repository.canonical_request_hash(data)
    stored = claim_repository.persist_submission(data, "PG-1", digest, lambda _duplicate, _meals: _policy_result())

    assert stored["persistent_claim_id"] == "pg-claim-record"
    claim_insert = next(params for statement, params in fake.statements if statement.startswith("INSERT INTO app_claims"))
    assert claim_insert[15] == 4321
    assert all("?" not in statement for statement, _ in fake.statements)
    assert all("%s" in statement or statement.startswith("INSERT INTO app_claims") for statement, _ in fake.statements)
