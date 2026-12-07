"""Inspecting (`diff`) and safely landing (`apply`) cumulative seat commits."""

import re
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from verifold.protocol.ids import CommitId
from verifold.runner.errors import GitLabError
from verifold.runner.git_cmd import run_git, run_git_bytes
from verifold.runner.workspace import START_REF, GitWorkspace
from verifold.society import Board, is_standing, standings

__all__ = (
    'ApplyOptions',
    'apply_artifact',
    'diff_artifact',
    'resolve_target_commit',
)

_POST_ID_RE = re.compile(r'^p-[1-9][0-9]*$')
_SAFE_SEAT_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{0,62}$')
_PORCELAIN_HEADER: Final = 3


@dataclass(frozen=True, slots=True)
class ApplyOptions:
    """Options controlling `apply_artifact`."""

    branch: str | None = None
    check_only: bool = False
    allow_disputed: bool = False
    paths: tuple[str, ...] = ()


async def resolve_target_commit(
    workspace: GitWorkspace,
    board: Board,
    target: str,
    *,
    require_standing: bool = False,
) -> CommitId:
    """Resolve a `PostId`, `SeatId`, or commit SHA to a verified commit in `workspace.repo_dir`."""
    if _POST_ID_RE.match(target):
        entry = board.post_entry(target)
        if entry is None:
            raise GitLabError(f'Unknown post {target}.')
        if entry.post.commit is None:
            raise GitLabError(f'Post {target} has no pinned Git commit.')
        if require_standing:
            st = standings(board)[entry.post.id]
            if not is_standing(st):
                raise GitLabError(
                    f'Refusing to apply {target} because its standing is {st}. Pass --allow-disputed to override.'
                )
        return entry.post.commit

    if _SAFE_SEAT_RE.match(target) and target != 'person':
        try:
            return (
                await run_git(
                    'rev-parse', '--verify', f'refs/heads/verifold/{target}^{{commit}}', cwd=workspace.repo_dir
                )
            ).strip()
        except GitLabError:
            seat_wt = workspace.lab_dir / 'seats' / target
            if board.seat(target) is not None and (seat_wt / '.git').exists():
                return (await run_git('rev-parse', 'HEAD', cwd=seat_wt)).strip()

    try:
        return (await run_git('rev-parse', '--verify', f'{target}^{{commit}}', cwd=workspace.repo_dir)).strip()
    except GitLabError as error:
        raise GitLabError(f'Cannot resolve target {target!r} as a post ID, seat, or commit.') from error


async def _base_commit(workspace: GitWorkspace, commit: CommitId) -> str:
    try:
        return (await run_git('rev-parse', '--verify', f'{START_REF}^{{commit}}', cwd=workspace.repo_dir)).strip()
    except GitLabError:
        return (await run_git('merge-base', 'HEAD', commit, cwd=workspace.repo_dir)).strip()


async def diff_artifact(
    workspace: GitWorkspace,
    board: Board,
    target: str,
    *,
    stat_only: bool = False,
    paths: Sequence[str] = (),
) -> str:
    """Return the cumulative Git diff from `START_REF` to `target`."""
    commit = await resolve_target_commit(workspace, board, target)
    base = await _base_commit(workspace, commit)
    flags = ('--stat',) if stat_only else ()
    tail = ('--', *paths) if paths else ()
    return await run_git('diff', *flags, base, commit, *tail, cwd=workspace.repo_dir)


def _parse_porcelain_z(status_out: str) -> list[str]:
    tokens = status_out.split('\x00')
    dirty: list[str] = []
    idx = 0
    while idx < len(tokens):
        entry = tokens[idx]
        idx += 1
        if len(entry) <= _PORCELAIN_HEADER:
            continue
        dirty.append(entry[_PORCELAIN_HEADER:])
        if entry[0] in {'R', 'C'} or entry[1] in {'R', 'C'}:
            if idx < len(tokens) and tokens[idx]:
                dirty.append(tokens[idx])
            idx += 1
    return dirty


async def _ensure_clean_paths(workspace: GitWorkspace, base: str, affected: Sequence[str]) -> None:
    if not affected:
        return
    if workspace.is_git_project:
        status_out = await run_git('status', '--porcelain=v1', '-z', '--', *affected, cwd=workspace.work_root)
        dirty = _parse_porcelain_z(status_out)
    else:
        with tempfile.TemporaryDirectory(prefix='verifold-clean-') as tmp:
            env = {
                'GIT_INDEX_FILE': str(Path(tmp) / 'index'),
                'GIT_DIR': str(workspace.repo_dir),
                'GIT_WORK_TREE': str(workspace.work_root),
            }
            await run_git('read-tree', base, cwd=workspace.work_root, extra_env=env)
            changed = await run_git(
                'diff', '--name-only', '-z', '--', *affected, cwd=workspace.work_root, extra_env=env
            )
            untracked = await run_git(
                'ls-files',
                '--others',
                '--exclude-standard',
                '-z',
                '--',
                *affected,
                cwd=workspace.work_root,
                extra_env=env,
            )
            dirty = [p for p in (*changed.split('\x00'), *untracked.split('\x00')) if p]
    if dirty:
        joined = ', '.join(dirty[:8])
        raise GitLabError(f'Refusing to overwrite local changes in: {joined}. Commit or stash them first.')


async def apply_artifact(
    workspace: GitWorkspace,
    board: Board,
    target: str,
    options: ApplyOptions | None = None,
) -> str:
    """Safely land `target` onto a new `--branch` or into `workspace.work_root`."""
    opts = options or ApplyOptions()
    commit = await resolve_target_commit(workspace, board, target, require_standing=not opts.allow_disputed)

    if opts.branch is not None:
        if not workspace.is_git_project:
            raise GitLabError('--branch requires a Git repository in the project directory.')
        await run_git('branch', opts.branch, commit, cwd=workspace.repo_dir)
        return f'Created branch {opts.branch} at {commit[:12]}.'

    base = await _base_commit(workspace, commit)
    tail = ('--', *opts.paths) if opts.paths else ()
    names_raw = await run_git('diff', '--name-only', '-z', base, commit, *tail, cwd=workspace.repo_dir)
    affected = [name for name in names_raw.split('\x00') if name]
    if not affected:
        return f'No file changes between {base[:12]} and {commit[:12]}.'

    await _ensure_clean_paths(workspace, base, affected)
    patch_bytes = await run_git_bytes('diff', '--binary', '--full-index', base, commit, *tail, cwd=workspace.repo_dir)
    apply_env = (
        None
        if workspace.is_git_project
        else {'GIT_DIR': str(workspace.repo_dir), 'GIT_WORK_TREE': str(workspace.work_root)}
    )
    await run_git_bytes('apply', '--check', '-', cwd=workspace.work_root, extra_env=apply_env, stdin_bytes=patch_bytes)
    if opts.check_only:
        return f'Check passed for {len(affected)} file(s) from {commit[:12]}.'
    await run_git_bytes('apply', '-', cwd=workspace.work_root, extra_env=apply_env, stdin_bytes=patch_bytes)
    return f'Applied {len(affected)} file(s) from {commit[:12]}: {", ".join(affected[:6])}.'
