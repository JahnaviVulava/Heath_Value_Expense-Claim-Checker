"""Persistence for operational claims, kept separate from benchmark tables."""

from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import json
import uuid

from app.config import APP_DATABASE_BACKEND
from app.operational_db import operational_connection


class CompanyNotFound(Exception):
    pass


class IdempotencyConflict(Exception):
    pass


class SubmissionAuthorizationFailed(Exception):
    """The authenticated principal no longer authorizes claim submission."""


def canonical_request_hash(data: dict) -> str:
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _placeholder() -> str:
    return "%s" if APP_DATABASE_BACKEND == "postgresql" else "?"


def _timestamp_value(now: datetime):
    return now if APP_DATABASE_BACKEND == "postgresql" else now.isoformat()


def _date_value(value):
    if value is None or APP_DATABASE_BACKEND == "sqlite":
        return value
    return date.fromisoformat(value)


def _paise(value) -> int | None:
    if value is None:
        return None
    amount = Decimal(str(value))
    paise = amount * 100
    if paise != paise.to_integral_value():
        raise ValueError("Persistent claim amount must be expressible in whole paise.")
    return int(paise)


def _result_from_row(row) -> dict:
    return {
        "persistent_claim_id": row["claim_record_id"],
        "claim_id": row["client_claim_id"],
        "workflow_status": row["workflow_status"],
        "decision": row["decision"],
        "detected_issues": json.loads(row["detected_issues_json"]),
        "policy_rules": json.loads(row["policy_rules_json"]),
        "explanation": row["explanation"],
        "review_flags": json.loads(row["review_flags_json"]),
    }


def get_employee_grade(company_id: str, employee_id: str) -> str | None:
    p = _placeholder()
    with operational_connection() as connection:
        row = connection.execute(
            f"SELECT grade FROM app_employees WHERE company_id={p} AND employee_id={p}",
            (company_id, employee_id),
        ).fetchone()
    return str(row["grade"]) if row else None


_CLAIM_VIEW_SQL = (
    "SELECT c.claim_record_id AS persistent_claim_id, c.client_claim_id AS claim_id, "
        "c.employee_id, c.category, c.manager_approval_reference, c.train_class, c.amount_paise, c.trip_purpose, c.travel_start, c.travel_end, "
    "c.vendor, c.bill_date, c.invoice_number, c.workflow_status, c.review_flags_json, "
    "d.decision, d.explanation, d.detected_issues_json, d.policy_rules_json, "
    "r.original_filename AS receipt_filename, r.content_type AS receipt_content_type, "
    "r.source_type AS receipt_source_type, r.receipt_text "
    "FROM app_claims c JOIN app_claim_decisions d ON d.claim_record_id=c.claim_record_id "
    "LEFT JOIN app_receipts r ON r.claim_record_id=c.claim_record_id "
)


def _claim_view(row) -> dict:
    result = {key: row[key] for key in (
        "persistent_claim_id", "claim_id", "employee_id", "category", "manager_approval_reference", "train_class", "amount_paise",
        "trip_purpose", "travel_start", "travel_end", "vendor", "bill_date", "invoice_number",
        "workflow_status", "decision", "explanation", "receipt_filename", "receipt_content_type",
        "receipt_source_type",
    )}
    result["detected_issues"] = json.loads(row["detected_issues_json"])
    result["policy_rules"] = json.loads(row["policy_rules_json"])
    result["review_flags"] = json.loads(row["review_flags_json"] or "[]")
    return result


def list_claims(company_id: str, employee_id: str | None, limit: int, offset: int) -> list[dict]:
    p = _placeholder()
    sql = _CLAIM_VIEW_SQL + f" WHERE c.company_id={p}"
    params: list = [company_id]
    if employee_id is not None:
        sql += f" AND c.employee_id={p}"
        params.append(employee_id)
    sql += f" ORDER BY c.created_at DESC, c.claim_record_id LIMIT {p} OFFSET {p}"
    params.extend((limit, offset))
    with operational_connection() as connection:
        return [_claim_view(row) for row in connection.execute(sql, tuple(params)).fetchall()]


def get_claim(company_id: str, claim_id: str, employee_id: str | None) -> dict | None:
    p = _placeholder()
    sql = _CLAIM_VIEW_SQL + f" WHERE c.company_id={p} AND c.client_claim_id={p}"
    params: list = [company_id, claim_id]
    if employee_id is not None:
        sql += f" AND c.employee_id={p}"
        params.append(employee_id)
    with operational_connection() as connection:
        row = connection.execute(sql, tuple(params)).fetchone()
    if row is None:
        return None
    result = _claim_view(row)
    result["receipt_text"] = row["receipt_text"]
    return result


def _get_existing(connection, company_id: str, idempotency_key: str, client_claim_id: str):
    p = _placeholder()
    return connection.execute(
        "SELECT c.claim_record_id, c.client_claim_id, c.request_hash, c.workflow_status, "
        "d.decision, d.explanation, d.detected_issues_json, d.policy_rules_json, c.review_flags_json "
        "FROM app_claims AS c JOIN app_claim_decisions AS d "
        "ON d.claim_record_id = c.claim_record_id "
        f"WHERE c.company_id = {p} AND (c.idempotency_key = {p} OR c.client_claim_id = {p}) "
        "ORDER BY c.created_at LIMIT 1",
        (company_id, idempotency_key, client_claim_id),
    ).fetchone()


_SQLITE_WS = "char(9) || char(10) || char(11) || char(12) || char(13) || ' '"
_PG_WS = "chr(9) || chr(10) || chr(11) || chr(12) || chr(13) || ' '"
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def _normalized(column: str) -> str:
    # Match the operational backend's ASCII-whitespace normalization on both
    # SQL dialects. Column identifiers are internal constants only.
    if APP_DATABASE_BACKEND == "postgresql":
        return f"lower(btrim({column}, {_PG_WS}))"
    return f"lower(trim({column}, {_SQLITE_WS}))"


def _policy_context(connection, data: dict) -> tuple[bool, Decimal, list[str], list[str]]:
    """Resolve operational duplicate and B8 context from same-company claims.

    Operational submissions are evaluated sequentially: any previously saved
    matching invoice makes a new submission a duplicate. Benchmark B6 instead
    sorts a complete batch by valid bill date and claim ID. If a new operational
    claim would sort before an existing one, return that existing record for a
    review flag; never rewrite its saved decision.
    """
    p = _placeholder()
    vendor = str(data.get("vendor") or "").strip(" \t\n\r\v\f").translate(_ASCII_LOWER)
    invoice = str(data.get("invoice_number") or "").strip(" \t\n\r\v\f").translate(_ASCII_LOWER)
    has_key = bool(vendor and invoice)
    duplicate = False
    peer_ids: list[str] = []
    out_of_order_peer_ids: list[str] = []
    if has_key:
        peers = connection.execute(
            f"SELECT claim_record_id, client_claim_id, bill_date FROM app_claims WHERE company_id = {p} "
            f"AND {_normalized('vendor')} = {p} AND {_normalized('invoice_number')} = {p}",
            (data["company_id"], vendor, invoice),
        ).fetchall()
        duplicate = bool(peers)
        peer_ids = [str(peer["claim_record_id"]) for peer in peers]
        try:
            candidate_date = date.fromisoformat(str(data.get("bill_date")))
        except (TypeError, ValueError):
            candidate_date = None
        if candidate_date is not None:
            for peer in peers:
                peer_date_value = peer["bill_date"]
                try:
                    peer_date = (peer_date_value if isinstance(peer_date_value, date)
                                 else date.fromisoformat(str(peer_date_value)))
                except (TypeError, ValueError):
                    continue
                if candidate_date < peer_date or (
                    peer_date == candidate_date and str(data["claim_id"]) < str(peer["client_claim_id"])
                ):
                    out_of_order_peer_ids.append(str(peer["claim_record_id"]))

    same_day_paise = 0
    if (str(data.get("category") or "").strip().casefold() == "meal" and
            data.get("employee_id") and data.get("bill_date")):
        params = [data["company_id"], data["employee_id"], _date_value(data["bill_date"])]
        row = connection.execute(
            f"SELECT COALESCE(SUM(amount_paise), 0) AS total_paise FROM app_claims "
            f"WHERE company_id = {p} AND employee_id = {p} AND bill_date = {p} "
            f"AND {_normalized('category')} = 'meal'",
            tuple(params),
        ).fetchone()
        same_day_paise = int(row["total_paise"] if isinstance(row, dict) else row[0])
    return duplicate, Decimal(same_day_paise) / Decimal(100), peer_ids, out_of_order_peer_ids


def _merge_review_flags(current_json: str | None, additions: list[dict]) -> list[dict]:
    current = json.loads(current_json or "[]")
    known = {(flag.get("code"), flag.get("conflict_group_id")) for flag in current}
    for flag in additions:
        key = (flag["code"], flag["conflict_group_id"])
        if key not in known:
            current.append(flag)
            known.add(key)
    return current


def _append_flags(connection, claim_record_id: str, additions: list[dict], timestamp) -> None:
    if not additions:
        return
    p = _placeholder()
    row = connection.execute(
        f"SELECT review_flags_json FROM app_claims WHERE claim_record_id = {p}", (claim_record_id,)
    ).fetchone()
    if row is None:
        raise RuntimeError("Invoice conflict review record is unavailable.")
    flags = _merge_review_flags(row["review_flags_json"], additions)
    stamp = _timestamp_value(timestamp)
    connection.execute(
        f"UPDATE app_claims SET review_flags_json = {p}, updated_at = {p} WHERE claim_record_id = {p}",
        (json.dumps(flags, ensure_ascii=False), stamp, claim_record_id),
    )


def find_existing_submission(
    company_id: str, idempotency_key: str, client_claim_id: str, request_hash: str
) -> dict | None:
    with operational_connection() as connection:
        row = _get_existing(connection, company_id, idempotency_key, client_claim_id)
        if row is None:
            return None
        if row["request_hash"] != request_hash:
            raise IdempotencyConflict("This idempotency key or claim ID was already used for different submission data.")
        return _result_from_row(row)


def _verify_submission_authority(connection, data: dict, context) -> None:
    """Lock and revalidate the session principal in the claim write transaction."""
    if context is None or context.company_id != data.get("company_id") or context.employee_id != data.get("employee_id"):
        raise SubmissionAuthorizationFailed()
    p = _placeholder()
    now = datetime.now(timezone.utc)
    sql = (
        "SELECT e.grade FROM app_sessions s "
        "JOIN app_users u ON u.id=s.user_id "
        "JOIN app_user_memberships m ON m.id=s.membership_id AND m.user_id=s.user_id "
        "JOIN app_membership_roles r ON r.membership_id=m.id AND r.company_id=m.company_id "
        "JOIN app_employees e ON e.company_id=m.company_id AND e.employee_id=m.employee_id "
        f"WHERE s.id={p} AND s.user_id={p} AND s.membership_id={p} "
        f"AND s.revoked_at IS NULL AND s.idle_expires_at>{p} AND s.absolute_expires_at>{p} "
        "AND u.is_enabled=TRUE AND m.is_enabled=TRUE "
        f"AND m.company_id={p} AND m.employee_id={p} AND r.role='EMPLOYEE'"
    )
    params = (
        context.session_id, context.user_id, context.membership_id,
        _timestamp_value(now), _timestamp_value(now), context.company_id, context.employee_id,
    )
    if APP_DATABASE_BACKEND == "postgresql":
        # Serialize against session revocation, account/membership disablement,
        # employee reassignment, and role removal until this claim transaction
        # commits. A revocation that commits first is observed as no row.
        sql += " FOR UPDATE OF s, u, m, r, e"
    row = connection.execute(sql, params).fetchone()
    if row is None or row["grade"] != data.get("employee_grade"):
        raise SubmissionAuthorizationFailed()


def persist_submission(
    data: dict, idempotency_key: str, request_hash: str, evaluate, *, auth_context=None
) -> dict:
    """Persist claim, receipt and immutable initial policy result atomically."""
    now = datetime.now(timezone.utc)
    timestamp = _timestamp_value(now)
    claim_record_id = str(uuid.uuid4())
    p = _placeholder()

    with operational_connection(write=True) as connection:
        # Serialize submissions within a company so idempotency, duplicate
        # detection, and meal totals see a consistent operational snapshot.
        if APP_DATABASE_BACKEND == "postgresql":
            company = connection.execute(
                f"SELECT company_id FROM app_companies WHERE company_id = {p} FOR UPDATE",
                (data["company_id"],),
            ).fetchone()
        else:
            company = connection.execute(
                f"SELECT company_id FROM app_companies WHERE company_id = {p}",
                (data["company_id"],),
            ).fetchone()
        if company is None:
            raise CompanyNotFound("Company is not provisioned in operational storage.")

        if auth_context is not None:
            _verify_submission_authority(connection, data, auth_context)

        existing = _get_existing(connection, data["company_id"], idempotency_key, data["claim_id"])
        if existing is not None:
            if existing["request_hash"] != request_hash:
                raise IdempotencyConflict("This idempotency key or claim ID was already used for different submission data.")
            return _result_from_row(existing)

        duplicate, same_day_meals, peer_ids, out_of_order_peer_ids = _policy_context(connection, data)
        policy_result = evaluate(duplicate, same_day_meals)
        conflict_group_id = str(uuid.uuid4()) if peer_ids else None
        new_review_flags = []
        old_review_flag = None
        ordering_flag = None
        if conflict_group_id:
            old_review_flag = {
                "code": "B6_DUPLICATE_INVOICE",
                "conflict_group_id": conflict_group_id,
                "message": "A later operational submission uses this vendor/invoice key; the saved policy decision was not changed.",
            }
            new_review_flags.append({
                "code": "B6_DUPLICATE_INVOICE",
                "conflict_group_id": conflict_group_id,
                "message": "This invoice key already exists in operational claims; the new submission was evaluated as a duplicate.",
            })
        if out_of_order_peer_ids:
            ordering_flag = {
                "code": "B6_ORDERING_REVIEW",
                "conflict_group_id": conflict_group_id,
                "message": "This submission sorts before a previously saved claim by benchmark bill-date/claim-ID order; saved decisions were not rewritten and require review.",
            }
            new_review_flags.append(ordering_flag)
        for peer_id in peer_ids:
            flags = [old_review_flag] if old_review_flag else []
            if peer_id in out_of_order_peer_ids and ordering_flag:
                flags = flags + [ordering_flag]
            _append_flags(connection, peer_id, flags, now)

        employee = connection.execute(
            f"SELECT employee_pk, department_id FROM app_employees "
            f"WHERE company_id = {p} AND employee_id = {p}",
            (data["company_id"], data["employee_id"]),
        ).fetchone()
        employee_pk = employee["employee_pk"] if employee else None
        department_id = employee["department_id"] if employee else None

        columns = (
            "claim_record_id, company_id, employee_pk, employee_id, department_id, client_claim_id, "
            "idempotency_key, request_hash, employee_grade, trip_purpose, travel_start, travel_end, "
            "vendor, bill_date, invoice_number, amount_paise, category, manager_approval_reference, train_class, workflow_status, review_flags_json, created_at, updated_at"
        )
        values = [
            claim_record_id, data["company_id"], employee_pk, data["employee_id"], department_id,
            data["claim_id"], idempotency_key, request_hash, data.get("employee_grade"),
            data.get("trip_purpose"), _date_value(data.get("travel_start")),
            _date_value(data.get("travel_end")), data.get("vendor"), _date_value(data.get("bill_date")),
            data.get("invoice_number"), _paise(data.get("amount")), data.get("category"),
            data.get("manager_approval_reference"), data.get("train_class"),
            "SUBMITTED", json.dumps(new_review_flags, ensure_ascii=False), timestamp, timestamp,
        ]
        placeholders = ", ".join([p] * len(values))
        inserted = connection.execute(
            f"INSERT INTO app_claims ({columns}) VALUES ({placeholders}) "
            "ON CONFLICT DO NOTHING RETURNING claim_record_id",
            tuple(values),
        ).fetchone()

        if inserted is None:
            existing = _get_existing(connection, data["company_id"], idempotency_key, data["claim_id"])
            if existing is None:
                raise RuntimeError("Claim idempotency conflict could not be resolved.")
            if existing["request_hash"] != request_hash:
                raise IdempotencyConflict("This idempotency key or claim ID was already used for different submission data.")
            return _result_from_row(existing)

        receipt_text = data.get("bill_text")
        if data.get("bill_text") is not None:
            source_type = "text"
        else:
            source_type = "none"
        text_digest = hashlib.sha256(receipt_text.encode("utf-8")).hexdigest() if receipt_text is not None else None
        connection.execute(
            f"INSERT INTO app_receipts "
            "(receipt_id, claim_record_id, source_type, original_filename, content_type, receipt_text, text_sha256, created_at) "
            f"VALUES ({', '.join([p] * 8)})",
            (str(uuid.uuid4()), claim_record_id, source_type, data.get("receipt_filename"),
             data.get("receipt_content_type"), receipt_text, text_digest, timestamp),
        )
        connection.execute(
            f"INSERT INTO app_claim_decisions "
            "(decision_id, claim_record_id, decision, explanation, detected_issues_json, policy_rules_json, policy_version, created_at) "
            f"VALUES ({', '.join([p] * 8)})",
            (str(uuid.uuid4()), claim_record_id, policy_result["decision"], policy_result["explanation"],
             json.dumps(policy_result["detected_issues"], ensure_ascii=False),
             json.dumps(policy_result["policy_rules"], ensure_ascii=False), "rules-v1", timestamp),
        )
        row = _get_existing(connection, data["company_id"], idempotency_key, data["claim_id"])
        return _result_from_row(row)
