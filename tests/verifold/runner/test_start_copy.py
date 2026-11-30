import asyncio
import shutil
import stat
from pathlib import Path

import pytest
from builders import until
from plants import old_folder, stand_in_git

from verifold.runner import reruns, start_copy
from verifold.runner.folders import agent_branch, agent_folder, folder_copy
from verifold.runner.git import GitError, commit_of, git
from verifold.runner.start_copy import START_REF, FolderTooLarge, StartCopy, make_start_copy


async def commit_all(folder: Path, message: str = 'Start') -> None:
    await git('add', '.', cwd=folder)
    await git('-c', 'user.name=T', '-c', 'user.email=t@example.com', 'commit', '--quiet', '-m', message, cwd=folder)


async def nested_repositories(folder: Path) -> None:
    # A repository with a commit, and one without, inside the folder.
    (folder / 'module').mkdir()
    (folder / 'module' / 'inner.txt').write_text('Its own file.')
    await git('init', '--quiet', cwd=folder / 'module')
    await commit_all(folder / 'module')
    (folder / 'empty').mkdir()
    await git('init', '--quiet', cwd=folder / 'empty')


async def a_git_project(path: Path, ignored: str = '*.log\nvendor/\n') -> Path:
    """Make a project with a commit, and with the person's work that no commit holds. `ignored` is its `.gitignore`."""
    path.mkdir()
    (path / '.gitignore').write_text(ignored)
    (path / 'data.csv').write_text('x,y\n1,2\n')
    (path / 'gone.txt').write_text('Deleted before the lab.')
    (path / 'vendor').mkdir()
    (path / 'vendor' / 'kept.js').write_text('Tracked, though the .gitignore names it.')
    # The repository tracks the lab's settings file, which a project may share.
    (path / '.verifold').mkdir()
    (path / '.verifold' / 'settings.json').write_text('{}\n')
    await git('init', '--quiet', '--initial-branch=main', cwd=path)
    await git('add', '.', cwd=path)
    await git('add', '--force', 'vendor/kept.js', '.verifold/settings.json', cwd=path)
    await commit_all(path)
    (path / 'data.csv').write_text('x,y\n1,2\n3,4\n')
    (path / 'staged.txt').write_text('Staged, in no commit.')
    await git('add', 'staged.txt', cwd=path)
    (path / 'notes.md').write_text('Untracked.')
    (path / 'run.log').write_text('Ignored.')
    (path / 'gone.txt').unlink()
    await nested_repositories(path)
    return path


GIT_COPY = {
    '.gitignore': '*.log\nvendor/\n',
    'data.csv': 'x,y\n1,2\n3,4\n',
    'notes.md': 'Untracked.',
    'staged.txt': 'Staged, in no commit.',
    'vendor/kept.js': 'Tracked, though the .gitignore names it.',
}
"""The files of the copy of `a_git_project`, with their text."""


def files_of(folder: Path) -> dict[str, str]:
    """Return the files under a folder with their text, a link as its target, and nothing of Git's own."""
    found: dict[str, str] = {}
    for path in sorted(folder.rglob('*')):
        name = path.relative_to(folder).as_posix()
        if '.git' in path.relative_to(folder).parts or name.startswith('.verifold/'):
            continue
        if path.is_symlink():
            found[name] = f'-> {path.readlink()}'
        elif path.is_file():
            found[name] = path.read_text()
    return found


async def tree_of(copy: StartCopy) -> dict[str, str]:
    """Return the files of the copy's commit with their text, as Git holds them."""
    names = (await git('ls-tree', '-r', '--name-only', copy.commit, cwd=copy.repository)).splitlines()
    return {name: await git('show', f'{copy.commit}:{name}', cwd=copy.repository, strip=False) for name in names}


async def persons_repository(project: Path) -> tuple[object, ...]:
    """Return what the person has in the project: the index file, HEAD, the person's branches, and the files."""
    branches = await git('for-each-ref', '--format=%(refname) %(objectname)', 'refs/heads', cwd=project)
    own = [line for line in branches.splitlines() if not line.startswith('refs/heads/verifold/')]
    index = (project / '.git' / 'index').read_bytes()
    head = await git('symbolic-ref', 'HEAD', cwd=project)
    return index, head, await commit_of(project, 'HEAD'), own, files_of(project)


@pytest.mark.parametrize('ignored', ['*.log\nvendor/\n', '*.log\nvendor/\n.verifold/\n'])
async def test_a_git_project_is_copied_as_it_is_and_the_persons_repository_stays_as_it_was(
    tmp_path: Path, ignored: str
) -> None:
    # The person's `.gitignore` can name the lab's folder too.
    project = await a_git_project(tmp_path / 'project', ignored)
    status = await git('status', '--porcelain', cwd=project)
    before = await persons_repository(project)
    head = await commit_of(project, 'HEAD')

    copy = await make_start_copy(project, project / '.verifold')
    folder = await agent_folder(project, 'ada')

    # The copy holds the tracked files with their changes, the staged file, and the untracked one. It holds no
    # ignored file, no file of the lab's folder, no repository inside the project, and no file that is gone.
    assert await tree_of(copy) == GIT_COPY | {'.gitignore': ignored}
    assert files_of(folder) == GIT_COPY | {'.gitignore': ignored}
    assert (copy.source, copy.repository, copy.is_git_project) == (project.resolve(), project.resolve(), True)
    assert await git('rev-parse', f'{copy.commit}^', cwd=project) == head
    assert await git('rev-parse', START_REF, cwd=project) == copy.commit
    assert await git('branch', '--show-current', cwd=folder) == agent_branch(copy, 'ada')
    assert await git('status', '--porcelain', cwd=folder) == ''
    # The person's working tree, index, HEAD, and branches are as they were, and so is what Git says of them.
    assert await persons_repository(project) == before
    assert await git('status', '--porcelain', cwd=project) == status


@pytest.mark.parametrize('ignores', ['nothing', 'a .gitignore', "the person's own list"])
async def test_a_folder_without_git_is_copied_whole_but_for_what_git_ignores(
    tmp_path: Path, home: Path, ignores: str
) -> None:
    project = tmp_path / 'project'
    (project / 'sub').mkdir(parents=True)
    (project / 'data.csv').write_text('x,y\n')
    (project / 'sub' / 'notes.md').write_text('Notes.')
    (project / 'run.log').write_text('A log.')
    (project / 'link').symlink_to('data.csv')
    (project / 'run.sh').write_text('#!/bin/sh\n')
    (project / 'run.sh').chmod(0o755)
    (project / '.verifold').mkdir()
    (project / '.verifold' / 'record.jsonl').write_text('')
    await nested_repositories(project)
    if ignores == 'a .gitignore':
        (project / '.gitignore').write_text('*.log\n')
    elif ignores == "the person's own list":
        (home / '.config' / 'git').mkdir(parents=True)
        (home / '.config' / 'git' / 'ignore').write_text('*.log\n')

    copy = await make_start_copy(project, project / '.verifold')
    folder = await agent_folder(project, 'ada')

    expected = {
        **({'.gitignore': '*.log\n'} if ignores == 'a .gitignore' else {}),
        'data.csv': 'x,y\n',
        'link': '-> data.csv',
        **({'run.log': 'A log.'} if ignores == 'nothing' else {}),
        'run.sh': '#!/bin/sh\n',
        'sub/notes.md': 'Notes.',
    }
    assert files_of(folder) == expected
    assert stat.S_IMODE((folder / 'run.sh').stat().st_mode) & 0o111
    # The copy is in a repository of Verifold's own in the lab's folder, and the person's folder gets no `.git`.
    own = project.resolve() / '.verifold' / 'project.git'
    assert (copy.repository, copy.is_git_project) == (own, False)
    assert not (project / '.git').exists()
    assert await git('rev-parse', '--path-format=absolute', '--git-common-dir', cwd=folder) == str(own)
    assert await git('branch', '--show-current', cwd=folder) == agent_branch(copy, 'ada')


async def test_a_repository_with_no_commit_is_copied_with_its_files_and_its_head_stays_unborn(tmp_path: Path) -> None:
    project = tmp_path / 'project'
    project.mkdir()
    await git('init', '--quiet', '--initial-branch=main', cwd=project)
    (project / 'staged.txt').write_text('Staged.')
    await git('add', 'staged.txt', cwd=project)
    (project / 'notes.md').write_text('Untracked.')

    copy = await make_start_copy(project, project / '.verifold')
    folder = await agent_folder(project, 'ada')

    assert files_of(folder) == {'notes.md': 'Untracked.', 'staged.txt': 'Staged.'}
    assert copy.is_git_project
    # The copy's commit has no parent, the person's HEAD names no commit still, and Git shows no lab folder.
    assert await git('rev-list', '--parents', '-n', '1', copy.commit, cwd=project) == copy.commit
    assert await commit_of(project, 'HEAD') is None
    assert await git('symbolic-ref', 'HEAD', cwd=project) == 'refs/heads/main'
    assert await git('status', '--porcelain', cwd=project) == 'A  staged.txt\n?? notes.md'


@pytest.mark.parametrize('with_git', [True, False])
async def test_an_agent_that_joins_later_starts_from_the_copy_and_a_resumed_agent_keeps_its_folder(
    tmp_path: Path, *, with_git: bool
) -> None:
    project = await a_git_project(tmp_path / 'project') if with_git else tmp_path / 'project'
    project.mkdir(exist_ok=True)
    (project / 'data.csv').write_text('At the start.')
    copy = await make_start_copy(project, project / '.verifold')
    ada = await agent_folder(project, 'ada')
    (ada / 'work.txt').write_text("Ada's work.")
    # The person goes on working while the lab runs.
    (project / 'data.csv').write_text('Later.')
    (project / 'later.txt').write_text('Later.')

    bo = await agent_folder(project, 'bo')
    again = await agent_folder(project, 'ada')

    assert (bo / 'data.csv').read_text() == 'At the start.'
    assert not (bo / 'later.txt').exists()
    assert (again, (again / 'work.txt').read_text()) == (ada, "Ada's work.")
    assert [await folder_copy(project, agent) for agent in ('ada', 'bo')] == [copy, copy]


async def test_a_new_copy_replaces_the_old_one_and_no_agent_starts_from_a_branch_of_an_earlier_lab(
    tmp_path: Path,
) -> None:
    project = tmp_path / 'project'
    project.mkdir()
    (project / 'data.csv').write_text('The first lab.')
    await git('init', '--quiet', '--initial-branch=main', cwd=project)
    await commit_all(project)
    first = await make_start_copy(project, project / '.verifold')
    await agent_folder(project, 'ada')
    # The person deletes the first lab's folder without Git, so Git still lists its worktrees, and changes the files.
    shutil.rmtree(project / '.verifold')
    (project / 'data.csv').write_text('The second lab.')

    second = await make_start_copy(project, project / '.verifold')
    folder = await agent_folder(project, 'ada')

    assert second.commit != first.commit
    assert (folder / 'data.csv').read_text() == 'The second lab.'
    assert await git('branch', '--show-current', cwd=folder) == agent_branch(second, 'ada')
    # The first lab's branch of ada is the person's to keep or delete.
    assert await commit_of(project, f'refs/heads/{agent_branch(first, "ada")}') == first.commit


@pytest.mark.parametrize('holds', ['the commit of this copy', 'another commit'])
@pytest.mark.parametrize('with_git', [True, False])
async def test_a_start_that_is_cut_at_its_ref_removes_the_lock_that_its_git_left(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, with_git: bool, holds: str
) -> None:
    project = tmp_path / 'project'
    project.mkdir()
    (project / 'data.csv').write_text('x,y\n')
    if with_git:
        await git('init', '--quiet', '--initial-branch=main', cwd=project)
        await commit_all(project)
    first = await make_start_copy(project, project / '.verifold')
    git_dir = project / '.git' if with_git else project / '.verifold' / 'project.git'
    lock = git_dir / 'refs' / 'worktree' / 'verifold' / 'start.lock'
    # A stand-in for Git that is Git itself, but for the command that moves the ref. That one writes its lock
    # with the new commit, as Git does, and then never ends. `commit` is the command's last word.
    written = '$commit' if holds == 'the commit of this copy' else 'f' * 40
    script = (
        'for word in "$@"; do\n'
        '  if [ "$word" = update-ref ]; then\n'
        '    for commit in "$@"; do :; done\n'
        f'    echo "{written}" > "{lock}"\n'
        '    exec sleep 600\n'
        '  fi\n'
        'done\n'
        f'exec "{shutil.which("git")}" "$@"'
    )
    (project / 'data.csv').write_text('x,y\n1,2\n')
    with monkeypatch.context() as patched:
        stand_in_git(tmp_path, script, patched)
        making = asyncio.create_task(make_start_copy(project, project / '.verifold'))
        await until(lambda: lock.exists() and bool(lock.read_text()))

        making.cancel()
        with pytest.raises(asyncio.CancelledError):
            await making

    if holds == 'another commit':
        # That lock is the one of another command that moves the ref at the same time, so it stays.
        assert lock.read_text() == f'{"f" * 40}\n'
    else:
        assert not lock.exists()
        # So the next start moves the ref to its own copy.
        second = await make_start_copy(project, project / '.verifold')
        assert second.commit != first.commit
        assert await start_copy.start_copy(project, project / '.verifold') == second


@pytest.mark.parametrize(('limit', 'value'), [('MAX_COPY_FILES', 4), ('MAX_COPY_BYTES', 60)])
@pytest.mark.parametrize('with_git', [True, False])
async def test_a_project_too_large_for_a_copy_is_refused_with_its_size_before_anything_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, with_git: bool, limit: str, value: int
) -> None:
    project = tmp_path / 'project'
    (project / 'data').mkdir(parents=True)
    for name in ('a.bin', 'b.bin', 'c.bin'):
        (project / 'data' / name).write_text('Twenty bytes of data')
    (project / 'small.txt').write_text('x')
    if with_git:
        await git('init', '--quiet', cwd=project)
    objects = sorted((project / '.git' / 'objects').rglob('*')) if with_git else []
    monkeypatch.setattr(start_copy, limit, value)

    with pytest.raises(FolderTooLarge) as refused:
        await make_start_copy(project, project / '.verifold')

    # The message says how large the files are, what a copy holds, and what keeps a file out of the copy.
    source = project.resolve()
    assert str(refused.value) == (
        f'{source} holds 5 files and folders with 61 bytes in all, without the files that Git ignores. The copy '
        f"that each agent's folder starts from holds at most {start_copy.MAX_COPY_FILES:,} files and folders and "
        f'{"2 GB" if limit == "MAX_COPY_FILES" else "60 bytes"}. A file that a `.gitignore` file in {source} names is not in the copy.'
    )
    # Nothing names a copy, and Git wrote no object.
    assert await start_copy.start_copy(project, project / '.verifold') is None
    if with_git:
        assert sorted((project / '.git' / 'objects').rglob('*')) == objects
    # A `.gitignore` that names the large files keeps them out, and the copy fits.
    (project / '.gitignore').write_text('data/\n')
    copy = await make_start_copy(project, project / '.verifold')
    assert await tree_of(copy) == {'.gitignore': 'data/\n', 'small.txt': 'x'}


def test_the_bound_of_a_copy_is_the_bound_of_a_clean_copy_for_a_rerun() -> None:
    # Each snapshot of an agent's folder holds the copy, and a rerun exports a snapshot within these bounds.
    assert (reruns.MAX_COPY_FILES, reruns.MAX_COPY_BYTES) == (start_copy.MAX_COPY_FILES, start_copy.MAX_COPY_BYTES)


async def test_a_folder_from_before_labs_had_a_copy_has_none_and_an_agent_that_joins_then_gets_one(
    tmp_path: Path,
) -> None:
    project = tmp_path / 'project'
    project.mkdir()
    (project / 'data.csv').write_text('x,y\n')
    # A lab from before such copies gave ada a repository of her own, without the project's files.
    ada = await old_folder(project, 'ada')
    assert await folder_copy(project, 'ada') is None

    bo = await agent_folder(project, 'bo')

    copy = await folder_copy(project, 'bo')
    assert copy is not None
    assert (bo / 'data.csv').read_text() == 'x,y\n'
    # Ada's folder did not start from that copy, so nothing says that it did.
    assert await folder_copy(project, 'ada') is None
    assert not (ada / 'data.csv').exists()


async def test_a_git_that_hangs_on_the_question_of_a_repository_is_no_sign_of_a_folder_without_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / 'project'
    project.mkdir()
    monkeypatch.setattr('verifold.runner.git.GIT_SECONDS', 0.0)

    with pytest.raises(GitError, match='did not end in 0 seconds'):
        await make_start_copy(project, project / '.verifold')

    assert not (project / '.verifold' / 'project.git').exists()
