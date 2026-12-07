"""Inspecting (`diff`) and safely landing (`apply`) cumulative seat commits."""

import re
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from verifold.protocol.ids import CommitId
from verifold.runner.errors import GitLabError
from verifold.runner.git_cmd import run_git
from verifold.runner.workspace import START_REF, GitWorkspace
from verifold.society import Board, is_standing, standings

__all__ = (
    'ApplyOptions',
    'apply_artifact',
    'diff_artifact',
    'resolve_target_commit',
)

_POST_ID_RE = re.compile(r'^p-[1-9][0-9]*$')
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

    seat_wt = workspace.lab_dir / 'seats' / target
    if (seat_wt / '.git').exists():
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


async def _ensure_clean_paths(project_dir: Path, affected: Sequence[str]) -> None:
    if not affected:
        return
    status_out = await run_git('status', '--porcelain=v1', '-z', '--', *affected, cwd=project_dir)
    dirty = [entry[_PORCELAIN_HEADER:] for entry in status_out.split('\x00') if len(entry) > _PORCELAIN_HEADER]
    if dirty:
        joined = ', '.join(dirty[:8])
        raise GitLabError(f'Refusing to overwrite local changes in: {joined}. Commit or stash them first.')


async def apply_artifact(
    workspace: GitWorkspace,
    board: Board,
    target: str,
    options: ApplyOptions | None = None,
) -> str:
    """Safely land `target` onto a new `--branch` or into `workspace.project_dir`."""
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

    if workspace.is_git_project:
        await _ensure_clean_paths(workspace.project_dir, affected)

    patch_text = await run_git('diff', '--binary', '--full-index', base, commit, *tail, cwd=workspace.repo_dir)
    with tempfile.NamedTemporaryFile('w', suffix='.patch', encoding='utf-8', delete=True) as patch_file:
        patch_file.write(patch_text)
        patch_file.flush()
        patch_arg = patch_file.name
        await run_git('apply', '--check', patch_arg, cwd=workspace.project_dir)
        if opts.check_only:
            return f'Check passed for {len(affected)} file(s) from {commit[:12]}.'
        await run_git('apply', patch_arg, cwd=workspace.project_dir)

    return f'Applied {len(affected)} file(s) from {commit[:12]}: {", ".join(affected[:6])}.'
