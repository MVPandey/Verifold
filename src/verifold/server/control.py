"""Local FastAPI `/control/*` endpoints and stdlib loopback `ControlClient`."""

import http.client
import secrets
import urllib.parse
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import timedelta
from http import HTTPStatus
from typing import Annotated, Literal, Protocol

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, ValidationError

from verifold.protocol import PERSON, LabClosed, LabUpdated, PostId, Record, SeatId, ThreadId, VerifoldError
from verifold.server.drafts import AgentPostKind, PostDraft
from verifold.server.errors import ServerError
from verifold.server.hub import LabHub
from verifold.server.mcp_server import create_mcp_server
from verifold.society import WaitTarget, milestone_since

__all__ = (
    'CloseRequest',
    'CloseResponse',
    'ControlClient',
    'RuntimeController',
    'SayRequest',
    'SayResponse',
    'SteerRequest',
    'SteerResponse',
    'WaitResponse',
    'create_daemon_app',
)


class RuntimeController(Protocol):
    """Lifecycle hooks implemented by the live runner for `/control/*` routes."""

    async def add_seats(self, spec: str, starting_angle: str = '') -> tuple[SeatId, ...]:
        """Provision and launch seats matching `spec`."""
        ...

    async def remove_seat(self, seat: SeatId) -> None:
        """Stop `seat`'s active turn and commit `AgentLeft`."""
        ...

    def request_stop(self) -> None:
        """Signal the supervisor loop to shut down gracefully."""
        ...


class SayRequest(Record):
    """Payload for `POST /control/say`."""

    text: str
    kind: AgentPostKind = 'message'
    body: str = ''
    thread: ThreadId | None = None
    title: str | None = None
    reply_to: PostId | None = None
    builds_on: tuple[PostId, ...] = ()


class SayResponse(Record):
    """Response from `POST /control/say`."""

    seq: int
    post_id: PostId
    thread_id: ThreadId


class SteerRequest(Record):
    """Payload for `POST /control/steer`."""

    add_spec: str | None = None
    angle: str = ''
    remove_seat: SeatId | None = None
    add_minutes: int | None = None
    set_minutes: int | None = None
    budget_dollars: float | None = None
    budget_tokens: int | None = None


class SteerResponse(Record):
    """Response from `POST /control/steer`."""

    seq: int
    added: tuple[SeatId, ...] = ()
    removed: SeatId | None = None


class CloseRequest(Record):
    """Payload for `POST /control/close`."""

    mode: Literal['stop', 'close'] = 'close'
    proposal: PostId | None = None
    summary: str = ''


class CloseResponse(Record):
    """Response from `POST /control/close`."""

    seq: int
    state: str


class WaitResponse(Record):
    """Response returned by `GET /control/wait`."""

    woke_on: str
    seq: int
    state: str


class _ErrorBody(BaseModel):
    model_config = ConfigDict(frozen=True, extra='ignore')
    error: str | None = None
    detail: str | None = None


async def _apply_steer(hub: LabHub, controller: RuntimeController | None, req: SteerRequest) -> SteerResponse:
    added: tuple[SeatId, ...] = ()
    if req.add_spec is not None:
        if controller is None:
            raise ServerError('Adding seats requires a live supervisor.')
        added = await controller.add_seats(req.add_spec, req.angle)
    if req.remove_seat is not None:
        if controller is None:
            raise ServerError('Removing seats over HTTP requires a live supervisor.')
        await controller.remove_seat(req.remove_seat)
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
        title = req.title if (req.title or req.thread or req.reply_to) else req.text[:80]
        draft = PostDraft(
            kind=req.kind,
            text=req.text,
            body=req.body,
            thread=req.thread,
            title=title,
            reply_to=req.reply_to,
            builds_on=req.builds_on,
        )
        ev = await hub.record_post(PERSON, draft)
        return SayResponse(seq=ev.seq, post_id=ev.post.id, thread_id=ev.post.thread)

    @app.post('/control/steer')
    async def steer_route(req: SteerRequest, _auth: AuthDep) -> SteerResponse:
        return await _apply_steer(hub, controller, req)

    @app.post('/control/close')
    async def close_route(req: CloseRequest, _auth: AuthDep) -> CloseResponse:
        if req.mode == 'close' and hub.board.state == 'open':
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
            board = await hub.wait_until(lambda b: milestone_since(b, since, until) is not None, timeout=timeout)
            hit = milestone_since(board, since, until) or 'timeout'
        except TimeoutError:
            board, hit = hub.board, 'timeout'
        return WaitResponse(woke_on=hit, seq=board.seq, state=board.state)

    app.mount('/', mcp_app)
    return app


class ControlClient:
    """Loopback HTTP client for `/control/*` using Python stdlib `http.client`."""

    def __init__(self, port: int, control_token: str) -> None:
        """Bind to `127.0.0.1:port` with `control_token`."""
        self._port = port
        self._headers = {'Authorization': f'Bearer {control_token}', 'Content-Type': 'application/json'}

    def request_bytes(self, method: str, path: str, body: Record | None = None, *, timeout: float = 15.0) -> bytes:
        """Send one loopback HTTP request and return raw JSON bytes, raising `ServerError` on error."""
        payload = body.model_dump_json(exclude_none=True).encode('utf-8') if body is not None else None
        conn = http.client.HTTPConnection('127.0.0.1', self._port, timeout=timeout)
        try:
            conn.request(method, path, body=payload, headers=self._headers)
            resp = conn.getresponse()
            raw = resp.read()
        except OSError as error:
            raise ServerError(f'Cannot reach Verifold daemon on 127.0.0.1:{self._port}: {error}') from error
        finally:
            conn.close()

        if resp.status >= HTTPStatus.BAD_REQUEST:
            try:
                parsed = _ErrorBody.model_validate_json(raw)
                detail = parsed.error or parsed.detail or raw.decode('utf-8', errors='replace')
            except ValidationError:
                detail = raw.decode('utf-8', errors='replace')
            raise ServerError(f'Daemon refused request ({resp.status}): {detail}')
        return raw

    def say(self, req: SayRequest) -> SayResponse:
        """Publish a post as `person` via `/control/say`."""
        return SayResponse.model_validate_json(self.request_bytes('POST', '/control/say', req))

    def steer(self, req: SteerRequest) -> SteerResponse:
        """Modify seats or resource bounds via `/control/steer`."""
        return SteerResponse.model_validate_json(self.request_bytes('POST', '/control/steer', req))

    def close(self, req: CloseRequest) -> CloseResponse:
        """Pause (`mode='stop'`) or close (`mode='close'`) the running daemon."""
        return CloseResponse.model_validate_json(self.request_bytes('POST', '/control/close', req))

    def wait(self, *, since: int, until: WaitTarget, timeout: float) -> WaitResponse:
        """Block on `GET /control/wait` and return the parsed `WaitResponse`."""
        query = urllib.parse.urlencode({'since': since, 'until': until, 'timeout': timeout})
        return WaitResponse.model_validate_json(
            self.request_bytes('GET', f'/control/wait?{query}', timeout=timeout + 5)
        )
