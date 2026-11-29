"""
A lab that is open to read, tested as an adversary would.

Each test builds a lab's folder as a lab that ran leaves it, takes the state of every path in it, serves the lab to
read, and sends requests. The folder must be the same afterwards, byte for byte and time for time, every request that
acts must get the one refusal, and no process but Git's reads of a pinned file may start.
"""

import asyncio
import json
import os
import re
import subprocess
import sys
import threading
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast

import httpx2
import psutil
import pytest
from builders import HTTP_WAIT, alive, until
from builders import lab as record_lab
from fastapi import Depends, FastAPI
from fastapi.routing import APIRoute
from labs import NOTES, PINNED, LabOnDisk, folder_state, lab_on_disk
from pydantic import SecretStr
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Mount, Route
from starlette.types import Message

from verifold.protocol.app import OpenToRead
from verifold.protocol.join import PostRequest
from verifold.server import read_api
from verifold.server.activity import Activity
from verifold.server.app_api import Host, app_api
from verifold.server.errors import TempInLab, TempUnusable
from verifold.server.lab import Lab
from verifold.server.read_api import authorize, read_routes
from verifold.server.reader import (
    OPEN_TO_READ,
    LabReader,
    ReadGate,
    ReadLab,
    Unseen,
    read_app,
    serve_to_read,
)
from verifold.store.errors import CorruptRecord, NoRecord
from verifold.store.record_file import RecordFile
from verifold.store.record_reader import EVENTS
from verifold.store.server_file import SERVER_FILE, server_file

TOKEN = 'person-secret'


@pytest.fixture
def project(tmp_path: Path) -> Path:
    folder = tmp_path / 'project'
    folder.mkdir()
    return folder


@pytest.fixture
async def on_disk(project: Path) -> LabOnDisk:
    return await lab_on_disk(project)


@pytest.fixture
def spawned(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Record the command of every process that this process starts from now on, by any of Python's ways."""
    commands: list[list[str]] = []
    popen = subprocess.Popen.__init__

    def noted_popen(self: subprocess.Popen[bytes], args: list[str], *more: object, **named: object) -> None:
        commands.append([str(part) for part in args])
        popen(self, args, *more, **named)  # ty: ignore[no-matching-overload]

    def refused(name: str) -> Callable[..., object]:
        def start(*args: object, **_: object) -> object:
            commands.append([name, *(str(arg) for arg in args)])
            raise AssertionError(f'The reader called os.{name}.')

        return start

    monkeypatch.setattr(subprocess.Popen, '__init__', noted_popen)
    for name in ('fork', 'forkpty', 'system', 'posix_spawn', 'posix_spawnp', 'execv', 'execve', 'spawnv'):
        if hasattr(os, name):
            monkeypatch.setattr(os, name, refused(name))
    return commands


@asynccontextmanager
async def reading(project: Path) -> AsyncGenerator[tuple[httpx2.AsyncClient, OpenToRead]]:
    """Serve the lab of `project` to read, and yield a client of its whole server that holds the person's token."""
    ready: asyncio.Future[tuple[str, OpenToRead]] = asyncio.get_running_loop().create_future()
    running = asyncio.create_task(
        serve_to_read(project, ready=lambda link, opened: ready.set_result((link, opened)), web=project.parent / 'web')
    )
    try:
        async with asyncio.timeout(20):
            link, opened = await ready
        base, _, token = link.partition('/#token=')
        headers = {'Authorization': f'Bearer {token}'}
        async with httpx2.AsyncClient(base_url=base, headers=headers, timeout=HTTP_WAIT) as client:
            yield client, opened
    finally:
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running


def running_children() -> set[int]:
    """Return the processes under this one that still run. A zombie has ended, so it does not count."""
    return {child.pid for child in psutil.Process().children(recursive=True) if alive(child.pid)}


def live_routes() -> list[tuple[str, str]]:
    """Return each method and path of the app API of a lab that runs: its reads and the person's actions."""
    api = app_api(cast(Host, object()), Activity(), SecretStr(TOKEN))
    return sorted(
        (method, route.path) for route in api.routes if isinstance(route, APIRoute) for method in route.methods or ()
    )


def filled(path: str, facts: LabOnDisk) -> str:
    """Return a route's path with an ID of the lab for each of its parameters, as the app sends it."""
    post = facts.request if 'requests' in path else facts.result if 'posts' in path else facts.action
    values = {
        'agent_id': 'bo',
        'post_id': post,
        'allowance_id': facts.allowance,
        'deliverable_id': 'd-1',
        'thread_id': facts.thread,
    }
    return path.format(**values)


def body(method: str, path: str, facts: LabOnDisk) -> dict[str, object]:
    """Return a body that the route of a lab that runs would take, for the routes that act most."""
    bodies: dict[tuple[str, str], dict[str, object]] = {
        ('POST', '/posts'): {'kind': 'message', 'text': 'Go on.', 'thread': facts.thread},
        ('POST', '/actions/{post_id}/decision'): {'yes': True},
        ('POST', '/requests/{post_id}'): {'yes': True},
        ('POST', '/time'): {'minutes': 30},
        ('POST', '/budget'): {'tokens': 1000},
        ('POST', '/agents'): {'harness': 'claude-code'},
        ('POST', '/labs'): {'question': 'Another?', 'agents': [{'harness': 'claude-code'}]},
        ('POST', '/actions/pause'): {'paused': True},
        ('POST', '/reruns'): {'post': facts.result},
    }
    return bodies.get((method, path), {})


async def every_route(client: httpx2.AsyncClient, facts: LabOnDisk) -> dict[tuple[str, str], httpx2.Response]:
    """Send a request to each route of the app of a lab that runs, with its own method, and return the answers."""
    answers: dict[tuple[str, str], httpx2.Response] = {}
    for method, path in live_routes():
        if path == '/events':
            continue
        params = {'path': PINNED} if path.endswith('/file') else None
        answers[method, path] = await client.request(
            method, f'/api{filled(path, facts)}', json=body(method, path, facts) or None, params=params
        )
    return answers


async def test_every_route_leaves_the_folder_as_it_was_and_every_action_gets_the_one_refusal(
    project: Path, on_disk: LabOnDisk, spawned: list[list[str]]
) -> None:
    before = folder_state(project)
    children = running_children()

    async with reading(project) as (client, _):
        first = await every_route(client, on_disk)
        # Any order, any number of times: the answers are the same, and so is the folder.
        again = await every_route(client, on_disk)
        odd = [
            await client.request(method, path)
            for method in ('PUT', 'PATCH', 'DELETE', 'OPTIONS', 'TRACE', 'PROPFIND', 'POST')
            for path in ('/api/lab', '/api/posts', '/mcp', '/', '/frame')
        ]

    acts = {key: answer for key, answer in first.items() if key[0] != 'GET'}
    # The person's every press: a post, an answer, a decision, a setting, an agent, more time, a budget, a stop, a
    # profile, the harnesses' offers, and the file manager, among the others.
    assert {
        ('POST', '/posts'),
        ('POST', '/actions/{post_id}/decision'),
        ('POST', '/requests/{post_id}'),
        ('POST', '/allowances/{allowance_id}/start'),
        ('POST', '/settings'),
        ('POST', '/norms'),
        ('POST', '/agents'),
        ('POST', '/agents/{agent_id}/start'),
        ('POST', '/time'),
        ('POST', '/budget'),
        ('POST', '/agents/{agent_id}/profile'),
        ('POST', '/offers'),
        ('POST', '/folder'),
        ('POST', '/labs'),
        ('DELETE', '/agents/{agent_id}'),
    } < set(acts)
    for (method, path), answer in acts.items():
        assert (answer.status_code, answer.json()) == (403, {'detail': OPEN_TO_READ}), (method, path)
    reads = {key: answer for key, answer in first.items() if key[0] == 'GET'}
    assert {key: answer.status_code for key, answer in reads.items()} == dict.fromkeys(reads, 200)
    assert {key: answer.status_code for key, answer in again.items()} == {
        key: answer.status_code for key, answer in first.items()
    }
    assert {(answer.status_code, answer.json()['detail']) for answer in odd} == {(403, OPEN_TO_READ)}
    assert folder_state(project) == before
    # The one kind of process that starts is Git's read of the pinned file, with a Git directory outside the lab.
    assert spawned
    for command in spawned:
        assert command[0] == 'git'
        assert command[-2:] == ['cat-file', '--batch']
        git_dir = Path(next(part for part in command if part.startswith('--git-dir=')).partition('=')[2])
        assert not git_dir.resolve().is_relative_to(project.resolve())
    await until(lambda: running_children() <= children)


async def test_the_lab_view_says_that_the_lab_is_open_to_read_and_knows_nothing_that_agents_do_now(
    project: Path, on_disk: LabOnDisk
) -> None:
    async with reading(project) as (client, opened):
        view = (await client.get('/api/lab')).json()
        needs = (await client.get('/api/needs')).json()
        setup = (await client.get('/api/setup')).json()

    assert (opened.served_elsewhere, opened.cut) == (False, 0)
    assert view['open_to_read'] == json.loads(opened.model_dump_json())
    assert {agent['agent']['id']: agent['activity']['state'] for agent in view['agents']} == dict.fromkeys(
        ('ada', 'bo', 'cy', 'dee'), 'unknown'
    )
    assert not any(agent['in_turn'] for agent in view['agents'])
    assert view['disk'] is None
    # What waits for the person is in the record, and the view shows it as the record holds it.
    assert {post['post']['id'] for post in needs} >= {on_disk.ask, on_disk.action, on_disk.request}
    assert setup['question'] == 'Does it hold?'


async def test_a_pinned_file_reads_through_a_git_directory_outside_the_lab_and_the_labs_own_stays_as_it_is(
    project: Path, on_disk: LabOnDisk
) -> None:
    # A lab that runs writes its own Git directory again where it is not as Verifold wrote it. A lab that is open to
    # read leaves it as it finds it.
    own = project / '.verifold' / 'snapshots.git'
    (own / 'config').write_text('[core]\n\trepositoryformatversion = 0\n\tbare = true\n# changed\n')
    (own / 'info').mkdir(exist_ok=True)
    (own / 'info' / 'attributes').write_text('* -text\n')
    before = folder_state(project)

    async with reading(project) as (client, _):
        shown = (await client.get(f'/api/posts/{on_disk.result}/file', params={'path': PINNED})).json()
        missing = await client.get(f'/api/posts/{on_disk.result}/file', params={'path': 'other.md'})

    assert (shown['path'], shown['text']) == (PINNED, NOTES)
    assert missing.status_code == 404
    assert folder_state(project) == before


async def test_a_route_of_any_method_but_get_is_refused_also_one_that_someone_adds_later(tmp_path: Path) -> None:
    written = tmp_path / 'written'

    async def write(request: Request) -> PlainTextResponse:
        written.write_text(request.method)
        return PlainTextResponse('written')

    # The read routes, and routes that write which someone added later, behind the gate.
    api = FastAPI()
    read_routes(api, cast(read_api.Reads, object()), Unseen(), Depends(authorize(SecretStr(TOKEN))))
    api.add_api_route('/later', write, methods=['POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'FROB'])
    gate = ReadGate(Starlette(routes=[Mount('/api', app=api), Route('/{path:path}', write, methods=['POST'])]))
    transport = httpx2.ASGITransport(app=gate)
    async with httpx2.AsyncClient(transport=transport, base_url='http://127.0.0.1') as client:
        answers = [
            await client.request(method, path)
            for method in ('POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'FROB')
            for path in ('/api/later', '/anything', '/api/posts')
        ]
    sent: list[Message] = []

    async def receive() -> Message:
        return {'type': 'websocket.connect'}

    async def send(message: Message) -> None:
        sent.append(message)

    await gate({'type': 'websocket', 'path': '/api/later', 'headers': []}, receive, send)

    assert {(answer.status_code, answer.json()['detail']) for answer in answers} == {(403, OPEN_TO_READ)}
    assert [message['type'] for message in sent] == ['websocket.close']
    assert not written.exists()


def test_the_read_app_serves_every_read_of_the_app_of_a_lab_that_runs_and_nothing_else(tmp_path: Path) -> None:
    opened = OpenToRead.model_validate({'at': '2026-11-28T12:00:00Z'})
    app = read_app(cast(LabReader, object()), SecretStr(TOKEN), opened, tmp_path)
    inner = cast(Starlette, cast(ReadGate, app)._app)
    mounted = next(route for route in inner.routes if isinstance(route, Mount) and route.path == '/api')
    served = sorted(
        (method, route.path)
        for route in cast(FastAPI, mounted.app).routes
        if isinstance(route, APIRoute)
        for method in route.methods or ()
    )

    assert served == [(method, path) for method, path in live_routes() if method == 'GET']
    assert {method for method, _ in served} == {'GET'}


async def test_beside_a_lab_that_runs_the_view_says_so_and_the_running_lab_goes_on_undisturbed(
    project: Path, on_disk: LabOnDisk
) -> None:
    record = project / '.verifold' / 'record.jsonl'
    with RecordFile(record) as held, server_file(project / '.verifold' / SERVER_FILE):
        running = Lab.load(held)
        others = folder_state(project)
        async with reading(project) as (client, opened):
            seen = (await client.get('/api/lab')).json()['seq']
            # The running lab writes while the reader serves, and its checks find the record as it left it.
            posted = await running.post(PostRequest(kind='message', text='Still here.', thread=on_disk.thread), 'ada')
            still = (await client.get('/api/lab')).json()['seq']
        await running.post(PostRequest(kind='message', text='And after.', thread=on_disk.thread), 'ada')
        assert held.read()[-2] == posted

    assert opened.served_elsewhere
    assert seen == still == posted.seq - 1
    after = folder_state(project)
    changed = {path for path in after if after[path] != others.get(path)}
    # Only the running lab's own writes changed anything: its record, and its server file that it removed after.
    assert changed <= {'.verifold', '.verifold/record.jsonl'}


async def test_a_record_that_ends_inside_an_event_shows_its_whole_events_and_keeps_the_cut_bytes(
    project: Path, on_disk: LabOnDisk
) -> None:
    record = project / '.verifold' / 'record.jsonl'
    whole = record.read_bytes()
    cut = b'{"type": "posted", "seq": 99, "at": "2026-11-28T'
    with record.open('ab') as file:
        file.write(cut)
    before = folder_state(project)

    async with reading(project) as (client, opened):
        view = (await client.get('/api/lab')).json()

    assert opened.cut == len(cut)
    assert view['open_to_read']['cut'] == len(cut)
    assert view['seq'] == len(whole.splitlines())
    assert folder_state(project) == before
    assert record.read_bytes() == whole + cut
    assert on_disk.result


def no_folder(project: Path) -> None:
    """Leave `project` with no lab folder."""


def empty_folder(project: Path) -> None:
    (project / '.verifold').mkdir()


def empty_record(project: Path) -> None:
    empty_folder(project)
    (project / '.verifold' / 'record.jsonl').touch()


def only_a_cut_line(project: Path) -> None:
    empty_folder(project)
    (project / '.verifold' / 'record.jsonl').write_bytes(b'{"type": "lab_opened", "seq": 1')


def a_folder(project: Path) -> None:
    (project / '.verifold' / 'record.jsonl').mkdir(parents=True)


def a_link(project: Path) -> None:
    empty_folder(project)
    elsewhere = project.parent / 'elsewhere.jsonl'
    elsewhere.write_bytes(b'')
    (project / '.verifold' / 'record.jsonl').symlink_to(elsewhere)


@pytest.mark.parametrize(
    ('leave', 'refusal'),
    [
        (no_folder, 'record.jsonl does not exist'),
        (empty_folder, 'record.jsonl does not exist'),
        (empty_record, 'holds no whole event yet'),
        (only_a_cut_line, 'holds no whole event yet'),
        (a_folder, 'record.jsonl is not a regular file'),
        (a_link, 'record.jsonl is a link or a file that Verifold cannot read'),
    ],
)
async def test_a_folder_without_a_lab_to_read_is_refused_and_nothing_is_made(
    project: Path, leave: Callable[[Path], None], refusal: str
) -> None:
    leave(project)
    before = folder_state(project)

    with pytest.raises(NoRecord, match=refusal):
        await serve_to_read(project)

    assert folder_state(project) == before


def not_an_event(project: Path) -> None:
    empty_folder(project)
    (project / '.verifold' / 'record.jsonl').write_bytes(b'{"type": "lab_opened", "seq": 1}\n')


def an_event_that_does_not_fit(project: Path) -> None:
    empty_folder(project)
    events = (
        b'{"type": "lab_opened", "seq": 1, "at": "2026-11-28T12:00:00Z", "question": "Q?"}\n'
        b'{"type": "time_ran_out", "seq": 5, "at": "2026-11-28T12:01:00Z"}\n'
    )
    (project / '.verifold' / 'record.jsonl').write_bytes(events)


@pytest.mark.parametrize('leave', [not_an_event, an_event_that_does_not_fit])
async def test_a_record_that_does_not_add_up_to_a_lab_is_refused_with_its_line(
    project: Path, leave: Callable[[Path], None]
) -> None:
    leave(project)
    before = folder_state(project)

    with pytest.raises(CorruptRecord, match=r'(?i)line'):
        await serve_to_read(project)

    assert folder_state(project) == before


async def test_a_temporary_folder_inside_the_lab_is_refused_before_anything_is_made(
    project: Path, on_disk: LabOnDisk, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / 'tmp').mkdir()
    monkeypatch.setenv('TMPDIR', str(project / 'tmp'))
    before = folder_state(project)

    with pytest.raises(TempInLab, match='TMPDIR'):
        await serve_to_read(project)

    assert folder_state(project) == before
    assert on_disk.result


@pytest.mark.parametrize('file', [False, True])
async def test_a_temporary_folder_that_cannot_hold_the_git_directory_is_refused_with_its_reason(
    project: Path, on_disk: LabOnDisk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, file: bool
) -> None:
    # TMPDIR names a folder that does not exist, or a file.
    temporary = tmp_path / 'temporary'
    if file:
        temporary.write_text('')
    monkeypatch.setenv('TMPDIR', str(temporary))
    before = folder_state(project)

    with pytest.raises(TempUnusable, match=f'temporary folder {re.escape(str(temporary))}: .*TMPDIR'):
        await serve_to_read(project)

    assert folder_state(project) == before
    assert on_disk.result


async def test_after_the_stop_no_task_timer_or_process_of_the_reader_is_left(project: Path, on_disk: LabOnDisk) -> None:
    children = running_children()
    async with reading(project) as (client, _):
        await client.get(f'/api/posts/{on_disk.result}/file', params={'path': PINNED})
        await client.get('/api/dashboard')

    await until(lambda: not [thread for thread in threading.enumerate() if isinstance(thread, threading.Timer)])
    assert asyncio.all_tasks() == {asyncio.current_task()}
    assert running_children() <= children


async def test_the_event_stream_only_beats_because_nothing_changes(
    project: Path, on_disk: LabOnDisk, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(read_api, 'HEARTBEAT', 0.05)
    beats: list[str] = []
    async with reading(project) as (client, _), client.stream('GET', '/api/events') as stream:
        async for line in stream.aiter_lines():
            if line.startswith('data:'):
                beats.append(line)
            if len(beats) == 3:
                break

    assert len(set(beats)) == 1
    assert on_disk.result


def test_the_reader_loads_no_module_that_writes_the_record_or_starts_an_agent() -> None:
    script = 'import sys, verifold.server.reader; print("\\n".join(sorted(sys.modules)))'
    loaded = set(
        subprocess.run([sys.executable, '-c', script], capture_output=True, text=True, check=True).stdout.split()
    )

    forbidden = {
        'verifold.app',
        'verifold.cli',
        'verifold.server.app_api',
        'verifold.server.activity',
        'verifold.server.join',
        'verifold.server.lab',
        'verifold.server.member',
        'verifold.server.timekeeper',
        'verifold.store.guests_file',
        'verifold.store.record_file',
        'verifold.runner.agent_loop',
        'verifold.runner.disk',
        'verifold.runner.jobs',
        'verifold.runner.limits',
        'verifold.runner.messages',
        'verifold.runner.permissions',
        'verifold.runner.processes',
        'verifold.runner.reruns',
        'verifold.runner.retry',
        'verifold.runner.session',
        'verifold.runner.snapshots',
        'acp',
        'mcp',
    }
    assert 'verifold.server.reader' in loaded
    assert loaded & forbidden == set()
    # A module that a later change adds to the runner or the server must be read before it joins this list.
    assert {name for name in loaded if name.startswith(('verifold.runner.', 'verifold.server.'))} == {
        'verifold.runner.environment',
        'verifold.runner.errors',
        'verifold.runner.folders',
        'verifold.runner.git',
        'verifold.runner.objects',
        'verifold.runner.start_copy',
        'verifold.server.actions',
        'verifold.server.conversation',
        'verifold.server.desk_chat',
        'verifold.server.errors',
        'verifold.server.measures',
        'verifold.server.pinned',
        'verifold.server.project_files',
        'verifold.server.read_api',
        'verifold.server.reader',
        'verifold.server.status',
        'verifold.server.web',
    }


def test_each_event_of_a_record_reads_back_as_the_record_wrote_it(project: Path) -> None:
    # The reader and the writer share one parser, so a record that the writer wrote is one that the reader reads.
    event = EVENTS.validate_json(b'{"type": "lab_opened", "seq": 1, "at": "2026-11-28T12:00:00Z", "question": "Q?"}')
    assert EVENTS.validate_json(EVENTS.dump_json(event)) == event
    assert project.is_dir()


async def test_the_lab_of_a_read_waits_for_no_change_and_the_setup_shows_the_harnesses_beside_a_settings_file_that_is_not_valid(
    project: Path, on_disk: LabOnDisk
) -> None:
    # A project's file may not hold harnesses, so the settings are not valid, and the setup shows the built-in ones.
    (project / '.verifold' / 'settings.json').write_text('{"harnesses": {"mine": {"command": ["mine"]}}}\n')
    async with reading(project) as (client, _):
        setup = (await client.get('/api/setup')).json()
        settings = await client.get('/api/settings')
    lab = ReadLab(record_lab().board())

    await lab.wait_for_change(lab.board.seq - 1)
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(lab.wait_for_change(lab.board.seq), 0.05)

    assert {harness['name'] for harness in setup['harnesses']} == {'claude-code', 'codex'}
    assert settings.status_code == 400
    assert on_disk.result
