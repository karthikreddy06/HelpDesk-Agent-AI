"""Ingest the fictional policy corpus into Qdrant (local or Docker mode)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.logging import configure_logging
from app.rag.ingest import ingest_policies


def main() -> None:
    configure_logging(os.getenv("LOG_LEVEL", "INFO"))
    try:
        result = ingest_policies()
    except Exception:
        # Do not print model paths, hub responses, or connection details.
        raise SystemExit("Policy ingestion failed; check Qdrant and the embedding model.") from None
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
