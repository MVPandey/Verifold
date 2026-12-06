"""Task state and single-claimant lease projections."""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, assert_never

from verifold.protocol.ids import PERSON, PostId, SeatId
from verifold.protocol.posts import Post, Result, RuledOut, Task
from verifold.society.board import Board, PostEntry
from verifold.society.leases import Span, Step, span
from verifold.society.standing import Standing, is_standing, standings

__all__ = (
    'TaskStatus',
    'TaskView',
    'task_views',
)

type TaskStatus = Literal['open', 'claimed', 'done', 'withdrawn']
type _ClaimAction = tuple[int, datetime, Literal['claim'], SeatId, PostId, bool]
type _PostAction = tuple[int, datetime, Literal['post'], SeatId, Post]
type _LeaveAction = tuple[int, datetime, Literal['leave'], SeatId]
type _TaskAction = _ClaimAction | _PostAction | _LeaveAction


@dataclass(frozen=True, slots=True)
class TaskView:
    """Projected status and lease holder of one `Task` post at `now`."""

    entry: PostEntry
    status: TaskStatus
    holder: SeatId | None = None
    lease: Span | None = None
    completed_by: PostId | None = None


def _record_action(
    action: _TaskAction,
    task_ids: set[PostId],
    steps_by_pair: dict[tuple[SeatId, PostId], list[Step]],
    touched_by_seat: dict[SeatId, set[PostId]],
) -> None:
    match action:
        case (seq, at, 'claim', agent, task_id, released):
            if task_id not in task_ids:
                return
            if released:
                steps_by_pair[(agent, task_id)].append((seq, at, 'end'))
                return
            for other_id in touched_by_seat[agent]:
                if other_id != task_id:
                    steps_by_pair[(agent, other_id)].append((seq, at, 'end'))
            touched_by_seat[agent].add(task_id)
            steps_by_pair[(agent, task_id)].append((seq, at, 'start'))
        case (seq, at, 'post', agent, post):
            ended_id = post.reply_to if isinstance(post, RuledOut | Result) and post.reply_to in task_ids else None
            if ended_id is not None:
                steps_by_pair[(agent, ended_id)].append((seq, at, 'end'))
            for other_id in touched_by_seat[agent]:
                if other_id != ended_id:
                    steps_by_pair[(agent, other_id)].append((seq, at, 'keep'))
        case (seq, at, 'leave', agent):
            for held_id in touched_by_seat[agent]:
                steps_by_pair[(agent, held_id)].append((seq, at, 'end'))
        case _:
            assert_never(action)


def _collect_steps(board: Board, task_ids: set[PostId]) -> dict[tuple[SeatId, PostId], list[Step]]:
    claims: list[_TaskAction] = [
        (claim.seq, claim.at, 'claim', claim.agent, claim.task, claim.released) for claim in board.claims
    ]
    posts: list[_TaskAction] = [
        (entry.seq, entry.at, 'post', entry.post.author, entry.post)
        for entry in board.posts
        if entry.post.author != PERSON
    ]
    leaves: list[_TaskAction] = [
        (seat.left_seq, seat.left_at, 'leave', seat.id)
        for seat in board.seats
        if not seat.active and seat.left_at is not None
    ]
    timeline = sorted((*claims, *posts, *leaves), key=lambda item: item[0])

    steps_by_pair: dict[tuple[SeatId, PostId], list[Step]] = defaultdict(list)
    touched_by_seat: dict[SeatId, set[PostId]] = defaultdict(set)
    for action in timeline:
        _record_action(action, task_ids, steps_by_pair, touched_by_seat)
    return steps_by_pair


def task_views(
    board: Board,
    now: datetime,
    post_standings: Mapping[PostId, Standing] | None = None,
) -> tuple[TaskView, ...]:
    """Project every `Task` post on `board` at `now`."""
    resolved = post_standings if post_standings is not None else standings(board)
    tasks = [entry for entry in board.posts if isinstance(entry.post, Task)]
    if not tasks:
        return ()

    task_ids = {entry.post.id for entry in tasks}
    done_by = {
        entry.post.reply_to: entry.post.id
        for entry in board.posts
        if isinstance(entry.post, Result) and entry.post.reply_to in task_ids and is_standing(resolved[entry.post.id])
    }

    steps_by_pair = _collect_steps(board, task_ids)
    seats_by_task: dict[PostId, list[SeatId]] = defaultdict(list)
    for seat_id, task_id in steps_by_pair:
        seats_by_task[task_id].append(seat_id)

    views: list[TaskView] = []
    for entry in tasks:
        task_id = entry.post.id
        if resolved[task_id] == 'conceded':
            views.append(TaskView(entry=entry, status='withdrawn'))
            continue
        if task_id in done_by:
            views.append(TaskView(entry=entry, status='done', completed_by=done_by[task_id]))
            continue

        standing_holds = [
            (seat_id, lease)
            for seat_id in seats_by_task[task_id]
            if (lease := span(steps_by_pair[(seat_id, task_id)], now, board.lease_minutes)) is not None
            and lease.stands(now)
        ]
        if standing_holds:
            winner_seat, winner_lease = max(standing_holds, key=lambda item: item[1].started)
            views.append(TaskView(entry=entry, status='claimed', holder=winner_seat, lease=winner_lease))
        else:
            views.append(TaskView(entry=entry, status='open'))
    return tuple(views)
