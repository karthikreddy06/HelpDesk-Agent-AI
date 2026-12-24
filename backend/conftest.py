"""Pytest fixtures: real embedded PostgreSQL (no SQLite / mocks) + app DSN.

Each pytest session gets a fresh temporary PostgreSQL data directory. Database
initialization is autouse so even a test that requests only the superuser DSN
starts with the real schema and seed, independent of test ordering.
"""
from __future__ import annotations

import secrets
import shutil

import pytest
from app.db.init import init_database
from embedded_postgres import get_server


@pytest.fixture(scope="session")
def embedded_pg(tmp_path_factory):
    pg_root = tmp_path_factory.mktemp("helpdesk-pg")
    pgdata = pg_root / "data"
    pg = get_server(pgdata=pgdata)
    pg.ensure_pgdata_inited()
    pg.ensure_postgres_running()
    yield pg
    try:
        pg.cleanup()
    finally:
        shutil.rmtree(pg_root, ignore_errors=True)


@pytest.fixture(scope="session")
def super_dsn(embedded_pg) -> str:
    return embedded_pg.get_uri()


@pytest.fixture(scope="session")
def database_credentials(super_dsn: str) -> str:
    app_password = secrets.token_urlsafe(24)
    ro_password = secrets.token_urlsafe(24)
    init_database(
        super_dsn,
        seed=True,
        app_password=app_password,
        ro_password=ro_password,
    )
    return app_password


_DB_FIXTURES = {"app_dsn", "super_dsn", "embedded_pg", "database_credentials"}


def _session_needs_database(session) -> bool:
    """True only when a collected test actually requests a database fixture.

    Starting PostgreSQL costs roughly 150 MB of resident memory. This sandbox has
    about 2 GB, and the voice/speech tests load real ONNX and Whisper models, so
    booting a database that no collected test uses has previously caused the
    process to be OOM-killed. Initialization behaviour for database tests is
    unchanged: any test that requests ``app_dsn`` or ``super_dsn`` still gets a
    freshly initialized schema and seed, and the autouse fixture below still
    guarantees initialization for ``super_dsn``-only tests.
    """
    for item in getattr(session, "items", []):
        if _DB_FIXTURES & set(getattr(item, "fixturenames", ())):
            return True
    return False


@pytest.fixture(scope="session", autouse=True)
def initialize_database(request) -> None:
    if not _session_needs_database(request.session):
        return
    # Requesting both fixtures performs initialization once for the whole session.
    request.getfixturevalue("super_dsn")
    request.getfixturevalue("database_credentials")
    return


@pytest.fixture(scope="session")
def app_dsn(super_dsn: str, database_credentials: str) -> str:
    return super_dsn.replace(
        "postgresql://postgres:@",
        f"postgresql://helpdesk_app:{database_credentials}@",
    )
