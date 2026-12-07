"""Isolated async Git command execution with hooks and network transport disabled."""

import asyncio
import os
import signal
from asyncio.subprocess import DEVNULL, PIPE
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path
from typing import Final

from verifold.runner.errors import GitLabError

__all__ = (
    'GIT_AUTHOR_ENV',
    'run_git',
    'run_git_bytes',
)

_SAFE_GIT_FLAGS: Final = (
    '-c',
    'core.hooksPath=/dev/null',
    '-c',
    'core.fsmonitor=false',
    '-c',
    'protocol.allow=never',
)

GIT_AUTHOR_ENV: Final[dict[str, str]] = {
    'GIT_AUTHOR_NAME': 'Verifold',
    'GIT_AUTHOR_EMAIL': 'verifold@localhost',
    'GIT_COMMITTER_NAME': 'Verifold',
    'GIT_COMMITTER_EMAIL': 'verifold@localhost',
}


def _git_env(extra_env: Mapping[str, str] | None) -> dict[str, str]:
    env = {
        key: value
        for key in ('PATH', 'HOME', 'TMPDIR', 'TEMP', 'TMP', 'LANG', 'LC_ALL', 'SYSTEMROOT')
        if (value := os.environ.get(key)) is not None
    }
    env.update(
        {
            'GIT_TERMINAL_PROMPT': '0',
            'GIT_NO_LAZY_FETCH': '1',
            'GIT_NO_REPLACE_OBJECTS': '1',
            'GIT_CONFIG_NOSYSTEM': '1',
            'GIT_CONFIG_GLOBAL': os.devnull,
            'GIT_ATTR_NOSYSTEM': '1',
            **GIT_AUTHOR_ENV,
        }
    )
    if extra_env is not None:
        env.update(extra_env)
    return env


async def run_git_bytes(
    *args: str,
    cwd: Path,
    extra_env: Mapping[str, str] | None = None,
    stdin_bytes: bytes | None = None,
    timeout: float = 120.0,
) -> bytes:
    """Run `git` with hooks/network off and return raw stdout bytes, raising `GitLabError` on failure."""
    try:
        proc = await asyncio.create_subprocess_exec(
            'git',
            *_SAFE_GIT_FLAGS,
            *args,
            cwd=cwd,
            env=_git_env(extra_env),
            stdin=PIPE if stdin_bytes is not None else DEVNULL,
            stdout=PIPE,
            stderr=PIPE,
            start_new_session=True,
        )
    except OSError as error:
        raise GitLabError(f'Failed to start git {args[0] if args else ""}: {error}') from error

    try:
        async with asyncio.timeout(timeout):
            stdout, stderr = await proc.communicate(stdin_bytes)
    except TimeoutError as error:
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        await proc.wait()
        raise GitLabError(f'git {" ".join(args[:2])} timed out after {timeout:g}s.') from error
    except BaseException:
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        await proc.wait()
        raise

    if proc.returncode != 0:
        detail = stderr.decode('utf-8', errors='replace').strip() or f'exit status {proc.returncode}'
        raise GitLabError(f'git {" ".join(args[:2])} failed: {detail}')
    return stdout


async def run_git(
    *args: str,
    cwd: Path,
    extra_env: Mapping[str, str] | None = None,
    timeout: float = 120.0,
) -> str:
    """Run `git` with hooks/network off and return UTF-8 decoded stdout."""
    raw = await run_git_bytes(*args, cwd=cwd, extra_env=extra_env, timeout=timeout)
    return raw.decode('utf-8', errors='replace')
