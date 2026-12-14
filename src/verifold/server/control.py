"""Local FastAPI `/control/*` endpoints and shared operator mutations."""

import secrets
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import timedelta
from http import HTTPStatus
from typing import Annotated, Protocol

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse

from verifold.protocol import PERSON, AgentLeft, LabClosed, LabUpdated, MapUpdated, SeatId, VerifoldError
from verifold.server.control_client import (
    CloseRequest,
    CloseResponse,
    MapWriteRequest,
    MapWriteResponse,
    SayRequest,
    SayResponse,
    SteerRequest,
    SteerResponse,
    WaitResponse,
)
from verifold.server.drafts import PostDraft
from verifold.server.errors import ServerError
from verifold.server.hub import LabHub
from verifold.server.mcp_server import create_mcp_server
from verifold.society import WaitTarget, milestone_since

__all__ = (
    'RuntimeController',
    'apply_steer',
    'create_daemon_app',
    'say_as_person',
    'set_map_as_person',
)


class RuntimeController(Protocol):
    """Lifecycle hooks implemented by the live runner for `/control/*` routes."""

    async def add_seats(self, spec: str, starting_angle: str = '') -> tuple[SeatId, ...]:
        """Provision and launch seats matching `spec`."""
        ...

    async def remove_seat(self, seat: SeatId) -> None:
        """Stop `seat`'s active turn and commit `AgentLeft`."""
        ...

    @property
    def idle(self) -> bool:
        """Return whether all workers are quiet with no follow-up scheduled."""
        ...

    @property
    def stopped(self) -> bool:
        """Return whether the daemon has started to shut down."""
        ...

    def request_stop(self) -> None:
        """Signal the supervisor loop to shut down gracefully."""
        ...


async def say_as_person(hub: LabHub, req: SayRequest) -> SayResponse:
    """Publish a `SayRequest` onto `hub` as `person`."""
    title = req.title if (req.title or req.thread or req.reply_to) else req.text[:80]
    ev = await hub.record_post(
        PERSON,
        PostDraft(
            kind=req.kind,
            text=req.text,
            body=req.body,
            thread=req.thread,
            title=title,
            reply_to=req.reply_to,
            builds_on=req.builds_on,
        ),
    )
    return SayResponse(seq=ev.seq, post_id=ev.post.id, thread_id=ev.post.thread)


async def set_map_as_person(hub: LabHub, req: MapWriteRequest) -> MapWriteResponse:
    """Create or overwrite map section `req.section` onto `hub` atomically as `person`."""
    ev = await hub.commit(
        lambda b, seq, at: MapUpdated(
            seq=seq,
            at=at,
            author=PERSON,
            section=req.section,
            content=req.content,
            rev=(sec.rev + 1 if (sec := b.section(req.section)) is not None else 1),
        )
    )
    return MapWriteResponse(seq=ev.seq, section=ev.section, rev=ev.rev)


async def apply_steer(hub: LabHub, controller: RuntimeController | None, req: SteerRequest) -> SteerResponse:
    """Apply `req` against `hub` and optional live `controller`."""
    added: tuple[SeatId, ...] = ()
    if req.add_spec is not None:
        if controller is None:
            raise ServerError('Adding seats requires a running daemon (run verifold start --detach first).')
        added = await controller.add_seats(req.add_spec, req.angle)
    if req.remove_seat is not None:
        seat_id = req.remove_seat
        if controller is not None:
            await controller.remove_seat(seat_id)
        else:
            await hub.commit(lambda _b, seq, at: AgentLeft(seq=seq, at=at, agent=seat_id, reason='Removed by person'))
    if any(val is not None for val in (req.add_minutes, req.set_minutes, req.budget_dollars, req.budget_tokens)):
        now = hub.now()
        ends_at = (
            (max(now, hub.board.ends_at) if hub.board.ends_at is not None else now) + timedelta(minutes=req.add_minutes)
            if req.add_minutes is not None
            else (now + timedelta(minutes=req.set_minutes) if req.set_minutes is not None else None)
        )
        await hub.commit(
            lambda _b, seq, at: LabUpdated(
                seq=seq,
                at=at,
                by=PERSON,
                ends_at=ends_at,
                budget_dollars=req.budget_dollars,
                budget_tokens=req.budget_tokens,
            )
        )
    return SteerResponse(seq=hub.board.seq, added=added, removed=req.remove_seat)


def create_daemon_app(
    hub: LabHub,
    control_token: str,
    controller: RuntimeController | None = None,
) -> FastAPI:
    """Create one ASGI app serving both operator `/control/*` and member `/mcp`."""
    if not control_token or not control_token.strip():
        raise ServerError('control_token must not be empty.')
    mcp_server = create_mcp_server(hub)
    mcp_app = mcp_server.streamable_http_app(streamable_http_path='/mcp')

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        async with mcp_server.session_manager.run():
            yield

    app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None)

    @app.exception_handler(VerifoldError)
    async def _on_error(_request: object, exc: VerifoldError) -> JSONResponse:
        return JSONResponse(status_code=HTTPStatus.BAD_REQUEST, content={'error': str(exc)})

    def verify_control(authorization: Annotated[str | None, Header()] = None) -> None:
        scheme, _, token = (authorization or '').partition(' ')
        if scheme.lower() != 'bearer' or not token:
            raise HTTPException(status_code=HTTPStatus.UNAUTHORIZED, detail='Missing control bearer token.')
        if not secrets.compare_digest(token.encode('utf-8'), control_token.encode('utf-8')):
            raise HTTPException(status_code=HTTPStatus.UNAUTHORIZED, detail='Invalid control bearer token.')

    AuthDep = Annotated[None, Depends(verify_control)]

    @app.post('/control/say')
    async def say_route(req: SayRequest, _auth: AuthDep) -> SayResponse:
        return await say_as_person(hub, req)

    @app.post('/control/map')
    async def map_route(req: MapWriteRequest, _auth: AuthDep) -> MapWriteResponse:
        return await set_map_as_person(hub, req)

    @app.post('/control/steer')
    async def steer_route(req: SteerRequest, _auth: AuthDep) -> SteerResponse:
        return await apply_steer(hub, controller, req)

    @app.post('/control/close')
    async def close_route(req: CloseRequest, _auth: AuthDep) -> CloseResponse:
        if req.mode == 'close':
            if hub.board.state != 'open':
                raise ServerError(f'Cannot close lab in state {hub.board.state}.')
            await hub.commit(
                lambda _b, seq, at: LabClosed(seq=seq, at=at, by=PERSON, proposal=req.proposal, summary=req.summary)
            )
        if controller is not None:
            controller.request_stop()
        hub.notify()
        return CloseResponse(seq=hub.board.seq, state=hub.board.state)

    @app.get('/control/wait')
    async def wait_route(
        _auth: AuthDep,
        since: Annotated[int, Query(ge=0)] = 0,
        until: WaitTarget = 'any',
        timeout: Annotated[float, Query(gt=0, le=3_600)] = 300.0,
    ) -> WaitResponse:
        try:
            board = await hub.wait_until(
                lambda b: (
                    (controller is not None and controller.stopped) or milestone_since(b, since, until) is not None
                ),
                timeout=timeout,
            )
            hit = milestone_since(board, since, until) or 'stopped'
        except TimeoutError:
            board, hit = hub.board, 'timeout'
            if until == 'progress' and controller is not None and controller.idle:
                hit = 'idle'
        return WaitResponse(woke_on=hit, seq=board.seq, state=board.state)

    app.mount('/', mcp_app)
    return app
