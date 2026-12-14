"""Total pure state folding over committed society events."""

from collections.abc import Iterable
from dataclasses import replace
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
from verifold.society.board import Board, ClaimStep, MapSection, PostEntry, Seat, Thread

__all__ = (
    'apply',
    'fold',
)


def _apply_posted(base: Board, event: Posted) -> Board:
    threads = base.threads
    if event.title is not None and base.thread(event.post.thread) is None:
        threads = (*threads, Thread(id=event.post.thread, title=event.title))
    entry = PostEntry(seq=event.seq, at=event.at, post=event.post)
    return replace(base, threads=threads, posts=(*base.posts, entry))


def apply(board: Board, event: Event) -> Board:
    """Return a new `Board` incorporating `event` without raising admission errors."""
    base = replace(board, seq=event.seq, last_at=event.at)
    match event:
        case LabOpened():
            result = replace(
                base,
                state='open',
                opened_at=event.at,
                question=event.question,
                deliverable=event.deliverable,
                deep_research=event.deep_research,
                lease_minutes=event.lease_minutes,
                ends_at=event.ends_at,
                budget_tokens=event.budget_tokens,
                budget_dollars=event.budget_dollars,
            )
        case LabClosed():
            result = replace(
                base,
                state='closed',
                closed_by=event.by,
                closed_proposal=event.proposal,
                closed_summary=event.summary,
            )
        case LabUpdated():
            dollars = event.budget_dollars if event.budget_dollars is not None else base.budget_dollars
            result = replace(
                base,
                ends_at=event.ends_at if event.ends_at is not None else base.ends_at,
                budget_tokens=event.budget_tokens if event.budget_tokens is not None else base.budget_tokens,
                budget_dollars=None if dollars == 'off' else dollars,
            )
        case AgentJoined():
            seat = Seat(
                id=event.agent,
                harness=event.harness,
                model=event.model,
                family=event.family,
                starting_angle=event.starting_angle,
            )
            seats = (
                tuple(seat if item.id == seat.id else item for item in base.seats)
                if base.seat(seat.id) is not None
                else (*base.seats, seat)
            )
            result = replace(base, seats=seats)
        case AgentLeft():
            existing = base.seat(event.agent)
            result = (
                base
                if existing is None
                else replace(
                    base,
                    seats=tuple(
                        replace(item, active=False, left_reason=event.reason, left_seq=event.seq, left_at=event.at)
                        if item.id == event.agent
                        else item
                        for item in base.seats
                    ),
                )
            )
        case Posted():
            result = _apply_posted(base, event)
        case TaskClaimed():
            step = ClaimStep(seq=event.seq, at=event.at, task=event.task, agent=event.agent, released=event.released)
            result = replace(base, claims=(*base.claims, step))
        case MapUpdated():
            section = MapSection(
                key=event.section,
                content=event.content,
                rev=event.rev,
                author=event.author,
                updated_seq=event.seq,
            )
            sections = (
                tuple(section if item.key == section.key else item for item in base.sections)
                if base.section(section.key) is not None
                else (*base.sections, section)
            )
            result = replace(base, sections=sections)
        case NotesUpdated():
            existing = base.seat(event.agent)
            result = (
                base
                if existing is None
                else replace(
                    base,
                    seats=tuple(
                        replace(item, notes=event.content) if item.id == event.agent else item for item in base.seats
                    ),
                )
            )
        case TurnStarted():
            existing = base.seat(event.agent)
            result = (
                base
                if existing is None
                else replace(
                    base,
                    seats=tuple(
                        replace(item, in_turn=True, turn_started_at=event.at) if item.id == event.agent else item
                        for item in base.seats
                    ),
                )
            )
        case TurnEnded():
            existing = base.seat(event.agent)
            updated_seats = (
                base.seats
                if existing is None
                else tuple(
                    replace(
                        item,
                        in_turn=False,
                        turn_started_at=None,
                        turns_completed=item.turns_completed + 1,
                        tokens_used=item.tokens_used + event.tokens,
                        cost_dollars=item.cost_dollars + event.cost_dollars,
                    )
                    if item.id == event.agent
                    else item
                    for item in base.seats
                )
            )
            result = replace(
                base,
                total_tokens=base.total_tokens + event.tokens,
                total_cost_dollars=base.total_cost_dollars + event.cost_dollars,
                seats=updated_seats,
            )
        case _:
            assert_never(event)
    return result


def fold(events: Iterable[Event]) -> Board:
    """Fold `events` from an empty `Board` into the resulting snapshot."""
    board = Board()
    for event in events:
        board = apply(board, event)
    return board
