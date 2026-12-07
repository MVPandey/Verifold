"""Multi-seat lab supervisor coordinating localhost HTTP, doorbell coalescing, and budgets."""

import asyncio
import secrets
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

import acp
from starlette.types import ASGIApp

from verifold.harnesses import HarnessSpec
from verifold.protocol import AgentJoined, AgentLeft, LabOpened, SeatId, TurnEnded, TurnStarted
from verifold.runner.acp_seat import SeatLaunch, open_acp_seat
from verifold.runner.errors import RunnerError
from verifold.runner.http_host import serve_localhost
from verifold.runner.seat_specs import SeatAssignment, parse_seat_assignments
from verifold.runner.workspace import GitWorkspace
from verifold.server import LabHub, create_mcp_server
from verifold.society import budget_stop_reason, wakeup_prompt
from verifold.store import RecordFile

__all__ = (
    'LabRunConfig',
    'LabSupervisor',
)


@dataclass(frozen=True, slots=True)
class LabRunConfig:
    """Lifecycle, timing, and resource bounds for opening or resuming a lab run."""

    question: str = ''
    lease_minutes: int = 30
    ends_at: datetime | None = None
    budget_tokens: int | None = None
    budget_dollars: float | None = None
    stop_when_idle: bool = False
    quiet_seconds: float = 1.0
    sandbox: bool = False


class LabSupervisor:
    """Supervises ACP seats, coalesced doorbell wakeups, live steering, and budget stops."""

    def __init__(
        self,
        *,
        workspace: GitWorkspace,
        record: RecordFile,
        seats: Sequence[SeatAssignment],
        custom_harnesses: Mapping[str, HarnessSpec] | None = None,
    ) -> None:
        """Bind a supervisor to `workspace`, open `record`, and initial seat assignments."""
        self.workspace = workspace
        self.hub = LabHub(record, pin_commit=workspace.verify_and_pin)
        self._seats: list[SeatAssignment] = list(seats)
        self._custom_harnesses = dict(custom_harnesses) if custom_harnesses is not None else {}
        self._quiet_seconds = 1.0
        self._sandbox = False
        self._stop_event = asyncio.Event()
        self._seen_seq: dict[SeatId, int] = {}
        self._seat_tasks: dict[SeatId, asyncio.Task[None]] = {}
        self._mcp_url = ''

    def request_stop(self) -> None:
        """Signal the supervisor loop to stop gracefully."""
        self._stop_event.set()
        self.hub.notify()

    async def add_seats(self, spec: str, starting_angle: str = '') -> tuple[SeatId, ...]:
        """Provision, register, and start new seat workers on the running lab."""
        existing = [item.id for item in self.hub.board.seats]
        overrides = {str(idx): starting_angle for idx in range(1, 17)} if starting_angle else None
        added = parse_seat_assignments(
            spec,
            custom=self._custom_harnesses,
            existing_ids=existing,
            angle_overrides=overrides,
        )
        for item in added:
            token = await self._provision_seat(item)
            self._seats.append(item)
            self._seen_seq[item.seat] = 0
            if self._mcp_url:
                self._seat_tasks[item.seat] = asyncio.create_task(self._seat_loop(item, token, self._mcp_url))
        return tuple(item.seat for item in added)

    async def remove_seat(self, seat: SeatId) -> None:
        """Cancel `seat`'s worker task if active and record `AgentLeft`."""
        target = self.hub.board.seat(seat)
        if target is None or not target.active:
            raise RunnerError(f'Seat {seat} is not active.')
        if (task := self._seat_tasks.pop(seat, None)) is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if (refreshed := self.hub.board.seat(seat)) is not None and refreshed.active:
            await self.hub.commit(lambda _b, seq, at: AgentLeft(seq=seq, at=at, agent=seat, reason='Removed by person'))

    async def _provision_seat(self, spec: SeatAssignment) -> str:
        await self.workspace.ensure_seat_worktree(spec.seat)
        if self.hub.board.seat(spec.seat) is None and self.hub.board.state == 'open':
            await self.hub.commit(
                lambda _b, seq, at: AgentJoined(
                    seq=seq,
                    at=at,
                    agent=spec.seat,
                    harness=spec.harness.name,
                    model=spec.model,
                    family=spec.harness.family,
                    starting_angle=spec.starting_angle,
                    is_steward=spec.is_steward,
                )
            )
        token = secrets.token_urlsafe(24)
        self.hub.set_seat_token(spec.seat, token)
        return token

    async def prepare(self, config: LabRunConfig) -> dict[SeatId, str]:
        """Open or recover the lab, initialize seat worktrees, and issue bearer tokens."""
        self._quiet_seconds = config.quiet_seconds
        self._sandbox = config.sandbox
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
        return {spec.seat: await self._provision_seat(spec) for spec in self._seats}

    async def run(
        self,
        config: LabRunConfig,
        *,
        app_factory: Callable[[LabHub], ASGIApp] | None = None,
        on_listening: Callable[[int], None] | None = None,
    ) -> str:
        """Run all seats until closed, stopped, out of budget, or quiescent."""
        tokens = await self.prepare(config)
        self._stop_event.clear()
        self._seen_seq = {spec.seat: 0 for spec in self._seats}
        app = app_factory(self.hub) if app_factory is not None else create_mcp_server(self.hub).streamable_http_app()

        async with serve_localhost(app) as port:
            self._mcp_url = f'http://127.0.0.1:{port}/mcp'
            if on_listening is not None:
                on_listening(port)
            for spec in list(self._seats):
                self._seat_tasks[spec.seat] = asyncio.create_task(
                    self._seat_loop(spec, tokens[spec.seat], self._mcp_url)
                )
            try:
                return await self._watch_stop(stop_when_idle=config.stop_when_idle)
            finally:
                self._stop_event.set()
                tasks = list(self._seat_tasks.values())
                for task in tasks:
                    task.cancel()
                if tasks:
                    await asyncio.gather(*tasks, return_exceptions=True)
                self._seat_tasks.clear()

    async def _watch_stop(self, *, stop_when_idle: bool) -> str:
        while not self._stop_event.is_set():
            board, now = self.hub.board, self.hub.now()
            if (reason := budget_stop_reason(board, now)) is not None:
                return reason
            active_seats = [s for s in board.seats if s.active]
            if self._seats and not active_seats:
                return 'all_seats_left'
            if (
                stop_when_idle
                and not any(s.in_turn for s in active_seats)
                and all(wakeup_prompt(board, s.id, self._seen_seq.get(s.id, 0)) is None for s in active_seats)
            ):
                return 'quiescent'
            deadline = max(0.005, (board.ends_at - now).total_seconds()) if board.ends_at is not None else None
            cur = board.seq
            try:
                await self.hub.wait_until(lambda b, seq=cur: b.seq > seq or self._stop_event.is_set(), deadline)
            except TimeoutError:
                continue
        return 'lab_closed' if self.hub.board.state == 'closed' else 'stopped'

    async def _seat_loop(self, spec: SeatAssignment, token: str, mcp_url: str) -> None:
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
        try:
            async with open_acp_seat(launch) as session:
                while not self._stop_event.is_set():
                    if (prompt := await self._await_prompt(spec.seat)) is None:
                        return
                    started = await self.hub.commit(lambda _b, seq, at: TurnStarted(seq=seq, at=at, agent=spec.seat))
                    try:
                        outcome = await session.run_turn(prompt)
                    except asyncio.CancelledError:
                        if self.hub.board.state == 'open':
                            await asyncio.shield(
                                self.hub.commit(
                                    lambda _b, seq, at: TurnEnded(
                                        seq=seq, at=at, agent=spec.seat, stop_reason='cancelled'
                                    )
                                )
                            )
                        raise
                    self._seen_seq[spec.seat] = started.seq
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
        except (acp.RequestError, EOFError, OSError, RunnerError, ValueError) as error:
            detail = ' '.join(str(error).split())[:96] or type(error).__name__
            seat_state = self.hub.board.seat(spec.seat)
            if self.hub.board.state == 'open' and seat_state is not None:
                if seat_state.in_turn:
                    await self.hub.commit(
                        lambda _b, seq, at: TurnEnded(seq=seq, at=at, agent=spec.seat, stop_reason='error')
                    )
                if seat_state.active:
                    await self.hub.commit(
                        lambda _b, seq, at, msg=detail: AgentLeft(
                            seq=seq, at=at, agent=spec.seat, reason=f'Harness error: {msg}'
                        )
                    )
            self.hub.notify()

    async def _await_prompt(self, seat: SeatId) -> str | None:
        while not self._stop_event.is_set():
            seen = self._seen_seq.get(seat, 0)
            if (prompt := wakeup_prompt(self.hub.board, seat, seen)) is None:
                cur = self.hub.board.seq
                await self.hub.wait_until(lambda b, seq=cur: b.seq > seq or self._stop_event.is_set())
                continue
            if seen > 0 and self._quiet_seconds > 0:
                settled = self.hub.board.seq
                while not self._stop_event.is_set():
                    try:
                        await self.hub.wait_until(lambda b, seq=settled: b.seq > seq, timeout=self._quiet_seconds)
                        settled = self.hub.board.seq
                    except TimeoutError:
                        break
                if (prompt := wakeup_prompt(self.hub.board, seat, seen)) is None:
                    continue
            if budget_stop_reason(self.hub.board, self.hub.now()) is not None:
                self._stop_event.set()
                return None
            return prompt
        return None
