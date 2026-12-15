"""Implementation of `verifold start` foreground, detached, and archive rotation."""

import argparse
import asyncio
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import threading
from collections.abc import Sequence
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psutil

from verifold import runner, store
from verifold.cli_doctor import check_harnesses
from verifold.cli_parser import parse_angle_flags
from verifold.cli_watch import run_watch
from verifold.harnesses import resolve_harness
from verifold.runner import GitWorkspace, LabRunConfig, LabSupervisor, SeatAssignment
from verifold.server import ServerError, create_daemon_app
from verifold.society import Board, fold
from verifold.store import LabSettings, RecordFile, ServerInfo

__all__ = ('load_board_if_exists', 'run_start')


def load_board_if_exists(record_path: Path) -> Board:
    """Fold `record_path` lock-free when present, returning an unopened `Board` when absent."""
    return fold(store.read_events(record_path)) if record_path.is_file() else Board()


async def _archive_closed_lab(project_dir: Path, lab_dir: Path, board: Board) -> None:
    archive_dir = lab_dir / 'archive'
    await asyncio.to_thread(archive_dir.mkdir, parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime('%Y%m%dT%H%M%S_%fZ')
    await asyncio.to_thread((lab_dir / 'record.jsonl').replace, archive_dir / f'{stamp}-seq{board.seq}.jsonl')
    if (seats_dir := lab_dir / 'seats').is_dir():
        await asyncio.to_thread(shutil.rmtree, seats_dir, ignore_errors=True)
    with suppress(OSError, runner.RunnerError):
        ws = await GitWorkspace.open_or_init(project_dir, lab_dir)
        await runner.run_git('update-ref', '-d', runner.START_REF, cwd=ws.repo_dir)
        out = await runner.run_git('for-each-ref', '--format=%(refname)', runner.PIN_REF_PREFIX, cwd=ws.repo_dir)
        for pin_ref in (line for line in out.splitlines() if line):
            await runner.run_git('update-ref', '-d', pin_ref, cwd=ws.repo_dir)
        await runner.run_git('worktree', 'prune', cwd=ws.repo_dir)


async def _resolve_seats(
    args: argparse.Namespace, board: Board, settings: LabSettings
) -> tuple[tuple[SeatAssignment, ...], str | None]:
    custom, overrides = settings.harness_map(), parse_angle_flags(args.angle)
    if board.state == 'open' and not args.seats:
        seats = tuple(
            SeatAssignment(
                s.id, resolve_harness(s.harness, custom=custom), s.model, overrides.get(s.id, s.starting_angle)
            )
            for s in board.seats
            if s.active
        )
        return seats, None
    spec = args.seats or settings.seats
    if not spec:
        if args.sandbox:
            settings = settings.model_copy(update={'sandbox': True})
        _, spec = await check_harnesses(settings, automatic=True)
        if not spec:
            raise runner.RunnerError('No harness could open a board session. Run verifold doctor.')
    existing = [s.id for s in board.seats] if board.state == 'open' else ()
    seats = runner.parse_seat_assignments(spec, custom=custom, existing_ids=existing, angle_overrides=overrides)
    return seats, spec


def _launch_detached_daemon(cmd: Sequence[str], log_path: Path) -> subprocess.Popen[bytes]:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open('ab') as log_file:
        log_path.chmod(0o600)
        # The child parses the same relative -C path from the caller's directory.
        return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log_file, stderr=log_file, start_new_session=True)


async def _spawn_detached(server_path: Path, record_path: Path, raw_argv: Sequence[str], *, as_json: bool) -> int:
    cmd = [sys.executable, '-m', 'verifold', *[a for a in raw_argv if a != '--detach'], '--daemon-child']
    log_path = server_path.parent / 'daemon.log'
    proc = await asyncio.to_thread(_launch_detached_daemon, cmd, log_path)

    for _ in range(500):
        if (info := await asyncio.to_thread(store.running_server, server_path)) is not None:
            board = await asyncio.to_thread(load_board_if_exists, record_path)
            if as_json:
                print(json.dumps({'pid': info.pid, 'port': info.port, 'seq': board.seq, 'state': board.state}))
            else:
                print(f'Started Verifold daemon pid {info.pid} (port {info.port}, seq={board.seq})')
                print(f'Seats: {", ".join(s.id for s in board.seats if s.active)}')
            return 0
        if proc.poll() is not None:
            tail = (await asyncio.to_thread(log_path.read_text, 'utf-8', 'replace'))[-400:].strip()
            raise ServerError(f'Detached daemon exited prematurely ({proc.returncode}): {tail}')
        await asyncio.sleep(0.02)
    raise ServerError('Timed out waiting for detached Verifold daemon to start.')


def _build_run_config(args: argparse.Namespace, board: Board, settings: LabSettings) -> LabRunConfig:
    is_new = board.state == 'unopened'
    minutes = args.minutes if args.minutes is not None else (settings.minutes if is_new else None)
    return LabRunConfig(
        question=args.question or board.question,
        deliverable=args.deliverable if args.deliverable is not None else (settings.deliverable or board.deliverable),
        deep_research=(
            args.deep_research
            if args.deep_research is not None
            else bool(settings.deep_research or board.deep_research)
        ),
        lease_minutes=args.lease_minutes or settings.lease_minutes or 30,
        ends_at=datetime.now(UTC) + timedelta(minutes=minutes) if minutes is not None else None,
        budget_dollars=args.budget if args.budget is not None else (settings.budget_dollars if is_new else None),
        budget_tokens=args.tokens if args.tokens is not None else (settings.budget_tokens if is_new else None),
        stop_when_idle=bool(args.stop_when_idle),
        quiet_seconds=0.15 if args.stop_when_idle else 1.0,
        sandbox=bool(args.sandbox or settings.sandbox),
    )


def _load_start_board(record_path: Path, question: str | None) -> tuple[Board, bool]:
    try:
        board, legacy = load_board_if_exists(record_path), False
    except store.LegacyRecord:
        if not question:
            raise
        board, legacy = Board(), True
    if board.state == 'open' and question:
        raise ServerError(f'An open lab exists at seq={board.seq}. Run verifold start to resume, or verifold close.')
    if board.state in {'unopened', 'closed'} and not question:
        raise ServerError('Pass a question to open a new lab: verifold start "question...".')
    return board, legacy


async def run_start(args: argparse.Namespace, project_dir: Path, raw_argv: Sequence[str] = ()) -> int:
    """Execute `verifold start` in foreground, detached parent, or daemon-child mode."""
    lab_dir = project_dir / '.verifold'
    server_path, record_path = lab_dir / 'server.json', lab_dir / 'record.jsonl'

    if (live := await asyncio.to_thread(store.running_server, server_path)) is not None:
        raise ServerError(f'Lab daemon is already running (pid {live.pid}). Run verifold status or verifold stop.')

    board, legacy = await asyncio.to_thread(_load_start_board, record_path, args.question)
    settings = await asyncio.to_thread(store.load_settings, project_dir)
    seats, spec = await _resolve_seats(args, Board() if board.state == 'closed' else board, settings)
    if args.detach and not args.daemon_child:
        if spec and not args.seats:
            raw_argv = (*raw_argv, '--seats', spec)
        return await _spawn_detached(server_path, record_path, raw_argv, as_json=bool(args.as_json))
    if board.state == 'closed' or legacy:
        await _archive_closed_lab(project_dir, lab_dir, board)
        board = Board()

    workspace = await GitWorkspace.open_or_init(project_dir, lab_dir)
    await asyncio.to_thread(store.register_project, project_dir)
    config = _build_run_config(args, board, settings)
    control_token, start_seq, watch_stop = secrets.token_urlsafe(24), board.seq, asyncio.Event()
    async with RecordFile(record_path) as record:
        supervisor = await asyncio.to_thread(
            LabSupervisor, workspace=workspace, record=record, seats=seats, custom_harnesses=settings.harness_map()
        )
        installed_sigs: list[signal.Signals] = []
        loop = asyncio.get_running_loop()
        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGINT, signal.SIGTERM):
                with suppress(NotImplementedError):
                    loop.add_signal_handler(sig, supervisor.request_stop)
                    installed_sigs.append(sig)

        def on_listening(port: int) -> None:
            started = psutil.Process(os.getpid()).create_time()
            store.write_server_file(
                server_path, ServerInfo(pid=os.getpid(), started=started, port=port, control_token=control_token)
            )

        watch_task = (
            asyncio.create_task(run_watch(record_path, since=start_seq, stop_event=watch_stop))
            if (not args.as_json and not args.daemon_child)
            else None
        )
        try:
            reason = await supervisor.run(
                config,
                app_factory=lambda hub: create_daemon_app(hub, control_token, controller=supervisor),
                on_listening=on_listening,
            )
        finally:
            watch_stop.set()
            if watch_task is not None:
                await asyncio.gather(watch_task, return_exceptions=True)
            for sig in installed_sigs:
                with suppress(NotImplementedError):
                    loop.remove_signal_handler(sig)
            await asyncio.to_thread(store.remove_server_file, server_path)

    if args.as_json:
        print(json.dumps({'stop_reason': reason, 'seq': supervisor.hub.board.seq, 'state': supervisor.hub.board.state}))
    elif not args.daemon_child:
        print(f'Lab stopped ({reason}) at seq={supervisor.hub.board.seq}.')
    return 0
