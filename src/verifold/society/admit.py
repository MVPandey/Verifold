"""Live write admission rules enforced before appending an event to disk."""

from typing import assert_never

from verifold.protocol.events import (
    AgentJoined,
    AgentLeft,
    Event,
    LabClosed,
    LabOpened,
    LabUpdated,
    MapUpdated,
    NotesUpdated,
    Posted,
    TaskClaimed,
    TurnEnded,
    TurnStarted,
)
from verifold.protocol.ids import PERSON, AuthorId, SeatId
from verifold.protocol.posts import Check, Objection, Post, Proposal, Task
from verifold.society.board import MAX_MAP_SECTIONS, Board, PostEntry
from verifold.society.errors import AdmissionRefused
from verifold.society.standing import standings
from verifold.society.tasks import task_views

__all__ = ('admit',)

type _OpenEvent = (
    LabClosed
    | LabUpdated
    | AgentJoined
    | AgentLeft
    | Posted
    | TaskClaimed
    | MapUpdated
    | NotesUpdated
    | TurnStarted
    | TurnEnded
)


def _require_active_seat(board: Board, seat_id: SeatId) -> None:
    seat = board.seat(seat_id)
    if seat is None:
        raise AdmissionRefused(f'Unknown seat {seat_id}.')
    if not seat.active:
        raise AdmissionRefused(f'Seat {seat_id} has left the lab.')


def _require_author(board: Board, author: AuthorId) -> None:
    if author != PERSON:
        _require_active_seat(board, author)


def _admit_reply_semantics(board: Board, post: Post, reply_target: PostEntry | None) -> None:
    if post.concede:
        if isinstance(post, Check | Objection):
            raise AdmissionRefused(f'{post.kind} posts cannot set concede=True.')
        if reply_target is None or reply_target.post.author != post.author:
            raise AdmissionRefused('concede=True is allowed only when replying to your own post.')
        if reply_target.post.concede:
            raise AdmissionRefused('Cannot withdraw a withdrawal post.')
        if standings(board)[reply_target.post.id] == 'conceded':
            raise AdmissionRefused(f'Post {reply_target.post.id} is already withdrawn.')

    if isinstance(post, Check | Objection) and reply_target is not None and reply_target.post.author == post.author:
        raise AdmissionRefused(f'Cannot post {post.kind} on your own post {reply_target.post.id}.')


def _admit_posted(board: Board, event: Posted) -> None:
    post = event.post
    _require_author(board, post.author)
    if board.post_entry(post.id) is not None:
        raise AdmissionRefused(f'Post {post.id} already exists.')

    if event.title is not None:
        if board.thread(post.thread) is not None:
            raise AdmissionRefused(f'Thread {post.thread} already exists.')
    elif board.thread(post.thread) is None:
        raise AdmissionRefused(f'Unknown thread {post.thread}.')

    reply_target: PostEntry | None = None
    if post.reply_to is not None:
        reply_target = board.post_entry(post.reply_to)
        if reply_target is None:
            raise AdmissionRefused(f'Unknown reply_to post {post.reply_to}.')
        if reply_target.post.thread != post.thread:
            raise AdmissionRefused(
                f'Post {post.reply_to} belongs to thread {reply_target.post.thread}, not {post.thread}.'
            )

    for ref_id in post.builds_on:
        if board.post_entry(ref_id) is None:
            raise AdmissionRefused(f'Unknown builds_on post {ref_id}.')

    _admit_reply_semantics(board, post, reply_target)


def _admit_task_claimed(board: Board, event: TaskClaimed) -> None:
    _require_active_seat(board, event.agent)
    target = board.post_entry(event.task)
    if target is None or not isinstance(target.post, Task):
        raise AdmissionRefused(f'{event.task} is not a task post.')

    view = next(item for item in task_views(board, event.at) if item.entry.post.id == event.task)
    if view.status == 'withdrawn':
        raise AdmissionRefused(f'Task {event.task} was withdrawn.')
    if view.status == 'done':
        raise AdmissionRefused(f'Task {event.task} is already done ({view.completed_by}).')

    if event.released:
        if view.holder != event.agent:
            raise AdmissionRefused(f'Seat {event.agent} does not hold task {event.task}.')
    elif view.holder is not None and view.holder != event.agent and view.lease is not None:
        raise AdmissionRefused(f'Task {event.task} is claimed by {view.holder} until {view.lease.until.isoformat()}.')


def _admit_map_updated(board: Board, event: MapUpdated) -> None:
    _require_author(board, event.author)
    existing = board.section(event.section)
    if existing is None:
        if len(board.sections) >= MAX_MAP_SECTIONS:
            raise AdmissionRefused(f'Map already has the maximum {MAX_MAP_SECTIONS} sections.')
        if event.rev != 1:
            raise AdmissionRefused(f'New section {event.section} must start at rev 1, got {event.rev}.')
    elif event.rev != existing.rev + 1:
        raise AdmissionRefused(
            f'Section {event.section} is at rev {existing.rev}. Expected rev {existing.rev + 1}, got {event.rev}.'
        )


def _admit_closed(board: Board, event: LabClosed) -> None:
    _require_author(board, event.by)
    if event.proposal is None:
        return
    prop = board.post_entry(event.proposal)
    if prop is None or not isinstance(prop.post, Proposal):
        raise AdmissionRefused(f'{event.proposal} is not a proposal post.')
    if standings(board)[event.proposal] == 'conceded':
        raise AdmissionRefused(f'Proposal {event.proposal} was withdrawn.')


def _admit_turn_started(board: Board, event: TurnStarted) -> None:
    _require_active_seat(board, event.agent)
    seat = board.seat(event.agent)
    if seat is not None and seat.in_turn:
        raise AdmissionRefused(f'Seat {event.agent} is already in an active turn.')


def _admit_open_event(board: Board, event: _OpenEvent) -> None:
    match event:
        case LabClosed():
            _admit_closed(board, event)
        case LabUpdated():
            _require_author(board, event.by)
        case AgentJoined():
            if board.seat(event.agent) is not None:
                raise AdmissionRefused(f'Seat {event.agent} already exists.')
        case AgentLeft() | NotesUpdated():
            _require_active_seat(board, event.agent)
        case Posted():
            _admit_posted(board, event)
        case TaskClaimed():
            _admit_task_claimed(board, event)
        case MapUpdated():
            _admit_map_updated(board, event)
        case TurnStarted():
            _admit_turn_started(board, event)
        case TurnEnded():
            seat = board.seat(event.agent)
            if seat is None or not seat.in_turn:
                raise AdmissionRefused(f'Seat {event.agent} has no active turn to end.')
        case _:
            assert_never(event)


def admit(board: Board, event: Event) -> None:
    """Validate `event` against live board invariants, raising `AdmissionRefused` on failure."""
    if event.seq != board.seq + 1:
        raise AdmissionRefused(f'Expected seq {board.seq + 1}, got {event.seq}.')
    if board.last_at is not None and event.at < board.last_at:
        raise AdmissionRefused(f'Event timestamp {event.at.isoformat()} precedes {board.last_at.isoformat()}.')

    if isinstance(event, LabOpened):
        if board.state != 'unopened':
            raise AdmissionRefused(f'Cannot open a lab in state {board.state}.')
        return

    if board.state != 'open':
        raise AdmissionRefused(f'Cannot record {event.type} while lab is {board.state}.')

    _admit_open_event(board, event)
