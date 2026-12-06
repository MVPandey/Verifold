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
    MapUpdated,
    NotesUpdated,
    Posted,
    TaskClaimed,
)
from verifold.society.board import Board, ClaimStep, MapSection, PostEntry, Seat, Thread

__all__ = (
    'apply',
    'fold',
)


def _upsert_seat(seats: tuple[Seat, ...], updated: Seat) -> tuple[Seat, ...]:
    if any(item.id == updated.id for item in seats):
        return tuple(updated if item.id == updated.id else item for item in seats)
    return (*seats, updated)


def _upsert_section(sections: tuple[MapSection, ...], updated: MapSection) -> tuple[MapSection, ...]:
    if any(item.key == updated.key for item in sections):
        return tuple(updated if item.key == updated.key else item for item in sections)
    return (*sections, updated)


def _apply_posted(base: Board, event: Posted) -> Board:
    threads = base.threads
    if event.title is not None and base.thread(event.post.thread) is None:
        new_thread = Thread(
            id=event.post.thread,
            title=event.title,
            opened_by=event.post.author,
            opened_seq=event.seq,
        )
        threads = (*threads, new_thread)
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
                question=event.question,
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
        case AgentJoined():
            seat = Seat(
                id=event.agent,
                harness=event.harness,
                model=event.model,
                family=event.family,
                starting_angle=event.starting_angle,
                is_steward=event.is_steward,
            )
            result = replace(base, seats=_upsert_seat(base.seats, seat))
        case AgentLeft():
            existing = base.seat(event.agent)
            result = (
                base
                if existing is None
                else replace(
                    base,
                    seats=_upsert_seat(
                        base.seats,
                        replace(
                            existing,
                            active=False,
                            left_reason=event.reason,
                            left_seq=event.seq,
                            left_at=event.at,
                        ),
                    ),
                )
            )
        case Posted():
            result = _apply_posted(base, event)
        case TaskClaimed():
            step = ClaimStep(
                seq=event.seq,
                at=event.at,
                task=event.task,
                agent=event.agent,
                released=event.released,
            )
            result = replace(base, claims=(*base.claims, step))
        case MapUpdated():
            section = MapSection(
                key=event.section,
                content=event.content,
                rev=event.rev,
                author=event.author,
                updated_seq=event.seq,
                updated_at=event.at,
            )
            result = replace(base, sections=_upsert_section(base.sections, section))
        case NotesUpdated():
            existing = base.seat(event.agent)
            result = (
                base
                if existing is None
                else replace(
                    base,
                    seats=_upsert_seat(base.seats, replace(existing, notes=event.content, notes_seq=event.seq)),
                )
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
