"""ASGI entrypoint for the Phase 2 FastAPI service."""

from app.api import app, create_app

__all__ = ["app", "create_app"]
