from pathlib import Path

import pytest

from verifold.protocol import AgentJoined, LabOpened, Objection, Posted
from verifold.runner import (
    ApplyOptions,
    GitLabError,
    GitWorkspace,
    apply_artifact,
    diff_artifact,
    resolve_target_commit,
    run_git,
)
from verifold.server import LabHub, PostDraft
from verifold.store import RecordFile


async def test_multi_commit_diff_and_safe_apply_guards(tmp_path: Path) -> None:
    project = tmp_path / 'repo'
    project.mkdir()
    await run_git('init', '-b', 'main', cwd=project)
    (project / 'src').mkdir()
    (project / 'src' / 'core.py').write_text('BASE = 1\n', encoding='utf-8')
    (project / 'NOTES.md').write_text('Initial notes\n', encoding='utf-8')
    await run_git('add', 'src/core.py', 'NOTES.md', cwd=project)
    await run_git('commit', '-m', 'Initial commit', cwd=project)

    ws = await GitWorkspace.open_or_init(project)
    seat_wt = await ws.ensure_seat_worktree('claude-1')

    # Seat makes 3 sequential commits (c1 -> c2 -> c3) building a compound feature.
    (seat_wt / 'src' / 'part1.py').write_text('PART1 = 10\n', encoding='utf-8')
    await run_git('add', 'src/part1.py', cwd=seat_wt)
    await run_git('commit', '-m', 'c1: add part1', cwd=seat_wt)

    (seat_wt / 'src' / 'part2.py').write_text('PART2 = 20\n', encoding='utf-8')
    await run_git('add', 'src/part2.py', cwd=seat_wt)
    await run_git('commit', '-m', 'c2: add part2', cwd=seat_wt)

    (seat_wt / 'src' / 'core.py').write_text('BASE = 2\nTOTAL = 30\n', encoding='utf-8')
    await run_git('add', 'src/core.py', cwd=seat_wt)
    await run_git('commit', '-m', 'c3: integrate parts into core', cwd=seat_wt)
    c3_sha = (await run_git('rev-parse', 'HEAD', cwd=seat_wt)).strip()

    with RecordFile(ws.lab_dir / 'record.jsonl') as record:
        hub = LabHub(record, pin_commit=ws.verify_and_pin)
        await hub.commit(lambda _b, seq, at: LabOpened(seq=seq, at=at, question='Multi-commit apply'))
        await hub.commit(
            lambda _b, seq, at: AgentJoined(
                seq=seq, at=at, agent='claude-1', harness='c', model='m', family='anthropic'
            )
        )
        await hub.commit(
            lambda _b, seq, at: AgentJoined(seq=seq, at=at, agent='codex-1', harness='x', model='m', family='openai')
        )
        unpinned = await hub.record_post('claude-1', PostDraft(kind='plan', title='Work', text='No commit'))
        pinned = await hub.record_post(
            'claude-1',
            PostDraft(
                kind='proposal',
                thread=unpinned.post.thread,
                text='3-commit solution',
                commit=c3_sha,
                files=('src/core.py', 'src/part1.py', 'src/part2.py'),
            ),
        )
        prop_id = pinned.post.id
        board = hub.board

        # 1. Cumulative diff includes all 3 commits (part1.py, part2.py, and core.py).
        full_diff = await diff_artifact(ws, board, prop_id)
        assert 'PART1 = 10' in full_diff
        assert 'PART2 = 20' in full_diff
        assert 'TOTAL = 30' in full_diff
        stat_diff = await diff_artifact(ws, board, 'claude-1', stat_only=True)
        assert '3 files changed' in stat_diff

        # Target resolution errors.
        with pytest.raises(GitLabError, match='no pinned Git commit'):
            await resolve_target_commit(ws, board, unpinned.post.id)
        with pytest.raises(GitLabError, match='Unknown post'):
            await resolve_target_commit(ws, board, 'p-999')
        with pytest.raises(GitLabError, match='Cannot resolve target'):
            await resolve_target_commit(ws, board, 'not-a-valid-ref')

        # 2. Disputed post is refused unless allow_disputed=True.
        await hub.commit(
            lambda _b, seq, at: Posted(
                seq=seq,
                at=at,
                post=Objection(
                    id=f'p-{seq}', thread=unpinned.post.thread, author='codex-1', reply_to=prop_id, text='Wait'
                ),
            )
        )
        disputed_board = hub.board

    with pytest.raises(GitLabError, match='standing is disputed'):
        await apply_artifact(ws, disputed_board, prop_id)

    # 3. --branch creates a local branch at c3 without touching working tree.
    branch_msg = await apply_artifact(
        ws, disputed_board, prop_id, ApplyOptions(branch='feat/winner', allow_disputed=True)
    )
    assert 'Created branch feat/winner' in branch_msg
    assert (await run_git('rev-parse', 'feat/winner', cwd=project)).strip() == c3_sha
    assert not (project / 'src' / 'part1.py').exists()

    # 4. Dirty edit in target file `src/core.py` blocks apply with zero mutations!
    (project / 'src' / 'core.py').write_text('LOCAL UNCOMMITTED EDIT\n', encoding='utf-8')
    with pytest.raises(GitLabError, match=r'Refusing to overwrite local changes in: src/core\.py'):
        await apply_artifact(ws, board, prop_id)
    assert not (project / 'src' / 'part1.py').exists()

    # Restore `src/core.py`, dirty an UNRELATED file `NOTES.md`, verify `--check` then full `apply` succeed!
    (project / 'src' / 'core.py').write_text('BASE = 1\n', encoding='utf-8')
    (project / 'NOTES.md').write_text('Unrelated local scratch note\n', encoding='utf-8')

    chk_msg = await apply_artifact(ws, board, prop_id, ApplyOptions(check_only=True))
    assert 'Check passed for 3 file(s)' in chk_msg
    assert not (project / 'src' / 'part1.py').exists()

    applied_msg = await apply_artifact(ws, board, prop_id)
    assert 'Applied 3 file(s)' in applied_msg
    assert (project / 'src' / 'part1.py').read_text(encoding='utf-8') == 'PART1 = 10\n'
    assert (project / 'src' / 'part2.py').read_text(encoding='utf-8') == 'PART2 = 20\n'
    assert (project / 'src' / 'core.py').read_text(encoding='utf-8') == 'BASE = 2\nTOTAL = 30\n'
    assert (project / 'NOTES.md').read_text(encoding='utf-8') == 'Unrelated local scratch note\n'
