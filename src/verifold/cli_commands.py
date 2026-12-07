"""Implementation of `stop`, `close`, `say`, `steer`, `diff`, and `apply` CLI commands."""

import argparse
import asyncio
import json
import time
from pathlib import Path

from verifold.cli_start import load_board_if_exists
from verifold.protocol import PERSON, LabClosed
from verifold.runner import ApplyOptions, GitLabError, GitWorkspace, apply_artifact, diff_artifact
from verifold.server import (
    CloseRequest,
    ControlClient,
    LabHub,
    MapWriteRequest,
    SayRequest,
    ServerError,
    SteerRequest,
    apply_steer,
    say_as_person,
    set_map_as_person,
)
from verifold.society import default_artifact_post
from verifold.store import RecordFile, StoreError, register_project, running_server

__all__ = (
    'run_apply_or_diff',
    'run_close_or_stop',
    'run_map_write',
    'run_say_or_steer',
)


async def run_close_or_stop(args: argparse.Namespace, project_dir: Path, *, mode: str) -> int:
    """Execute `verifold stop` or `verifold close` online or offline."""
    lab_dir = project_dir / '.verifold'
    server_path = lab_dir / 'server.json'
    record_path = lab_dir / 'record.jsonl'

    live = await asyncio.to_thread(running_server, server_path)
    if live is not None:
        client = ControlClient(live.port, live.control_token)
        req = CloseRequest(
            mode='stop' if mode == 'stop' else 'close',
            proposal=getattr(args, 'proposal', None),
            summary=getattr(args, 'summary', ''),
        )
        resp = await asyncio.to_thread(client.close, req)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and (await asyncio.to_thread(running_server, server_path)) is not None:
            await asyncio.sleep(0.02)
        if (await asyncio.to_thread(running_server, server_path)) is not None:
            raise ServerError('Timed out waiting for Verifold daemon to stop.')
        if args.as_json:
            print(resp.model_dump_json())
        else:
            verb = 'Paused daemon' if mode == 'stop' else 'Closed lab'
            print(f'{verb} at seq={resp.seq} (state={resp.state}).')
        return 0

    if mode == 'stop':
        raise ServerError('No running Verifold daemon found.')

    async with RecordFile(record_path) as record:
        hub = await asyncio.to_thread(LabHub, record)
        if hub.board.state != 'open':
            raise ServerError(f'Cannot close lab in state {hub.board.state}.')
        await hub.commit(
            lambda _b, seq, at: LabClosed(seq=seq, at=at, by=PERSON, proposal=args.proposal, summary=args.summary)
        )
        seq = hub.board.seq
    await asyncio.to_thread(register_project, project_dir)
    print(json.dumps({'seq': seq, 'state': 'closed'}) if args.as_json else f'Closed lab at seq={seq}.')
    return 0


async def run_map_write(args: argparse.Namespace, project_dir: Path) -> int:
    """Create or update a shared map section as `person` online or offline."""
    if args.run_id not in {None, 'active'}:
        raise ServerError('Cannot modify map sections on an archived run.')
    if not args.section:
        raise ServerError('Pass a section key when writing to the shared map: verifold map <section> --set "...".')
    if args.set_content is not None and args.content_file is not None:
        raise ServerError('Pass either --set or --file, not both.')
    if args.content_file is not None:
        try:
            text = await asyncio.to_thread(args.content_file.read_text, 'utf-8')
        except OSError as error:
            raise StoreError(f'Cannot read map file {args.content_file}: {error}') from error
    else:
        text = str(args.set_content)
    req = MapWriteRequest(section=args.section, content=text)
    lab_dir = project_dir / '.verifold'
    if (live := await asyncio.to_thread(running_server, lab_dir / 'server.json')) is not None:
        resp = await asyncio.to_thread(ControlClient(live.port, live.control_token).write_map, req)
    else:
        async with RecordFile(lab_dir / 'record.jsonl') as record:
            hub = await asyncio.to_thread(LabHub, record)
            resp = await set_map_as_person(hub, req)
    if args.as_json:
        print(resp.model_dump_json())
    else:
        print(f'Updated map section {resp.section}@r{resp.rev} at seq={resp.seq}.')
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
    live = await asyncio.to_thread(running_server, server_path)
    if live is not None:
        resp = await asyncio.to_thread(ControlClient(live.port, live.control_token).say, say_req)
    else:
        async with RecordFile(record_path) as record:
            hub = await asyncio.to_thread(LabHub, record)
            resp = await say_as_person(hub, say_req)
    print(resp.model_dump_json() if args.as_json else f'Posted {resp.post_id} in {resp.thread_id} at seq={resp.seq}.')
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
    live = await asyncio.to_thread(running_server, server_path)
    if live is not None:
        s_resp = await asyncio.to_thread(ControlClient(live.port, live.control_token).steer, steer_req)
    else:
        async with RecordFile(record_path) as record:
            hub = await asyncio.to_thread(LabHub, record)
            s_resp = await apply_steer(hub, None, steer_req)
    print(s_resp.model_dump_json() if args.as_json else f'Steered lab at seq={s_resp.seq}.')
    return 0


async def run_apply_or_diff(args: argparse.Namespace, project_dir: Path) -> int:
    """Execute `verifold diff` or `verifold apply` against the shared workspace."""
    lab_dir = project_dir / '.verifold'
    board = await asyncio.to_thread(load_board_if_exists, lab_dir / 'record.jsonl')
    target = args.target or default_artifact_post(board)
    if target is None:
        raise GitLabError('No standing proposal or result with a Git commit yet. Pass a post ID, seat, or commit.')
    workspace = await GitWorkspace.open_or_init(project_dir, lab_dir)
    if args.command == 'diff':
        diff_text = await diff_artifact(
            workspace,
            board,
            target,
            stat_only=bool(args.stat),
            paths=tuple(args.paths),
        )
        if args.as_json:
            print(json.dumps({'target': target, 'diff': diff_text}))
        elif diff_text:
            print(diff_text, end='' if diff_text.endswith('\n') else '\n')
        return 0

    summary = await apply_artifact(
        workspace,
        board,
        target,
        ApplyOptions(
            branch=args.branch,
            check_only=bool(args.check),
            allow_disputed=bool(args.allow_disputed),
            paths=tuple(args.paths),
        ),
    )
    print(json.dumps({'target': target, 'result': summary}) if args.as_json else summary)
    return 0
