"""Operator CLI for employee provisioning and one-time initial-admin bootstrap."""

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.account_provisioning import (
    ADMIN_BOOTSTRAP_AUTHORIZATION,
    ProvisioningRejected,
    bootstrap_initial_admin,
    provision_employee_account,
)
from app.config import APP_DATABASE_BACKEND, APP_DATABASE_PATH
from app.operational_db import verify_sqlite_operational_path


def _confirmed_target(value: str) -> str:
    if APP_DATABASE_BACKEND == "sqlite":
        return str(verify_sqlite_operational_path(Path(value)))
    return value


def _emit_result(action: str, result) -> None:
    # This is the sole one-time operator handoff of the raw activation secret.
    print(f"{action} completed for user {result.user_id} and membership {result.membership_id}.")
    print(f"Invitation expires at {result.expires_at.isoformat()}.")
    print(f"One-time activation token for out-of-band delivery: {result.activation_token}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    employee = commands.add_parser("employee", help="Provision an employee account and invitation.")
    employee.add_argument("--email", required=True)
    employee.add_argument("--company-id", required=True)
    employee.add_argument("--employee-id", required=True)
    employee.add_argument("--confirm-target", required=True)

    admin = commands.add_parser("bootstrap-admin", help="Create the single initial administrator.")
    admin.add_argument("--email", required=True)
    admin.add_argument("--company-id", required=True)
    admin.add_argument("--confirm-target", required=True)
    admin.add_argument("--authorize", required=True, choices=[ADMIN_BOOTSTRAP_AUTHORIZATION])

    args = parser.parse_args()
    try:
        if args.command == "employee":
            target = _confirmed_target(args.confirm_target)
            result = provision_employee_account(
                email=args.email, company_id=args.company_id, employee_id=args.employee_id,
                confirm_target=target,
            )
            _emit_result("Employee account provisioning", result)
        else:
            target = _confirmed_target(args.confirm_target)
            result = bootstrap_initial_admin(
                email=args.email, company_id=args.company_id, confirm_target=target,
                authorization=args.authorize,
            )
            _emit_result("Initial administrator bootstrap", result)
    except ProvisioningRejected as exc:
        raise SystemExit(f"Provisioning rejected ({exc.reason_code}).") from None
    except Exception:
        # Do not echo manifest/request values, database diagnostics, or secrets.
        raise SystemExit("Provisioning failed; database details were suppressed.") from None
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
