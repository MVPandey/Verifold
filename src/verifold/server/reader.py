"""
A lab that is open to read: its record, served to the person's app, with no agent and no write.

`verifold read` serves a folder's lab in this way. The server reads the record once, with no lock, and keeps the
board in memory. It writes nothing in the lab's folder: not the record, not a file of an agent, and no server file,
so `verifold open`, `verifold stop`, and a later `verifold` see the folder as they would without it. It starts no
agent, no harness, and no task or timer that could start one, and it serves no board for agents.

This holds by what the server is made of, not by steps that it skips:

- `store.record_reader` opens the record to read only. `RecordFile`, the one object that writes a record, and `Lab`,
  the one object that writes through it, are in modules that this module does not import. Neither are the host
  that starts agents, the runner's loops and sessions, the timekeepers, and the board's MCP server.
- The API is `read_api.read_routes`. Each of its routes takes a GET request and reaches the lab through `Reads`,
  which has no way to change anything. The routes that act are in `app_api`, which this module does not import.
- `ReadGate` answers every request of another method than GET and HEAD, and every WebSocket, with `OPEN_TO_READ`
  before any route sees it. So a route that acts, and a route that a later change adds, gets the same refusal.
- The one program that the server starts is Git, to read a file that a post pins. Git reads its configuration from
  a Git directory in a temporary folder outside the lab's folder, and it reads the lab's object stores as data.

The tests check the modules that this module loads, and that the lab's folder stays the same, byte for byte, after
requests to every route of the app.
"""

import asyncio
import os
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import override

import uvicorn
from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from pydantic import SecretStr
from starlette.applications import Starlette
from starlette.routing import Mount
from starlette.types import ASGIApp, Receive, Scope, Send
from starlette.websockets import WebSocketClose

from verifold.harnesses.catalog import CATALOG, available, catalog_with
from verifold.protocol.app import (
    NORMS_NAMES,
    AgentActivity,
    HarnessOption,
    Heard,
    NormsView,
    OpenToRead,
    SettingsView,
    SetupView,
)
from verifold.protocol.ids import AgentId, PostId
from verifold.protocol.join import FileText
from verifold.protocol.usage import DiskUse
from verifold.runner.folders import LAB_FOLDER
from verifold.runner.git import own_repository
from verifold.server.errors import TempInLab, TempUnusable
from verifold.server.pinned import PinnedFiles
from verifold.server.project_files import norms_file, settings_view, shown
from verifold.server.read_api import Seen, authorize, new_person_token, read_routes, refusals
from verifold.server.web import WEB_FOLDER, WebServer, bound_port, closed, web_app
from verifold.society.board import Board
from verifold.store.errors import SettingsInvalid
from verifold.store.record_reader import RECORD_FILE, board_of, read_record
from verifold.store.server_file import SERVER_FILE, running_server
from verifold.store.settings_file import load_settings

OPEN_TO_READ = (
    'This lab is open to read, so nothing can be sent from here, and no agent starts from here. To work in the lab, '
    'run `verifold` in its folder. That starts its agents again.'
)
"""The one answer to every request that would act or write."""

READS = frozenset({'GET', 'HEAD'})
"""The methods of the requests that the server answers. Every other request gets `OPEN_TO_READ`."""

type Clock = Callable[[], datetime]
type Ready = Callable[[str, OpenToRead], None]
"""Gets the link to the app, with the person's token, and how the lab is open, once the server listens."""


def utc_now() -> datetime:
    """Return the current time in UTC."""
    return datetime.now(UTC)


def _ignore(_: str, __: OpenToRead) -> None:
    """Drop the link."""


class ReadGate:
    """
    Answers every request that could act with `OPEN_TO_READ`, before any route sees it.

    Those are the HTTP requests of every method but GET and HEAD, and every WebSocket. The rest go to the app that it
    wraps. So the refusal does not depend on a list of routes: a route of any other method, also one that is added
    later, never runs.
    """

    def __init__(self, app: ASGIApp) -> None:
        """Guard `app`."""
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Refuse a request that could act, and pass every other one on."""
        if scope['type'] == 'websocket':
            await WebSocketClose()(scope, receive, send)
        elif scope['type'] == 'http' and scope['method'] not in READS:
            await JSONResponse({'detail': OPEN_TO_READ}, status_code=403)(scope, receive, send)
        else:
            await self._app(scope, receive, send)


class ReadLab:
    """The lab as its record held it when the server read it. Nothing changes it."""

    def __init__(self, board: Board, clock: Clock = utc_now) -> None:
        """Hold `board`, which the record's events add up to."""
        self._board = board
        self._clock = clock

    @property
    def board(self) -> Board:
        """The board that the record held."""
        return self._board

    @property
    def disk(self) -> DiskUse | None:
        """`None`: the server does not measure the lab's files."""
        return None

    def now(self) -> datetime:
        """Return the current time."""
        return self._clock()

    async def wait_for_change(self, after: int, timeout: float | None = None) -> None:
        """Return at once when the board has an event after `after`, and else after `timeout` seconds."""
        if self._board.seq <= after:
            await _wait(timeout)


class Unseen(Seen):
    """What a server that runs no agent sees of the agents now: nothing. Every agent's state is `unknown`."""

    @property
    @override
    def version(self) -> int:
        """Zero, for ever: nothing that the server sees changes."""
        return 0

    @override
    def of(self, agent_id: AgentId) -> AgentActivity:
        """Return the state `unknown`, for every agent."""
        return AgentActivity(state='unknown')

    @override
    def shown(self, agent_id: AgentId) -> AgentActivity:
        """Return the state `unknown`, for every agent."""
        return self.of(agent_id)

    @override
    def heard(self, agent_id: AgentId) -> Heard | None:
        """Return `None`: the record does not say which post the agent's tools carried to it."""
        return None

    @override
    async def wait_for_change(self, after: int, timeout: float | None) -> None:
        """Return after `timeout` seconds."""
        await _wait(timeout)


class LabReader:
    """The folder's lab, for the read routes: the record as it was read, the files beside it, and the pinned files."""

    def __init__(self, project: Path, lab: ReadLab, files: PinnedFiles) -> None:
        """Serve `lab`, the lab of the folder at `project`, and read its pinned files with `files`."""
        self._project = project
        self._lab = lab
        self._files = files

    @property
    def lab(self) -> ReadLab:
        """The lab as its record held it."""
        return self._lab

    def setup(self) -> SetupView:
        """Return the folder, the harnesses that this computer has, and the lab's question."""
        try:
            catalog = catalog_with(load_settings(self._project).harnesses)
        except SettingsInvalid:
            catalog = CATALOG
        harnesses = tuple(
            HarnessOption(name=entry.name, title=entry.title, family=entry.family, available=available(entry))
            for entry in catalog.values()
        )
        return SetupView(folder=shown(self._project), harnesses=harnesses, question=self._lab.board.question)

    def settings(self) -> SettingsView:
        """Return the person's settings files, and the settings that the lab's record holds."""
        return settings_view(self._project, self._lab.board.settings)

    def norms(self) -> NormsView:
        """Return the lab's two norms files as they are in the lab folder."""
        return NormsView(files=tuple(norms_file(self._project, name) for name in NORMS_NAMES))

    async def file_text(self, post_id: PostId, path: str) -> FileText:
        """Return the text of a file that backs a post, at the commit that the post pins."""
        return await self._files.file_text(self._lab.board, post_id, path)


def read_app(reader: LabReader, token: SecretStr, open_to_read: OpenToRead, web: Path = WEB_FOLDER) -> ASGIApp:
    """Return the app and its read routes for `reader`, behind `ReadGate`. It answers the person who holds `token`."""
    api = FastAPI(title='Verifold', docs_url=None, redoc_url=None, openapi_url=None)
    refusals(api)
    read_routes(api, reader, Unseen(), Depends(authorize(token)), open_to_read)
    return ReadGate(Starlette(routes=[Mount('/api', app=api), Mount('/', app=web_app(web))]))


async def serve_to_read(
    project: Path, ready: Ready = _ignore, port: int = 0, web: Path = WEB_FOLDER, clock: Clock = utc_now
) -> None:
    """
    Serve the lab of the folder at `project` to read, on 127.0.0.1, until the caller cancels it.

    The server reads the record once, now. `ready` gets the link and how the lab is open. A port of 0 picks a free
    one.

    Raises:
        NoRecord: The folder has no lab: no record, or a record with no whole event.
        CorruptRecord: A whole line of the record is not a valid event, or the events do not add up to a lab.
        TempInLab: The temporary folder for the server's Git directory is inside the lab's folder.
        TempUnusable: The server cannot make a folder in the temporary folder, such as one that does not exist.

    """
    record = project / LAB_FOLDER / RECORD_FILE
    copy = read_record(record)
    board = board_of(copy.events, record)
    served = running_server(project / LAB_FOLDER / SERVER_FILE) is not None
    opened = OpenToRead(at=clock(), served_elsewhere=served, cut=copy.cut)
    # The check comes before the folder exists, so that nothing is made in the lab's folder, not even for a moment.
    root = Path(os.environ.get('TMPDIR') or '/tmp').resolve()
    if root.is_relative_to(project.resolve()):
        raise TempInLab(
            f"The temporary folder {root} is in this lab's folder, and `verifold read` writes nothing there. Set "
            'TMPDIR to a folder outside the lab, and run it again.'
        )
    try:
        held = tempfile.TemporaryDirectory(prefix='verifold-read-', dir=root)
    except OSError as error:
        raise TempUnusable(
            f'`verifold read` cannot make its Git directory in the temporary folder {root}: '
            f'{error.strerror or error}. Set TMPDIR to a folder outside the lab where you can write, and run it again.'
        ) from error
    with held as temporary:
        files = PinnedFiles(project, git_dir=own_repository(Path(temporary)))
        token = new_person_token()
        app = read_app(LabReader(project, ReadLab(board, clock), files), token, opened, web)
        config = uvicorn.Config(app, host='127.0.0.1', port=port, log_level='warning', timeout_graceful_shutdown=5)
        server = WebServer(config)
        serving = asyncio.create_task(server.serve())
        try:
            bound = await bound_port(server)
            ready(f'http://127.0.0.1:{bound}/#token={token.get_secret_value()}', opened)
            # This waits until the caller cancels the server.
            await asyncio.Future()
        finally:
            files.stop()
            server.should_exit = True
            await closed(serving)


async def _wait(timeout: float | None) -> None:
    # Nothing that the server holds changes, so a wait for a change only waits out its time.
    if timeout is None:
        await asyncio.Future()
    else:
        await asyncio.sleep(timeout)
