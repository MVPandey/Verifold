"""Implementation of `stop`, `close`, `say`, `steer`, `watch`, `diff`, and `apply` CLI commands."""

import argparse
import asyncio
import json
import time
from datetime import timedelta
from pathlib import Path

from verifold.cli_start import load_board_if_exists
from verifold.protocol import EVENT_ADAPTER, PERSON, AgentLeft, LabClosed, LabUpdated
from verifold.runner import ApplyOptions, GitWorkspace, apply_artifact, diff_artifact
from verifold.server import (
    CloseRequest,
    ControlClient,
    LabHub,
    PostDraft,
    SayRequest,
    ServerError,
    SteerRequest,
    format_event_line,
)
from verifold.store import RecordFile, read_events, running_server

__all__ = (
    'run_apply_or_diff',
    'run_close_or_stop',
    'run_say_or_steer',
    'run_watch',
)


async def run_close_or_stop(args: argparse.Namespace, project_dir: Path, *, mode: str) -> int:
    """Execute `verifold stop` or `verifold close` online or offline."""
    lab_dir = project_dir / '.verifold'
    server_path = lab_dir / 'server.json'
    record_path = lab_dir / 'record.jsonl'

    if (live := running_server(server_path)) is not None:
        client = ControlClient(live.port, live.control_token)
        req = CloseRequest(
            mode='stop' if mode == 'stop' else 'close',
            proposal=getattr(args, 'proposal', None),
            summary=getattr(args, 'summary', ''),
        )
        resp = client.close(req)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and running_server(server_path) is not None:
            await asyncio.sleep(0.02)
        if args.as_json:
            print(resp.model_dump_json())
        else:
            verb = 'Paused daemon' if mode == 'stop' else 'Closed lab'
            print(f'{verb} at seq={resp.seq} (state={resp.state}).')
        return 0

    if mode == 'stop':
        raise ServerError('No running Verifold daemon found.')

    with RecordFile(record_path) as record:
        hub = LabHub(record)
        if hub.board.state != 'open':
            raise ServerError(f'Cannot close lab in state {hub.board.state}.')
        await hub.commit(
            lambda _b, seq, at: LabClosed(seq=seq, at=at, by=PERSON, proposal=args.proposal, summary=args.summary)
        )
        seq = hub.board.seq
    print(json.dumps({'seq': seq, 'state': 'closed'}) if args.as_json else f'Closed lab at seq={seq}.')
    return 0


async def _run_say(args: argparse.Namespace, record_path: Path, server_path: Path) -> int:
    say_req = SayRequest(
        text=args.text,
        kind=args.kind,
        body=args.body,
        thread=args.thread,
        title=args.title,
        reply_to=args.reply_to,
        builds_on=tuple(args.builds_on),
    )
    if (live := running_server(server_path)) is not None:
        resp = ControlClient(live.port, live.control_token).say(say_req)
        print(
            resp.model_dump_json() if args.as_json else f'Posted {resp.post_id} in {resp.thread_id} at seq={resp.seq}.'
        )
        return 0
    with RecordFile(record_path) as record:
        hub = LabHub(record)
        title = say_req.title if (say_req.title or say_req.thread or say_req.reply_to) else say_req.text[:80]
        ev = await hub.record_post(
            PERSON,
            PostDraft(
                kind=say_req.kind,
                text=say_req.text,
                body=say_req.body,
                thread=say_req.thread,
                title=title,
                reply_to=say_req.reply_to,
                builds_on=say_req.builds_on,
            ),
        )
    print(
        json.dumps({'seq': ev.seq, 'post_id': ev.post.id, 'thread_id': ev.post.thread})
        if args.as_json
        else f'Posted {ev.post.id} in {ev.post.thread} at seq={ev.seq}.'
    )
    return 0


async def run_say_or_steer(args: argparse.Namespace, project_dir: Path) -> int:
    """Execute `verifold say` or `verifold steer` via live daemon or offline record."""
    lab_dir = project_dir / '.verifold'
    record_path = lab_dir / 'record.jsonl'
    server_path = lab_dir / 'server.json'
    if args.command == 'say':
        return await _run_say(args, record_path, server_path)

    raw_min = str(args.minutes).strip() if args.minutes is not None else ''
    add_min = int(raw_min[1:]) if raw_min.startswith('+') else None
    set_min = int(raw_min) if (raw_min and not raw_min.startswith('+')) else None

    steer_req = SteerRequest(
        add_spec=args.add_spec,
        angle=args.angle,
        remove_seat=args.remove_seat,
        add_minutes=add_min,
        set_minutes=set_min,
        budget_dollars=args.budget,
        budget_tokens=args.tokens,
    )
    if (live := running_server(server_path)) is not None:
        s_resp = ControlClient(live.port, live.control_token).steer(steer_req)
        print(s_resp.model_dump_json() if args.as_json else f'Steered lab at seq={s_resp.seq}.')
        return 0

    if steer_req.add_spec is not None:
        raise ServerError('Adding seats requires a running daemon (run verifold start --detach first).')
    with RecordFile(record_path) as record:
        hub = LabHub(record)
        if steer_req.remove_seat is not None:
            seat_to_remove = steer_req.remove_seat
            await hub.commit(
                lambda _b, seq, at: AgentLeft(seq=seq, at=at, agent=seat_to_remove, reason='Removed by person')
            )
        if any(v is not None for v in (add_min, set_min, steer_req.budget_dollars, steer_req.budget_tokens)):
            now = hub.now()
            ends = (
                (max(now, hub.board.ends_at) if hub.board.ends_at else now) + timedelta(minutes=add_min)
                if add_min is not None
                else (now + timedelta(minutes=set_min) if set_min is not None else None)
            )
            await hub.commit(
                lambda _b, seq, at: LabUpdated(
                    seq=seq,
                    at=at,
                    by=PERSON,
                    ends_at=ends,
                    budget_dollars=steer_req.budget_dollars,
                    budget_tokens=steer_req.budget_tokens,
                )
            )
        final_seq = hub.board.seq
    print(json.dumps({'seq': final_seq}) if args.as_json else f'Steered lab at seq={final_seq}.')
    return 0


async def run_watch(
    record_path: Path,
    *,
    since: int | None = None,
    no_follow: bool = False,
    as_json: bool = False,
    poll_interval: float = 0.2,
) -> int:
    """Tail `record_path` lock-free by byte offset until `LabClosed` or `--no-follow`."""
    offset = 0
    seen = since if since is not None else -1
    initialized = since is not None

    while True:
        if record_path.is_file():
            raw = record_path.read_bytes()
            if not initialized:
                all_events = read_events(record_path)
                seen = max(0, (all_events[-1].seq - 10) if all_events else 0)
                initialized = True
            chunk = raw[offset:]
            if b'\n' in chunk:
                complete, _, _ = chunk.rpartition(b'\n')
                offset += len(complete) + 1
                for line in complete.split(b'\n'):
                    event = EVENT_ADAPTER.validate_json(line)
                    if event.seq > seen:
                        seen = event.seq
                        print(line.decode('utf-8') if as_json else format_event_line(event), flush=True)
                    if isinstance(event, LabClosed):
                        return 0
        if no_follow:
            return 0
        await asyncio.sleep(poll_interval)


async def run_apply_or_diff(args: argparse.Namespace, project_dir: Path) -> int:
    """Execute `verifold diff` or `verifold apply` against the shared workspace."""
    lab_dir = project_dir / '.verifold'
    board = load_board_if_exists(lab_dir / 'record.jsonl')
    workspace = await GitWorkspace.open_or_init(project_dir, lab_dir)
    if args.command == 'diff':
        diff_text = await diff_artifact(
            workspace,
            board,
            args.target,
            stat_only=bool(args.stat),
            paths=tuple(args.paths),
        )
        if args.as_json:
            print(json.dumps({'target': args.target, 'diff': diff_text}))
        elif diff_text:
            print(diff_text, end='' if diff_text.endswith('\n') else '\n')
        return 0

    summary = await apply_artifact(
        workspace,
        board,
        args.target,
        ApplyOptions(
            branch=args.branch,
            check_only=bool(args.check),
            allow_disputed=bool(args.allow_disputed),
            paths=tuple(args.paths),
        ),
    )
    print(json.dumps({'target': args.target, 'result': summary}) if args.as_json else summary)
    return 0
