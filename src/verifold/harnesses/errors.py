"""Exception hierarchy for declarative ACP harness specifications."""

from verifold.protocol.errors import VerifoldError

__all__ = (
    'HarnessError',
    'UnknownHarness',
)


class HarnessError(VerifoldError):
    """Base error raised by harness catalog lookup and validation."""


class UnknownHarness(HarnessError):
    """Raised when a requested harness name is not in the catalog or custom settings."""
