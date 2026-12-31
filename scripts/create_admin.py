from __future__ import annotations

import argparse
import getpass
from pathlib import Path

from app.accounts import AccountStore


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Provision the first administrator account."
    )
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--data-dir", default="data")
    args = parser.parse_args()

    password = getpass.getpass("Administrator password: ")
    confirmation = getpass.getpass("Confirm administrator password: ")
    if password != confirmation:
        parser.error("Passwords do not match.")

    data_dir = Path(args.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    accounts = AccountStore(data_dir / "accounts.db")
    try:
        if accounts.admin_count() > 0:
            parser.error("An admin account already exists.")
        accounts.create_user(args.email, password, "admin", args.name)
    except ValueError as exc:
        parser.error(str(exc))
    finally:
        accounts._db.close()

    print("Administrator account created.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
