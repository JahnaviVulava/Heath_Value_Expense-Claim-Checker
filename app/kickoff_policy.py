"""Operational-only policy additions requested for the hackathon kickoff.

The legacy synthetic benchmark remains B0-B8. These B9-B11 checks apply only
to authenticated operational submissions and never rewrite existing decisions.
"""

from datetime import date


RULE_NAMES = {
    "B9": "Weekend manager approval",
    "B10": "Submission within 30 days",
    "B11": "Train class eligibility",
}

TRAIN_CLASSES = {"SL", "CC", "3A", "2A", "EC", "1A"}
GRADE_TRAIN_CLASSES = {
    "standard": {"SL", "CC", "3A"},
    "senior": {"SL", "CC", "3A", "2A", "EC"},
}


def apply_operational_rules(payload: dict, result: dict) -> dict:
    """Apply additional rules to a fresh operational result, preserving B0-B8.

    Missing approval/class details are NEEDS_INFO. These checks never promote
    a rejection, suppress an existing finding, or alter saved prior decisions.
    """
    issues = list(result["detected_issues"])
    rules = list(result["policy_rules"])
    additions: list[tuple[str, str]] = []

    bill_date = _date(payload.get("bill_date"))
    if bill_date and bill_date.weekday() >= 5 and not _present(payload.get("manager_approval_reference")):
        additions.append(("B9", "Weekend expense requires a manager approval reference."))

    submitted = _date(payload.get("_submission_date"))
    if bill_date and submitted and (submitted - bill_date).days > 30:
        additions.append(("B10", "Claim was submitted more than 30 calendar days after the bill date; additional information is required."))

    if str(payload.get("category") or "").strip().casefold() == "train":
        train_class = str(payload.get("train_class") or "").strip().upper()
        grade = str(payload.get("employee_grade") or "").strip().casefold()
        allowed = GRADE_TRAIN_CLASSES.get(grade)
        if train_class not in TRAIN_CLASSES:
            additions.append(("B11", "A supported train class is required to verify travel eligibility."))
        elif allowed is None:
            if not _present(payload.get("manager_approval_reference")):
                additions.append(("B11", "Employee grade does not have a defined train-class allowance; provide a manager approval reference."))
        elif train_class not in allowed and not _present(payload.get("manager_approval_reference")):
            additions.append(("B11", f"Train class {train_class} exceeds the allowance for grade {grade}; a manager approval reference is required."))

    for code, message in additions:
        issues.append(message)
        if not any(rule.startswith(code + " ") for rule in rules):
            rules.append(f"{code} {RULE_NAMES[code]}")

    if additions and result["decision"] == "APPROVE":
        result["decision"] = "NEEDS_INFO"
    if additions:
        rules = [rule for rule in rules if not rule.startswith("B0 ")]
        result["detected_issues"] = issues
        result["policy_rules"] = rules
        result["explanation"] = f"{' '.join(issues)} Applicable policy rules: {', '.join(rule.split(' ', 1)[0] for rule in rules)}."
    return result


def _date(value) -> date | None:
    if not value:
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _present(value) -> bool:
    return isinstance(value, str) and bool(value.strip())
