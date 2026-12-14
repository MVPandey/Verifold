"""Pure budget stop conditions, event-driven doorbell prompts, and bounded idle recovery."""

from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import Final, Literal

from verifold.protocol.ids import PostId, SeatId
from verifold.protocol.posts import Check, Proposal, Result, RuledOut
from verifold.society.board import Board, PostEntry, Seat
from verifold.society.health import unanswered_asks
from verifold.society.standing import Standing, active_proposals, author_family, is_standing, standings
from verifold.society.tasks import task_views

__all__ = (
    'MAX_TARGET_NUDGES',
    'IdleNudge',
    'IdleReason',
    'IdleStateKey',
    'IdleTargetKey',
    'budget_stop_reason',
    'idle_recovery_nudge',
    'next_idle_wakeup',
    'wakeup_prompt',
)

MAX_TARGET_NUDGES: Final = 2
_MAX_QUESTION_PREVIEW: Final = 400

type IdleReason = Literal['open_task', 'inconclusive_result']
type IdleStateKey = tuple[int, tuple[PostId, ...]]
type IdleTargetKey = tuple[IdleReason, PostId]
type _PostSets = tuple[set[PostId], set[PostId], set[PostId]]

_EMPTY_COUNTS: Final[Mapping[IdleTargetKey, int]] = MappingProxyType({})


@dataclass(frozen=True, slots=True)
class IdleNudge:
    """Bounded one-seat wakeup decision for an idle time-bounded lab with unfinished work."""

    seat: SeatId
    reason: IdleReason
    target: PostId
    state_key: IdleStateKey
    prompt: str


@dataclass(frozen=True, slots=True)
class _IdleContext:
    board: Board
    active: tuple[Seat, ...]
    resolved: Mapping[PostId, Standing]
    seen_seq: Mapping[SeatId, int]
    state_key: IdleStateKey
    nudge_counts: Mapping[IdleTargetKey, int]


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


def next_idle_wakeup(board: Board, now: datetime) -> datetime | None:
    """Return the earliest future task-lease expiry before `board.ends_at`, or None."""
    if board.ends_at is None or budget_stop_reason(board, now) is not None or unanswered_asks(board):
        return None
    expiries = [
        view.lease.until
        for view in task_views(board, now)
        if view.status == 'claimed'
        and view.lease is not None
        and (view.holder is None or (holder := board.seat(view.holder)) is None or not holder.in_turn)
        and now < view.lease.until < board.ends_at
    ]
    return min(expiries, default=None)


def _linked_refs(entry: PostEntry) -> tuple[PostId, ...]:
    return (*entry.post.builds_on, *((entry.post.reply_to,) if entry.post.reply_to is not None else ()))


def _unresolved_post_sets(board: Board, resolved: Mapping[PostId, Standing]) -> _PostSets:
    superseded: set[PostId] = set()
    ruled_out: set[PostId] = set()
    for entry in board.posts:
        if isinstance(entry.post, Result | Proposal) and is_standing(resolved[entry.post.id]):
            superseded.update(_linked_refs(entry))
        elif isinstance(entry.post, RuledOut) and resolved[entry.post.id] != 'conceded':
            ruled_out.update(_linked_refs(entry))

    verified_seq = max(
        (e.seq for e in board.posts if isinstance(e.post, Result) and resolved[e.post.id] in {'checked', 'upheld'}),
        default=0,
    )
    excluded = superseded | ruled_out
    inconclusive: set[PostId] = set()
    for entry in board.posts:
        pid = entry.post.id
        if not isinstance(entry.post, Result | Proposal) or resolved[pid] in {'conceded', 'upheld'} or pid in excluded:
            continue
        checks = [
            (chk.seq, chk.post)
            for chk in board.posts
            if isinstance(chk.post, Check)
            and chk.post.reply_to == pid
            and resolved[chk.post.id] != 'conceded'
            and chk.post.id not in excluded
        ]
        if (
            checks
            and checks[-1][1].outcome == 'inconclusive'
            and (isinstance(entry.post, Proposal) or checks[-1][0] > verified_seq)
        ):
            inconclusive.add(pid)
    return inconclusive, superseded, ruled_out


def _pick_open_task_nudge(ctx: _IdleContext, open_tasks: Sequence[PostEntry]) -> IdleNudge | None:
    eligible = [e for e in open_tasks if ctx.nudge_counts.get(('open_task', e.post.id), 0) < MAX_TARGET_NUDGES]
    if not eligible:
        return None
    target_entry = min(eligible, key=lambda e: (ctx.nudge_counts.get(('open_task', e.post.id), 0), e.seq))
    tid, author = target_entry.post.id, target_entry.post.author
    abandoned_by = {c.agent for c in ctx.board.claims if c.task == tid} | {
        e.post.author for e in ctx.board.posts if isinstance(e.post, RuledOut) and e.post.reply_to == tid
    }
    chosen = min(ctx.active, key=lambda s: (s.id in abandoned_by, s.id == author, s.turns_completed, s.id))
    prompt = (
        f'Idle recovery: task {tid} remains open with no active lease (board seq={ctx.board.seq}). '
        f'Call `brief(since={ctx.seen_seq.get(chosen.id, 0)})` and claim {tid}, rule it out, '
        'or post a standing proposal.'
    )
    return IdleNudge(seat=chosen.id, reason='open_task', target=tid, state_key=ctx.state_key, prompt=prompt)


def _pick_inconclusive_nudge(ctx: _IdleContext, sets: _PostSets) -> IdleNudge | None:
    inconclusive, superseded, ruled_out = sets
    candidates = [e for e in reversed(ctx.board.posts) if e.post.id in inconclusive]
    candidates.extend(
        p.entry
        for p in reversed(active_proposals(ctx.board, ctx.resolved))
        if p.standing == 'disputed' and p.entry.post.id not in inconclusive
    )
    latest_res = next(
        (e for e in reversed(ctx.board.posts) if isinstance(e.post, Result) and ctx.resolved[e.post.id] != 'conceded'),
        None,
    )
    if (
        latest_res is not None
        and (lid := latest_res.post.id) not in (inconclusive | superseded | ruled_out)
        and ctx.resolved[lid] in {'open', 'disputed'}
    ):
        candidates.append(latest_res)

    target_entry = next(
        (e for e in candidates if ctx.nudge_counts.get(('inconclusive_result', e.post.id), 0) < MAX_TARGET_NUDGES),
        None,
    )
    if target_entry is None:
        return None

    tid, author = target_entry.post.id, target_entry.post.author
    target_fam = author_family(ctx.board, author)
    if tid in inconclusive or ctx.resolved[tid] == 'disputed':
        challengers = {
            e.post.author for e in ctx.board.posts if e.post.reply_to == tid and ctx.resolved[e.post.id] != 'conceded'
        }
        chosen = min(
            ctx.active,
            key=lambda s: (s.id != author, s.id in challengers, s.family == target_fam, s.turns_completed, s.id),
        )
    else:
        chosen = min(ctx.active, key=lambda s: (s.id == author, s.family == target_fam, s.turns_completed, s.id))

    prompt = (
        f'Idle recovery: post {tid} remains unresolved without a standing proposal (board seq={ctx.board.seq}). '
        f'Call `brief(since={ctx.seen_seq.get(chosen.id, 0)})` to check {tid}, post a follow-up result, '
        'or post a proposal.'
    )
    return IdleNudge(seat=chosen.id, reason='inconclusive_result', target=tid, state_key=ctx.state_key, prompt=prompt)


def idle_recovery_nudge(
    board: Board,
    now: datetime,
    seen_seq: Mapping[SeatId, int],
    *,
    nudged_states: AbstractSet[IdleStateKey] = frozenset(),
    nudge_counts: Mapping[IdleTargetKey, int] = _EMPTY_COUNTS,
) -> IdleNudge | None:
    """Return one bounded recovery nudge when a time-bounded lab goes idle with unfinished work."""
    active = tuple(s for s in board.seats if s.active)
    eligible_board = (
        board.ends_at is not None
        and budget_stop_reason(board, now) is None
        and bool(active)
        and not any(s.in_turn for s in active)
        and all(wakeup_prompt(board, s.id, seen_seq.get(s.id, 0)) is None for s in active)
        and not unanswered_asks(board)
    )
    if not eligible_board:
        return None

    resolved = standings(board)
    sets = _unresolved_post_sets(board, resolved)
    if any(is_standing(p.standing) and p.entry.post.id not in sets[0] for p in active_proposals(board, resolved)):
        return None

    open_tasks = tuple(view.entry for view in task_views(board, now, resolved) if view.status == 'open')
    substantive_seq = max((*(e.seq for e in board.posts), *(s.updated_seq for s in board.sections)), default=0)
    state_key: IdleStateKey = (substantive_seq, tuple(e.post.id for e in open_tasks))
    if state_key in nudged_states:
        return None

    ctx = _IdleContext(board, active, resolved, seen_seq, state_key, nudge_counts)
    return _pick_open_task_nudge(ctx, open_tasks) or _pick_inconclusive_nudge(ctx, sets)
