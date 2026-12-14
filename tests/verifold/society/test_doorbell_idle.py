from datetime import UTC, datetime, timedelta

import pytest

from verifold.protocol import (
    PERSON,
    AgentJoined,
    AgentLeft,
    Ask,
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
    TurnEnded,
    TurnStarted,
)
from verifold.society import Board, apply, fold
from verifold.society.doorbell import (
    MAX_TARGET_NUDGES,
    IdleTargetKey,
    idle_recovery_nudge,
    next_idle_wakeup,
)

T0 = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
DEFAULT_END = T0 + timedelta(minutes=120)


def _at(minutes: int) -> datetime:
    return T0 + timedelta(minutes=minutes)


def _append(board: Board, *events: Event) -> Board:
    for event in events:
        board = apply(board, event)
    return board


def _two_seat_board(*, ends_at: datetime | None = DEFAULT_END, budget_tokens: int | None = None) -> Board:
    return fold(
        (
            LabOpened(
                seq=1,
                at=_at(0),
                question='Investigate drift under distribution shift',
                lease_minutes=15,
                ends_at=ends_at,
                budget_tokens=budget_tokens,
            ),
            AgentJoined(seq=2, at=_at(1), agent='alpha-1', harness='h-a', model='m-a', family='fam-a'),
            AgentJoined(seq=3, at=_at(1), agent='beta-1', harness='h-b', model='m-b', family='fam-b'),
        )
    )


def test_idle_recovery_blockers_prevent_unwanted_nudges() -> None:
    # 1. Unbounded lab (ends_at=None) never nudges even with an open task.
    unbounded = _append(
        _two_seat_board(ends_at=None),
        Posted(seq=4, at=_at(2), title='Tasks', post=Task(id='p-4', thread='t-4', author='alpha-1', text='Run sweep')),
    )
    seen = {'alpha-1': 4, 'beta-1': 4}
    assert idle_recovery_nudge(unbounded, _at(5), seen) is None
    assert next_idle_wakeup(unbounded, _at(5)) is None

    # 2. Active turn, pending normal wakeup (seen_seq=0 or unseen peer post), or zero active seats block nudging.
    bounded = _append(
        _two_seat_board(),
        Posted(seq=4, at=_at(2), title='Tasks', post=Task(id='p-4', thread='t-4', author='alpha-1', text='Run sweep')),
    )
    assert idle_recovery_nudge(bounded, _at(5), {'alpha-1': 4, 'beta-1': 0}) is None
    assert idle_recovery_nudge(bounded, _at(5), {'alpha-1': 4, 'beta-1': 3}) is None

    in_turn = _append(bounded, TurnStarted(seq=5, at=_at(3), agent='beta-1'))
    assert idle_recovery_nudge(in_turn, _at(5), {'alpha-1': 5, 'beta-1': 5}) is None

    all_left = _append(
        bounded,
        AgentLeft(seq=5, at=_at(3), agent='alpha-1'),
        AgentLeft(seq=6, at=_at(3), agent='beta-1'),
    )
    assert idle_recovery_nudge(all_left, _at(5), {'alpha-1': 6, 'beta-1': 6}) is None

    # 3. Exhausted time/token/dollar budget or closed lab blocks nudging.
    assert idle_recovery_nudge(bounded, _at(120), seen) is None
    closed = _append(bounded, LabClosed(seq=5, at=_at(4), by=PERSON))
    assert idle_recovery_nudge(closed, _at(5), {'alpha-1': 5, 'beta-1': 5}) is None

    out_of_tokens = _append(
        _two_seat_board(budget_tokens=100),
        Posted(seq=4, at=_at(2), title='Tasks', post=Task(id='p-4', thread='t-4', author='alpha-1', text='Run sweep')),
        TurnStarted(seq=5, at=_at(3), agent='alpha-1'),
        TurnEnded(seq=6, at=_at(4), agent='alpha-1', tokens=100),
    )
    assert idle_recovery_nudge(out_of_tokens, _at(5), {'alpha-1': 6, 'beta-1': 6}) is None

    # 4. Unanswered Ask (waiting for user) blocks nudging and lease-wakeup timers until person replies.
    waiting_user = _append(
        bounded,
        Posted(seq=5, at=_at(3), post=Ask(id='p-5', thread='t-4', author='alpha-1', text='Which dataset split?')),
    )
    assert idle_recovery_nudge(waiting_user, _at(5), {'alpha-1': 5, 'beta-1': 5}) is None
    assert next_idle_wakeup(waiting_user, _at(5)) is None

    answered = _append(
        waiting_user,
        Posted(
            seq=6,
            at=_at(4),
            post=Message(id='p-6', thread='t-4', author=PERSON, reply_to='p-5', text='Use held-out split B'),
        ),
    )
    unblocked = idle_recovery_nudge(answered, _at(5), {'alpha-1': 6, 'beta-1': 6})
    assert unblocked is not None
    assert unblocked.reason == 'open_task'

    # 5. Standing Proposal blocks nudging even if an older task remains open.
    solved = _append(
        bounded,
        Posted(
            seq=5,
            at=_at(3),
            post=Proposal(id='p-5', thread='t-4', author='beta-1', text='Synthesized solution across splits'),
        ),
    )
    assert idle_recovery_nudge(solved, _at(5), {'alpha-1': 5, 'beta-1': 5}) is None


def test_no_useful_work_remains_produces_no_nudge() -> None:
    # Empty board after initial turns, or only Plan/RuledOut/MapUpdated, or verified Result with no open tasks.
    base = _two_seat_board()
    assert idle_recovery_nudge(base, _at(5), {'alpha-1': 3, 'beta-1': 3}) is None

    only_dead_ends = _append(
        base,
        Posted(seq=4, at=_at(2), title='Front', post=Plan(id='p-4', thread='t-4', author='alpha-1', text='Try A')),
        Posted(seq=5, at=_at(3), post=RuledOut(id='p-5', thread='t-4', author='alpha-1', text='A diverges')),
        MapUpdated(seq=6, at=_at(4), author='beta-1', section='dead-ends', content='A ruled out.', rev=1),
    )
    assert idle_recovery_nudge(only_dead_ends, _at(5), {'alpha-1': 6, 'beta-1': 6}) is None

    # An open Result explicitly ruled out by a follow-up RuledOut leaves no useful work.
    ruled_out_result = _append(
        base,
        Posted(
            seq=4,
            at=_at(2),
            title='Probe',
            post=Result(id='p-4', thread='t-4', author='alpha-1', text='Candidate metric'),
        ),
        Posted(
            seq=5,
            at=_at(3),
            post=RuledOut(id='p-5', thread='t-4', author='beta-1', reply_to='p-4', text='Metric leaks label'),
        ),
    )
    assert idle_recovery_nudge(ruled_out_result, _at(5), {'alpha-1': 5, 'beta-1': 5}) is None

    # Verified Result (checked/upheld) with no open tasks leaves no unfinished cliffhanger.
    verified_result = _append(
        base,
        Posted(seq=4, at=_at(2), title='Run', post=Result(id='p-4', thread='t-4', author='alpha-1', text='Clean win')),
        Posted(
            seq=5,
            at=_at(3),
            post=Check(
                id='p-5',
                thread='t-4',
                author='beta-1',
                reply_to='p-4',
                method='rerun',
                outcome='holds',
                text='Reproduced across seeds',
            ),
        ),
    )
    assert idle_recovery_nudge(verified_result, _at(5), {'alpha-1': 5, 'beta-1': 5}) is None


def test_open_and_abandoned_task_recovery_seat_selection_and_lease_wakeup() -> None:
    board = _append(
        _two_seat_board(),
        Posted(
            seq=4,
            at=_at(2),
            title='Bench',
            post=Task(id='p-4', thread='t-4', author='alpha-1', text='Benchmark tail latency'),
        ),
    )
    seen = {'alpha-1': 4, 'beta-1': 4}

    # Unclaimed task authored by alpha-1 prefers active peer beta-1.
    unclaimed = idle_recovery_nudge(board, _at(3), seen)
    assert unclaimed is not None
    assert (unclaimed.seat, unclaimed.reason, unclaimed.target) == ('beta-1', 'open_task', 'p-4')

    # While beta-1 holds a standing 15-minute lease (until t=20) and is not in_turn, no nudge fires yet
    # and next_idle_wakeup returns the exact lease expiry timestamp (_at(20)).
    claimed = _append(board, TaskClaimed(seq=5, at=_at(5), task='p-4', agent='beta-1'))
    seen_claimed = {'alpha-1': 5, 'beta-1': 5}
    assert idle_recovery_nudge(claimed, _at(10), seen_claimed) is None
    assert next_idle_wakeup(claimed, _at(10)) == _at(20)

    # While holder is actively in_turn, next_idle_wakeup does not schedule an expiry wakeup.
    holder_in_turn = _append(claimed, TurnStarted(seq=6, at=_at(10), agent='beta-1'))
    assert next_idle_wakeup(holder_in_turn, _at(12)) is None

    # Once t=20 arrives, beta-1's lease has expired; seat selection avoids abandoner beta-1 and picks alpha-1!
    assert next_idle_wakeup(claimed, _at(20)) is None
    expired = idle_recovery_nudge(claimed, _at(20), seen_claimed)
    assert expired is not None
    assert (expired.seat, expired.reason, expired.target) == ('alpha-1', 'open_task', 'p-4')

    # If a fresh third seat exists, it wins over both the abandoner (beta-1) and the task author (alpha-1).
    with_third = _append(
        claimed,
        AgentJoined(seq=6, at=_at(6), agent='gamma-1', harness='h-c', model='m-c', family='fam-b'),
    )
    third_nudge = idle_recovery_nudge(with_third, _at(20), {'alpha-1': 6, 'beta-1': 6, 'gamma-1': 6})
    assert third_nudge is not None
    assert third_nudge.seat == 'gamma-1'


def test_inconclusive_and_disputed_results_pick_relevant_seat() -> None:
    # 1. Unchecked open Result without Proposal wakes cross-family peer beta-1 first.
    open_res = _append(
        _two_seat_board(),
        Posted(
            seq=4,
            at=_at(2),
            title='Sweep',
            post=Result(id='p-4', thread='t-4', author='alpha-1', text='Pilot correlation r=0.19'),
        ),
    )
    nudge1 = idle_recovery_nudge(open_res, _at(5), {'alpha-1': 4, 'beta-1': 4})
    assert nudge1 is not None
    assert (nudge1.seat, nudge1.reason, nudge1.target) == ('beta-1', 'inconclusive_result', 'p-4')

    # 2. Check(outcome='inconclusive') on Result (or Proposal) wakes author alpha-1 to resolve it.
    inconc = _append(
        open_res,
        Posted(
            seq=5,
            at=_at(3),
            post=Check(
                id='p-5',
                thread='t-4',
                author='beta-1',
                reply_to='p-4',
                method='rerun',
                outcome='inconclusive',
                text='Confidence interval spans zero at n=20',
            ),
        ),
    )
    nudge2 = idle_recovery_nudge(inconc, _at(5), {'alpha-1': 5, 'beta-1': 5})
    assert nudge2 is not None
    assert (nudge2.seat, nudge2.reason, nudge2.target) == ('alpha-1', 'inconclusive_result', 'p-4')

    # If author alpha-1 left, prefers a non-challenger active seat when available.
    author_left = _append(
        inconc,
        AgentJoined(seq=6, at=_at(4), agent='gamma-1', harness='h-c', model='m-c', family='fam-c'),
        AgentLeft(seq=7, at=_at(4), agent='alpha-1'),
    )
    nudge_after_leave = idle_recovery_nudge(author_left, _at(5), {'beta-1': 7, 'gamma-1': 7})
    assert nudge_after_leave is not None
    assert nudge_after_leave.seat == 'gamma-1'

    # 3. Proposal with Check(outcome='inconclusive') or Objection (disputed) is NOT treated as a settled solution.
    prop_board = _append(
        _two_seat_board(),
        Posted(
            seq=4,
            at=_at(2),
            title='Synthesis',
            post=Proposal(id='p-4', thread='t-4', author='alpha-1', text='Draft synthesis'),
        ),
        Posted(
            seq=5,
            at=_at(3),
            post=Check(
                id='p-5',
                thread='t-4',
                author='beta-1',
                reply_to='p-4',
                method='code_read',
                outcome='inconclusive',
                text='Missing ablation script output',
            ),
        ),
    )
    prop_inconc = idle_recovery_nudge(prop_board, _at(5), {'alpha-1': 5, 'beta-1': 5})
    assert prop_inconc is not None
    assert (prop_inconc.seat, prop_inconc.target) == ('alpha-1', 'p-4')

    disputed_prop = _append(
        prop_board,
        Posted(
            seq=6,
            at=_at(4),
            post=Objection(id='p-6', thread='t-4', author='beta-1', reply_to='p-4', text='Counterexample on seed 7'),
        ),
    )
    prop_disp = idle_recovery_nudge(disputed_prop, _at(5), {'alpha-1': 6, 'beta-1': 6})
    assert prop_disp is not None
    assert (prop_disp.seat, prop_disp.target) == ('alpha-1', 'p-4')


def test_same_state_deduplication_and_per_target_cap_prevent_replay_loops() -> None:
    board = _append(
        _two_seat_board(),
        Posted(seq=4, at=_at(2), title='Tasks', post=Task(id='p-4', thread='t-4', author='alpha-1', text='Task A')),
    )
    first = idle_recovery_nudge(board, _at(5), {'alpha-1': 4, 'beta-1': 4})
    assert first is not None

    # TurnStarted, NotesUpdated, TurnEnded, and even claim + expiry without new posts keep the same state_key!
    after_noop_turn = _append(
        board,
        TurnStarted(seq=5, at=_at(5), agent=first.seat),
        NotesUpdated(seq=6, at=_at(6), agent=first.seat, content='Checked environment, still blocked'),
        TaskClaimed(seq=7, at=_at(6), task='p-4', agent=first.seat),
        TurnEnded(seq=8, at=_at(7), agent=first.seat, tokens=50),
    )
    nudged = {first.state_key}
    assert (
        idle_recovery_nudge(
            after_noop_turn,
            _at(30),
            {'alpha-1': 8, 'beta-1': 8},
            nudged_states=nudged,
        )
        is None
    )

    # Even when substantive Plan posts advance substantive_seq, MAX_TARGET_NUDGES caps replay on p-4.
    capped_counts: dict[IdleTargetKey, int] = {('open_task', 'p-4'): MAX_TARGET_NUDGES}
    progressed_only_plan = _append(
        after_noop_turn,
        Posted(seq=9, at=_at(31), post=Plan(id='p-9', thread='t-4', author='beta-1', text='Still pondering p-4')),
    )
    assert (
        idle_recovery_nudge(
            progressed_only_plan,
            _at(35),
            {'alpha-1': 9, 'beta-1': 9},
            nudged_states=nudged,
            nudge_counts=capped_counts,
        )
        is None
    )

    # Capped inconclusive_result target also returns None once MAX_TARGET_NUDGES is reached.
    inconc_board = _append(
        _two_seat_board(),
        Posted(seq=4, at=_at(2), title='R', post=Result(id='p-4', thread='t-4', author='alpha-1', text='Partial')),
    )
    assert (
        idle_recovery_nudge(
            inconc_board,
            _at(5),
            {'alpha-1': 4, 'beta-1': 4},
            nudge_counts={('inconclusive_result', 'p-4'): MAX_TARGET_NUDGES},
        )
        is None
    )


@pytest.mark.parametrize(
    ('lease_minutes', 'ends_minutes', 'expected_wakeup'),
    [
        (15, 120, _at(20)),
        (120, 60, None),
    ],
)
def test_next_idle_wakeup_respects_lab_end_boundary(
    lease_minutes: int,
    ends_minutes: int,
    expected_wakeup: datetime | None,
) -> None:
    board = fold(
        (
            LabOpened(
                seq=1,
                at=_at(0),
                question='Boundary check',
                lease_minutes=lease_minutes,
                ends_at=_at(ends_minutes),
            ),
            AgentJoined(seq=2, at=_at(1), agent='alpha-1', harness='h-a', model='m-a', family='fam-a'),
            Posted(seq=3, at=_at(2), title='T', post=Task(id='p-3', thread='t-3', author='alpha-1', text='Work')),
            TaskClaimed(seq=4, at=_at(5), task='p-3', agent='alpha-1'),
        )
    )
    assert next_idle_wakeup(board, _at(10)) == expected_wakeup
