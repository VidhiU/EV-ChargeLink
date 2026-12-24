"""Create an administrator from a trusted deployment terminal."""

import argparse
import sys
import warnings
from getpass import GetPassWarning, getpass
from uuid import UUID, uuid4

from email_validator import EmailNotValidError

from app.auth import normalize_account_email, password_hash
from app.database import Connection, connect
from app.events import audit


def provision_admin(db: Connection, *, email: str, display_name: str, password: str) -> UUID:
    try:
        email = normalize_account_email(email.strip())
    except EmailNotValidError as error:
        raise ValueError("Enter a valid administrator email address.") from error
    display_name = display_name.strip()
    if email in {"admin@chargelink.test", "driver@chargelink.test", "operator@chargelink.test"}:
        raise ValueError("Choose a unique email outside the shared demo accounts.")
    if not 1 <= len(display_name) <= 120:
        raise ValueError("Enter an administrator name of 1 to 120 characters.")
    if not 12 <= len(password) <= 256:
        raise ValueError("Use a password of 12 to 256 characters.")
    account = db.execute("""
        INSERT INTO accounts (id, role, display_name, email, password_hash, demo_only)
        VALUES (%s, 'admin', %s, %s, %s, false)
        ON CONFLICT (email) DO NOTHING RETURNING id
    """, (uuid4(), display_name, email, password_hash.hash(password))).fetchone()
    if not account:
        raise ValueError("That email is already registered. Use a unique administrator email.")
    audit(db, "admin_account_provisioned", account["id"], reason="Created through the internal provisioning command.")
    return account["id"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Create an internal ChargeLink administrator.")
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True)
    args = parser.parse_args()
    if not sys.stdin.isatty():
        parser.exit(1, "Run this command in an interactive terminal to enter the password privately.\n")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            password = getpass("New administrator password: ")
            confirmation = getpass("Confirm password: ")
        if password != confirmation:
            raise ValueError("The passwords must match.")
        with connect() as db:
            account_id = provision_admin(db, email=args.email, display_name=args.name, password=password)
    except (GetPassWarning, EOFError, KeyboardInterrupt):
        parser.exit(1, "Administrator provisioning cancelled. Use a terminal with hidden password entry.\n")
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    print(f"Administrator created ({account_id}). Sign in with the chosen email and password.")


if __name__ == "__main__":
    main()
