"""Load synthetic claims/history into the explicitly named PostgreSQL benchmark DB.

This loader reads only claims.json and history_50000.csv. It never reads the
SQLite database, bills, labels, splits, or evaluation outputs. The PostgreSQL
schema must be created separately before running this script.

Initial load (target confirmation is required):
    python scripts/load_postgres_benchmark.py --confirm-target expense_task5b_benchmark

Explicit reset and reload (deletes rows in the two benchmark tables only):
    python scripts/load_postgres_benchmark.py --reset --confirm-target expense_task5b_benchmark
"""

import argparse
import csv
import json
import sys
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
CLAIMS_PATH = ROOT / "data" / "claims" / "claims.json"
HISTORY_PATH = ROOT / "data" / "history" / "history_50000.csv"
TARGET_DATABASE_NAME = "expense_task5b_benchmark"
EXPECTED_CLAIM_COUNT = 100
EXPECTED_HISTORY_COUNT = 50_000

CLAIM_COLUMNS = (
    "claim_id", "employee_id", "employee_grade", "trip_purpose", "travel_start",
    "travel_end", "vendor", "bill_date", "invoice_number", "amount", "category",
    "bill_text_path",
)
HISTORY_COLUMNS = (
    "history_id", "employee_id", "expense_date", "vendor", "invoice_number", "amount", "category",
)
CLAIM_DATE_COLUMNS = ("travel_start", "travel_end", "bill_date")

CLAIMS_INSERT_SQL = (
    "INSERT INTO public.claims (" + ", ".join(CLAIM_COLUMNS) + ") VALUES ("
    + ", ".join(["%s"] * len(CLAIM_COLUMNS)) + ")"
)
HISTORY_INSERT_SQL = (
    "INSERT INTO public.expense_history (" + ", ".join(HISTORY_COLUMNS) + ") VALUES ("
    + ", ".join(["%s"] * len(HISTORY_COLUMNS)) + ")"
)


class LoaderError(RuntimeError):
    """Safe, user-facing loader/configuration failure."""


def validate_target(database_backend, database_url, confirmed_target):
    """Require PostgreSQL and an explicit confirmation for the fixed benchmark DB."""
    if database_backend != "postgresql":
        raise LoaderError("DATABASE_BACKEND must be 'postgresql' to run this loader.")
    if not database_url:
        raise LoaderError("DATABASE_URL is required to run this loader.")
    try:
        parsed = urlsplit(database_url)
        parsed.port  # Reject malformed ports without displaying the URL.
        database_name = unquote(parsed.path.lstrip("/"))
        valid_url = (
            parsed.scheme.lower() in {"postgres", "postgresql"}
            and parsed.hostname is not None
            and bool(database_name)
        )
    except ValueError:
        valid_url = False
        database_name = ""
    if not valid_url:
        raise LoaderError("DATABASE_URL must be a valid PostgreSQL connection URL.")
    if database_name != TARGET_DATABASE_NAME:
        raise LoaderError(
            f"Refusing target database; DATABASE_URL must name {TARGET_DATABASE_NAME}."
        )
    if confirmed_target != TARGET_DATABASE_NAME:
        raise LoaderError(
            f"Explicitly confirm the target with --confirm-target {TARGET_DATABASE_NAME}."
        )
    return database_name


def _parse_decimal(value, field_name, record_id):
    if value is None or value == "":
        return None
    try:
        amount = value if isinstance(value, Decimal) else Decimal(str(value))
        if not amount.is_finite():
            raise InvalidOperation
        cents = amount.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        raise LoaderError(f"Invalid {field_name} for source record {record_id}.") from None
    if cents != amount:
        raise LoaderError(f"{field_name} has more than two decimal places in source record {record_id}.")
    return cents


def _parse_date(value, field_name, record_id, required=False):
    if value is None:
        if required:
            raise LoaderError(f"Missing {field_name} in source record {record_id}.")
        return None
    if not isinstance(value, str) or not value:
        raise LoaderError(f"Invalid {field_name} in source record {record_id}.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise LoaderError(f"Invalid ISO {field_name} in source record {record_id}.") from None


def load_claims_json(path=CLAIMS_PATH, expected_count=EXPECTED_CLAIM_COUNT):
    """Read claim rows without converting JSON decimal tokens through float."""
    with Path(path).open(encoding="utf-8") as source:
        records = json.load(source, parse_float=Decimal)
    if not isinstance(records, list):
        raise LoaderError("Claims source must contain a JSON array.")
    if len(records) != expected_count:
        raise LoaderError(f"Expected {expected_count} source claims; found {len(records)}.")

    rows = []
    purpose_nulls = 0
    blank_invoices = 0
    for record in records:
        if not isinstance(record, dict) or any(column not in record for column in CLAIM_COLUMNS):
            raise LoaderError("A claims source record is missing a required source field.")
        record_id = record.get("claim_id")
        if not record_id or not record.get("employee_id") or not record.get("employee_grade"):
            raise LoaderError("A claim is missing a required identifier or employee field.")
        purpose_nulls += record.get("trip_purpose") is None
        blank_invoices += record.get("invoice_number") == ""
        values = []
        for column in CLAIM_COLUMNS:
            value = record[column]
            if column in CLAIM_DATE_COLUMNS:
                value = _parse_date(value, column, record_id)
            elif column == "amount":
                value = _parse_decimal(value, column, record_id)
            values.append(value)
        rows.append(tuple(values))
    return rows, {"null_trip_purpose": purpose_nulls, "blank_invoice_number": blank_invoices}


def load_history_csv(path=HISTORY_PATH, expected_count=EXPECTED_HISTORY_COUNT):
    """Read history CSV values and adapt dates/amounts to PostgreSQL types."""
    rows = []
    with Path(path).open(encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        if reader.fieldnames is None or not set(HISTORY_COLUMNS).issubset(reader.fieldnames):
            raise LoaderError("History CSV is missing one or more required columns.")
        for record in reader:
            record_id = record.get("history_id")
            try:
                history_id = int(record_id)
            except (TypeError, ValueError):
                raise LoaderError("Invalid history_id in history CSV.") from None
            if not record.get("employee_id"):
                raise LoaderError(f"Missing employee_id in history record {record_id}.")
            values = []
            for column in HISTORY_COLUMNS:
                value = record.get(column)
                if column == "history_id":
                    value = history_id
                elif column == "expense_date":
                    value = _parse_date(value, column, record_id, required=True)
                elif column == "amount":
                    value = _parse_decimal(value, column, record_id)
                values.append(value)
            rows.append(tuple(values))
    if len(rows) != expected_count:
        raise LoaderError(f"Expected {expected_count} history rows; found {len(rows)}.")
    return rows


def load_source_records(claims_path=CLAIMS_PATH, history_path=HISTORY_PATH,
                        expected_claims=EXPECTED_CLAIM_COUNT,
                        expected_history=EXPECTED_HISTORY_COUNT):
    claims, claim_summary = load_claims_json(claims_path, expected_claims)
    history = load_history_csv(history_path, expected_history)
    return claims, history, claim_summary


def _require_schema(connection):
    found = {
        row["table_name"]
        for row in connection.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = %s AND table_name IN (%s, %s)",
            ("public", "claims", "expense_history"),
        ).fetchall()
    }
    missing = {"claims", "expense_history"} - found
    if missing:
        raise LoaderError(
            "Required PostgreSQL tables are missing from schema public: "
            + ", ".join(sorted(missing))
            + ". Apply scripts/migrations/postgresql/001_schema_indexes.sql to the disposable benchmark database first."
        )


def _table_count(connection, table_name):
    # Table names are fixed internal constants, never supplied by the caller.
    return int(connection.execute(f"SELECT COUNT(*) AS row_count FROM public.{table_name}").fetchone()["row_count"])


def _executemany(connection, sql, rows):
    with connection.cursor() as cursor:
        cursor.executemany(sql, rows)


def _load_into_connection(connection, claims, history, reset=False):
    """Perform checks, optional confirmed reset, inserts and verification atomically."""
    with connection.transaction():
        _require_schema(connection)
        existing_claims = _table_count(connection, "claims")
        existing_history = _table_count(connection, "expense_history")
        if not reset and (existing_claims or existing_history):
            raise LoaderError(
                "Benchmark tables are not empty; use --reset with the required target confirmation to reload."
            )
        if reset:
            connection.execute("DELETE FROM public.claims")
            connection.execute("DELETE FROM public.expense_history")

        _executemany(connection, CLAIMS_INSERT_SQL, claims)
        _executemany(connection, HISTORY_INSERT_SQL, history)

        claim_count = _table_count(connection, "claims")
        history_count = _table_count(connection, "expense_history")
        if claim_count != len(claims) or history_count != len(history):
            raise LoaderError("Post-load table counts did not match the source row counts; transaction rolled back.")
    return {"claims_inserted": len(claims), "history_inserted": len(history)}


def _connect_for_load(database_url):
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError:
        raise LoaderError("PostgreSQL loading requires psycopg 3 to be installed.") from None
    try:
        return psycopg.connect(database_url, row_factory=dict_row)
    except psycopg.Error:
        raise LoaderError("PostgreSQL benchmark connection failed; credentials were not displayed.") from None


def load_postgres_benchmark(database_backend, database_url, confirmed_target,
                            reset=False, claims_path=CLAIMS_PATH, history_path=HISTORY_PATH,
                            expected_claims=EXPECTED_CLAIM_COUNT,
                            expected_history=EXPECTED_HISTORY_COUNT, connector=None):
    validate_target(database_backend, database_url, confirmed_target)
    claims, history, claim_summary = load_source_records(
        claims_path, history_path, expected_claims, expected_history
    )
    try:
        connection = (connector or _connect_for_load)(database_url)
    except Exception:
        # Connector/driver diagnostics can contain credentials from the URL.
        raise LoaderError("PostgreSQL benchmark connection failed; credentials were not displayed.") from None
    try:
        try:
            counts = _load_into_connection(connection, claims, history, reset=reset)
        except LoaderError:
            raise
        except Exception:
            # Never print driver diagnostics; these can contain connection details.
            raise LoaderError("PostgreSQL benchmark load failed; the transaction was rolled back.") from None
        return {**counts, **claim_summary, "source_rows_validated": True}
    finally:
        connection.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--confirm-target", required=True, metavar="DATABASE",
        help=f"confirm the exact disposable target database name ({TARGET_DATABASE_NAME})",
    )
    parser.add_argument(
        "--reset", action="store_true",
        help="delete existing rows from the two benchmark tables and reload atomically",
    )
    args = parser.parse_args(argv)
    try:
        from app.config import DATABASE_BACKEND, DATABASE_URL
        result = load_postgres_benchmark(
            DATABASE_BACKEND, DATABASE_URL, args.confirm_target, reset=args.reset
        )
    except LoaderError as exc:
        raise SystemExit(str(exc)) from None
    except ValueError:
        raise SystemExit("PostgreSQL configuration is invalid; check backend and URL settings.") from None
    except Exception:
        raise SystemExit("PostgreSQL benchmark load failed; no connection details were displayed.") from None
    print(f"Loaded {result['claims_inserted']} synthetic claim rows and {result['history_inserted']} history rows.")
    print("Source row counts and ISO dates validated; amounts preserved as Decimal values.")
    print(f"Claims with null trip purpose: {result['null_trip_purpose']}; blank invoice numbers: {result['blank_invoice_number']}.")
    print("Decision/reason columns were left NULL because they are not present in the source claims JSON.")


if __name__ == "__main__":
    main()
