"""Compact deterministic text formatters for MCP tool responses."""

from collections.abc import Sequence
from datetime import datetime
from typing import Final

from verifold.protocol.ids import PostId, SeatId, SectionKey, ThreadId
from verifold.protocol.posts import Result
from verifold.society import (
    Board,
    PostEntry,
    Standing,
    active_fronts,
    active_proposals,
    is_standing,
    obstacle_views,
    standings,
    task_views,
)
from verifold.society.errors import AdmissionRefused

__all__ = (
    'format_brief',
    'format_map',
    'format_post_ack',
    'format_thread',
    'format_threads',
)

MAX_PROPOSALS_SHOWN: Final = 4
MAX_RESULTS_SHOWN: Final = 5
MAX_OBSTACLES_SHOWN: Final = 6
MAX_TASKS_SHOWN: Final = 5
MAX_SINCE_DELTA: Final = 8
MAX_NOTES_PREVIEW: Final = 280


def _clip(text: str, limit: int = 72) -> str:
    compact = ' '.join(text.split())
    return compact if len(compact) <= limit else compact[: limit - 3] + '...'


def _post_summary_line(entry: PostEntry, standing: Standing, *, full_sha: bool = False) -> str:
    post = entry.post
    parts = [f'[{post.id}] seq={entry.seq} {post.kind} by {post.author}']
    if standing != 'open':
        parts.append(f'({standing})')
    if post.reply_to is not None:
        parts.append(f're:{post.reply_to}')
    if post.commit is not None:
        sha = post.commit if full_sha else post.commit[:12]
        parts.append(f'commit={sha}')
    return ' '.join(parts) + f': {_clip(post.text, 80)}'


def _append_capped(lines: list[str], heading: str, items: Sequence[str], limit: int) -> None:
    if not items:
        return
    lines.append(heading)
    lines.extend(items[:limit])
    if len(items) > limit:
        lines.append(f'  (+{len(items) - limit} more)')


def format_brief(board: Board, caller: SeatId, now: datetime, *, since: int = 0) -> str:
    """Render a bounded orientation digest and optional `since` delta feed for `caller`."""
    resolved = standings(board)
    lines = [
        f'Lab seq={board.seq} state={board.state} lease={board.lease_minutes}m caller={caller}',
        f'Question: {_clip(board.question, 200)}',
    ]

    fronts = [
        f'  - {f.seat} ({f.family}): {_clip(f.headline, 60)}' + (f' [{f.plan_id}]' if f.plan_id else '')
        for f in active_fronts(board, resolved)
    ]
    _append_capped(lines, 'Active fronts:', fronts, 8)

    proposals = [
        f'  - [{p.entry.post.id}] {p.entry.post.author} ({p.standing})'
        + (f' commit={p.entry.post.commit[:12]}' if p.entry.post.commit else '')
        + f': {_clip(p.entry.post.text, 56)}'
        for p in active_proposals(board, resolved)
    ]
    _append_capped(lines, 'Proposals:', proposals, MAX_PROPOSALS_SHOWN)

    results = [
        f'  - [{e.post.id}] {e.post.thread} {e.post.author} ({resolved[e.post.id]})'
        + (f' commit={e.post.commit[:12]}' if e.post.commit else '')
        + f': {_clip(e.post.text, 56)}'
        for e in reversed(board.posts)
        if isinstance(e.post, Result) and is_standing(resolved[e.post.id])
    ]
    _append_capped(lines, 'Standing results:', results, MAX_RESULTS_SHOWN)

    obstacles = [
        f'  - [{o.entry.post.id}] ({o.status}'
        + (f' by {o.by}' if o.by else '')
        + f') {o.entry.post.author}: {_clip(o.entry.post.text, 56)}'
        for o in reversed(obstacle_views(board, resolved))
    ]
    _append_capped(lines, 'Ruled-out dead ends:', obstacles, MAX_OBSTACLES_SHOWN)

    open_tasks = [
        f'  - [{t.entry.post.id}] {t.entry.post.thread} '
        + (
            f'(claimed by {t.holder} until {t.lease.until.strftime("%H:%MZ")})'
            if t.status == 'claimed' and t.lease is not None
            else '(open)'
        )
        + f': {_clip(t.entry.post.text, 56)}'
        for t in task_views(board, now, resolved)
        if t.status in {'open', 'claimed'}
    ]
    _append_capped(lines, 'Active tasks:', open_tasks, MAX_TASKS_SHOWN)

    if board.sections:
        tags = ', '.join(f'{sec.key}@r{sec.rev}' for sec in board.sections)
        lines.append(f'Map sections: {tags}')

    seat = board.seat(caller)
    if seat is not None and seat.notes:
        preview = _clip(seat.notes, MAX_NOTES_PREVIEW)
        extra = (
            f' (+{len(seat.notes) - MAX_NOTES_PREVIEW} chars; call notes())'
            if len(seat.notes) > MAX_NOTES_PREVIEW
            else ''
        )
        lines.append(f'Your notes: {preview}{extra}')

    if since > 0:
        deltas = [entry for entry in board.posts if entry.seq > since]
        if deltas:
            shown = deltas[-MAX_SINCE_DELTA:]
            skipped = len(deltas) - len(shown)
            label = (
                f'Recent posts (since={since}):'
                if skipped == 0
                else f'Recent posts (newest {len(shown)}, +{skipped} older):'
            )
            lines.append(label)
            lines.extend('  ' + _post_summary_line(entry, resolved[entry.post.id]) for entry in shown)

    return '\n'.join(lines)


def format_threads(board: Board) -> str:
    """List every thread with its post count and latest post sequence number."""
    if not board.threads:
        return 'No threads yet.'
    lines: list[str] = []
    for item in board.threads:
        thread_posts = [entry for entry in board.posts if entry.post.thread == item.id]
        latest = thread_posts[-1] if thread_posts else None
        tail = f'latest seq={latest.seq} by {latest.post.author}' if latest is not None else 'empty'
        lines.append(f'{item.id}: {item.title} ({len(thread_posts)} posts, {tail})')
    return '\n'.join(lines)


def format_thread(board: Board, thread_id: ThreadId, *, since: int = 0, full: bool = False) -> str:
    """Format posts in `thread_id` after `since`, including bodies when `full=True`."""
    target = board.thread(thread_id)
    if target is None:
        raise AdmissionRefused(f'Unknown thread {thread_id}.')
    resolved = standings(board)
    entries = [entry for entry in board.posts if entry.post.thread == thread_id and entry.seq > since]
    lines = [f'# {target.id}: {target.title} (seq={board.seq}, {len(entries)} posts shown)']
    for entry in entries:
        post = entry.post
        header = _post_summary_line(entry, resolved[post.id], full_sha=True)
        if post.builds_on:
            header += f' builds_on={",".join(post.builds_on)}'
        if post.files:
            header += f' files={",".join(post.files)}'
        if post.body and not full:
            header += f' (+body {len(post.body)} chars)'
        lines.append(header)
        if full and post.body:
            lines.extend(f'    {body_line}' for body_line in post.body.splitlines())
    return '\n'.join(lines)


def format_map(board: Board, section: SectionKey | None = None) -> str:
    """Format either the keyed map index or one full `MapSection`."""
    if section is None:
        if not board.sections:
            return 'Map is empty. Create a section with map(section=..., content=..., rev=0).'
        return '\n'.join(
            f'{item.key} (rev {item.rev}, by {item.author}, seq={item.updated_seq}): {_clip(item.content, 80)}'
            for item in board.sections
        )
    found = board.section(section)
    if found is None:
        raise AdmissionRefused(f'Unknown map section {section}.')
    return f'# {found.key} (rev {found.rev}, by {found.author}, seq={found.updated_seq})\n{found.content}'


def format_post_ack(post_id: PostId, thread_id: ThreadId, seq: int) -> str:
    """Format a compact confirmation line after recording a post."""
    return f'Recorded {post_id} in {thread_id} at seq={seq}.'
