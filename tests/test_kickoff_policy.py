from app.kickoff_policy import apply_operational_rules
from app.service import evaluate_operational_claim
from app.policy import check_claim
from app.config import ROOT
from scripts.migrate_operational import apply_sqlite
import sqlite3


def _result(decision="APPROVE", rules=None, issues=None):
    return {
        "claim_id": "KICKOFF-1", "decision": decision,
        "detected_issues": list(issues or []),
        "policy_rules": list(rules or (["B0 No benchmark violation"] if decision == "APPROVE" else [])),
        "explanation": "Base decision.",
    }


def _payload(**changes):
    payload = {
        "category": "meal", "bill_date": "2026-04-10", "_submission_date": "2026-04-10",
        "amount": "100.00", "employee_grade": "standard", "train_class": None,
        "manager_approval_reference": None,
    }
    payload.update(changes)
    return payload


def test_weekend_claim_requires_manager_approval_reference():
    result = apply_operational_rules(_payload(bill_date="2026-04-11"), _result())
    assert result["decision"] == "NEEDS_INFO"
    assert "B9 Weekend manager approval" in result["policy_rules"]
    assert "manager approval reference" in result["explanation"]


def test_weekend_claim_with_reference_passes_and_weekday_is_unchanged():
    approved = apply_operational_rules(
        _payload(bill_date="2026-04-11", manager_approval_reference="APR-908"), _result()
    )
    weekday = apply_operational_rules(_payload(), _result())
    assert approved["decision"] == weekday["decision"] == "APPROVE"
    assert "B9 Weekend manager approval" not in approved["policy_rules"]


def test_submission_limit_is_31_days_and_uses_server_derived_date():
    at_boundary = apply_operational_rules(
        _payload(bill_date="2026-04-10", _submission_date="2026-05-10"), _result()
    )
    beyond = apply_operational_rules(
        _payload(bill_date="2026-04-10", _submission_date="2026-05-11"), _result()
    )
    assert at_boundary["decision"] == "APPROVE"
    assert beyond["decision"] == "NEEDS_INFO"
    assert "B10 Submission within 30 days" in beyond["policy_rules"]


def test_train_class_grade_allowance_and_approval_reference():
    allowed = apply_operational_rules(_payload(category="train", train_class="3A"), _result())
    upgrade = apply_operational_rules(_payload(category="train", train_class="2A"), _result())
    approved_upgrade = apply_operational_rules(
        _payload(category="train", train_class="2A", manager_approval_reference="APR-1"), _result()
    )
    missing_class = apply_operational_rules(_payload(category="train"), _result())
    assert allowed["decision"] == approved_upgrade["decision"] == "APPROVE"
    assert upgrade["decision"] == missing_class["decision"] == "NEEDS_INFO"
    assert "B11 Train class eligibility" in upgrade["policy_rules"]
    assert "B11 Train class eligibility" in missing_class["policy_rules"]


def test_new_information_rules_do_not_override_existing_b8_rejection():
    base = _result("REJECT", ["B8 Daily meal ceiling"], ["Daily meal limit exceeded."])
    result = apply_operational_rules(
        _payload(category="meal", bill_date="2026-04-11", _submission_date="2026-05-12"), base
    )
    assert result["decision"] == "REJECT"
    assert "B8 Daily meal ceiling" in result["policy_rules"]
    assert "B9 Weekend manager approval" in result["policy_rules"]
    assert "B10 Submission within 30 days" in result["policy_rules"]


def test_operational_service_applies_additions_but_legacy_b0_b8_policy_is_unchanged():
    payload = _payload(
        claim_id="KICKOFF-SVC", employee_id="EMP-1", employee_grade="standard",
        trip_purpose="Business travel", travel_start="2026-04-11", travel_end="2026-04-11",
        vendor="Cafe", bill_date="2026-04-11", invoice_number="INV-1", amount="100.00",
        category="meal", bill_text="VENDOR: Cafe\nDATE: 2026-04-11\nINVOICE: INV-1\nTOTAL: 100.00",
    )
    operational = evaluate_operational_claim(payload)
    assert operational["decision"] == "NEEDS_INFO"
    assert "B9 Weekend manager approval" in operational["policy_rules"]
    legacy = check_claim({
        "claim_id": "LEGACY-1", "employee_id": "EMP-1", "trip_purpose": "Business travel",
        "travel_start": "2026-04-10", "travel_end": "2026-04-10", "vendor": "Cafe",
        "bill_date": "2026-04-10", "invoice_number": "INV-1", "amount": "100.00", "category": "meal",
    }, bill={"vendor": "Cafe", "bill_date": "2026-04-10", "invoice_number": "INV-1", "amount": "100.00"})
    assert legacy.decision == "APPROVE"
    assert legacy.policy_rules == ["B0 No benchmark violation"]


def test_operational_migration_adds_nullable_policy_metadata_only_to_temp_database(tmp_path):
    path = tmp_path / "kickoff.sqlite3"
    assert apply_sqlite(path) is True
    assert apply_sqlite(path) is False
    connection = sqlite3.connect(path)
    try:
        columns = {row[1]: row for row in connection.execute("PRAGMA table_info(app_claims)")}
        assert columns["manager_approval_reference"][3] == 0
        assert columns["train_class"][3] == 0
        assert connection.execute("SELECT version FROM app_schema_migrations ORDER BY version").fetchall()[-1] == ("007_kickoff_policy",)
    finally:
        connection.close()


def test_postgresql_migration_adds_same_nullable_fields():
    migration = ROOT / "scripts/migrations/operational/postgresql/007_kickoff_policy.sql"
    sql = migration.read_text(encoding="utf-8")
    assert "ALTER TABLE app_claims ADD COLUMN manager_approval_reference TEXT" in sql
    assert "ALTER TABLE app_claims ADD COLUMN train_class TEXT" in sql
