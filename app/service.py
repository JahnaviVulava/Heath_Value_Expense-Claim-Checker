import re
import sqlite3
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from app.config import DATABASE_BACKEND, DATA_DIR
from app.db import connect, connect_postgres
from app.policy import check_claim
from app.kickoff_policy import apply_operational_rules
from app import postgres_queries

LABELS = {"vendor": "VENDOR", "bill_date": "DATE", "invoice_number": "INVOICE", "amount": "AMOUNT", "category": "CATEGORY"}
_SQLITE_ASCII_WHITESPACE = "char(9) || char(10) || char(11) || char(12) || char(13) || ' '"
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def _normalized_sql(column: str) -> str:
    return f"lower(trim({column}, {_SQLITE_ASCII_WHITESPACE}))"


def extract_bill(text: str) -> dict:
    values = {}
    for field, label in LABELS.items():
        # Match horizontal spacing only so an empty value cannot consume the
        # next labeled field on the following line. Keep CRLF files supported.
        match = re.search(rf"(?im)^[ \t]*{label}[ \t]*:[ \t]*([^\r\n]*)\r?$", text)
        if match:
            val = match.group(1).strip()
            if field == "amount":
                parsed = _parse_receipt_amount(val)
                if parsed is None:
                    continue
                val = parsed
            values[field] = val
    # Ordinary receipts label the payable amount as TOTAL / GRAND TOTAL,
    # rather than using the benchmark's canonical AMOUNT label. Prefer an
    # explicit AMOUNT line when present; otherwise use the final-total label
    # and never fall back to subtotal or tax lines.
    if "amount" not in values:
        total_labels = (
            r"GRAND[ \t]+TOTAL|FINAL[ \t]+TOTAL|FINAL[ \t]+AMOUNT|"
            r"TOTAL[ \t]+(?:PAYABLE|DUE|AMOUNT)|AMOUNT[ \t]+(?:PAID|DUE|PAYABLE)|TOTAL"
        )
        total_match = re.search(
            rf"(?im)^[ \t]*(?:{total_labels})[ \t]*[:=\-]?[ \t]*(?:₹|\$|€|£|¥|INR\b|RS\.?\s*)?[ \t]*"
            r"([0-9][0-9,]*(?:\.[0-9]{1,2})?)[ \t]*\r?$",
            text,
        )
        if total_match:
            parsed = _parse_receipt_amount(total_match.group(1))
            if parsed is not None:
                values["amount"] = parsed
    return values


def _parse_receipt_amount(value: str) -> Decimal | None:
    normalized = value.replace(",", "").strip()
    if not re.fullmatch(r"\d+(?:\.\d{1,2})?", normalized):
        return None
    try:
        amount = Decimal(normalized)
    except InvalidOperation:
        return None
    return amount if amount.is_finite() else None


def _bill_text(payload: dict) -> tuple[str | None, str | None]:
    if payload.get("bill_text"):
        return payload["bill_text"], None
    rel = payload.get("bill_text_path")
    if not rel:
        return None, "Bill attachment is missing"
    project_root = DATA_DIR.parent.resolve()
    candidate = Path(rel)
    path = (project_root / candidate if candidate.parts and candidate.parts[0].lower() == "data"
            else DATA_DIR / candidate).resolve()
    if not path.is_relative_to(DATA_DIR.resolve()):
        return None, "Bill attachment path is invalid"
    try:
        return path.read_text(encoding="utf-8"), None
    except (OSError, UnicodeError):
        return None, "Bill attachment is missing or unreadable"


def _normalized_key_part(value) -> str:
    """Match SQLite lower() plus the same ASCII whitespace trim set."""
    return str(value or "").strip(" \t\n\r\v\f").translate(_ASCII_LOWER)


def _valid_bill_date(value) -> date | None:
    if value is None or not str(value).strip():
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except (TypeError, ValueError):
        return None


def _has_invoice_key(payload: dict) -> bool:
    return bool(_normalized_key_part(payload.get("vendor")) and
                _normalized_key_part(payload.get("invoice_number")))


def _table_columns(conn, table: str) -> set[str]:
    # Table names are internal constants at every call site.
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def _is_duplicate(conn, payload: dict) -> bool:
    """Return whether this claim is a historical match or a later batch claim.

    The benchmark treats any matching historical invoice as a duplicate. For
    claim-batch peers, only a peer earlier by valid bill date (or by claim ID
    for an equal date) makes the candidate a duplicate. Invalid dates are not
    used to invent an ordering.
    """
    if not _has_invoice_key(payload):
        return False

    vendor = _normalized_key_part(payload["vendor"])
    invoice = _normalized_key_part(payload["invoice_number"])
    historical = conn.execute(
        """SELECT 1
           FROM expense_history
           WHERE """ + _normalized_sql("vendor") + " = ? AND " + _normalized_sql("invoice_number") + " = ? LIMIT 1",
        (vendor, invoice),
    ).fetchone()
    if historical:
        return True

    candidate_date = _valid_bill_date(payload.get("bill_date"))
    if candidate_date is None:
        return False

    claim_id = payload.get("claim_id")
    where = "WHERE " + _normalized_sql("vendor") + " = ? AND " + _normalized_sql("invoice_number") + " = ?"
    params = [vendor, invoice]
    if claim_id is not None and str(claim_id).strip():
        where += " AND claim_id <> ?"
        params.append(claim_id)

    claim_columns = _table_columns(conn, "claims")
    if "bill_date" not in claim_columns:
        # Without the comparison date, a matching peer cannot safely be
        # classified as earlier or later. Fail closed only when such a peer
        # exists; a minimal empty test/legacy table has no duplicate evidence.
        peer = conn.execute("SELECT 1 FROM claims " + where + " LIMIT 1", params).fetchone()
        if peer:
            raise sqlite3.OperationalError("claims table needs bill_date to resolve duplicate ordering")
        return False

    peers = conn.execute("SELECT claim_id, bill_date FROM claims " + where, params).fetchall()
    for peer in peers:
        peer_date = _valid_bill_date(peer["bill_date"])
        if peer_date is None:
            continue
        if peer_date < candidate_date:
            return True
        if (peer_date == candidate_date and claim_id is not None and
                str(claim_id).strip() and str(peer["claim_id"]) < str(claim_id)):
            return True
    return False


def _same_day_meals(conn, payload: dict) -> Decimal:
    """Sum other same-day meal records, excluding this claim exactly once.

    Amounts are accumulated as integer paise in SQLite to avoid floating point
    drift at the ₹1,200 boundary. The policy engine adds the current claim's
    amount after this function returns.
    """
    employee_id = payload.get("employee_id")
    bill_date = payload.get("bill_date")
    if (str(payload.get("category") or "").strip().lower() != "meal" or
            employee_id is None or not str(employee_id).strip() or
            bill_date is None or not str(bill_date).strip()):
        return Decimal("0")

    history_sql = """SELECT CAST(ROUND(amount * 100.0) AS INTEGER) AS paise
                    FROM expense_history
                    WHERE employee_id = ? AND expense_date = ?
                      AND """ + _normalized_sql("category") + " = 'meal'"
    params = [employee_id, str(bill_date)]

    # A matching historical row is also the B6 duplicate evidence. Exclude
    # that same invoice from B8 so the current claim is not counted twice.
    if _has_invoice_key(payload):
        history_sql += " AND NOT (" + _normalized_sql("vendor") + " = ? AND " + _normalized_sql("invoice_number") + " = ?)"
        params.extend((_normalized_key_part(payload["vendor"]), _normalized_key_part(payload["invoice_number"])))

    claim_columns = _table_columns(conn, "claims")
    required_claim_columns = {"claim_id", "employee_id", "bill_date", "category", "amount"}
    if required_claim_columns.issubset(claim_columns):
        claims_sql = """SELECT CAST(ROUND(amount * 100.0) AS INTEGER) AS paise
                       FROM claims
                       WHERE employee_id = ? AND bill_date = ?
                         AND """ + _normalized_sql("category") + " = 'meal'"
        claims_params = [employee_id, str(bill_date)]
        claim_id = payload.get("claim_id")
        if claim_id is not None:
            claims_sql += " AND claim_id <> ?"
            claims_params.append(claim_id)
        aggregate_sql = """SELECT COALESCE(SUM(paise), 0) FROM (
                           """ + history_sql + " UNION ALL " + claims_sql + " )"
        aggregate_params = (*params, *claims_params)
    else:
        if conn.execute("SELECT 1 FROM claims LIMIT 1").fetchone():
            raise sqlite3.OperationalError("claims table lacks columns required for meal aggregation")
        # Allows an empty minimal test database; the configured dataset schema
        # has all columns and always includes claim-batch aggregation.
        aggregate_sql = "SELECT COALESCE(SUM(paise), 0) FROM (" + history_sql + ")"
        aggregate_params = tuple(params)

    row = conn.execute(aggregate_sql, aggregate_params).fetchone()
    return Decimal(int(row[0])) / Decimal(100)


def evaluate_claim(payload: dict, db_path=None) -> dict:
    text, error = _bill_text(payload)
    bill = extract_bill(text) if text is not None else None
    if DATABASE_BACKEND == "postgresql":
        with connect_postgres() as conn:
            duplicate = postgres_queries.is_duplicate(conn, payload)
            same_day = postgres_queries.same_day_meals(conn, payload)
    else:
        with connect() as conn:
            duplicate = _is_duplicate(conn, payload)
            same_day = _same_day_meals(conn, payload)
    result = check_claim(payload, duplicate, same_day, bill, error)
    return {"claim_id": payload.get("claim_id"), "decision": result.decision,
            "detected_issues": result.issues, "policy_rules": result.policy_rules,
            "explanation": result.explanation}


def evaluate_operational_claim(payload: dict, duplicate: bool = False, same_day_meals: Decimal = Decimal("0")) -> dict:
    """Apply the existing B0–B8 engine with operational-store context only.

    The persistent submission flow deliberately does not query benchmark
    claims or expense history. Its duplicate and meal context is supplied from
    operational records by the repository.
    """
    # Authenticated operational submissions accept receipt text only. Never
    # resolve a client-supplied path through the filesystem in this flow.
    text = payload.get("bill_text")
    error = None if text else "Bill attachment is missing"
    bill = extract_bill(text) if text is not None else None
    result = check_claim(payload, duplicate, same_day_meals, bill, error)
    result_data = {"claim_id": payload.get("claim_id"), "decision": result.decision,
                   "detected_issues": result.issues, "policy_rules": result.policy_rules,
                   "explanation": result.explanation}
    result_data = apply_operational_rules(payload, result_data)
    return result_data


def evaluate_and_save(payload: dict):
    """Compatibility alias; decisions are deliberately not written to protected DB."""
    return evaluate_claim(payload)
