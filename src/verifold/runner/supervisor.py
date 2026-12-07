"""Multi-seat lab supervisor coordinating localhost HTTP, doorbell coalescing, and budgets."""

import asyncio
import secrets
import socket
from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import override

import uvicorn
from starlette.types import ASGIApp

from verifold.harnesses import HarnessSpec
from verifold.protocol import AgentJoined, LabOpened, SeatId, TurnEnded, TurnStarted
from verifold.runner.acp_seat import SeatLaunch, open_acp_seat
from verifold.runner.workspace import GitWorkspace
from verifold.server import LabHub, create_mcp_server
from verifold.society import budget_stop_reason, wakeup_prompt
from verifold.store import RecordFile

__all__ = (
    'LabRunConfig',
    'LabSupervisor',
    'SeatAssignment',
    'serve_localhost',
)


@dataclass(frozen=True, slots=True)
class SeatAssignment:
    """Configuration for one coding-agent seat launched by `LabSupervisor`."""

    seat: SeatId
    harness: HarnessSpec
    model: str = 'default'
    starting_angle: str = ''
    is_steward: bool = False


@dataclass(frozen=True, slots=True)
class LabRunConfig:
    """Lifecycle and resource bounds for opening or resuming a lab run."""

    question: str = ''
    lease_minutes: int = 30
    ends_at: datetime | None = None
    budget_tokens: int | None = None
    budget_dollars: float | None = None
    stop_when_idle: bool = False


class _ReadyServer(uvicorn.Server):
    def __init__(self, config: uvicorn.Config) -> None:
        super().__init__(config)
        self.ready = asyncio.Event()

    @override
    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        self.ready.set()


@asynccontextmanager
async def serve_localhost(app: ASGIApp) -> AsyncGenerator[int]:
    """Serve `app` on an ephemeral `127.0.0.1` port and yield the bound port."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(('127.0.0.1', 0))
    port = int(sock.getsockname()[1])
    server = _ReadyServer(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='error', lifespan='on'))
    serve_task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        async with asyncio.timeout(10.0):
            await server.ready.wait()
        yield port
    finally:
        server.should_exit = True
        async with asyncio.timeout(5.0):
            await serve_task
        sock.close()


class LabSupervisor:
    """Supervises ACP seats, coalesced doorbell wakeups, and time/spend stops."""

    def __init__(
        self,
        *,
        workspace: GitWorkspace,
        record: RecordFile,
        seats: Sequence[SeatAssignment],
        quiet_seconds: float = 1.0,
        sandbox: bool = False,
    ) -> None:
        """Bind a supervisor to `workspace`, open `record`, and seat assignments."""
        self.workspace = workspace
        self.hub = LabHub(record, pin_commit=workspace.verify_and_pin)
        self._seats = tuple(seats)
        self._quiet_seconds = quiet_seconds
        self._sandbox = sandbox

    async def prepare(self, config: LabRunConfig) -> dict[SeatId, str]:
        """Open or recover the lab, initialize seat worktrees, and issue bearer tokens."""
        if self.hub.board.state == 'unopened':
            await self.hub.commit(
                lambda _b, seq, at: LabOpened(
                    seq=seq,
                    at=at,
                    question=config.question,
                    lease_minutes=config.lease_minutes,
                    ends_at=config.ends_at,
                    budget_tokens=config.budget_tokens,
                    budget_dollars=config.budget_dollars,
                )
            )
        else:
            for existing in self.hub.board.seats:
                if existing.in_turn:
                    await self.hub.commit(
                        lambda _b, seq, at, sid=existing.id: TurnEnded(
                            seq=seq, at=at, agent=sid, stop_reason='recovered_crash'
                        )
                    )

        issued: dict[SeatId, str] = {}
        for spec in self._seats:
            await self.workspace.ensure_seat_worktree(spec.seat)
            if self.hub.board.seat(spec.seat) is None and self.hub.board.state == 'open':
                await self.hub.commit(
                    lambda _b, seq, at, item=spec: AgentJoined(
                        seq=seq,
                        at=at,
                        agent=item.seat,
                        harness=item.harness.name,
                        model=item.model,
                        family=item.harness.family,
                        starting_angle=item.starting_angle,
                        is_steward=item.is_steward,
                    )
                )
            token = secrets.token_urlsafe(24)
            self.hub.set_seat_token(spec.seat, token)
            issued[spec.seat] = token
        return issued

    async def run(
        self,
        config: LabRunConfig,
        *,
        app_factory: Callable[[LabHub], ASGIApp] | None = None,
        on_listening: Callable[[int], None] | None = None,
    ) -> str:
        """Run all seats until closed, out of budget, or quiescent (`config.stop_when_idle=True`)."""
        tokens = await self.prepare(config)
        stop_event = asyncio.Event()
        seen_seq = {spec.seat: 0 for spec in self._seats}
        app = app_factory(self.hub) if app_factory is not None else create_mcp_server(self.hub).streamable_http_app()

        async with serve_localhost(app) as port:
            if on_listening is not None:
                on_listening(port)
            mcp_url = f'http://127.0.0.1:{port}/mcp'
            async with asyncio.TaskGroup() as tg:
                seat_tasks = [
                    tg.create_task(self._seat_loop(spec, tokens[spec.seat], mcp_url, seen_seq, stop_event))
                    for spec in self._seats
                ]
                stop_reason = await self._watch_stop(seen_seq, stop_event, stop_when_idle=config.stop_when_idle)
                for task in seat_tasks:
                    task.cancel()
        return stop_reason

    async def _watch_stop(self, seen_seq: dict[SeatId, int], stop_event: asyncio.Event, *, stop_when_idle: bool) -> str:
        while True:
            board = self.hub.board
            now = self.hub.now()
            if (reason := budget_stop_reason(board, now)) is not None:
                stop_event.set()
                return reason
            if (
                stop_when_idle
                and not any(s.in_turn for s in board.seats if s.active)
                and all(wakeup_prompt(board, spec.seat, seen_seq[spec.seat]) is None for spec in self._seats)
            ):
                stop_event.set()
                return 'quiescent'

            deadline = max(0.005, (board.ends_at - now).total_seconds()) if board.ends_at is not None else None
            current_seq = board.seq
            try:
                await self.hub.wait_until(lambda b, seq=current_seq: b.seq > seq or stop_event.is_set(), deadline)
            except TimeoutError:
                continue

    async def _seat_loop(
        self,
        spec: SeatAssignment,
        token: str,
        mcp_url: str,
        seen_seq: dict[SeatId, int],
        stop_event: asyncio.Event,
    ) -> None:
        worktree = await self.workspace.ensure_seat_worktree(spec.seat)
        launch = SeatLaunch(
            seat=spec.seat,
            harness=spec.harness,
            worktree=worktree,
            repo_dir=self.workspace.repo_dir,
            mcp_url=mcp_url,
            bearer_token=token,
            sandbox=self._sandbox,
        )
        async with open_acp_seat(launch) as session:
            while not stop_event.is_set():
                prompt = await self._await_coalesced_prompt(spec.seat, seen_seq, stop_event)
                if prompt is None:
                    return
                started = await self.hub.commit(lambda _b, seq, at: TurnStarted(seq=seq, at=at, agent=spec.seat))
                try:
                    outcome = await session.run_turn(prompt)
                except asyncio.CancelledError:
                    if self.hub.board.state == 'open':
                        await asyncio.shield(
                            self.hub.commit(
                                lambda _b, seq, at: TurnEnded(seq=seq, at=at, agent=spec.seat, stop_reason='cancelled')
                            )
                        )
                    raise
                seen_seq[spec.seat] = started.seq
                if self.hub.board.state == 'open':
                    await self.hub.commit(
                        lambda _b, seq, at, res=outcome: TurnEnded(
                            seq=seq,
                            at=at,
                            agent=spec.seat,
                            tokens=res.tokens,
                            cost_dollars=res.cost_dollars,
                            stop_reason=res.stop_reason,
                        )
                    )
                self.hub.notify()

    async def _await_coalesced_prompt(
        self,
        seat: SeatId,
        seen_seq: dict[SeatId, int],
        stop_event: asyncio.Event,
    ) -> str | None:
        while not stop_event.is_set():
            prompt = wakeup_prompt(self.hub.board, seat, seen_seq[seat])
            if prompt is None:
                cur = self.hub.board.seq
                await self.hub.wait_until(lambda b, seq=cur: b.seq > seq or stop_event.is_set())
                continue
            if seen_seq[seat] > 0 and self._quiet_seconds > 0:
                settled = self.hub.board.seq
                while not stop_event.is_set():
                    try:
                        await self.hub.wait_until(lambda b, seq=settled: b.seq > seq, timeout=self._quiet_seconds)
                        settled = self.hub.board.seq
                    except TimeoutError:
                        break
                prompt = wakeup_prompt(self.hub.board, seat, seen_seq[seat])
                if prompt is None:
                    continue
            if budget_stop_reason(self.hub.board, self.hub.now()) is not None:
                stop_event.set()
                return None
            return prompt
        return None
