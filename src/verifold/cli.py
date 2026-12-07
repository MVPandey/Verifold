"""Command-line entrypoint for Verifold."""

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from verifold.cli_commands import (
    run_apply_or_diff,
    run_close_or_stop,
    run_say_or_steer,
)
from verifold.cli_parser import build_parser, normalize_argv
from verifold.cli_skill import run_skill
from verifold.cli_start import load_board_if_exists, run_start
from verifold.cli_watch import run_watch
from verifold.protocol import VerifoldError
from verifold.server import (
    ControlClient,
    build_status_snapshot,
    format_map,
    format_status,
    format_thread,
    format_threads,
)
from verifold.store import running_server

__all__ = ('main',)


def _run_status(args: argparse.Namespace, project_dir: Path) -> int:
    lab_dir = project_dir / '.verifold'
    record_path = lab_dir / 'record.jsonl'
    live = running_server(lab_dir / 'server.json')
    board = load_board_if_exists(record_path)
    woke_on: str | None = None

    if args.wait and live is not None and board.state != 'closed':
        cursor = args.since if args.since is not None else board.seq
        wait_resp = ControlClient(live.port, live.control_token).wait(
            since=cursor,
            until=args.until,
            timeout=args.timeout,
        )
        woke_on = wait_resp.woke_on
        board = load_board_if_exists(record_path)
        live = running_server(lab_dir / 'server.json')

    now = datetime.now(UTC)
    pid = live.pid if live is not None else None
    if args.as_json:
        snap = build_status_snapshot(board, now, daemon_pid=pid, woke_on=woke_on)
        print(snap.model_dump_json(exclude_none=True))
    else:
        print(format_status(board, now, daemon_pid=pid, woke_on=woke_on))
    return 0


def _run_read_view(args: argparse.Namespace, project_dir: Path) -> int:
    board = load_board_if_exists(project_dir / '.verifold' / 'record.jsonl')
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


async def _dispatch(args: argparse.Namespace, parser: argparse.ArgumentParser, raw_argv: Sequence[str]) -> int:
    project_dir = (args.project if args.project is not None else Path.cwd()).resolve()
    match args.command:
        case None:
            parser.print_help()
            code = 0
        case 'status':
            code = await asyncio.to_thread(_run_status, args, project_dir)
        case 'thread' | 'map':
            code = await asyncio.to_thread(_run_read_view, args, project_dir)
        case 'watch':
            code = await run_watch(
                project_dir / '.verifold' / 'record.jsonl',
                since=args.since,
                no_follow=bool(args.no_follow),
                as_json=bool(args.as_json),
            )
        case 'start':
            code = await run_start(args, project_dir, raw_argv)
        case 'stop':
            code = await run_close_or_stop(args, project_dir, mode='stop')
        case 'close':
            code = await run_close_or_stop(args, project_dir, mode='close')
        case 'say' | 'steer':
            code = await run_say_or_steer(args, project_dir)
        case 'skill':
            code = await asyncio.to_thread(run_skill, args)
        case _:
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
