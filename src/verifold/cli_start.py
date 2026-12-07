"""Implementation of `verifold start` foreground, detached, and archive rotation."""

import argparse
import asyncio
import json
import os
import secrets
import shutil
import signal
import sys
import threading
import time
from collections.abc import Sequence
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psutil

from verifold.cli_parser import parse_angle_flags
from verifold.runner import (
    START_REF,
    GitWorkspace,
    LabRunConfig,
    LabSupervisor,
    RunnerError,
    SeatAssignment,
    default_seat_spec,
    parse_seat_assignments,
    run_git,
)
from verifold.server import ServerError, create_daemon_app
from verifold.society import Board, fold
from verifold.store import (
    LabSettings,
    RecordFile,
    ServerInfo,
    load_settings,
    read_events,
    remove_server_file,
    running_server,
    write_server_file,
)

__all__ = (
    'load_board_if_exists',
    'run_start',
)


def load_board_if_exists(record_path: Path) -> Board:
    """Fold `record_path` lock-free when present, returning an unopened `Board` when absent."""
    return fold(read_events(record_path)) if record_path.is_file() else Board()


async def _archive_closed_lab(project_dir: Path, lab_dir: Path, board: Board) -> None:
    record_path = lab_dir / 'record.jsonl'
    archive_dir = lab_dir / 'archive'
    archive_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')
    record_path.replace(archive_dir / f'{stamp}-seq{board.seq}.jsonl')
    if (seats_dir := lab_dir / 'seats').is_dir():
        shutil.rmtree(seats_dir, ignore_errors=True)
    with suppress(OSError, RunnerError):
        ws = await GitWorkspace.open_or_init(project_dir, lab_dir)
        await run_git('update-ref', '-d', START_REF, cwd=ws.repo_dir)
        await run_git('worktree', 'prune', cwd=ws.repo_dir)


def _resolve_seats(args: argparse.Namespace, board: Board, settings: LabSettings) -> tuple[SeatAssignment, ...]:
    custom = settings.harness_map()
    if board.state == 'open' and not args.seats:
        resumed: list[SeatAssignment] = []
        for seat in board.seats:
            if seat.active:
                parsed = parse_seat_assignments(f'{seat.harness}/{seat.model}:1', custom=custom)[0]
                resumed.append(
                    SeatAssignment(
                        seat=seat.id,
                        harness=parsed.harness,
                        model=seat.model,
                        starting_angle=seat.starting_angle,
                        is_steward=seat.is_steward,
                    )
                )
        return tuple(resumed)
    spec = args.seats or settings.seats or default_seat_spec(custom)
    return parse_seat_assignments(spec, custom=custom, angle_overrides=parse_angle_flags(args.angle))


async def _spawn_detached(
    project_dir: Path,
    server_path: Path,
    record_path: Path,
    raw_argv: Sequence[str],
    *,
    as_json: bool,
) -> int:
    child_argv = [arg for arg in raw_argv if arg != '--detach']
    cmd = [sys.executable, '-m', 'verifold', *child_argv, '--daemon-child']
    server_path.parent.mkdir(parents=True, exist_ok=True)
    log_path = server_path.parent / 'daemon.log'
    with log_path.open('ab') as log_file:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=project_dir,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=log_file,
            stderr=log_file,
            start_new_session=True,
        )

    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        if (info := running_server(server_path)) is not None:
            board = load_board_if_exists(record_path)
            if as_json:
                print(json.dumps({'pid': info.pid, 'port': info.port, 'seq': board.seq, 'state': board.state}))
            else:
                seat_list = ', '.join(s.id for s in board.seats if s.active)
                print(f'Started Verifold daemon pid {info.pid} (port {info.port}, seq={board.seq})')
                print(f'Seats: {seat_list}')
            return 0
        if proc.returncode is not None:
            tail = (await asyncio.to_thread(log_path.read_text, 'utf-8', 'replace'))[-400:].strip()
            raise ServerError(f'Detached daemon exited prematurely ({proc.returncode}): {tail}')
        await asyncio.sleep(0.02)
    raise ServerError('Timed out waiting for detached Verifold daemon to start.')


async def run_start(args: argparse.Namespace, project_dir: Path, raw_argv: Sequence[str] = ()) -> int:
    """Execute `verifold start` in foreground, detached parent, or daemon-child mode."""
    lab_dir = project_dir / '.verifold'
    server_path = lab_dir / 'server.json'
    record_path = lab_dir / 'record.jsonl'

    if (live := running_server(server_path)) is not None:
        raise ServerError(f'Lab daemon is already running (pid {live.pid}). Run verifold status or verifold stop.')

    board = load_board_if_exists(record_path)
    if board.state == 'open' and args.question:
        raise ServerError(
            f'An open lab exists at seq={board.seq}. Run verifold start to resume it, or verifold close first.'
        )
    if board.state == 'unopened' and not args.question:
        raise ServerError('Pass a question to open a new lab: verifold start "question...".')
    if board.state == 'closed':
        if not args.question:
            raise ServerError('Previous lab is closed. Pass a new question to start a fresh lab.')
        await _archive_closed_lab(project_dir, lab_dir, board)
        board = Board()

    settings = load_settings(project_dir)
    seats = _resolve_seats(args, board, settings)
    if args.detach and not args.daemon_child:
        return await _spawn_detached(project_dir, server_path, record_path, raw_argv, as_json=bool(args.as_json))

    workspace = await GitWorkspace.open_or_init(project_dir, lab_dir)
    minutes = args.minutes if args.minutes is not None else settings.minutes
    ends_at = (
        datetime.now(UTC) + timedelta(minutes=minutes) if (minutes is not None and board.state == 'unopened') else None
    )
    config = LabRunConfig(
        question=args.question or board.question,
        lease_minutes=args.lease_minutes or settings.lease_minutes or 30,
        ends_at=ends_at,
        budget_dollars=args.budget if args.budget is not None else settings.budget_dollars,
        budget_tokens=args.tokens if args.tokens is not None else settings.budget_tokens,
        stop_when_idle=bool(args.stop_when_idle),
        quiet_seconds=0.15 if args.stop_when_idle else 1.0,
        sandbox=bool(args.sandbox),
    )

    control_token = secrets.token_urlsafe(24)
    with RecordFile(record_path) as record:
        supervisor = LabSupervisor(
            workspace=workspace,
            record=record,
            seats=seats,
            custom_harnesses=settings.harness_map(),
        )
        if threading.current_thread() is threading.main_thread():
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGINT, signal.SIGTERM):
                with suppress(NotImplementedError):
                    loop.add_signal_handler(sig, supervisor.request_stop)

        def on_listening(port: int) -> None:
            proc_start = psutil.Process(os.getpid()).create_time()
            write_server_file(
                server_path, ServerInfo(pid=os.getpid(), started=proc_start, port=port, control_token=control_token)
            )

        try:
            reason = await supervisor.run(
                config,
                app_factory=lambda hub: create_daemon_app(hub, control_token, controller=supervisor),
                on_listening=on_listening,
            )
        finally:
            remove_server_file(server_path)

    if args.as_json:
        print(json.dumps({'stop_reason': reason, 'seq': supervisor.hub.board.seq, 'state': supervisor.hub.board.state}))
    elif not args.daemon_child:
        print(f'Lab stopped ({reason}) at seq={supervisor.hub.board.seq}.')
    return 0
