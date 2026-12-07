"""Git worktrees, artifact pinning/application, OS sandboxing, and ACP harness supervision."""

from verifold.runner.acp_seat import AcpSeatSession, SeatLaunch, TurnOutcome, open_acp_seat
from verifold.runner.artifacts import ApplyOptions, apply_artifact, diff_artifact, resolve_target_commit
from verifold.runner.errors import GitLabError, RunnerError
from verifold.runner.git_cmd import GIT_AUTHOR_ENV, run_git, run_git_bytes
from verifold.runner.http_host import serve_localhost
from verifold.runner.sandbox import seat_environment, wrap_sandbox_command
from verifold.runner.seat_specs import SeatAssignment, default_seat_spec, parse_seat_assignments
from verifold.runner.supervisor import LabRunConfig, LabSupervisor
from verifold.runner.workspace import PIN_REF_PREFIX, START_REF, GitWorkspace

__all__ = (
    'GIT_AUTHOR_ENV',
    'PIN_REF_PREFIX',
    'START_REF',
    'AcpSeatSession',
    'ApplyOptions',
    'GitLabError',
    'GitWorkspace',
    'LabRunConfig',
    'LabSupervisor',
    'RunnerError',
    'SeatAssignment',
    'SeatLaunch',
    'TurnOutcome',
    'apply_artifact',
    'default_seat_spec',
    'diff_artifact',
    'open_acp_seat',
    'parse_seat_assignments',
    'resolve_target_commit',
    'run_git',
    'run_git_bytes',
    'seat_environment',
    'serve_localhost',
    'wrap_sandbox_command',
)
