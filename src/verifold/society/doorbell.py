"""Pure budget stop conditions and event-driven doorbell wakeup prompts."""

from datetime import datetime
from typing import Final

from verifold.protocol.ids import SeatId
from verifold.society.board import Board

__all__ = (
    'budget_stop_reason',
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
