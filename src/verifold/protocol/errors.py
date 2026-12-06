"""Protocol validation and schema exceptions."""

__all__ = ('ProtocolError',)


class ProtocolError(Exception):
    """Base exception for protocol schema and boundary errors."""
