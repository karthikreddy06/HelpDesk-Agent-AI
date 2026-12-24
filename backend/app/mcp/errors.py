"""Typed errors for the MCP service layer.

These are raised inside the DB/service layer and converted to sanitized
tool errors at the MCP boundary (app.mcp.server). They deliberately carry no
raw SQL, no stack traces, and no other employees' data.
"""


class InvalidIdentifierError(Exception):
    """Raised when an identifier (employee_id / ticket_id / key) fails validation."""


class NotFoundError(Exception):
    """Raised when a requested entity does not exist."""


class AuthzError(Exception):
    """Raised when authorization is denied (cross-employee / role violation)."""


class DatabaseError(Exception):
    """Raised for unexpected database failures (message is sanitized before use)."""
