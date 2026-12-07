"""Exception hierarchy for Git workspaces, sandboxing, and ACP seat execution."""

from verifold.protocol.errors import VerifoldError

__all__ = (
    'GitLabError',
    'RunnerError',
)


class RunnerError(VerifoldError):
    """Base error raised by workspace setup and agent runner components."""


class GitLabError(RunnerError):
    """Raised when a Git command fails or a pinned commit/file is missing."""
