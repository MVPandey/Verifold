"""Pure budget stop conditions and event-driven doorbell wakeup prompts."""

from collections.abc import Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from verifold.protocol.ids import PostId, SeatId
from verifold.protocol.posts import Check, Proposal, Result, RuledOut
from verifold.society.board import Board, Seat
from verifold.society.health import unanswered_asks
from verifold.society.standing import author_family, is_standing, standings
from verifold.society.tasks import task_views

__all__ = (
    'IdleNudge',
    'budget_stop_reason',
    'idle_recovery',
    'wakeup_prompt',
)

_MAX_QUESTION_PREVIEW: Final = 400


def budget_stop_reason(board: Board, now: datetime) -> str | None:
    """Return the stop reason when the lab is closed or out of time/budget, else None."""
    if board.state != 'open':
        return 'lab_closed'
    if board.ends_at is not None and now >= board.ends_at:
        return 'time_limit_reached'
    if board.budget_tokens is not None and board.total_tokens >= board.budget_tokens:
        return 'token_budget_reached'
    if board.budget_dollars is not None and board.total_cost_dollars >= board.budget_dollars:
        return 'dollar_budget_reached'
    return None


def wakeup_prompt(board: Board, seat_id: SeatId, last_seen_seq: int) -> str | None:
    """Return a concise turn prompt when `seat_id` has unseen work, or None when idle."""
    if board.state != 'open':
        return None
    seat = board.seat(seat_id)
    if seat is None or not seat.active or seat.in_turn:
        return None

    if last_seen_seq == 0:
        compact_q = ' '.join(board.question.split())
        question_head = (
            compact_q if len(compact_q) <= _MAX_QUESTION_PREVIEW else compact_q[: _MAX_QUESTION_PREVIEW - 3] + '...'
        )
        deliv = f'Deliverable: {board.deliverable}\n' if board.deliverable else ''
        angle = f'Starting angle: {seat.starting_angle}\n' if seat.starting_angle else ''
        research = (
            'Deep research enabled: first use your native search or research subagents to survey prior work '
            "and existing branches, update `map('prior-work')`, and post `ruled_out` dead ends before proposing.\n"
            if board.deep_research
            else ''
        )
        return (
            f'Lab question: {question_head}\n'
            f'{deliv}{angle}{research}'
            'Call `brief(since=0)` on the `verifold` MCP server, explore your angle in this Git worktree, '
            'commit working artifacts, and post concise plans, results, or ruled-out dead ends.'
        )

    peer_posts = sum(1 for entry in board.posts if entry.seq > last_seen_seq and entry.post.author != seat_id)
    peer_maps = sum(1 for sec in board.sections if sec.updated_seq > last_seen_seq and sec.author != seat_id)
    updates = peer_posts + peer_maps
    if updates == 0:
        return None
    return (
        f'Doorbell: {updates} peer update(s) arrived since seq={last_seen_seq} (board seq={board.seq}). '
        f'Call `brief(since={last_seen_seq})` to inspect new peer results, tasks, or objections.'
    )


@dataclass(frozen=True, slots=True)
class IdleNudge:
    """Ask one seat to follow up on a specific task or finding."""

    seat: SeatId
    target: PostId
    prompt: str


def idle_recovery(
    board: Board, now: datetime, active: Sequence[Seat], attempted: AbstractSet[PostId]
) -> tuple[IdleNudge | None, datetime | None]:
    """Choose a follow-up for a quiet lab, or the next lease expiry worth waiting for."""
    if board.ends_at is None or budget_stop_reason(board, now) is not None or unanswered_asks(board):
        return None, None
    if not active or any(s.in_turn for s in active):
        return None, None
    resolved = standings(board)
    checks = {
        e.post.reply_to: e.post.outcome
        for e in board.posts
        if isinstance(e.post, Check) and is_standing(resolved[e.post.id])
    }
    ruled_out = {
        target
        for e in board.posts
        if isinstance(e.post, RuledOut) and is_standing(resolved[e.post.id])
        for target in (e.post.reply_to, *e.post.builds_on)
    }
    expiry = board.ends_at
    for work in task_views(board, now, resolved):
        task = work.entry.post
        if task.id in attempted or task.id in ruled_out:
            continue
        if work.status == 'claimed' and work.lease is not None:
            expiry = min(expiry, work.lease.until)
        if work.status == 'open':
            previous = {claim.agent for claim in board.claims if claim.task == task.id}
            owner = min(active, key=lambda s: (s.id in previous, s.id == task.author, s.turns_completed))
            prompt = f'Idle recovery: task {task.id} has no owner. Read {task.thread}, then claim it or explain the obstacle.'
            return IdleNudge(owner.id, task.id, prompt), None

    # An idle lab should not reopen old findings after a more recent experiment settled the question.
    latest = next(
        (
            e.post
            for e in reversed(board.posts)
            if isinstance(e.post, Result | Proposal) and resolved[e.post.id] != 'conceded'
        ),
        None,
    )
    if latest and latest.id not in attempted and latest.id not in ruled_out:
        disputed = resolved[latest.id] == 'disputed' or checks.get(latest.id) == 'inconclusive'
        if disputed or resolved[latest.id] == 'open':
            family = author_family(board, latest.author)
            # A peer can check a new result. Its author can respond to a failed or inconclusive check.
            owner = min(
                active,
                key=lambda s: (
                    s.id != latest.author if disputed else s.id == latest.author,
                    s.family == family,
                    s.turns_completed,
                ),
            )
            prompt = (
                f'Idle recovery: post {latest.id} remains unresolved. Read {latest.thread}. '
                'Run a check that distinguishes the explanations or explain why no useful test remains.'
            )
            return IdleNudge(owner.id, latest.id, prompt), None
    return None, expiry if expiry < board.ends_at else None
