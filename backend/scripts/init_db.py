"""One-shot database initializer (superuser).

Run before the MCP server starts. It creates the schema, seeds synthetic data,
provisions least-privilege roles, and sets their passwords from environment
variables. It is idempotent and never logs credentials.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# Allow running as a script: ensure backend/ is importable.
BACKEND = Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.db.init import init_database
from app.logging import configure_logging


def main() -> None:
    configure_logging(os.getenv("LOG_LEVEL", "INFO"))
    super_dsn = os.environ.get("POSTGRES_SUPER_DSN")
    if not super_dsn:
        raise SystemExit("POSTGRES_SUPER_DSN is required to initialize the database.")
    app_password = os.environ.get("HELPDESK_APP_PASSWORD")
    ro_password = os.environ.get("HELPDESK_RO_PASSWORD")
    if not app_password or not ro_password:
        raise SystemExit(
            "HELPDESK_APP_PASSWORD and HELPDESK_RO_PASSWORD are required; "
            "use unique values from your local secret store or .env."
        )
    seed = os.getenv("SEED", "true").lower() != "false"
    init_database(
        super_dsn,
        seed=seed,
        app_password=app_password,
        ro_password=ro_password,
    )
    print(f"Database initialized (seed={seed}).")


if __name__ == "__main__":
    main()
