from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from verifold.protocol import (
    PERSON,
    AgentJoined,
    Ask,
    Check,
    LabOpened,
    Message,
    Objection,
    Post,
    Posted,
    Proposal,
    Result,
    RuledOut,
    Task,
    TaskClaimed,
    TurnStarted,
)
from verifold.society import Board, apply, fold
from verifold.society.doorbell import idle_recovery

T0 = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
DEADLINE = T0 + timedelta(hours=1)
TASK = Task(id='p-4', thread='t-4', author='a', text='Test case mix')
FINDING = Result(id='p-4', thread='t-4', author='a', text='No visible effect')


def _board(*posts: Post) -> Board:
    return fold(
        (
            LabOpened(seq=1, at=T0, question='What changed?', ends_at=DEADLINE, lease_minutes=15),
            AgentJoined(seq=2, at=T0, agent='a', harness='a', model='x', family='x'),
            AgentJoined(seq=3, at=T0, agent='b', harness='b', model='y', family='y'),
            *(Posted(seq=i, at=T0, post=p, title='Tests' if i == 4 else None) for i, p in enumerate(posts, 4)),
        )
    )


def test_recovery_respects_the_deadline_active_turns_human_decisions_and_usage() -> None:
    task = _board(TASK)
    for blocked in (
        replace(task, ends_at=None),
        replace(task, state='closed'),
        replace(task, budget_tokens=5, total_tokens=5),
        replace(task, budget_dollars=1, total_cost_dollars=2),
        apply(task, TurnStarted(seq=5, at=T0, agent='a')),
        _board(),
        _board(TASK, Ask(id='p-5', thread='t-4', author='a', text='May we extend the deadline?')),
        _board(TASK, RuledOut(id='p-5', thread='t-4', author='a', reply_to='p-4', text='Missing data')),
        _board(FINDING, Message(id='p-5', thread='t-4', author='a', reply_to='p-4', concede=True, text='Withdrawn')),
    ):
        assert idle_recovery(blocked, T0, blocked.seats, set()) == (None, None)
    assert idle_recovery(task, DEADLINE, task.seats, set()) == (None, None)
    assert idle_recovery(task, T0, (), set()) == (None, None)
    answered = _board(
        TASK,
        Ask(id='p-5', thread='t-4', author='a', text='May we extend the deadline?'),
        Message(id='p-6', thread='t-4', author=PERSON, reply_to='p-5', text='No, use the local data'),
    )
    assert idle_recovery(answered, T0, answered.seats, set())[0] is not None


def test_open_task_reassigned_at_expiry_once_before_deadline() -> None:
    board = _board(TASK)
    unclaimed, _ = idle_recovery(board, T0, board.seats, set())
    assert unclaimed is not None
    assert (unclaimed.seat, unclaimed.target) == ('b', 'p-4')
    claimed = apply(board, TaskClaimed(seq=5, at=T0, task='p-4', agent='b'))
    expiry = T0 + timedelta(minutes=15)
    assert idle_recovery(claimed, T0, claimed.seats, set()) == (None, expiry)
    assert idle_recovery(replace(claimed, ends_at=expiry), T0, claimed.seats, set()) == (None, None)
    retried, _ = idle_recovery(claimed, expiry, claimed.seats, set())
    assert retried is not None
    assert (retried.seat, retried.target) == ('a', 'p-4')
    assert idle_recovery(claimed, expiry, claimed.seats, {'p-4'}) == (None, None)


@pytest.mark.parametrize(
    ('reply', 'owner'),
    [
        (None, 'b'),
        (
            Check(
                id='p-5', thread='t-4', author='b', reply_to='p-4', text='Noisy', method='rerun', outcome='inconclusive'
            ),
            'a',
        ),
        (Objection(id='p-5', thread='t-4', author='b', reply_to='p-4', text='Wrong sample'), 'a'),
        (
            Check(
                id='p-5', thread='t-4', author='b', reply_to='p-4', text='Confirmed', method='rerun', outcome='holds'
            ),
            None,
        ),
        (RuledOut(id='p-5', thread='t-4', author='b', reply_to='p-4', text='No data'), None),
        (RuledOut(id='p-5', thread='t-4', author='b', builds_on=('p-4',), text='No data'), None),
        (Proposal(id='p-5', thread='t-4', author='b', reply_to='p-4', text='Candidate result'), 'a'),
    ],
)
def test_only_unresolved_evidence_gets_a_follow_up(reply: Post | None, owner: str | None) -> None:
    board = _board(FINDING, reply) if reply else _board(FINDING)
    nudge, _ = idle_recovery(board, T0, board.seats, set())
    assert (nudge.seat if nudge else None) == owner
    if nudge:
        assert idle_recovery(board, T0, board.seats, {nudge.target})[0] is None
