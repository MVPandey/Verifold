"""Root and protocol-level exception hierarchy."""

__all__ = (
    'ProtocolError',
    'VerifoldError',
)


class VerifoldError(Exception):
    """Root base exception for all Verifold packages."""


class ProtocolError(VerifoldError):
    """Base error for protocol schema and identifier violations."""
