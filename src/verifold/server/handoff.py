"""Give a host agent the public evidence it needs to continue a lab."""

from dataclasses import replace
from datetime import datetime
from typing import Final

from verifold.protocol import PERSON, AuthorId, Check, Objection, Post, PostId, Record, Result, RuledOut, SeatId
from verifold.society import (
    Board,
    LabState,
    MapSection,
    Standing,
    active_fronts,
    active_proposals,
    budget_stop_reason,
    default_artifact_post,
    is_standing,
    standings,
    task_views,
    unanswered_asks,
)

__all__ = ('Handoff', 'build_handoff')

_RECENT: Final = 12


class Member(Record):
    """Report a seat's declared model, current plan and activity without private notes."""

    id: SeatId
    harness: str
    model: str
    family: str
    plan: str | None
    active: bool
    in_turn: bool
    left_reason: str | None
    left_seq: int | None


class Work(Record):
    """Identify an unfinished task and its current lease."""

    id: PostId
    text: str
    holder: SeatId | None
    until: datetime | None


class Evidence(Record):
    """Preserve the source thread, revision, artifact pins and present standing."""

    seq: int
    at: datetime
    standing: Standing
    has_body: bool
    post: Post


class Handoff(Record):
    """Summarize one lab for a new host or refresh a host's existing context."""

    state: LabState
    seq: int
    opened_at: datetime | None
    last_at: datetime | None
    daemon_pid: int | None
    woke_on: str | None
    stop_reason: str | None
    question: str
    deliverable: str
    deep_research: bool
    ends_at: datetime | None
    budget_tokens: int | None
    budget_dollars: float | None
    total_tokens: int
    total_cost_dollars: float
    seats: tuple[Member, ...]
    unanswered_asks: tuple[Post, ...]
    tasks: tuple[Work, ...]
    sections: tuple[MapSection, ...]
    posts: tuple[Evidence, ...]
    standing_changes: dict[PostId, Standing]
    omitted_posts: int
    closed_summary: str
    closed_proposal: PostId | None


def build_handoff(
    board: Board, now: datetime, *, daemon_pid: int | None, woke_on: str | None, since: int | None
) -> Handoff:
    """Select recent evidence on first contact and all public changes after an explicit cursor."""
    resolved = standings(board)
    fronts = {front.seat: front.headline for front in active_fronts(board, resolved) if front.plan_id}
    changes: dict[PostId, Standing] = {}
    if since is None:
        # Keep each researcher's findings visible even when one seat dominates the discussion.
        keep: set[PostId] = set()
        latest: dict[tuple[AuthorId, str, bool], PostId] = {}
        for entry in board.posts:
            post = entry.post
            if post.author == PERSON:
                keep.add(post.id)
            elif isinstance(post, Result | RuledOut | Check | Objection):
                latest[post.author, post.kind, is_standing(resolved[post.id])] = post.id
        keep.update(latest.values())
        keep.update(p.entry.post.id for p in active_proposals(board, resolved))
        keep.update(entry.post.id for entry in board.posts[-_RECENT:])
        if artifact := board.closed_proposal or default_artifact_post(board):
            keep.add(artifact)
        # Include the claim behind a recent challenge and the checks on selected claims.
        targets = {e.post.reply_to for e in board.posts if e.post.id in keep}
        entries = tuple(
            e
            for e in board.posts
            if e.post.id in keep
            or e.post.id in targets
            or (e.post.reply_to in keep and isinstance(e.post, Check | Objection))
        )
    else:
        entries = tuple(e for e in board.posts if e.seq > since)
        if entries and since:
            # Withdrawing a check can change a claim from before the cursor.
            previous = standings(replace(board, posts=board.posts[: -len(entries)]))
            changes = {pid: resolved[pid] for pid, old in previous.items() if old != resolved[pid]}
    reason = budget_stop_reason(board, now) if board.state == 'open' else None
    if board.state == 'open' and reason is None:
        if not any(s.active for s in board.seats):
            reason = 'all_seats_left'
        elif daemon_pid is None:
            reason = 'daemon_stopped'
    return Handoff(
        state=board.state,
        seq=board.seq,
        opened_at=board.opened_at,
        last_at=board.last_at,
        daemon_pid=daemon_pid,
        woke_on=woke_on,
        stop_reason=reason,
        question=board.question,
        deliverable=board.deliverable,
        deep_research=board.deep_research,
        ends_at=board.ends_at,
        budget_tokens=board.budget_tokens,
        budget_dollars=board.budget_dollars,
        total_tokens=board.total_tokens,
        total_cost_dollars=round(board.total_cost_dollars, 4),
        seats=tuple(
            Member(
                id=s.id,
                harness=s.harness,
                model=s.model,
                family=s.family,
                plan=fronts.get(s.id),
                active=bool(daemon_pid and s.active and board.state == 'open'),
                in_turn=bool(daemon_pid and s.active and s.in_turn and board.state == 'open'),
                left_reason=s.left_reason or None,
                left_seq=s.left_seq or None,
            )
            for s in board.seats
        ),
        unanswered_asks=tuple(e.post for e in unanswered_asks(board)),
        tasks=tuple(
            Work(id=t.entry.post.id, text=t.entry.post.text, holder=t.holder, until=t.lease.until if t.lease else None)
            for t in task_views(board, now, resolved)
            if t.status in {'open', 'claimed'}
        ),
        sections=tuple(s for s in board.sections if s.updated_seq > (since or 0)),
        posts=tuple(
            Evidence(
                seq=e.seq,
                at=e.at,
                standing=resolved[e.post.id],
                has_body=bool(e.post.body),
                post=e.post,
            )
            for e in entries
        ),
        standing_changes=changes,
        omitted_posts=len(board.posts) - len(entries) if since is None else 0,
        closed_summary=board.closed_summary,
        closed_proposal=board.closed_proposal,
    )
