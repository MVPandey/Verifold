"""Exception hierarchy for the Verifold MCP server and local hub."""

from verifold.protocol.errors import VerifoldError

__all__ = (
    'ServerError',
    'UnauthorizedSeat',
)


class ServerError(VerifoldError):
    """Base error raised by the MCP server and lab hub."""


class UnauthorizedSeat(ServerError):
    """Raised when a request carries no valid seat bearer token."""
