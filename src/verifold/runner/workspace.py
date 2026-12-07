"""Shared Git object store, non-destructive start snapshot, seat worktrees, and commit pins."""

import asyncio
import re
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from verifold.protocol.ids import CommitId, PostId, RelativePath, SeatId
from verifold.runner.errors import GitLabError
from verifold.runner.git_cmd import run_git

__all__ = (
    'PIN_REF_PREFIX',
    'START_REF',
    'GitWorkspace',
)

START_REF: Final = 'refs/verifold/start'
PIN_REF_PREFIX: Final = 'refs/verifold/pins'
_HEX_PREFIX_RE: Final = re.compile(r'^[0-9a-f]{7,64}$')


def _ensure_exclude_line(exclude_file: Path, pattern: str) -> None:
    exclude_file.parent.mkdir(parents=True, exist_ok=True)
    existing = exclude_file.read_text(encoding='utf-8') if exclude_file.exists() else ''
    if pattern in existing.splitlines():
        return
    prefix = '' if not existing or existing.endswith('\n') else '\n'
    with exclude_file.open('a', encoding='utf-8') as handle:
        handle.write(f'{prefix}{pattern}\n')


async def _head_commit_or_none(repo_dir: Path) -> str | None:
    try:
        out = await run_git('rev-parse', '--verify', 'HEAD^{commit}', cwd=repo_dir)
    except GitLabError:
        return None
    return out.strip()


async def _snapshot_tree(
    *,
    work_tree: Path,
    git_dir: Path | None,
    parent_commit: str | None,
) -> CommitId:
    with tempfile.TemporaryDirectory(prefix='verifold-index-') as tmp:
        env: dict[str, str] = {'GIT_INDEX_FILE': str(Path(tmp) / 'index')}
        if git_dir is not None:
            env['GIT_DIR'] = str(git_dir)
            env['GIT_WORK_TREE'] = str(work_tree)
        if parent_commit is not None:
            await run_git('read-tree', parent_commit, cwd=work_tree, extra_env=env)
        await run_git('add', '-A', '--', '.', cwd=work_tree, extra_env=env)
        tree_sha = (await run_git('write-tree', cwd=work_tree, extra_env=env)).strip()
        parents = ('-p', parent_commit) if parent_commit is not None else ()
        return (
            await run_git(
                'commit-tree',
                tree_sha,
                *parents,
                '-m',
                'Verifold start snapshot',
                cwd=work_tree,
                extra_env=env,
            )
        ).strip()


@dataclass(frozen=True, slots=True)
class GitWorkspace:
    """Manages one lab's shared Git repository, per-seat worktrees, and pinned commit refs."""

    project_dir: Path
    lab_dir: Path
    repo_dir: Path
    common_dir: Path
    start_commit: CommitId
    is_git_project: bool

    @property
    def work_root(self) -> Path:
        """Return the root working directory corresponding to trees in `repo_dir`."""
        return self.repo_dir if self.is_git_project else self.project_dir

    @classmethod
    async def open_or_init(cls, project_dir: Path, lab_dir: Path | None = None) -> 'GitWorkspace':
        """Create or reopen the lab workspace without modifying the user's index or HEAD."""
        resolved_project = project_dir.resolve()
        raw_lab = lab_dir if lab_dir is not None else resolved_project / '.verifold'
        if raw_lab.is_symlink():
            raise GitLabError(f'Refusing to use symlinked lab directory {raw_lab}.')
        resolved_lab = raw_lab.resolve()
        resolved_lab.mkdir(parents=True, exist_ok=True)

        try:
            probe = await run_git('rev-parse', '--show-toplevel', '--git-common-dir', cwd=resolved_project)
            raw_lines = probe.splitlines()
            git_root = Path(raw_lines[0]).resolve()
            common_dir = (resolved_project / raw_lines[1]).resolve()
            is_git = True
        except GitLabError:
            git_root = resolved_project
            common_dir = resolved_lab / 'project.git'
            is_git = False

        rel_lab = resolved_lab.relative_to(git_root).as_posix() if resolved_lab.is_relative_to(git_root) else ''
        if not is_git and not (common_dir / 'HEAD').exists():
            await run_git('init', '--bare', str(common_dir), cwd=resolved_lab)
        if rel_lab:
            await asyncio.to_thread(_ensure_exclude_line, common_dir / 'info' / 'exclude', f'/{rel_lab}/')

        repo_dir = git_root if is_git else common_dir
        existing_start = await _existing_ref(repo_dir, START_REF)
        if existing_start is None:
            head = await _head_commit_or_none(repo_dir) if is_git else None
            start_sha = await _snapshot_tree(
                work_tree=git_root,
                git_dir=None if is_git else repo_dir,
                parent_commit=head,
            )
            await run_git('update-ref', START_REF, start_sha, cwd=repo_dir)
        else:
            start_sha = existing_start

        return cls(
            project_dir=resolved_project,
            lab_dir=resolved_lab,
            repo_dir=repo_dir,
            common_dir=common_dir,
            start_commit=start_sha,
            is_git_project=is_git,
        )

    async def ensure_seat_worktree(self, seat: SeatId) -> Path:
        """Return `seat`'s isolated worktree path, creating it on branch `verifold/<seat>` if absent."""
        seat_dir = self.lab_dir / 'seats' / seat
        if (seat_dir / '.git').exists():
            return seat_dir
        seat_dir.parent.mkdir(parents=True, exist_ok=True)
        await run_git('worktree', 'prune', cwd=self.repo_dir)
        await run_git(
            'worktree', 'add', '--force', '-B', f'verifold/{seat}', str(seat_dir), START_REF, cwd=self.repo_dir
        )
        return seat_dir

    async def remove_seat_worktree(self, seat: SeatId) -> None:
        """Remove `seat`'s worktree checkout while keeping its branch and commits in `repo_dir`."""
        seat_dir = self.lab_dir / 'seats' / seat
        if not seat_dir.exists():
            return
        await run_git('worktree', 'remove', '--force', str(seat_dir), cwd=self.repo_dir)

    async def verify_and_pin(
        self,
        post_id: PostId,
        commit: str,
        files: Sequence[RelativePath] = (),
    ) -> CommitId:
        """Resolve `commit` (`7..64` hex), verify each path in `files` is a blob, and pin `refs/verifold/pins/<post_id>`."""
        clean = commit.strip().lower()
        if not _HEX_PREFIX_RE.match(clean):
            raise GitLabError(f'Invalid commit hash {commit!r}. Expected 7 to 64 hex characters.')
        try:
            resolved = (await run_git('rev-parse', '--verify', f'{clean}^{{commit}}', cwd=self.repo_dir)).strip()
        except GitLabError as error:
            raise GitLabError(f'Commit {clean[:12]} is not in the shared Git store. Run git commit first.') from error

        for rel_path in files:
            try:
                obj_type = (await run_git('cat-file', '-t', f'{resolved}:{rel_path}', cwd=self.repo_dir)).strip()
            except GitLabError as error:
                raise GitLabError(f'File {rel_path} does not exist in commit {resolved[:12]}.') from error
            if obj_type != 'blob':
                raise GitLabError(f'Path {rel_path} in commit {resolved[:12]} is a {obj_type}, not a file.')

        await run_git('update-ref', f'{PIN_REF_PREFIX}/{post_id}', resolved, cwd=self.repo_dir)
        return resolved


async def _existing_ref(repo_dir: Path, ref_name: str) -> CommitId | None:
    try:
        out = await run_git('rev-parse', '--verify', f'{ref_name}^{{commit}}', cwd=repo_dir)
    except GitLabError:
        return None
    return out.strip()
