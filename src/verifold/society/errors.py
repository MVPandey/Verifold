"""Exception hierarchy for society state transitions and live admission rules."""

__all__ = (
    'AdmissionRefused',
    'SocietyError',
)


class SocietyError(Exception):
    """Base error raised by pure society projections and admission checks."""


class AdmissionRefused(SocietyError):
    """Raised when a candidate event breaks a live board rule."""
