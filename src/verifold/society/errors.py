"""Exception hierarchy for society state transitions and live admission rules."""

from verifold.protocol.errors import VerifoldError

__all__ = (
    'AdmissionRefused',
    'SocietyError',
)


class SocietyError(VerifoldError):
    """Base error raised by pure society projections and admission checks."""


class AdmissionRefused(SocietyError):
    """Raised when a candidate event breaks a live board rule."""
