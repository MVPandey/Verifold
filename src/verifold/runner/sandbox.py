"""Clean seat environment variables and optional OS write-confinement wrapper."""

import os
import shutil
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from verifold.protocol.ids import SeatId

__all__ = (
    'seat_environment',
    'wrap_sandbox_command',
)

_PASSTHROUGH_KEYS: Final = (
    'PATH',
    'HOME',
    'USER',
    'LOGNAME',
    'SHELL',
    'LANG',
    'LC_ALL',
    'TMPDIR',
    'TEMP',
    'TMP',
    'XDG_CONFIG_HOME',
    'XDG_DATA_HOME',
    'XDG_CACHE_HOME',
    'SSL_CERT_FILE',
    'SSL_CERT_DIR',
    'NODE_EXTRA_CA_CERTS',
    'ANTHROPIC_API_KEY',
    'OPENAI_API_KEY',
    'GEMINI_API_KEY',
    'GOOGLE_API_KEY',
    'VIRTUAL_ENV',
)


def seat_environment(seat: SeatId) -> dict[str, str]:
    """Build the environment passed to one ACP harness subprocess."""
    env = {key: val for key, val in os.environ.items() if key in _PASSTHROUGH_KEYS or key.startswith('FAKE_ACP_')}
    env.update(
        {
            'GIT_TERMINAL_PROMPT': '0',
            'GIT_AUTHOR_NAME': seat,
            'GIT_AUTHOR_EMAIL': f'{seat}@verifold.local',
            'GIT_COMMITTER_NAME': seat,
            'GIT_COMMITTER_EMAIL': f'{seat}@verifold.local',
        }
    )
    return env


def _seatbelt_escape(path: Path) -> str:
    resolved = str(path.resolve())
    return resolved.replace('\\', '\\\\').replace('"', '\\"')


def wrap_sandbox_command(
    command: Sequence[str],
    *,
    worktree: Path,
    repo_dir: Path,
    enabled: bool = False,
) -> tuple[str, ...]:
    """Wrap `command` in an OS write-confinement sandbox when `enabled=True` and supported."""
    if not enabled:
        return tuple(command)

    if sys.platform == 'darwin' and shutil.which('sandbox-exec') is not None:
        git_meta = repo_dir / '.git' if (repo_dir / '.git').is_dir() else repo_dir
        writable = [
            worktree,
            git_meta,
            Path(tempfile.gettempdir()),
            Path('/private/tmp'),
            Path.home() / '.verifold',
            Path.home() / '.claude',
            Path.home() / '.codex',
            Path.home() / '.gemini',
            Path.home() / '.npm',
            Path.home() / '.cache',
        ]
        subpaths = ' '.join(f'(subpath "{_seatbelt_escape(item)}")' for item in writable)
        profile = f'(version 1)(allow default)(deny file-write*)(allow file-write* (literal "/dev/null") {subpaths})'
        return ('sandbox-exec', '-p', profile, *command)

    return tuple(command)
