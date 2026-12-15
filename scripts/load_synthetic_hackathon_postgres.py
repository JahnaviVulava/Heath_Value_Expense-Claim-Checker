"""Load only the newly generated isolated synthetic dataset into PostgreSQL."""

import argparse
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
DATA_ROOT = ROOT / "data" / "synthetic_hackathon" / "generated"
CLAIMS_PATH = DATA_ROOT / "claims.json"
HISTORY_PATH = DATA_ROOT / "history_50000.csv"
TARGET_DATABASE = "expense_task5b_benchmark"


class SyntheticLoadSafetyError(RuntimeError):
    pass


def validate_target(backend, url, confirmation):
    if backend != "postgresql":
        raise SyntheticLoadSafetyError("DATABASE_BACKEND must be postgresql.")
    if not url:
        raise SyntheticLoadSafetyError("DATABASE_URL is required.")
    try:
        parsed = urlsplit(url)
        parsed.port
        name = unquote(parsed.path.lstrip("/"))
        valid = parsed.scheme.lower() in {"postgres", "postgresql"} and parsed.hostname and name
    except ValueError:
        valid, name = False, ""
    if not valid or name != TARGET_DATABASE:
        raise SyntheticLoadSafetyError(f"Refusing target; DATABASE_URL must name {TARGET_DATABASE}.")
    if confirmation != TARGET_DATABASE:
        raise SyntheticLoadSafetyError(f"Pass --confirm-target {TARGET_DATABASE}.")


def _verified_connector(url):
    import psycopg
    from psycopg.rows import dict_row

    connection = psycopg.connect(url, row_factory=dict_row)
    try:
        actual = connection.execute("SELECT current_database() AS name").fetchone()["name"]
        if actual != TARGET_DATABASE:
            raise SyntheticLoadSafetyError("Connected PostgreSQL database identity did not match the confirmed target.")
        # End the identity-check transaction before handing the connection to
        # the transactional loader. Otherwise the nested loader transaction
        # would be only a savepoint and connection.close() would roll it back.
        connection.commit()
        return connection
    except Exception:
        connection.close()
        raise


def load(backend, url, confirmation, connector=None, reset=False):
    validate_target(backend, url, confirmation)
    if not CLAIMS_PATH.is_file() or not HISTORY_PATH.is_file():
        raise SyntheticLoadSafetyError(
            "Isolated synthetic claims/history files are missing; run scripts/generate_synthetic_hackathon.py first."
        )
    from scripts.load_postgres_benchmark import load_postgres_benchmark

    # The existing transaction-safe loader is reused with explicit synthetic
    # file paths, exact counts, an identity-checking connector and no reset.
    return load_postgres_benchmark(
        backend,
        url,
        confirmation,
        reset=reset,
        claims_path=CLAIMS_PATH,
        history_path=HISTORY_PATH,
        expected_claims=100,
        expected_history=50_000,
        connector=connector or _verified_connector,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-target", required=True)
    parser.add_argument("--reset", action="store_true",
                        help="replace rows in the two benchmark tables in the confirmed disposable DB")
    args = parser.parse_args(argv)
    try:
        from app.config import DATABASE_BACKEND, DATABASE_URL
        result = load(DATABASE_BACKEND, DATABASE_URL, args.confirm_target, reset=args.reset)
    except SyntheticLoadSafetyError as exc:
        raise SystemExit(str(exc)) from None
    except Exception:
        raise SystemExit("Synthetic PostgreSQL load failed; no credentials or records were displayed.") from None
    print(f"Verified target {TARGET_DATABASE}: claims={result['claims_inserted']}, history={result['history_inserted']}.")
    print("The loader used only data/synthetic_hackathon/generated; labels, splits, bills, and SQLite were not loaded.")


if __name__ == "__main__":
    main()
