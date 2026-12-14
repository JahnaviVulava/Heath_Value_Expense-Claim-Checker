"""PostgreSQL-only query implementations for the expense checker.

Policy decisions remain in ``app.policy``. This module only looks up duplicate
evidence and aggregates amounts from the PostgreSQL benchmark schema.
"""

from datetime import date
from decimal import Decimal

ASCII_WHITESPACE = "chr(9) || chr(10) || chr(11) || chr(12) || chr(13) || ' '"


def normalized_sql(column: str) -> str:
    """Expression must match expression indexes in the PostgreSQL migration."""
    return f"lower(btrim({column}, {ASCII_WHITESPACE}))"


def _normalized_value(value) -> str:
    """Normalize ordinary ASCII keys consistently with the existing service."""
    return str(value or "").strip(" \t\n\r\v\f").translate(
        str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
    )


def _valid_date(value) -> date | None:
    if value is None or not str(value).strip():
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except (TypeError, ValueError):
        return None


def _invoice_key(payload: dict) -> tuple[str, str] | None:
    vendor = _normalized_value(payload.get("vendor"))
    invoice = _normalized_value(payload.get("invoice_number"))
    return (vendor, invoice) if vendor and invoice else None


def is_duplicate(connection, payload: dict) -> bool:
    """Find a historical match or a later claim-batch duplicate (B6 evidence)."""
    key = _invoice_key(payload)
    if key is None:
        return False
    vendor, invoice = key

    historical_sql = (
        "SELECT 1 FROM expense_history WHERE "
        + normalized_sql("vendor")
        + " = %s AND "
        + normalized_sql("invoice_number")
        + " = %s LIMIT 1"
    )
    if connection.execute(historical_sql, (vendor, invoice)).fetchone():
        return True

    candidate_date = _valid_date(payload.get("bill_date"))
    if candidate_date is None:
        return False

    claim_id = payload.get("claim_id")
    batch_sql = (
        "SELECT claim_id, bill_date FROM claims WHERE "
        + normalized_sql("vendor")
        + " = %s AND "
        + normalized_sql("invoice_number")
        + " = %s"
    )
    params = [vendor, invoice]
    if claim_id is not None and str(claim_id).strip():
        batch_sql += " AND claim_id <> %s"
        params.append(claim_id)

    peers = connection.execute(batch_sql, tuple(params)).fetchall()
    for peer in peers:
        peer_date = _valid_date(peer["bill_date"])
        if peer_date is None:
            continue
        if peer_date < candidate_date:
            return True
        if (
            peer_date == candidate_date
            and claim_id is not None
            and str(claim_id).strip()
            and str(peer["claim_id"]) < str(claim_id)
        ):
            return True
    return False


def same_day_meals(connection, payload: dict) -> Decimal:
    """Return other qualifying meal spend in integer paise, excluding current claim."""
    employee_id = payload.get("employee_id")
    bill_date = payload.get("bill_date")
    if (
        str(payload.get("category") or "").strip().lower() != "meal"
        or employee_id is None
        or not str(employee_id).strip()
        or bill_date is None
        or not str(bill_date).strip()
    ):
        return Decimal("0")

    history_sql = (
        "SELECT ROUND(amount * 100)::BIGINT AS paise FROM expense_history "
        "WHERE employee_id = %s AND expense_date = %s AND "
        + normalized_sql("category")
        + " = 'meal'"
    )
    history_params = [employee_id, str(bill_date)]
    key = _invoice_key(payload)
    if key is not None:
        history_sql += (
            " AND NOT (" + normalized_sql("vendor") + " = %s AND "
            + normalized_sql("invoice_number") + " = %s)"
        )
        history_params.extend(key)

    claims_sql = (
        "SELECT ROUND(amount * 100)::BIGINT AS paise FROM claims "
        "WHERE employee_id = %s AND bill_date = %s AND "
        + normalized_sql("category")
        + " = 'meal'"
    )
    claims_params = [employee_id, str(bill_date)]
    claim_id = payload.get("claim_id")
    if claim_id is not None:
        claims_sql += " AND claim_id <> %s"
        claims_params.append(claim_id)

    aggregate_sql = (
        "SELECT COALESCE(SUM(paise), 0) AS total_paise FROM ("
        + history_sql
        + " UNION ALL "
        + claims_sql
        + ") AS meal_rows"
    )
    row = connection.execute(aggregate_sql, (*history_params, *claims_params)).fetchone()
    return Decimal(int(row["total_paise"])) / Decimal(100)


def _employee_aggregate_sql(by_category: bool) -> str:
    category_select = ", category" if by_category else ""
    category_group = ", category" if by_category else ""
    return (
        "SELECT employee_id" + category_select + ", "
        "SUM(paise) / 100.0 AS total_amount, COUNT(*) AS transaction_count "
        "FROM ("
        "SELECT employee_id, category, ROUND(amount * 100)::BIGINT AS paise FROM expense_history "
        "UNION ALL "
        "SELECT employee_id, category, ROUND(amount * 100)::BIGINT AS paise FROM claims"
        ") AS expense_rows GROUP BY employee_id" + category_group
        + " ORDER BY employee_id" + category_group
    )


def _employee_rows(connection, by_category: bool) -> list[dict]:
    rows = connection.execute(_employee_aggregate_sql(by_category), ()).fetchall()
    result = []
    for row in rows:
        total_paise = row["total_amount"]
        record = {
            "employee_id": row["employee_id"],
            "total_amount": Decimal(total_paise) if total_paise is not None else None,
            "transaction_count": int(row["transaction_count"]),
        }
        if by_category:
            record["category"] = row["category"]
        result.append(record)
    return result


def employee_totals(connection) -> list[dict]:
    """Return employee totals and transaction counts using integer-paise sums."""
    return _employee_rows(connection, by_category=False)


def employee_category_totals(connection) -> list[dict]:
    """Return raw employee/category groups, totals, and transaction counts."""
    return _employee_rows(connection, by_category=True)
