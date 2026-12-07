from datetime import UTC, datetime
from pathlib import Path

import pytest

from verifold.protocol import AgentJoined, LabOpened, Posted
from verifold.runner import PIN_REF_PREFIX, GitLabError, GitWorkspace, run_git
from verifold.server import CheckDraft, LabHub, PostDraft
from verifold.store import RecordFile, read_events


async def test_git_project_start_snapshot_worktrees_pinning_and_peer_cherry_pick(tmp_path: Path) -> None:
    project = tmp_path / 'project'
    project.mkdir()
    await run_git('init', '-b', 'main', cwd=project)

    (project / '.gitignore').write_text('build/\n', encoding='utf-8')
    (project / 'src').mkdir()
    (project / 'src' / 'base.py').write_text('VALUE = 1\n', encoding='utf-8')
    await run_git('add', '.gitignore', 'src/base.py', cwd=project)
    await run_git('commit', '-m', 'Initial commit', cwd=project)
    user_head = (await run_git('rev-parse', 'HEAD', cwd=project)).strip()

    # Create staged change, unstaged dirty edit, untracked file, and gitignored artifact.
    (project / 'src' / 'staged.py').write_text('STAGED = True\n', encoding='utf-8')
    await run_git('add', 'src/staged.py', cwd=project)
    (project / 'src' / 'base.py').write_text('VALUE = 2\n', encoding='utf-8')
    (project / 'untracked.txt').write_text('scratch note\n', encoding='utf-8')
    (project / 'build').mkdir()
    (project / 'build' / 'ignored.bin').write_bytes(b'ignored')

    status_before = await run_git('status', '--porcelain', cwd=project)
    staged_before = await run_git('diff', '--cached', cwd=project)

    ws = await GitWorkspace.open_or_init(project)
    assert ws.is_git_project is True
    # Reopening preserves the exact start snapshot commit and exclude entry idempotently.
    reopened = await GitWorkspace.open_or_init(project)
    assert reopened.start_commit == ws.start_commit

    # User HEAD, staged index, and `git status` remain completely untouched (.verifold is excluded).
    assert (await run_git('rev-parse', 'HEAD', cwd=project)).strip() == user_head
    assert await run_git('status', '--porcelain', cwd=project) == status_before
    assert await run_git('diff', '--cached', cwd=project) == staged_before

    claude_wt = await ws.ensure_seat_worktree('claude-1')
    assert await ws.ensure_seat_worktree('claude-1') == claude_wt
    codex_wt = await ws.ensure_seat_worktree('codex-1')

    for wt in (claude_wt, codex_wt):
        assert (wt / 'src' / 'base.py').read_text(encoding='utf-8') == 'VALUE = 2\n'
        assert (wt / 'src' / 'staged.py').read_text(encoding='utf-8') == 'STAGED = True\n'
        assert (wt / 'untracked.txt').read_text(encoding='utf-8') == 'scratch note\n'
        assert not (wt / 'build' / 'ignored.bin').exists()
        assert not (wt / '.verifold').exists()

    # Wire GitWorkspace.verify_and_pin into LabHub and verify commit/file enforcement + ref pinning.
    with RecordFile(ws.lab_dir / 'record.jsonl') as record:
        hub = LabHub(record, pin_commit=ws.verify_and_pin)
        await hub.commit(lambda _b, seq, at: LabOpened(seq=seq, at=at, question='Compose peer commits'))
        await hub.commit(
            lambda _b, seq, at: AgentJoined(
                seq=seq, at=at, agent='claude-1', harness='c', model='m', family='anthropic'
            )
        )
        await hub.commit(
            lambda _b, seq, at: AgentJoined(seq=seq, at=at, agent='codex-1', harness='x', model='m', family='openai')
        )

        # Missing commit SHA is rejected before touching record.jsonl.
        with pytest.raises(GitLabError, match='not in the shared Git store'):
            await hub.record_post(
                'claude-1',
                PostDraft(
                    kind='result', title='Solver', text='Uncommitted sha', commit='0' * 40, files=('src/base.py',)
                ),
            )
        assert hub.board.seq == 3

        # claude-1 writes and commits a new module in its isolated worktree.
        (claude_wt / 'src' / 'solver.py').write_text('def solve() -> int:\n    return 42\n', encoding='utf-8')
        await run_git('add', 'src/solver.py', cwd=claude_wt)
        await run_git('commit', '-m', 'Add fast solver', cwd=claude_wt)
        solver_sha = (await run_git('rev-parse', 'HEAD', cwd=claude_wt)).strip()

        # Nonexistent file or directory path in commit is rejected.
        with pytest.raises(GitLabError, match=r'File src/nope\.py does not exist'):
            await hub.record_post(
                'claude-1',
                PostDraft(kind='result', title='Solver', text='Bad file', commit=solver_sha, files=('src/nope.py',)),
            )
        with pytest.raises(GitLabError, match='is a tree, not a file'):
            await hub.record_post(
                'claude-1',
                PostDraft(kind='result', title='Solver', text='Dir path', commit=solver_sha, files=('src',)),
            )

        # Valid commit + file succeeds and creates refs/verifold/pins/p-4.
        posted = await hub.record_post(
            'claude-1',
            PostDraft(kind='result', title='Solver', text='Solver ready', commit=solver_sha, files=('src/solver.py',)),
        )
        pinned_sha = (await run_git('rev-parse', f'{PIN_REF_PREFIX}/{posted.post.id}', cwd=project)).strip()
        assert pinned_sha == solver_sha

    # Even if claude-1 resets its branch and its worktree is removed, codex-1 can cherry-pick the pinned commit!
    await run_git('reset', '--hard', 'HEAD~1', cwd=claude_wt)
    await ws.remove_seat_worktree('claude-1')
    await ws.remove_seat_worktree('claude-1')  # idempotent when already removed

    await run_git('cherry-pick', solver_sha, cwd=codex_wt)
    assert (codex_wt / 'src' / 'solver.py').read_text(encoding='utf-8') == 'def solve() -> int:\n    return 42\n'


async def test_plain_folder_unborn_repo_and_git_command_errors(tmp_path: Path) -> None:
    # 1. Plain directory without Git uses a bare .verifold/project.git and leaves no .git in project_dir.
    plain = tmp_path / 'plain_folder'
    plain.mkdir()
    (plain / 'data.csv').write_text('a,b\n1,2\n', encoding='utf-8')

    ws_plain = await GitWorkspace.open_or_init(plain)
    assert ws_plain.is_git_project is False
    assert not (plain / '.git').exists()
    assert (await GitWorkspace.open_or_init(plain)).start_commit == ws_plain.start_commit

    seat_wt = await ws_plain.ensure_seat_worktree('claude-1')
    assert (seat_wt / 'data.csv').read_text(encoding='utf-8') == 'a,b\n1,2\n'

    # 2. Unborn Git repository (git init with zero commits) snapshots untracked files cleanly.
    unborn = tmp_path / 'unborn_repo'
    unborn.mkdir()
    await run_git('init', cwd=unborn)
    (unborn / 'readme.md').write_text('# Unborn\n', encoding='utf-8')
    ws_unborn = await GitWorkspace.open_or_init(unborn)
    assert ws_unborn.is_git_project is True
    unborn_wt = await ws_unborn.ensure_seat_worktree('codex-1')
    assert (unborn_wt / 'readme.md').read_text(encoding='utf-8') == '# Unborn\n'

    # 3. Nonzero exit code and command timeout raise GitLabError cleanly.
    with pytest.raises(GitLabError, match='failed'):
        await run_git('rev-parse', '--verify', 'refs/does-not-exist', cwd=unborn)

    with pytest.raises(GitLabError, match='timed out'):
        await run_git(
            '-c',
            'alias. stall=!python3 -c "import select; select.select([], [], [], 5)"'.replace('alias. ', 'alias.'),
            'stall',
            cwd=unborn,
            timeout=0.02,
        )


async def test_short_commit_prefix_resolves_to_full_canonical_sha_via_hub(tmp_path: Path) -> None:
    repo = tmp_path / 'short_sha_repo'
    repo.mkdir()
    await run_git('init', '-b', 'main', cwd=repo)
    (repo / 'notes.txt').write_text('hello\n', encoding='utf-8')
    await run_git('add', 'notes.txt', cwd=repo)
    await run_git('commit', '-m', 'init', cwd=repo)
    full_sha = (await run_git('rev-parse', 'HEAD', cwd=repo)).strip()
    short_upper = full_sha[:7].upper()

    ws = await GitWorkspace.open_or_init(repo)
    t0 = datetime(2026, 12, 7, tzinfo=UTC)
    record_path = ws.lab_dir / 'record.jsonl'
    async with RecordFile(record_path) as record:
        hub = LabHub(record, clock=lambda: t0, pin_commit=ws.verify_and_pin)
        await hub.commit(lambda _b, seq, at: LabOpened(seq=seq, at=at, question='Short SHA test'))
        await hub.commit(
            lambda _b, seq, at: AgentJoined(seq=seq, at=at, agent='claude-1', harness='c', model='m', family='a')
        )
        await hub.commit(
            lambda _b, seq, at: AgentJoined(seq=seq, at=at, agent='codex-1', harness='x', model='m', family='o')
        )

        posted = await hub.record_post(
            'claude-1',
            PostDraft(
                kind='result', title='Lead', text='Short prefix commit', commit=short_upper, files=('notes.txt',)
            ),
        )
        assert posted.post.commit == full_sha

        checked = await hub.record_check(
            'codex-1',
            CheckDraft(target=posted.post.id, method='rerun', outcome='holds', text='Verified', commit=full_sha[:8]),
        )
        assert checked.post.commit == full_sha

        with pytest.raises(GitLabError, match='Expected 7 to 64 hex'):
            await ws.verify_and_pin('p-99', 'HEAD')

    persisted = [e for e in read_events(record_path) if isinstance(e, Posted)]
    assert all(e.post.commit == full_sha for e in persisted)
