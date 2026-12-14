"""Multi-seat lab supervisor coordinating localhost HTTP, doorbell coalescing, and budgets."""

import asyncio
import secrets
from collections.abc import Callable, Mapping, Sequence

from starlette.types import ASGIApp

from verifold.harnesses import HarnessSpec
from verifold.protocol import PERSON, AgentJoined, AgentLeft, LabOpened, LabUpdated, PostId, SeatId, TurnEnded
from verifold.runner.errors import RunnerError
from verifold.runner.http_host import serve_localhost
from verifold.runner.seat_specs import SeatAssignment, parse_seat_assignments
from verifold.runner.seat_worker import LabRunConfig, SeatWorkerEnv, run_seat_worker
from verifold.runner.workspace import GitWorkspace
from verifold.server import LabHub, create_mcp_server
from verifold.society import budget_stop_reason, wakeup_prompt
from verifold.society.doorbell import idle_recovery
from verifold.store import RecordFile

__all__ = ('LabRunConfig', 'LabSupervisor')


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
        self._config = LabRunConfig()
        self._stop_event = asyncio.Event()
        self._seen_seq: dict[SeatId, int] = {}
        self._seat_tasks: dict[SeatId, asyncio.Task[None]] = {}
        self._pending: dict[SeatId, tuple[int, str]] = {}
        self._idle_seq: int | None = None
        self._mcp_url = ''

    @property
    def idle(self) -> bool:
        """Report idle only while the supervisor's last decision still applies."""
        board = self.hub.board
        return self._idle_seq == board.seq and not self.stopped and budget_stop_reason(board, self.hub.now()) is None

    @property
    def stopped(self) -> bool:
        """Let waiting hosts observe shutdown even when the board stays open."""
        return self._stop_event.is_set()

    def request_stop(self) -> None:
        """Signal the supervisor loop to stop gracefully."""
        self._stop_event.set()
        self.hub.notify()

    def _worker_env(self) -> SeatWorkerEnv:
        return SeatWorkerEnv(
            self.workspace, self.hub, self._stop_event, self._seen_seq, self._mcp_url, self._config, self._pending
        )

    async def add_seats(self, spec: str, starting_angle: str = '') -> tuple[SeatId, ...]:
        """Provision, register, and start new seat workers on the running lab."""
        existing = [item.id for item in self.hub.board.seats]
        added = parse_seat_assignments(
            spec, custom=self._custom_harnesses, existing_ids=existing, default_angle=starting_angle
        )
        for item in added:
            token = await self._provision_seat(item)
            self._seats.append(item)
            self._seen_seq[item.seat] = 0
            if self._mcp_url:
                self._seat_tasks[item.seat] = asyncio.create_task(run_seat_worker(self._worker_env(), item, token))
        return tuple(item.seat for item in added)

    async def remove_seat(self, seat: SeatId) -> None:
        """Revoke `seat`'s token, cancel its worker, commit `AgentLeft`, and prune its worktree."""
        target = self.hub.board.seat(seat)
        if target is None or not target.active:
            raise RunnerError(f'Seat {seat} is not active.')
        self.hub.revoke_seat_token(seat)
        if (task := self._seat_tasks.pop(seat, None)) is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if (refreshed := self.hub.board.seat(seat)) is not None and refreshed.active:
            await self.hub.commit(lambda _b, seq, at: AgentLeft(seq=seq, at=at, agent=seat, reason='Removed by person'))
        await self.workspace.remove_seat_worktree(seat)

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
                )
            )
        token = secrets.token_urlsafe(24)
        self.hub.set_seat_token(spec.seat, token)
        return token

    async def prepare(self, config: LabRunConfig) -> dict[SeatId, str]:
        """Open or recover the lab, initialize seat worktrees, and issue bearer tokens."""
        self._config = config
        if self.hub.board.state == 'unopened':
            await self.hub.commit(
                lambda _b, seq, at: LabOpened(
                    seq=seq,
                    at=at,
                    question=config.question,
                    deliverable=config.deliverable,
                    deep_research=config.deep_research,
                    lease_minutes=config.lease_minutes,
                    ends_at=config.ends_at,
                    budget_tokens=config.budget_tokens,
                    budget_dollars=config.budget_dollars,
                )
            )
        else:
            for existing in (s for s in self.hub.board.seats if s.in_turn):
                await self.hub.commit(
                    lambda _b, seq, at, sid=existing.id: TurnEnded(
                        seq=seq, at=at, agent=sid, stop_reason='recovered_crash'
                    )
                )
            if self.hub.board.state == 'open' and any(
                v is not None for v in (config.ends_at, config.budget_tokens, config.budget_dollars)
            ):
                await self.hub.commit(
                    lambda _b, seq, at: LabUpdated(
                        seq=seq,
                        at=at,
                        by=PERSON,
                        ends_at=config.ends_at,
                        budget_tokens=config.budget_tokens,
                        budget_dollars=config.budget_dollars,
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
        self._pending.clear()
        self._idle_seq = None
        self._seen_seq = {spec.seat: 0 for spec in self._seats}
        app = app_factory(self.hub) if app_factory is not None else create_mcp_server(self.hub).streamable_http_app()

        async with serve_localhost(app) as port:
            self._mcp_url = f'http://127.0.0.1:{port}/mcp'
            if on_listening is not None:
                on_listening(port)
            env = self._worker_env()
            for spec in list(self._seats):
                self._seat_tasks[spec.seat] = asyncio.create_task(run_seat_worker(env, spec, tokens[spec.seat]))
            try:
                return await self._watch_stop(stop_when_idle=config.stop_when_idle)
            finally:
                self.request_stop()
                tasks = list(self._seat_tasks.values())
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                self._seat_tasks.clear()

    def _has_failed_worker(self, *, raise_first: bool = False) -> bool:
        for task in list(self._seat_tasks.values()):
            if task.done() and not task.cancelled() and (exc := task.exception()) is not None:
                if raise_first:
                    raise exc
                return True
        return False

    async def _watch_stop(self, *, stop_when_idle: bool) -> str:
        attempted: set[PostId] = set()
        while not self._stop_event.is_set():
            self._has_failed_worker(raise_first=True)
            board, now = self.hub.board, self.hub.now()
            if (reason := budget_stop_reason(board, now)) is not None:
                return reason
            active = [s for s in board.seats if s.active and s.id in self._seat_tasks]
            if not active:
                return 'all_seats_left'
            nudge = expiry = None
            self._idle_seq = None
            if (
                not self._pending
                and not any(s.in_turn for s in active)
                and all(wakeup_prompt(board, s.id, self._seen_seq.get(s.id, 0)) is None for s in active)
            ):
                if stop_when_idle:
                    return 'quiescent'
                if board.ends_at and len(attempted) < len(active):
                    nudge, expiry = idle_recovery(board, now, active, attempted)
                if nudge is None and expiry is None:
                    self._idle_seq = board.seq
            until = expiry or board.ends_at
            timeout = (until - now).total_seconds() if until else None
            if nudge and timeout is not None:
                timeout = min(timeout, self._config.quiet_seconds)
            try:
                await self.hub.wait_until(
                    lambda b, seq=board.seq: b.seq > seq or self._stop_event.is_set() or self._has_failed_worker(),
                    timeout,
                )
                self._pending.clear()
            except TimeoutError:
                if nudge and self.hub.board.seq == board.seq and budget_stop_reason(board, self.hub.now()) is None:
                    attempted.add(nudge.target)
                    self._pending[nudge.seat] = (board.seq, nudge.prompt)
                    self.hub.notify()
        return budget_stop_reason(self.hub.board, self.hub.now()) or 'stopped'
