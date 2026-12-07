"""Human-scannable and JSON-serializable formatters for CLI `status` and `watch`."""

from datetime import datetime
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
from verifold.protocol.ids import PostId
from verifold.protocol.posts import Check, Record, Result
from verifold.society import (
    Board,
    LabState,
    Standing,
    active_fronts,
    active_proposals,
    is_standing,
    obstacle_views,
    standings,
    swarm_health,
    task_views,
    unanswered_asks,
)

__all__ = (
    'StatusSnapshot',
    'build_status_snapshot',
    'format_event_line',
    'format_status',
)


def _short(text: str, limit: int = 72) -> str:
    compact = ' '.join(text.split())
    return compact if len(compact) <= limit else compact[: limit - 3] + '...'


class StatusSnapshot(Record):
    """Structured `--json` status projection of a lab."""

    state: LabState
    seq: int
    daemon_pid: int | None = None
    woke_on: str | None = None
    question: str
    total_tokens: int
    total_cost_dollars: float
    unanswered_asks: tuple[str, ...]
    active_seats: tuple[str, ...]
    proposals: tuple[str, ...]
    results: tuple[str, ...]
    obstacles: tuple[str, ...]
    open_tasks: tuple[str, ...]
    map_sections: tuple[str, ...]


def build_status_snapshot(
    board: Board,
    now: datetime,
    *,
    daemon_pid: int | None = None,
    woke_on: str | None = None,
) -> StatusSnapshot:
    """Build a structured `StatusSnapshot` from `board` at `now`."""
    resolved = standings(board)
    asks = tuple(f'{e.post.id} ({e.post.thread} {e.post.author}): {e.post.text}' for e in unanswered_asks(board))
    seats = tuple(f'{f.seat} ({f.family}): {f.headline}' for f in active_fronts(board, resolved))
    proposals = tuple(
        f'{p.entry.post.id} ({p.standing}): {p.entry.post.text}' for p in active_proposals(board, resolved)
    )
    results = tuple(
        f'{e.post.id} ({resolved[e.post.id]}): {e.post.text}'
        for e in reversed(board.posts)
        if isinstance(e.post, Result) and is_standing(resolved[e.post.id])
    )
    obstacles = tuple(f'{o.entry.post.id} ({o.status}): {o.entry.post.text}' for o in obstacle_views(board, resolved))
    tasks = tuple(
        f'{t.entry.post.id} ({t.status}): {t.entry.post.text}'
        for t in task_views(board, now, resolved)
        if t.status in {'open', 'claimed'}
    )
    sections = tuple(f'{sec.key}@r{sec.rev}' for sec in board.sections)
    return StatusSnapshot(
        state=board.state,
        seq=board.seq,
        daemon_pid=daemon_pid,
        woke_on=woke_on,
        question=board.question,
        total_tokens=board.total_tokens,
        total_cost_dollars=round(board.total_cost_dollars, 4),
        unanswered_asks=asks,
        active_seats=seats,
        proposals=proposals,
        results=results,
        obstacles=obstacles,
        open_tasks=tasks,
        map_sections=sections,
    )


def _append_findings_and_tasks(
    lines: list[str],
    board: Board,
    now: datetime,
    resolved: dict[PostId, Standing],
) -> None:
    props = active_proposals(board, resolved)
    standing_res = [e for e in reversed(board.posts) if isinstance(e.post, Result) and is_standing(resolved[e.post.id])]
    if props or standing_res:
        lines.append('Proposals & standing results:')
        lines.extend(
            f'  [{p.entry.post.id}] proposal by {p.entry.post.author} ({p.standing})'
            + (f' commit={p.entry.post.commit[:12]}' if p.entry.post.commit else '')
            + f': {_short(p.entry.post.text, 56)}'
            for p in props[:4]
        )
        lines.extend(
            f'  [{r.post.id}] result by {r.post.author} ({resolved[r.post.id]})'
            + (f' commit={r.post.commit[:12]}' if r.post.commit else '')
            + f': {_short(r.post.text, 56)}'
            for r in standing_res[:4]
        )

    if obs := obstacle_views(board, resolved):
        lines.append(f'Ruled-out dead ends ({len(obs)}):')
        lines.extend(
            f'  [{o.entry.post.id}] ({o.status}'
            + (f' by {o.by}' if o.by else '')
            + f') {o.entry.post.author}: {_short(o.entry.post.text, 56)}'
            for o in obs[-4:]
        )

    active_tasks = [t for t in task_views(board, now, resolved) if t.status in {'open', 'claimed'}]
    if active_tasks or board.sections:
        lines.append('Active tasks & map:')
        lines.extend(
            f'  [{t.entry.post.id}] {t.entry.post.thread} '
            + (f'(claimed by {t.holder})' if t.status == 'claimed' else '(open)')
            + f': {_short(t.entry.post.text, 56)}'
            for t in active_tasks[:4]
        )
        if board.sections:
            lines.append('  Map: ' + ', '.join(f'{sec.key}@r{sec.rev}' for sec in board.sections))


def format_status(
    board: Board,
    now: datetime,
    *,
    daemon_pid: int | None = None,
    woke_on: str | None = None,
) -> str:
    """Format a single-screen human-readable lab summary (15 to 25 lines)."""
    if board.state == 'unopened':
        return 'No lab opened yet in this directory.'

    resolved = standings(board)
    daemon = f'daemon pid {daemon_pid}' if daemon_pid is not None else 'daemon stopped'
    spend = f'${board.total_cost_dollars:.2f}' + (f'/${board.budget_dollars:.2f}' if board.budget_dollars else '')
    tokens = f'{board.total_tokens} tok' + (f'/{board.budget_tokens}' if board.budget_tokens else '')
    mins_left = (
        f' | {max(0, int((board.ends_at - now).total_seconds() // 60))}m left'
        if (board.ends_at is not None and board.state == 'open')
        else ''
    )
    woke = f' | woke={woke_on}' if woke_on else ''

    lines = [
        f'Lab: {board.state} | {daemon} | seq={board.seq}{mins_left} | {spend} ({tokens}){woke}',
        f'Question: {_short(board.question, 100)}',
    ]
    if asks := unanswered_asks(board):
        lines.append(f'Needs you ({len(asks)} unanswered ask):')
        lines.extend(
            f'  [{a.post.id}] {a.post.thread} {a.post.author}: {_short(a.post.text, 64)} -> verifold say "..." --to {a.post.id}'
            for a in asks[:3]
        )
    if fronts := active_fronts(board, resolved):
        lines.append(f'Seats ({len(fronts)} active):')
        for front in fronts[:8]:
            seat_obj = board.seat(front.seat)
            busy = ' *running*' if seat_obj is not None and seat_obj.in_turn else ''
            tag = f'[{front.plan_id}] ' if front.plan_id else ''
            lines.append(f'  {front.seat} ({front.family}){busy}: {tag}{_short(front.headline, 64)}')

    _append_findings_and_tasks(lines, board, now, resolved)
    health = swarm_health(board, now)
    lines.append(
        f'Balance: {health.thread_count} threads (busiest {health.busiest_thread_share:.0%}) | '
        f'{health.cross_seat_builds} cross-seat builds | {health.open_tasks} open tasks'
    )
    return '\n'.join(lines)


def format_event_line(event: Event) -> str:
    """Format one committed event as a single-line `verifold watch` entry."""
    prefix = f'[{event.at.strftime("%H:%M:%S")} #{event.seq}]'
    match event:
        case LabOpened():
            detail = f'opened     {_short(event.question, 76)}'
        case LabClosed():
            prop = f' proposal={event.proposal}' if event.proposal else ''
            detail = f'closed     by {event.by}{prop} {_short(event.summary, 56)}'.rstrip()
        case LabUpdated():
            detail = f'limits     updated by {event.by}'
        case AgentJoined():
            detail = f'joined     {event.agent} ({event.harness}/{event.model}, {event.family})'
        case AgentLeft():
            detail = f'left       {event.agent} {_short(event.reason, 56)}'.rstrip()
        case Posted():
            post = event.post
            sha = f' commit={post.commit[:12]}' if post.commit else ''
            extra = f' ({post.method}={post.outcome})' if isinstance(post, Check) else ''
            detail = f'{post.kind:<10} {post.author} [{post.id} in {post.thread}]{extra}{sha}: {_short(post.text, 60)}'
        case TaskClaimed():
            verb = 'released' if event.released else 'claimed'
            detail = f'claim      {event.agent} {verb} [{event.task}]'
        case MapUpdated():
            detail = f'map        {event.author} updated {event.section}@r{event.rev}'
        case NotesUpdated():
            detail = f'notes      {event.agent} saved notes ({len(event.content)} chars)'
        case TurnStarted():
            detail = f'turn+      {event.agent} started turn'
        case TurnEnded():
            detail = f'turn-      {event.agent} ended ({event.tokens} tok, ${event.cost_dollars:.2f})'
        case _:
            assert_never(event)
    return f'{prefix} {detail}'
