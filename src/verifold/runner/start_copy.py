"""
The copy of the project's files that each agent's folder of a lab starts from.

Verifold makes the copy once, when a lab starts, and every agent of the lab gets it, also an agent that joins later.
The copy holds the project's files as Git sees them at that moment. In a Git project, those are the files that Git
tracks, with the changes that no commit holds, and the files that Git does not track. In a folder without Git, they
are all of its files. Files that Git ignores are not in the copy, and neither are the lab's folder and the files of
a repository inside the project. The copy is a commit, and each agent's folder is a worktree at that commit.

In a Git project, the commit is in the project's repository, and its parent is the commit that the project has
checked out, when it has one. Git makes it with an index of Verifold's own, which starts as a copy of the project's
index. So the project's working tree, its index, its HEAD, and its branches stay as they are. The commands read the
person's and the repository's Git configuration, so that the person's own clean filters, such as Git LFS, run as
they do for the person's own `git add`. In a folder without Git, the commit is in a bare repository of Verifold's
own in the lab's folder, `project.git`, and Verifold makes no `.git` in the person's folder. Every Git command runs
with hooks and the file watcher off, and fetches no object that a repository lacks.

The ref `START_REF` names the commit. It is a ref of the worktree that holds the project, so two labs in two
worktrees of one repository each keep their own copy.
"""

import asyncio
import os
import shutil
import tempfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Final

from verifold.protocol.ids import CommitId
from verifold.runner.git import AUTHOR, GitCut, GitError, commit_of, git, unlock

START_REF: Final = 'refs/worktree/verifold/start'
"""
The ref that names the lab's copy. Git keeps a ref under `refs/worktree/` for one worktree alone, and the agents'
worktrees do not see it. `git status` and `git branch` do not show it.
"""

PROJECT_REPOSITORY: Final = 'project.git'
"""The bare repository in the lab's folder that holds the copy of a folder without Git, and the agents' branches."""

MAX_COPY_FILES: Final = 50_000
"""The most files and folders of a copy that Verifold makes: of the project at a lab's start, and for a rerun."""

MAX_COPY_BYTES: Final = 2 * 1024**3
"""The most bytes of the files of such a copy."""

ADD_SECONDS: Final = 1800.0
"""How long `git add` of the project's files may run. It runs the person's own clean filters, which take long."""

MESSAGE: Final = "Verifold: the project's files at the start of the lab, without the files that Git ignores"
"""The message of the copy's commit."""

_NO_FETCH: Final[Mapping[str, str]] = MappingProxyType({'GIT_NO_LAZY_FETCH': '1'})


class FolderTooLarge(GitError):
    """The project holds more files or more bytes than a copy holds."""


@dataclass(frozen=True, slots=True)
class StartCopy:
    """The copy of the project's files that the agents' folders of a lab start from."""

    source: Path
    """The folder that Verifold copied: the top of the project's Git repository, or the project's folder."""
    repository: Path
    """Where Git runs for the agents' worktrees: `source` in a Git project, and else Verifold's bare repository."""
    lab: Path
    """The lab's folder, which the copy leaves out."""
    commit: CommitId
    """The commit that holds the copy."""
    made_at: datetime
    """When Verifold made the copy: the time of its commit, to the second."""

    @property
    def is_git_project(self) -> bool:
        """Return whether the project is in a Git repository of the person's, which then holds the copy."""
        return self.repository == self.source


async def make_start_copy(project: Path, lab: Path) -> StartCopy:
    """
    Copy the files of `project` as they are now, and return the copy. The lab's folder `lab` is not in it.

    The new copy replaces the copy that the project had before. Verifold checks the size of the files before it
    writes anything, so a folder that is too large leaves no object in a repository. When the command that moves
    `START_REF` to the new copy is cut, at its time limit, because the caller was cancelled, or by a signal, the lock
    that Git left at the ref goes, so that it stops no later start.

    Raises:
        FolderTooLarge: The files and folders of the copy would be more than `MAX_COPY_FILES`, or their bytes more
            than `MAX_COPY_BYTES`. The message says how large they are.
        GitError: Git failed, or it did not end in time.
        OSError: Verifold could not make its folder for the index in the lab's folder.

    """
    await asyncio.to_thread(lab.mkdir, parents=True, exist_ok=True)
    top = await _top(project)
    source = top or project.resolve()
    repository = top or await _project_repository(lab)
    where = () if top else (f'--git-dir={repository}', f'--work-tree={source}')
    # The lab's folder by its own name, also when it is a link, because that name is what Git finds in the folder.
    relative_lab = (lab.parent.resolve() / lab.name).relative_to(source).as_posix()
    files, nested = await _listed(where, source, relative_lab)
    entries, size = await asyncio.to_thread(_measured, source, files)
    if entries > MAX_COPY_FILES or size > MAX_COPY_BYTES:
        raise FolderTooLarge(
            f'{source} holds {entries:,} files and folders with {_shown(size)} in all, without the files that Git '
            f"ignores. The copy that each agent's folder starts from holds at most {MAX_COPY_FILES:,} files and "
            f'folders and {_shown(MAX_COPY_BYTES)}. A file that a `.gitignore` file in {source} names is not in the '
            'copy.'
        )
    with tempfile.TemporaryDirectory(dir=lab, prefix='start-') as temporary:
        index, specs = Path(temporary) / 'index', Path(temporary) / 'pathspecs'
        env = {**_NO_FETCH, 'GIT_INDEX_FILE': str(index)}
        # A split index would write a shared part of Verifold's index into the project's repository.
        options = (*where, '-c', 'core.splitIndex=false')
        if top:
            await _copy_index(top, index)
            # A repository can track the settings file in the lab's folder.
            await git(
                *options,
                'rm',
                '--cached',
                '-r',
                '--quiet',
                '--ignore-unmatch',
                '--sparse',
                '--',
                f':(top,literal){relative_lab}',
                cwd=source,
                env=env,
            )
        # A repository inside the folder that has no commit makes `git add` fail, so the copy names each one. Git
        # also refuses to add with a pathspec that names a folder that it ignores, and it adds nothing there anyway.
        lab_spec = () if await _is_ignored(where, source, relative_lab) else (relative_lab,)
        excluded = (f':(top,exclude,literal){name}' for name in (*lab_spec, *nested))
        await asyncio.to_thread(specs.write_bytes, b'\0'.join(os.fsencode(spec) for spec in (':/', *excluded)))
        await git(
            *options,
            'add',
            '--all',
            '--sparse',
            f'--pathspec-from-file={specs}',
            '--pathspec-file-nul',
            cwd=source,
            env=env,
            seconds=ADD_SECONDS,
        )
        tree = await git(*options, 'write-tree', cwd=source, env=env)
    head = await commit_of(source, 'HEAD') if top else None
    parent = ('-p', head) if head else ()
    commit = await git(
        *where, 'commit-tree', '--no-gpg-sign', tree, *parent, '-m', MESSAGE, cwd=source, env={**_NO_FETCH, **AUTHOR}
    )
    # The ref is the worktree's own, so its lock is in the Git directory of the worktree that holds the project.
    lock = await git(*where, 'rev-parse', '--path-format=absolute', '--git-path', f'{START_REF}.lock', cwd=source)
    try:
        await git(*where, 'update-ref', START_REF, commit, cwd=source)
    except (GitCut, asyncio.CancelledError):
        # With Git's lock left at the ref, no later start could move the ref. The thread removes it also when the
        # caller cancels this call again.
        await asyncio.to_thread(unlock, Path(lock), commit)
        raise
    return await _copy(source, repository, lab, commit)


async def start_copy(project: Path, lab: Path) -> StartCopy | None:
    """Return the copy of the project's files that a lab started from, or `None` when the project has none."""
    top = await _top(project)
    repository = top or lab / PROJECT_REPOSITORY
    if top is None and not await asyncio.to_thread(repository.is_dir):
        return None
    commit = await commit_of(repository, f'{START_REF}^{{commit}}')
    return None if commit is None else await _copy(top or project.resolve(), repository, lab, commit)


async def _copy(source: Path, repository: Path, lab: Path, commit: CommitId) -> StartCopy:
    # The copy's time is its commit's.
    seconds = await git('show', '--no-patch', '--format=%ct', commit, cwd=repository)
    return StartCopy(
        source=source,
        repository=repository,
        lab=lab,
        commit=commit,
        made_at=datetime.fromtimestamp(int(seconds), UTC),
    )


async def _listed(where: tuple[str, ...], source: Path, relative_lab: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """
    Return the files of the copy, and the repositories inside `source`, by their paths in `source`.

    The files are those that Git tracks, also the ones that are gone from the folder, and those that Git does not
    track and does not ignore. `relative_lab` is the lab's folder, which neither list holds.
    """
    listed = await git(
        *where,
        'ls-files',
        '-z',
        '--cached',
        '--others',
        '--exclude-standard',
        '--',
        ':/',
        f':(top,exclude,literal){relative_lab}',
        cwd=source,
        env=_NO_FETCH,
        strip=False,
    )
    names = tuple(dict.fromkeys(name for name in listed.split('\0') if name))
    # Git lists a repository inside the folder with a slash at the end, and does not look into it.
    files = tuple(name for name in names if not name.endswith('/'))
    return files, tuple(name.removesuffix('/') for name in names if name.endswith('/'))


async def _is_ignored(where: tuple[str, ...], source: Path, relative_lab: str) -> bool:
    """
    Return whether Git ignores the lab's folder in `source`, by a `.gitignore` file or by an exclude list.

    Raises:
        GitCut: Git did not end by itself. That says nothing about the folder.

    """
    try:
        await git(*where, 'check-ignore', '--quiet', '--no-index', '--', f'{relative_lab}/', cwd=source, env=_NO_FETCH)
    except GitCut:
        raise
    except GitError:
        return False
    return True


async def _top(project: Path) -> Path | None:
    """
    Return the top of the Git repository that holds the project, or `None` when no repository holds it.

    Raises:
        GitCut: Git did not end by itself. That says nothing about a repository.

    """
    try:
        return Path(await git('rev-parse', '--show-toplevel', cwd=project))
    except GitCut:
        raise
    except GitError:
        return None


async def _project_repository(lab: Path) -> Path:
    # The bare repository of Verifold's own for a folder without Git. Git keeps what a repository there holds.
    repository = lab / PROJECT_REPOSITORY
    await git('init', '--bare', '--quiet', str(repository), cwd=lab)
    return repository


async def _copy_index(top: Path, index: Path) -> None:
    # Verifold's index starts as the project's, with its times, so Git reads again only the files that changed.
    persons = Path(await git('rev-parse', '--path-format=absolute', '--git-path', 'index', cwd=top))
    await asyncio.to_thread(_copy_file, persons, index)


def _copy_file(source: Path, target: Path) -> None:
    # A repository without an index, as a new one, has nothing to copy, and Git takes the missing index as empty.
    if source.is_file():
        shutil.copy2(source, target)


def _measured(source: Path, names: Iterable[str]) -> tuple[int, int]:
    """
    Return how many files and folders the copy holds, and the bytes of its files, as they are on disk.

    A file that Git tracks and that is gone from the folder counts as nothing, because the copy does not hold it.
    """
    files = folders = size = 0
    seen: set[str] = set()
    for name in names:
        try:
            found = (source / name).lstat()
        except OSError:
            continue
        files += 1
        size += found.st_size
        for parent in PurePosixPath(name).parents:
            text = str(parent)
            if text == '.' or text in seen:
                break
            seen.add(text)
            folders += 1
    return files + folders, size


def _shown(size: int) -> str:
    # A size as the person reads it: in GB or in MB with at most two decimals, and below 1 MB in bytes.
    if size < 1024**2:
        return f'{size:,} bytes'
    unit, scale = ('GB', 1024**3) if size >= 1024**3 else ('MB', 1024**2)
    return f'{f"{size / scale:.2f}".rstrip("0").rstrip(".")} {unit}'
