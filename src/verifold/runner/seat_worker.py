"""Per-seat ACP worker loop, run configuration, and coalesced doorbell scheduling."""

import asyncio
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final

import acp

from verifold.protocol import AgentLeft, SeatId, TurnEnded, TurnStarted
from verifold.runner.acp_seat import SeatLaunch, open_acp_seat
from verifold.runner.errors import RunnerError
from verifold.runner.seat_specs import SeatAssignment
from verifold.runner.workspace import GitWorkspace
from verifold.server import LabHub
from verifold.society import Board, budget_stop_reason, wakeup_prompt
from verifold.society.doorbell import (
    IdleNudge,
    IdleStateKey,
    IdleTargetKey,
    idle_recovery_nudge,
    next_idle_wakeup,
)

__all__ = ('LabRunConfig', 'SeatWorkerEnv', 'run_seat_worker')

_MAX_QUIET_MULTIPLIER: Final = 5.0
_MIN_WAIT_SECONDS: Final = 0.005


@dataclass(frozen=True, slots=True)
class LabRunConfig:
    """Lifecycle, timing, and resource bounds for opening or resuming a lab run."""

    question: str = ''
    deliverable: str = ''
    deep_research: bool = False
    lease_minutes: int = 30
    ends_at: datetime | None = None
    budget_tokens: int | None = None
    budget_dollars: float | None = None
    stop_when_idle: bool = False
    quiet_seconds: float = 1.0
    turn_timeout_seconds: float = 900.0
    sandbox: bool = False


@dataclass(frozen=True, slots=True)
class SeatWorkerEnv:
    """Shared runtime handles passed to one seat worker loop."""

    workspace: GitWorkspace
    hub: LabHub
    stop_event: asyncio.Event
    seen_seq: dict[SeatId, int]
    mcp_url: str
    config: LabRunConfig
    nudged_states: set[IdleStateKey] = field(default_factory=set)
    nudge_counts: Counter[IdleTargetKey] = field(default_factory=Counter)


def _peer_activity_seq(board: Board, seat: SeatId) -> int:
    last_post = max((e.seq for e in board.posts if e.post.author != seat), default=0)
    last_map = max((s.updated_seq for s in board.sections if s.author != seat), default=0)
    return max(last_post, last_map)


def _seat_idle_nudge(env: SeatWorkerEnv, board: Board, seat: SeatId) -> IdleNudge | None:
    if env.config.stop_when_idle:
        return None
    nudge = idle_recovery_nudge(
        board,
        env.hub.now(),
        env.seen_seq,
        nudged_states=env.nudged_states,
        nudge_counts=env.nudge_counts,
    )
    return nudge if nudge is not None and nudge.seat == seat else None


def _within_budget(env: SeatWorkerEnv) -> bool:
    if budget_stop_reason(env.hub.board, env.hub.now()) is not None:
        env.stop_event.set()
        env.hub.notify()
        return False
    return True


async def _coalesce_peer_updates(env: SeatWorkerEnv, seat: SeatId, quiet: float) -> None:
    loop = asyncio.get_running_loop()
    max_deadline = loop.time() + (_MAX_QUIET_MULTIPLIER * quiet)
    settled = _peer_activity_seq(env.hub.board, seat)
    while not env.stop_event.is_set():
        remaining = min(quiet, max_deadline - loop.time())
        if remaining <= 0:
            return
        try:
            await env.hub.wait_until(
                lambda b, prev=settled: _peer_activity_seq(b, seat) > prev or env.stop_event.is_set(),
                timeout=remaining,
            )
            settled = _peer_activity_seq(env.hub.board, seat)
        except TimeoutError:
            return


async def _board_changed_within(env: SeatWorkerEnv, timeout: float) -> bool:
    cur = env.hub.board.seq
    try:
        await env.hub.wait_until(lambda b, seq=cur: b.seq > seq or env.stop_event.is_set(), timeout=timeout)
    except TimeoutError:
        return False
    return True


async def _wait_for_board_or_lease(env: SeatWorkerEnv, seat: SeatId) -> None:
    board, now = env.hub.board, env.hub.now()
    cur = board.seq
    expiry = None if env.config.stop_when_idle else next_idle_wakeup(board, now)
    timeout = max(_MIN_WAIT_SECONDS, (expiry - now).total_seconds()) if expiry is not None else None
    try:
        await env.hub.wait_until(
            lambda b, seq=cur: b.seq > seq or env.stop_event.is_set() or _seat_idle_nudge(env, b, seat) is not None,
            timeout=timeout,
        )
    except TimeoutError:
        return


async def _await_prompt(env: SeatWorkerEnv, seat: SeatId) -> str | None:
    quiet = env.config.quiet_seconds
    while not env.stop_event.is_set():
        seen = env.seen_seq.get(seat, 0)
        if (prompt := wakeup_prompt(env.hub.board, seat, seen)) is not None:
            if seen > 0 and quiet > 0:
                await _coalesce_peer_updates(env, seat, quiet)
                if (prompt := wakeup_prompt(env.hub.board, seat, seen)) is None:
                    continue
            return prompt if _within_budget(env) else None

        if _seat_idle_nudge(env, env.hub.board, seat) is None:
            await _wait_for_board_or_lease(env, seat)
            continue

        if quiet > 0 and await _board_changed_within(env, quiet):
            continue
        if not _within_budget(env):
            return None
        if (nudge := _seat_idle_nudge(env, env.hub.board, seat)) is None:
            continue
        env.nudged_states.add(nudge.state_key)
        env.nudge_counts[(nudge.reason, nudge.target)] += 1
        return nudge.prompt
    return None


async def run_seat_worker(env: SeatWorkerEnv, spec: SeatAssignment, token: str) -> None:
    """Run `spec.seat`'s ACP session loop until stopped, closed, or out of budget."""
    worktree = await env.workspace.ensure_seat_worktree(spec.seat)
    launch = SeatLaunch(
        seat=spec.seat,
        harness=spec.harness,
        model=spec.model,
        worktree=worktree,
        common_dir=env.workspace.common_dir,
        mcp_url=env.mcp_url,
        bearer_token=token,
        sandbox=env.config.sandbox,
    )
    try:
        async with open_acp_seat(launch) as session:
            while not env.stop_event.is_set():
                if (prompt := await _await_prompt(env, spec.seat)) is None:
                    return
                try:
                    started = await env.hub.commit(lambda _b, seq, at: TurnStarted(seq=seq, at=at, agent=spec.seat))
                    outcome = await session.run_turn(prompt, timeout=env.config.turn_timeout_seconds)
                except asyncio.CancelledError:
                    seat_now = env.hub.board.seat(spec.seat)
                    if env.hub.board.state == 'open' and seat_now is not None and seat_now.in_turn:
                        await asyncio.shield(
                            env.hub.commit(
                                lambda _b, seq, at: TurnEnded(seq=seq, at=at, agent=spec.seat, stop_reason='cancelled')
                            )
                        )
                    raise
                env.seen_seq[spec.seat] = started.seq
                if env.hub.board.state == 'open':
                    await env.hub.commit(
                        lambda _b, seq, at, res=outcome: TurnEnded(
                            seq=seq,
                            at=at,
                            agent=spec.seat,
                            tokens=res.tokens,
                            cost_dollars=res.cost_dollars,
                            stop_reason=res.stop_reason,
                        )
                    )
    except (acp.RequestError, EOFError, OSError, RunnerError, RuntimeError, ValueError) as error:
        detail = ' '.join(str(error).split())[:96] or type(error).__name__
        seat_state = env.hub.board.seat(spec.seat)
        if env.hub.board.state == 'open' and seat_state is not None:
            if seat_state.in_turn:
                await env.hub.commit(
                    lambda _b, seq, at: TurnEnded(seq=seq, at=at, agent=spec.seat, stop_reason='error')
                )
            if seat_state.active:
                await env.hub.commit(
                    lambda _b, seq, at, msg=detail: AgentLeft(
                        seq=seq, at=at, agent=spec.seat, reason=f'Harness error: {msg}'
                    )
                )
    finally:
        env.hub.notify()
