"""Policy engine for the synthetic B0–B8 reimbursement benchmark."""
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

# These thresholds are the project's documented synthetic benchmark values.
MEAL_DAILY_CAP = Decimal("1200")
CATEGORY_LIMITS = {"hotel": Decimal("5000"), "cab": Decimal("1500")}
ALLOWED_CATEGORIES = {"meal", "hotel", "cab", "flight", "train", "other"}

RULE_NAMES = {
    "B0": "No benchmark violation",
    "B1": "Required claim information",
    "B2": "Positive amount",
    "B3": "Receipt required",
    "B4": "Claim agrees with receipt",
    "B5": "Valid dates",
    "B6": "One reimbursement per invoice",
    "B7": "Category amount ceiling",
    "B8": "Daily meal ceiling",
}

REQUIRED_FIELDS = (
    "claim_id", "employee_id", "trip_purpose", "travel_start", "travel_end",
    "vendor", "bill_date", "invoice_number", "amount", "category",
)
FIELD_NAMES = {
    "claim_id": "Claim ID",
    "employee_id": "Employee ID",
    "trip_purpose": "Business purpose",
    "travel_start": "Travel start date",
    "travel_end": "Travel end date",
    "vendor": "Vendor",
    "bill_date": "Expense date",
    "invoice_number": "Invoice number",
    "amount": "Total amount",
    "category": "Expense category",
}


@dataclass
class Result:
    decision: str
    explanation: str
    issues: list[str] = field(default_factory=list)
    policy_rules: list[str] = field(default_factory=list)

    @property
    def reason(self) -> str:
        """Compatibility alias for callers that still use `reason`."""
        return self.explanation


def _is_missing(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _number(value: Any) -> Decimal | None:
    if _is_missing(value) or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value).strip())
    except (TypeError, ValueError, InvalidOperation):
        return None
    return parsed if parsed.is_finite() else None


def _date(value: Any) -> date | None:
    if _is_missing(value):
        return None
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def check_claim(
    claim: dict,
    duplicate: bool = False,
    same_day_meals: float = 0.0,
    bill: dict | None = None,
    bill_error: str | None = None,
) -> Result:
    """Apply B0–B8 checks to claim and bill values supplied by the caller.

    `same_day_meals` is the qualifying same-day meal total excluding this
    claim. The caller remains responsible for resolving duplicate identity and
    calculating that aggregate from the records available to it.
    """
    issues: list[str] = []
    rule_codes: list[str] = []

    def add(code: str, message: str) -> None:
        issues.append(message)
        if code not in rule_codes:
            rule_codes.append(code)

    missing = [name for name in REQUIRED_FIELDS if _is_missing(claim.get(name))]
    if missing:
        for name in missing:
            add("B1", f"{FIELD_NAMES[name]} is required.")

    category = str(claim.get("category") or "").strip().casefold()
    if not _is_missing(claim.get("category")) and category not in ALLOWED_CATEGORIES:
        add("B1", f"Unsupported category '{claim.get('category')}'; use a supported benchmark category.")

    amount = _number(claim.get("amount"))
    if amount is None or amount <= 0:
        add("B2", "Amount must be a finite numeric value greater than zero.")

    # A provided bill is never used to fill a missing claim value. Missing
    # receipt values are separate from missing claim fields and receive B3.
    if bill_error:
        add("B3", f"Bill attachment cannot be checked: {bill_error}.")
    elif bill is None:
        add("B3", "A readable bill attachment is required.")
    else:
        # B3 requires evidence for the receipt itself. Category is claim
        # metadata entered by the employee and is commonly absent from a
        # merchant receipt, so its absence is not a missing receipt value.
        for key in ("vendor", "invoice_number", "bill_date", "amount"):
            claimed, extracted = claim.get(key), bill.get(key)
            field_name = FIELD_NAMES.get(key, key.replace("_", " ").title())
            if _is_missing(extracted):
                add("B3", f"The bill is missing {field_name.lower()}.")
                continue
            if _is_missing(claimed):
                continue

            if key == "amount":
                bill_amount = _number(extracted)
                if bill_amount is None:
                    add("B3", "The bill amount is not a valid finite number.")
                    continue
                claimed_amount = _number(claimed)
                if claimed_amount is not None and abs(claimed_amount - bill_amount) > Decimal("0.01"):
                    add("B4", f"Claim amount ₹{claimed_amount:.2f} does not match bill amount ₹{bill_amount:.2f} within ₹0.01.")
            elif str(claimed).strip().casefold() != str(extracted).strip().casefold():
                add("B4", f"Claim {field_name.lower()} does not match the bill.")

        # Compare a category only when the receipt actually states one. Do
        # not synthesize receipt content from the claim's category field.
        extracted_category = bill.get("category")
        claimed_category = claim.get("category")
        if not _is_missing(extracted_category) and not _is_missing(claimed_category):
            if str(claimed_category).strip().casefold() != str(extracted_category).strip().casefold():
                add("B4", "Claim expense category does not match the bill.")

    # B5 checks every supplied date, the required travel range, and the bill
    # date's inclusion in that range. Missing fields are separately B1 issues.
    parsed_dates = {name: _date(claim.get(name)) for name in ("travel_start", "travel_end", "bill_date")}
    for name, parsed in parsed_dates.items():
        if not _is_missing(claim.get(name)) and parsed is None:
            add("B5", f"{FIELD_NAMES[name]} is not a valid ISO date.")
    start, end, bill_date = (parsed_dates[name] for name in ("travel_start", "travel_end", "bill_date"))
    if start is not None and end is not None:
        if start > end:
            add("B5", "Travel start date is after travel end date.")
        elif bill_date is not None and not start <= bill_date <= end:
            add("B5", "Bill date falls outside the travel period.")

    # `duplicate` is a caller-provided finding. A blank vendor/invoice key is
    # incomplete under B1 and must not be promoted to a duplicate under B6.
    has_invoice_key = not _is_missing(claim.get("vendor")) and not _is_missing(claim.get("invoice_number"))
    duplicate_violation = bool(duplicate and has_invoice_key)
    if duplicate_violation:
        add("B6", "This vendor and invoice number already appear in the claim batch or expense history.")

    category_violation = bool(
        amount is not None and category in CATEGORY_LIMITS and amount > CATEGORY_LIMITS[category]
    )
    if category_violation:
        limit = CATEGORY_LIMITS[category]
        add("B7", f"{category.title()} claim ₹{amount:.2f} exceeds the ₹{limit:.2f} per-claim benchmark ceiling.")

    meal_violation = False
    if category == "meal":
        other_meals = _number(same_day_meals)
        if other_meals is None or other_meals < 0:
            add("B8", "Same-day meal expenditure could not be verified as a nonnegative numeric total.")
        elif amount is not None and other_meals + amount > MEAL_DAILY_CAP:
            meal_violation = True
            add("B8", f"Combined daily meal expenditure ₹{other_meals + amount:.2f} exceeds the ₹{MEAL_DAILY_CAP:.2f} ceiling.")

    if duplicate_violation or category_violation or meal_violation:
        decision = "REJECT"
    elif issues:
        decision = "NEEDS_INFO"
    else:
        decision = "APPROVE"
        rule_codes.append("B0")

    policy_rules = [f"{code} {RULE_NAMES[code]}" for code in rule_codes]
    if decision == "APPROVE":
        explanation = "All required claim and receipt checks passed; no benchmark violation was found (B0)."
    else:
        citations = ", ".join(rule_codes)
        explanation = f"{' '.join(issues)} Applicable policy rules: {citations}."
    return Result(decision, explanation, issues, policy_rules)
