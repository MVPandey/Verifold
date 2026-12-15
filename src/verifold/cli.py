"""Command-line entrypoint for Verifold."""

import argparse
import asyncio
import json
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from verifold.cli_commands import (
    run_apply_or_diff,
    run_close_or_stop,
    run_map_write,
    run_say_or_steer,
)
from verifold.cli_doctor import run_doctor
from verifold.cli_parser import build_parser, normalize_argv
from verifold.cli_runs_config import run_config, run_runs
from verifold.cli_skill import run_skill
from verifold.cli_start import load_board_if_exists, run_start
from verifold.cli_view import run_view
from verifold.cli_watch import run_watch
from verifold.protocol import VerifoldError
from verifold.server import (
    ControlClient,
    ServerError,
    build_status_snapshot,
    format_map,
    format_status,
    format_thread,
    format_threads,
)
from verifold.server.handoff import build_handoff
from verifold.store import resolve_record_path, running_server

__all__ = ('main',)


def _run_status(args: argparse.Namespace, project_dir: Path) -> int:
    lab_dir = project_dir / '.verifold'
    record_path = resolve_record_path(project_dir, args.run_id)
    is_active = args.run_id in {None, 'active'}
    live = running_server(lab_dir / 'server.json') if is_active else None
    board = load_board_if_exists(record_path)
    woke_on: str | None = None

    if args.since is not None and not 0 <= args.since <= board.seq:
        raise ServerError(f'Choose a cursor from 0 to {board.seq} for this run.')
    if args.wait and live is not None and board.state != 'closed':
        cursor = args.since if args.since is not None else board.seq
        client = ControlClient(live.port, live.control_token)
        try:
            response = client.wait(since=cursor, until=args.until, timeout=args.timeout)
        except ServerError:
            # The daemon may have exited between discovery and the request.
            if running_server(lab_dir / 'server.json') is not None:
                raise
            response = None
        woke_on = response.woke_on if response else 'stopped'
        board = load_board_if_exists(record_path)
        current = None if woke_on == 'stopped' else running_server(lab_dir / 'server.json')
        if response and woke_on == 'idle' and (current != live or board.seq != response.seq):
            woke_on = 'timeout'
        live = current

    now = datetime.now(UTC)
    pid = live.pid if live is not None else None
    if args.handoff:
        handoff = build_handoff(board, now, daemon_pid=pid, woke_on=woke_on, since=args.since)
        print(
            handoff.model_dump_json(
                exclude_none=True,
                exclude={
                    'posts': {'__all__': {'post': {'body'}}},
                    'unanswered_asks': {'__all__': {'body'}},
                },
            )
        )
    elif args.as_json:
        snap = build_status_snapshot(board, now, daemon_pid=pid, woke_on=woke_on)
        print(snap.model_dump_json(exclude_none=True))
    else:
        print(format_status(board, now, daemon_pid=pid, woke_on=woke_on))
    return 0


def _run_read_view(args: argparse.Namespace, project_dir: Path) -> int:
    board = load_board_if_exists(resolve_record_path(project_dir, args.run_id))
    if args.command == 'thread':
        text = (
            format_threads(board)
            if args.id is None
            else format_thread(board, args.id, since=args.since, full=bool(args.full))
        )
    else:
        text = format_map(board, args.section)
    print(json.dumps({'output': text}) if args.as_json else text)
    return 0


_SYNC_COMMANDS: dict[str, Callable[[argparse.Namespace, Path], int]] = {
    'status': _run_status,
    'thread': _run_read_view,
    'map': _run_read_view,
    'runs': run_runs,
    'list': run_runs,
    'config': run_config,
    'view': run_view,
    'skill': lambda args, _proj: run_skill(args),
}


async def _dispatch(args: argparse.Namespace, parser: argparse.ArgumentParser, raw_argv: Sequence[str]) -> int:
    project_dir = (args.project if args.project is not None else Path.cwd()).resolve()
    code = 0
    if args.command is None:
        parser.print_help()
    elif args.command == 'map' and (args.set_content is not None or args.content_file is not None):
        code = await run_map_write(args, project_dir)
    elif (sync_fn := _SYNC_COMMANDS.get(args.command)) is not None:
        code = await asyncio.to_thread(sync_fn, args, project_dir)
    elif args.command == 'watch':
        code = await run_watch(
            project_dir / '.verifold' / 'record.jsonl',
            since=args.since,
            no_follow=bool(args.no_follow),
            as_json=bool(args.as_json),
        )
    elif args.command == 'doctor':
        code = await run_doctor(args, project_dir)
    elif args.command == 'start':
        code = await run_start(args, project_dir, raw_argv)
    elif args.command in {'stop', 'close'}:
        code = await run_close_or_stop(args, project_dir, mode=args.command)
    elif args.command in {'say', 'steer'}:
        code = await run_say_or_steer(args, project_dir)
    else:
        code = await run_apply_or_diff(args, project_dir)
    return code


def main(argv: Sequence[str] | None = None) -> int:
    """Run the `verifold` CLI and return its process exit code."""
    raw_argv = normalize_argv(argv if argv is not None else sys.argv[1:])
    parser = build_parser()
    args = parser.parse_args(raw_argv)
    try:
        return asyncio.run(_dispatch(args, parser, raw_argv))
    except (VerifoldError, ValidationError, ValueError) as error:
        print(f'verifold: {error}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
