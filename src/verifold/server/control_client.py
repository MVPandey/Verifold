"""Control-plane wire schemas and stdlib loopback `ControlClient`."""

import http.client
import urllib.parse
from http import HTTPStatus
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from verifold.protocol import PostId, Record, SeatId, SectionKey, ThreadId
from verifold.server.drafts import AgentPostKind
from verifold.server.errors import ServerError
from verifold.society import WaitTarget

__all__ = (
    'CloseRequest',
    'CloseResponse',
    'ControlClient',
    'MapWriteRequest',
    'MapWriteResponse',
    'SayRequest',
    'SayResponse',
    'SteerRequest',
    'SteerResponse',
    'WaitResponse',
)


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
    add_minutes: int | None = Field(default=None, ge=1, le=10_080)
    set_minutes: int | None = Field(default=None, ge=1, le=10_080)
    budget_dollars: float | None = Field(default=None, gt=0)
    budget_tokens: int | None = Field(default=None, ge=1)

    @model_validator(mode='after')
    def _validate_actions(self) -> Self:
        if self.add_minutes is not None and self.set_minutes is not None:
            raise ValueError('Cannot set both add_minutes and set_minutes.')
        fields = (
            self.add_spec,
            self.remove_seat,
            self.add_minutes,
            self.set_minutes,
            self.budget_dollars,
            self.budget_tokens,
        )
        if all(val is None for val in fields):
            raise ValueError('Steer requires at least one seat, time, or budget flag.')
        return self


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


class MapWriteRequest(Record):
    """Payload for `POST /control/map`."""

    section: SectionKey
    content: Annotated[str, Field(min_length=1, max_length=1_500)]


class MapWriteResponse(Record):
    """Response from `POST /control/map`."""

    seq: int
    section: SectionKey
    rev: int


class _ErrorBody(BaseModel):
    model_config = ConfigDict(frozen=True, extra='ignore')
    error: str | None = None
    detail: str | None = None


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

    def write_map(self, req: MapWriteRequest) -> MapWriteResponse:
        """Create or update a shared map section as `person` via `/control/map`."""
        return MapWriteResponse.model_validate_json(self.request_bytes('POST', '/control/map', req))

    def wait(self, *, since: int, until: WaitTarget, timeout: float) -> WaitResponse:
        """Block on `GET /control/wait` and return the parsed `WaitResponse`."""
        query = urllib.parse.urlencode({'since': since, 'until': until, 'timeout': timeout})
        return WaitResponse.model_validate_json(
            self.request_bytes('GET', f'/control/wait?{query}', timeout=timeout + 5)
        )
