"""Lock-free incremental byte-offset tailing and line formatter for `verifold watch`."""

import asyncio
from pathlib import Path
from typing import assert_never

from pydantic import ValidationError

from verifold.protocol import (
    EVENT_ADAPTER,
    AgentJoined,
    AgentLeft,
    Check,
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
from verifold.server import clip
from verifold.store import CorruptRecord, StoreError, read_events

__all__ = (
    'format_event_line',
    'run_watch',
)


def format_event_line(event: Event) -> str:
    """Format one committed event as a single-line `verifold watch` entry."""
    prefix = f'[{event.at.strftime("%H:%M:%S")} #{event.seq}]'
    match event:
        case LabOpened():
            detail = f'opened     {clip(event.question, 76)}'
        case LabClosed():
            prop = f' proposal={event.proposal}' if event.proposal else ''
            detail = f'closed     by {event.by}{prop} {clip(event.summary, 56)}'.rstrip()
        case LabUpdated():
            detail = f'limits     updated by {event.by}'
        case AgentJoined():
            detail = f'joined     {event.agent} ({event.harness}/{event.model}, {event.family})'
        case AgentLeft():
            detail = f'left       {event.agent} {clip(event.reason, 56)}'.rstrip()
        case Posted():
            post = event.post
            sha = f' commit={post.commit[:12]}' if post.commit else ''
            extra = f' ({post.method}={post.outcome})' if isinstance(post, Check) else ''
            detail = f'{post.kind:<10} {post.author} [{post.id} in {post.thread}]{extra}{sha}: {clip(post.text, 60)}'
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


def _read_watch_batch(
    record_path: Path,
    offset: int,
    seen: int,
    *,
    initialized: bool,
) -> tuple[int, int, bool, list[tuple[bytes, Event]]]:
    if record_path.parent.is_symlink() or record_path.is_symlink():
        raise StoreError(f'Refusing to watch symlinked record path {record_path}.')
    if not record_path.is_file():
        return offset, seen, initialized, []

    if not initialized:
        all_events = read_events(record_path)
        seen = max(0, (all_events[-1].seq - 10) if all_events else 0)
        initialized = True

    with record_path.open('rb') as handle:
        handle.seek(0, 2)
        size = handle.tell()
        if size < offset:
            offset = 0
        handle.seek(offset)
        chunk = handle.read()

    if b'\n' not in chunk:
        return offset, seen, initialized, []

    complete, _, _ = chunk.rpartition(b'\n')
    new_offset = offset + len(complete) + 1
    parsed: list[tuple[bytes, Event]] = []
    for raw_line in complete.split(b'\n'):
        try:
            event = EVENT_ADAPTER.validate_json(raw_line)
        except ValidationError as error:
            raise CorruptRecord(f'Invalid event in {record_path}: {error}') from error
        parsed.append((raw_line, event))
    return new_offset, seen, initialized, parsed


async def run_watch(
    record_path: Path,
    *,
    since: int | None = None,
    no_follow: bool = False,
    as_json: bool = False,
    stop_event: asyncio.Event | None = None,
) -> int:
    """Tail `record_path` lock-free by incremental byte offset until `LabClosed`, `stop_event`, or `--no-follow`."""
    offset = 0
    seen = since if since is not None else -1
    initialized = since is not None
    interval = 0.05 if stop_event is not None else 0.2

    while True:
        stopping = stop_event is not None and stop_event.is_set()
        offset, seen, initialized, batch = await asyncio.to_thread(
            _read_watch_batch, record_path, offset, seen, initialized=initialized
        )
        for raw_line, event in batch:
            if event.seq > seen:
                seen = event.seq
                print(raw_line.decode('utf-8') if as_json else format_event_line(event), flush=True)
            if isinstance(event, LabClosed):
                return 0
        if no_follow or stopping:
            return 0
        if stop_event is None:
            await asyncio.sleep(interval)
        else:
            try:
                async with asyncio.timeout(interval):
                    await stop_event.wait()
            except TimeoutError:
                pass
