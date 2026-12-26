"""Provision synthetic local demo passwords; never run for production."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from argon2 import PasswordHasher
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import get_settings
from app.db.connection import get_connection

ACCOUNTS = {
    "E102": "NorthwindDemo!102",
    "E105": "NorthwindDemo!105",
    "E101": "NorthwindDemo!101",
}


def main() -> None:
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    settings = get_settings()
    if settings.is_production:
        raise SystemExit("Synthetic demo credentials are disabled in production.")
    hasher = PasswordHasher()
    super_dsn = os.environ.get("POSTGRES_SUPER_DSN")
    if not super_dsn:
        raise SystemExit("POSTGRES_SUPER_DSN is required to provision synthetic accounts.")
    with get_connection(super_dsn) as conn:
        for employee_id, password in ACCOUNTS.items():
            conn.execute("""INSERT INTO employee_credentials(employee_id,password_hash,is_demo)
                VALUES(%s,%s,TRUE) ON CONFLICT(employee_id) DO UPDATE
                SET password_hash=EXCLUDED.password_hash,is_demo=TRUE""",
                (employee_id, hasher.hash(password)))
        conn.commit()
    print("Provisioned three synthetic local demo accounts.")


if __name__ == "__main__":
    main()
