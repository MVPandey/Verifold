"""Human-scannable and JSON-serializable formatters for CLI `status`."""

from datetime import datetime

from verifold.protocol.ids import PostId
from verifold.protocol.posts import Record, Result
from verifold.server.views import clip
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
    'format_status',
)


class StatusSnapshot(Record):
    """Structured `--json` status projection of a lab."""

    state: LabState
    seq: int
    daemon_pid: int | None = None
    woke_on: str | None = None
    question: str
    deliverable: str = ''
    deep_research: bool = False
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
        deliverable=board.deliverable,
        deep_research=board.deep_research,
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
            + f': {clip(p.entry.post.text, 56)}'
            for p in props[:4]
        )
        lines.extend(
            f'  [{r.post.id}] result by {r.post.author} ({resolved[r.post.id]})'
            + (f' commit={r.post.commit[:12]}' if r.post.commit else '')
            + f': {clip(r.post.text, 56)}'
            for r in standing_res[:4]
        )

    if obs := obstacle_views(board, resolved):
        lines.append(f'Ruled-out dead ends ({len(obs)}):')
        lines.extend(
            f'  [{o.entry.post.id}] ({o.status}'
            + (f' by {o.by}' if o.by else '')
            + f') {o.entry.post.author}: {clip(o.entry.post.text, 56)}'
            for o in obs[-4:]
        )

    active_tasks = [t for t in task_views(board, now, resolved) if t.status in {'open', 'claimed'}]
    if active_tasks or board.sections:
        lines.append('Active tasks & map:')
        lines.extend(
            f'  [{t.entry.post.id}] {t.entry.post.thread} '
            + (f'(claimed by {t.holder})' if t.status == 'claimed' else '(open)')
            + f': {clip(t.entry.post.text, 56)}'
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
        f'Question: {clip(board.question, 100)}',
    ]
    if board.deliverable:
        lines.append(f'Deliverable: {clip(board.deliverable, 100)}')
    if asks := unanswered_asks(board):
        lines.append(f'Unanswered requests ({len(asks)}):')
        lines.extend(
            f'  [{a.post.id}] {a.post.thread} {a.post.author}: {clip(a.post.text, 64)} -> verifold say "..." --to {a.post.id}'
            for a in asks[:3]
        )
    if fronts := active_fronts(board, resolved):
        lines.append(f'Seats ({len(fronts)}):')
        for front in fronts[:8]:
            seat_obj = board.seat(front.seat)
            busy = ' *running*' if daemon_pid and board.state == 'open' and seat_obj and seat_obj.in_turn else ''
            tag = f'[{front.plan_id}] ' if front.plan_id else ''
            lines.append(f'  {front.seat} ({front.family}){busy}: {tag}{clip(front.headline, 64)}')

    _append_findings_and_tasks(lines, board, now, resolved)
    health = swarm_health(board, now)
    lines.append(
        f'Balance: {health.thread_count} threads (busiest {health.busiest_thread_share:.0%}) | '
        f'{health.cross_seat_builds} cross-seat builds | {health.open_tasks} open tasks'
    )
    return '\n'.join(lines)
