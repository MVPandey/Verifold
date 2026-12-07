from datetime import UTC, datetime, timedelta

import pytest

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
    RuledOut,
    Task,
    TaskClaimed,
)
from verifold.society import (
    AdmissionRefused,
    Board,
    active_fronts,
    active_proposals,
    admit,
    apply,
    fold,
    obstacle_views,
    standings,
    task_views,
)

START = datetime(2026, 12, 6, 15, 0, tzinfo=UTC)
SHA_PREEL = 'a' * 40
SHA_HYBRID = 'b' * 40
SHA_CHECK = 'c' * 40


def _at(minutes: int) -> datetime:
    return START + timedelta(minutes=minutes)


def _commit(board: Board, history: list[Event], event: Event) -> Board:
    admit(board, event)
    history.append(event)
    return apply(board, event)


def test_four_seat_two_family_collaborative_society_lifecycle() -> None:
    board = Board()
    history: list[Event] = []
    snapshots: list[Board] = []

    # 1. Open lab and seat 4 agents across 2 model families (anthropic + openai).
    for event in (
        LabOpened(seq=1, at=_at(1), question='Minimize tail latency of lock-free ring buffer.', lease_minutes=20),
        AgentJoined(
            seq=2,
            at=_at(2),
            agent='claude-1',
            harness='claude-code',
            model='opus',
            family='anthropic',
            starting_angle='Cache-line padded head/tail pointers',
            is_steward=True,
        ),
        AgentJoined(
            seq=3,
            at=_at(3),
            agent='claude-2',
            harness='claude-code',
            model='sonnet',
            family='anthropic',
        ),
        AgentJoined(
            seq=4,
            at=_at(4),
            agent='codex-1',
            harness='codex',
            model='gpt',
            family='openai',
            starting_angle='Batch-amortized shadow indices',
        ),
        AgentJoined(
            seq=5,
            at=_at(5),
            agent='codex-2',
            harness='codex',
            model='gpt',
            family='openai',
            starting_angle='Adaptive backoff under burst contention',
        ),
    ):
        board = _commit(board, history, event)
        snapshots.append(board)

    assert [(f.seat, f.headline) for f in active_fronts(board)] == [
        ('claude-1', 'Cache-line padded head/tail pointers'),
        ('claude-2', '(no plan posted yet)'),
        ('codex-1', 'Batch-amortized shadow indices'),
        ('codex-2', 'Adaptive backoff under burst contention'),
    ]

    # 2. Concurrent MapUpdated to DIFFERENT sections both succeed; stale rev on same section fails.
    board = _commit(
        board,
        history,
        MapUpdated(seq=6, at=_at(6), author='claude-1', section='design', content='64B aligned slots.', rev=1),
    )
    board = _commit(
        board,
        history,
        MapUpdated(seq=7, at=_at(7), author='codex-1', section='benchmarks', content='p99 baseline: 410ns.', rev=1),
    )
    with pytest.raises(AdmissionRefused, match='Section design is at rev 1'):
        admit(
            board,
            MapUpdated(seq=8, at=_at(8), author='codex-2', section='design', content='Stale overwrite', rev=1),
        )
    board = _commit(
        board,
        history,
        MapUpdated(seq=8, at=_at(8), author='codex-2', section='design', content='64B slots + shadow index.', rev=2),
    )
    design = board.section('design')
    benchmarks = board.section('benchmarks')
    assert design is not None
    assert (design.rev, design.content) == (2, '64B slots + shadow index.')
    assert benchmarks is not None
    assert (benchmarks.rev, benchmarks.content) == (1, 'p99 baseline: 410ns.')

    # 3. Open thread with task + second task, test single-claim-per-seat, lease renewal, and expiry.
    board = _commit(
        board,
        history,
        Posted(
            seq=9,
            at=_at(9),
            title='Contention benchmark tasks',
            post=Task(id='p-9', thread='t-9', author='claude-1', text='Implement 8-producer stress harness'),
        ),
    )
    board = _commit(
        board,
        history,
        Posted(
            seq=10,
            at=_at(10),
            post=Task(id='p-10', thread='t-9', author='claude-1', text='Profile false sharing under perf c2c'),
        ),
    )
    board = _commit(board, history, TaskClaimed(seq=11, at=_at(11), task='p-9', agent='codex-1'))

    # Posting at t=25 renews codex-1's 20-minute lease on p-9 until t=45.
    board = _commit(
        board,
        history,
        Posted(seq=12, at=_at(25), post=Plan(id='p-12', thread='t-9', author='codex-1', text='Pin threads to cores')),
    )
    t_at_35 = {v.entry.post.id: v for v in task_views(board, _at(35))}
    assert t_at_35['p-9'].holder == 'codex-1'

    # At t=46, codex-1's lease has expired, allowing claude-2 to claim p-9.
    assert {v.entry.post.id: v for v in task_views(board, _at(46))}['p-9'].status == 'open'
    board = _commit(board, history, TaskClaimed(seq=13, at=_at(46), task='p-9', agent='claude-2'))

    # claude-2 hits a dead end on p-9: RuledOut reply releases p-9 back to open AND creates an open obstacle.
    board = _commit(
        board,
        history,
        Posted(
            seq=14,
            at=_at(50),
            post=RuledOut(
                id='p-14',
                thread='t-9',
                author='claude-2',
                reply_to='p-9',
                text='sched_setaffinity blocked inside macOS sandbox',
            ),
        ),
    )
    assert {v.entry.post.id: v for v in task_views(board, _at(50))}['p-9'].status == 'open'
    assert [(o.entry.post.id, o.status) for o in obstacle_views(board)] == [('p-14', 'open')]

    # claude-2 claims p-10, then claims p-9 (releasing p-10), then codex-1 claims p-10 and leaves (ending p-10 claim).
    board = _commit(board, history, TaskClaimed(seq=15, at=_at(51), task='p-10', agent='claude-2'))
    board = _commit(board, history, TaskClaimed(seq=16, at=_at(52), task='p-9', agent='claude-2'))
    assert {v.entry.post.id: v for v in task_views(board, _at(52))}['p-10'].status == 'open'
    board = _commit(board, history, TaskClaimed(seq=17, at=_at(53), task='p-10', agent='codex-1'))
    board = _commit(board, history, AgentLeft(seq=18, at=_at(54), agent='codex-1', reason='Context budget spent'))
    assert {v.entry.post.id: v for v in task_views(board, _at(54))}['p-10'].status == 'open'
    board = _commit(board, history, TaskClaimed(seq=19, at=_at(55), task='p-9', agent='claude-2', released=True))

    # 4. codex-2 takes up obstacle p-14 with a Plan, claims p-9, and resolves both with a pinned Result.
    board = _commit(
        board,
        history,
        Posted(
            seq=20,
            at=_at(56),
            post=Plan(
                id='p-20',
                thread='t-9',
                author='codex-2',
                builds_on=('p-14',),
                text='Use portable QoS + barrier sync instead of sched_setaffinity',
            ),
        ),
    )
    assert [(o.entry.post.id, o.status, o.by) for o in obstacle_views(board)] == [('p-14', 'taken_up', 'p-20')]

    board = _commit(board, history, TaskClaimed(seq=21, at=_at(57), task='p-9', agent='codex-2'))
    board = _commit(
        board,
        history,
        Posted(
            seq=22,
            at=_at(60),
            post=Result(
                id='p-22',
                thread='t-9',
                author='codex-2',
                reply_to='p-9',
                builds_on=('p-14', 'p-20'),
                commit=SHA_HYBRID,
                files=('src/ring.py', 'bench/stress8.py'),
                text='8-producer p99 drops from 410ns to 88ns',
            ),
        ),
    )
    assert {v.entry.post.id: v for v in task_views(board, _at(60))}['p-9'].status == 'done'
    assert [(o.entry.post.id, o.status, o.by) for o in obstacle_views(board)] == [('p-14', 'resolved', 'p-22')]

    with pytest.raises(AdmissionRefused, match='already done'):
        admit(board, TaskClaimed(seq=23, at=_at(61), task='p-9', agent='claude-1'))

    # 5. Objection marks p-22 disputed (reopening p-9 and reverting p-14 to taken_up), then 3rd-seat cross-family
    # challenge check from claude-2 resolves the dispute and promotes p-22 to upheld.
    board = _commit(
        board,
        history,
        Posted(
            seq=23,
            at=_at(62),
            post=Objection(
                id='p-23',
                thread='t-9',
                author='claude-1',
                reply_to='p-22',
                text='Verify wrap-around at 2^32 index boundary',
            ),
        ),
    )
    assert standings(board)['p-22'] == 'disputed'
    assert {v.entry.post.id: v for v in task_views(board, _at(62))}['p-9'].status == 'open'
    assert [(o.entry.post.id, o.status) for o in obstacle_views(board)] == [('p-14', 'taken_up')]

    board = _commit(
        board,
        history,
        Posted(
            seq=24,
            at=_at(65),
            post=Check(
                id='p-24',
                thread='t-9',
                author='claude-2',
                reply_to='p-22',
                method='challenge',
                outcome='holds',
                text='Seeded ring start at 2^32 - 64; 10M ops pass with p99=91ns',
                body='Initialized sequence counter near uint32 wrap boundary and verified FIFO ordering.',
                commit=SHA_CHECK,
                files=('bench/wrap_challenge.py',),
            ),
        ),
    )
    assert standings(board)['p-22'] == 'upheld'
    assert {v.entry.post.id: v for v in task_views(board, _at(65))}['p-9'].status == 'done'
    # Resolved dead end p-14 remains permanently visible in obstacle_views!
    assert [(o.entry.post.id, o.status, o.by) for o in obstacle_views(board)] == [('p-14', 'resolved', 'p-22')]

    # 6. Proposal supersession per seat, notes update, self-withdrawal, and terminal LabClosed.
    board = _commit(
        board,
        history,
        Posted(
            seq=25,
            at=_at(66),
            post=Proposal(id='p-25', thread='t-9', author='claude-1', text='Draft v1 proposal', commit=SHA_PREEL),
        ),
    )
    board = _commit(
        board,
        history,
        Posted(
            seq=26,
            at=_at(67),
            post=Proposal(
                id='p-26',
                thread='t-9',
                author='claude-1',
                builds_on=('p-22', 'p-24'),
                commit=SHA_HYBRID,
                text='Ship 64B-padded shadow-index ring buffer (p99=88ns, wrap-checked)',
            ),
        ),
    )
    proposals = active_proposals(board)
    assert [(p.entry.post.id, p.standing) for p in proposals] == [('p-26', 'open')]

    board = _commit(board, history, NotesUpdated(seq=27, at=_at(68), agent='claude-1', content='Ready to close.'))
    steward = board.seat('claude-1')
    assert steward is not None
    assert steward.notes == 'Ready to close.'

    board = _commit(
        board,
        history,
        Posted(
            seq=28,
            at=_at(69),
            post=Message(id='p-28', thread='t-9', author='claude-1', reply_to='p-10', text='Not needed', concede=True),
        ),
    )
    assert {v.entry.post.id: v for v in task_views(board, _at(69))}['p-10'].status == 'withdrawn'

    board = _commit(board, history, LabClosed(seq=29, at=_at(70), by=PERSON, proposal='p-26', summary='Merged.'))
    assert board.state == 'closed'

    with pytest.raises(AdmissionRefused, match='while lab is closed'):
        admit(board, NotesUpdated(seq=30, at=_at(71), agent='claude-1', content='Late write'))

    # 7. Deterministic replay equivalence & immutability of earlier snapshots.
    assert fold(history) == board
    assert snapshots[0].seq == 1
    assert snapshots[0].seats == ()
