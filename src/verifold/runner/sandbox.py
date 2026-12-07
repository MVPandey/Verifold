"""Clean seat environment variables and OS write-confinement wrapper."""

import os
import shutil
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from verifold.protocol.ids import SeatId
from verifold.runner.errors import RunnerError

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
    env = {key: val for key, val in os.environ.items() if key in _PASSTHROUGH_KEYS}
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
    common_dir: Path,
    enabled: bool = False,
) -> tuple[str, ...]:
    """Wrap `command` in an OS write-confinement sandbox when `enabled=True`."""
    if not enabled:
        return tuple(command)

    if sys.platform == 'darwin' and shutil.which('sandbox-exec') is not None:
        home = Path.home()
        writable = [
            worktree,
            common_dir,
            Path(tempfile.gettempdir()),
            Path('/private/tmp'),
            home / '.verifold',
            home / '.claude',
            home / '.codex',
            home / '.gemini',
            home / '.npm',
            home / '.cache',
        ]
        subpaths = ' '.join(f'(subpath "{_seatbelt_escape(item)}")' for item in writable)
        hooks_path = _seatbelt_escape(common_dir / 'hooks')
        config_path = _seatbelt_escape(common_dir / 'config')
        profile = (
            f'(version 1)(allow default)(deny file-write*)'
            f'(allow file-write* (literal "/dev/null") {subpaths})'
            f'(deny file-write* (subpath "{hooks_path}") (literal "{config_path}"))'
        )
        return ('sandbox-exec', '-p', profile, *command)

    raise RunnerError(f'OS write sandbox is not available on {sys.platform}. Omit --sandbox or run inside a container.')
