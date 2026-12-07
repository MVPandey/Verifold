import ast
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import verifold.society as society_pkg
from verifold.protocol import (
    PERSON,
    AgentJoined,
    AgentLeft,
    Check,
    Event,
    LabClosed,
    LabOpened,
    MapUpdated,
    Message,
    NotesUpdated,
    Objection,
    Plan,
    Posted,
    Proposal,
    Result,
    Task,
    TaskClaimed,
)
from verifold.society import (
    MAX_MAP_SECTIONS,
    AdmissionRefused,
    Board,
    Span,
    Step,
    active_fronts,
    active_proposals,
    admit,
    apply,
    author_family,
    fold,
    span,
    standings,
    task_views,
)

T0 = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def _at(minutes: int) -> datetime:
    return T0 + timedelta(minutes=minutes)


@pytest.mark.parametrize(
    ('steps', 'now_min', 'expected'),
    [
        ((), 10, None),
        (((1, _at(20), 'start'),), 10, None),
        (((1, _at(5), 'keep'),), 10, None),
        (((1, _at(5), 'start'),), 20, Span(started=1, since=_at(5), until=_at(35))),
        (
            ((1, _at(5), 'start'), (2, _at(20), 'keep')),
            40,
            Span(started=1, since=_at(5), until=_at(50)),
        ),
        (
            ((1, _at(5), 'start'), (2, _at(40), 'keep')),
            45,
            Span(started=1, since=_at(5), until=_at(35)),
        ),
        (
            ((1, _at(5), 'start'), (2, _at(40), 'start')),
            45,
            Span(started=2, since=_at(40), until=_at(70)),
        ),
        (
            ((1, _at(5), 'start'), (2, _at(15), 'end')),
            20,
            None,
        ),
    ],
)
def test_span_calculates_expiring_and_renewed_leases(
    steps: tuple[Step, ...],
    now_min: int,
    expected: Span | None,
) -> None:
    now = _at(now_min)
    lease = span(steps, now, lease_minutes=30)
    assert lease == expected
    if lease is not None:
        assert lease.stands(now) is (now < lease.until)


def test_standing_precedence_and_inconclusive_checks() -> None:
    events: tuple[Event, ...] = (
        LabOpened(seq=1, at=_at(1), question='Check standing precedence'),
        AgentJoined(seq=2, at=_at(2), agent='claude-1', harness='claude', model='opus', family='anthropic'),
        AgentJoined(seq=3, at=_at(3), agent='claude-2', harness='claude', model='sonnet', family='anthropic'),
        AgentJoined(seq=4, at=_at(4), agent='codex-1', harness='codex', model='gpt', family='openai'),
        Posted(seq=5, at=_at(5), title='Main', post=Result(id='p-5', thread='t-5', author='claude-1', text='R1')),
        Posted(
            seq=6,
            at=_at(6),
            post=Check(
                id='p-6',
                thread='t-5',
                author='codex-1',
                reply_to='p-5',
                method='rerun',
                outcome='inconclusive',
                text='Noisy timer',
            ),
        ),
        Posted(
            seq=7,
            at=_at(7),
            post=Check(
                id='p-7',
                thread='t-5',
                author='claude-2',
                reply_to='p-5',
                method='rerun',
                outcome='holds',
                text='Same-family rerun holds',
            ),
        ),
        Posted(
            seq=8,
            at=_at(8),
            post=Check(
                id='p-8',
                thread='t-5',
                author='codex-1',
                reply_to='p-5',
                method='code_read',
                outcome='holds',
                text='Cross-family code read holds',
            ),
        ),
    )
    board = fold(events)
    assert author_family(board, PERSON) == PERSON
    assert author_family(board, 'ghost-1') == 'ghost-1'
    assert standings(board)['p-5'] == 'checked'

    # Cross-family rerun promotes checked -> upheld.
    board = apply(
        board,
        Posted(
            seq=9,
            at=_at(9),
            post=Check(
                id='p-9',
                thread='t-5',
                author='codex-1',
                reply_to='p-5',
                method='rerun',
                outcome='holds',
                text='Cross-family rerun holds',
            ),
        ),
    )
    assert standings(board)['p-5'] == 'upheld'

    # Failing check from claude-2 overrides upheld -> disputed.
    board = apply(
        board,
        Posted(
            seq=10,
            at=_at(10),
            post=Check(
                id='p-10',
                thread='t-5',
                author='claude-2',
                reply_to='p-5',
                method='rerun',
                outcome='fails',
                text='OOM at batch=64',
            ),
        ),
    )
    assert standings(board)['p-5'] == 'disputed'

    # Author conceding overrides disputed -> conceded.
    board = apply(
        board,
        Posted(
            seq=11,
            at=_at(11),
            post=Message(
                id='p-11',
                thread='t-5',
                author='claude-1',
                reply_to='p-5',
                text='Withdrawing R1',
                concede=True,
            ),
        ),
    )
    assert standings(board)['p-5'] == 'conceded'


def _base_open_board() -> Board:
    return fold(
        (
            LabOpened(seq=1, at=_at(1), question='Base lab', lease_minutes=30),
            AgentJoined(seq=2, at=_at(2), agent='claude-1', harness='claude', model='opus', family='anthropic'),
            AgentJoined(
                seq=3,
                at=_at(3),
                agent='codex-1',
                harness='codex',
                model='gpt',
                family='openai',
                starting_angle='SIMD scan',
            ),
            AgentJoined(seq=4, at=_at(4), agent='claude-2', harness='claude', model='sonnet', family='anthropic'),
            AgentLeft(seq=5, at=_at(5), agent='claude-2', reason='Finished early'),
            Posted(
                seq=6,
                at=_at(6),
                title='Main thread',
                post=Task(id='p-6', thread='t-6', author='claude-1', text='Benchmark SIMD kernel'),
            ),
            Posted(
                seq=7,
                at=_at(7),
                title='Second thread',
                post=Plan(id='p-7', thread='t-7', author='claude-1', text='Test scalar baseline'),
            ),
            TaskClaimed(seq=8, at=_at(8), task='p-6', agent='codex-1'),
            MapUpdated(seq=9, at=_at(9), author='claude-1', section='summary', content='Initial summary', rev=1),
        )
    )


@pytest.mark.parametrize(
    ('bad_event', 'match'),
    [
        (NotesUpdated(seq=99, at=_at(10), agent='claude-1', content='x'), 'Expected seq 10'),
        (NotesUpdated(seq=10, at=_at(1), agent='claude-1', content='x'), 'precedes'),
        (LabOpened(seq=10, at=_at(10), question='Again'), 'Cannot open a lab in state open'),
        (AgentJoined(seq=10, at=_at(10), agent='claude-1', harness='c', model='m', family='f'), 'already exists'),
        (AgentLeft(seq=10, at=_at(10), agent='ghost-1'), 'Unknown seat'),
        (AgentLeft(seq=10, at=_at(10), agent='claude-2'), 'has left'),
        (
            Posted(seq=10, at=_at(10), post=Plan(id='p-6', thread='t-6', author='claude-1', text='Dup post')),
            'Post p-6 already exists',
        ),
        (
            Posted(
                seq=10,
                at=_at(10),
                title='Dup thread',
                post=Plan(id='p-10', thread='t-6', author='claude-1', text='Dup thread'),
            ),
            'Thread t-6 already exists',
        ),
        (
            Posted(seq=10, at=_at(10), post=Plan(id='p-10', thread='t-99', author='claude-1', text='No thread')),
            'Unknown thread t-99',
        ),
        (
            Posted(
                seq=10,
                at=_at(10),
                post=Message(id='p-10', thread='t-6', author='claude-1', reply_to='p-99', text='Missing target'),
            ),
            'Unknown reply_to post p-99',
        ),
        (
            Posted(
                seq=10,
                at=_at(10),
                post=Message(id='p-10', thread='t-7', author='claude-1', reply_to='p-6', text='Wrong thread'),
            ),
            'belongs to thread t-6',
        ),
        (
            Posted(
                seq=10,
                at=_at(10),
                post=Plan(id='p-10', thread='t-6', author='claude-1', builds_on=('p-99',), text='Missing build'),
            ),
            'Unknown builds_on post p-99',
        ),
        (
            Posted(
                seq=10,
                at=_at(10),
                post=Objection(
                    id='p-10', thread='t-6', author='codex-1', reply_to='p-6', text='Bad concede', concede=True
                ),
            ),
            'cannot set concede=True',
        ),
        (
            Posted(
                seq=10,
                at=_at(10),
                post=Message(
                    id='p-10', thread='t-6', author='codex-1', reply_to='p-6', text='Concede peer', concede=True
                ),
            ),
            'replying to your own post',
        ),
        (
            Posted(
                seq=10,
                at=_at(10),
                post=Check(
                    id='p-10',
                    thread='t-6',
                    author='claude-1',
                    reply_to='p-6',
                    method='code_read',
                    outcome='holds',
                    text='Self check',
                ),
            ),
            'on your own post',
        ),
        (TaskClaimed(seq=10, at=_at(10), task='p-7', agent='claude-1'), 'is not a task post'),
        (TaskClaimed(seq=10, at=_at(10), task='p-6', agent='claude-1'), 'is claimed by codex-1'),
        (TaskClaimed(seq=10, at=_at(10), task='p-6', agent='claude-1', released=True), 'does not hold task p-6'),
        (MapUpdated(seq=10, at=_at(10), author='claude-1', section='fresh', content='x', rev=2), 'must start at rev 1'),
        (
            MapUpdated(seq=10, at=_at(10), author='claude-1', section='summary', content='x', rev=1),
            'Expected rev 2, got 1',
        ),
        (LabClosed(seq=10, at=_at(10), by=PERSON, proposal='p-6'), 'is not a proposal post'),
    ],
)
def test_admit_refuses_invalid_live_writes(bad_event: Event, match: str) -> None:
    board = _base_open_board()
    with pytest.raises(AdmissionRefused, match=match):
        admit(board, bad_event)


def test_admit_edge_cases_map_cap_unopened_withdrawn_and_replay_totality() -> None:
    # Writing before LabOpened is refused.
    with pytest.raises(AdmissionRefused, match='unopened'):
        admit(Board(), AgentLeft(seq=1, at=_at(1), agent='claude-1'))

    board = _base_open_board()
    assert [(f.seat, f.headline) for f in active_fronts(board)] == [
        ('claude-1', 'Test scalar baseline'),
        ('codex-1', 'SIMD scan'),
    ]
    assert task_views(Board(), _at(1)) == ()

    # Withdraw task p-6, reject withdrawing a withdrawal, reject double-concede, and reject claiming withdrawn task.
    withdraw_task = Posted(
        seq=10,
        at=_at(10),
        post=Message(id='p-10', thread='t-6', author='claude-1', reply_to='p-6', text='Drop task', concede=True),
    )
    admit(board, withdraw_task)
    board = apply(board, withdraw_task)

    with pytest.raises(AdmissionRefused, match='Cannot withdraw a withdrawal post'):
        admit(
            board,
            Posted(
                seq=11,
                at=_at(11),
                post=Message(
                    id='p-11', thread='t-6', author='claude-1', reply_to='p-10', text='Undo withdraw', concede=True
                ),
            ),
        )
    with pytest.raises(AdmissionRefused, match='already withdrawn'):
        admit(
            board,
            Posted(
                seq=11,
                at=_at(11),
                post=Message(id='p-11', thread='t-6', author='claude-1', reply_to='p-6', text='Again', concede=True),
            ),
        )
    with pytest.raises(AdmissionRefused, match='Task p-6 was withdrawn'):
        admit(board, TaskClaimed(seq=11, at=_at(11), task='p-6', agent='codex-1'))

    # Posting proposal v1, superseding with v2, and withdrawing v2 falls back to standing v1.
    prop_v1 = Posted(
        seq=11,
        at=_at(11),
        post=Proposal(id='p-11', thread='t-6', author='claude-1', text='Proposal v1'),
    )
    prop_v2 = Posted(
        seq=12,
        at=_at(12),
        post=Proposal(id='p-12', thread='t-6', author='claude-1', text='Proposal v2'),
    )
    withdraw_v2 = Posted(
        seq=13,
        at=_at(13),
        post=Message(id='p-13', thread='t-6', author='claude-1', reply_to='p-12', text='Withdraw v2', concede=True),
    )
    board = apply(apply(apply(board, prop_v1), prop_v2), withdraw_v2)
    assert [item.entry.post.id for item in active_proposals(board)] == ['p-11']
    with pytest.raises(AdmissionRefused, match='Proposal p-12 was withdrawn'):
        admit(board, LabClosed(seq=14, at=_at(14), by=PERSON, proposal='p-12'))

    # Fill map to MAX_MAP_SECTIONS and verify section 13 is refused.
    for index in range(len(board.sections), MAX_MAP_SECTIONS):
        sec_event = MapUpdated(
            seq=board.seq + 1,
            at=_at(20 + index),
            author=PERSON,
            section=f'sec-{index}',
            content=f'Section {index}',
            rev=1,
        )
        admit(board, sec_event)
        board = apply(board, sec_event)

    with pytest.raises(AdmissionRefused, match='maximum 12 sections'):
        admit(
            board,
            MapUpdated(seq=board.seq + 1, at=_at(40), author=PERSON, section='sec-extra', content='Overflow', rev=1),
        )

    # Total apply ignores historical orphan AgentLeft/NotesUpdated without raising.
    replayed = apply(board, AgentLeft(seq=board.seq + 1, at=_at(41), agent='ghost-seat'))
    replayed = apply(replayed, NotesUpdated(seq=replayed.seq + 1, at=_at(42), agent='ghost-seat', content='ignored'))
    assert replayed.seat('ghost-seat') is None


def test_default_artifact_post_ranks_upheld_proposals_and_result_fallback() -> None:
    c1 = 'a' * 40
    c2 = 'b' * 40
    c3 = 'c' * 40
    board = _base_open_board()
    assert society_pkg.default_artifact_post(board) is None

    # Standing Result with commit serves as fallback when no Proposal exists.
    board = apply(
        board,
        Posted(
            seq=board.seq + 1,
            at=_at(20),
            post=Result(id='p-20', thread='t-6', author='claude-1', text='Benchmarked baseline', commit=c1),
        ),
    )
    assert society_pkg.default_artifact_post(board) == 'p-20'

    # Open Proposal beats Result, and Upheld Proposal beats newer Open Proposal.
    board = apply(
        board,
        Posted(
            seq=board.seq + 1,
            at=_at(21),
            post=Proposal(id='p-21', thread='t-6', author='claude-1', text='Verified fix', commit=c2),
        ),
    )
    assert society_pkg.default_artifact_post(board) == 'p-21'

    board = apply(
        board,
        Posted(
            seq=board.seq + 1,
            at=_at(22),
            post=Check(
                id='p-22',
                thread='t-6',
                author='codex-1',
                reply_to='p-21',
                method='rerun',
                outcome='holds',
                text='Cross-family rerun passed',
            ),
        ),
    )
    board = apply(
        board,
        Posted(
            seq=board.seq + 1,
            at=_at(23),
            post=Proposal(id='p-23', thread='t-6', author='codex-1', text='Unchecked alternative', commit=c3),
        ),
    )
    assert society_pkg.default_artifact_post(board) == 'p-21'


def test_society_package_is_pure_and_imports_no_adapters() -> None:
    forbidden = (
        'verifold.store',
        'verifold.server',
        'verifold.runner',
        'verifold.harnesses',
        'fcntl',
        'httpx',
        'httpx2',
        'logging',
        'os',
        'pathlib',
        'subprocess',
    )
    society_dir = Path(society_pkg.__file__).parent
    for py_file in society_dir.glob('*.py'):
        source = py_file.read_text(encoding='utf-8')
        assert 'datetime.now' not in source
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(forbidden)
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                assert not node.module.startswith(forbidden)
