import asyncio
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from collections.abc import AsyncGenerator, Iterator, Mapping
from contextlib import asynccontextmanager, suppress
from datetime import timedelta
from pathlib import Path

import httpx2
import psutil
import pytest
import uvicorn
from builders import HTTP_WAIT, SLEEP, RecordBuilder, alive, start_orphan, until
from fakes import FAKE_HARNESS
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from plants import old_pin
from pydantic import TypeAdapter

from verifold.app import (
    NORMS_TEMPLATE,
    WRITING_TEMPLATE,
    Host,
    ServeHooks,
    ServeOptions,
    WebServer,
    _agent,
    _options,
    serve,
)
from verifold.harnesses.catalog import CATALOG as BUILT_IN
from verifold.harnesses.catalog import HarnessEntry
from verifold.protocol.agents import Agent, AgentChoice, ModelSpec
from verifold.protocol.app import AgentView, DeskView, LabView, NormsView, StartRequest
from verifold.protocol.events import (
    AgentJoined,
    AgentNamed,
    DeskSet,
    Event,
    Posted,
    RerunRequested,
    SeatsGranted,
    SettingsSet,
    ThreadOpened,
    TimeRanOut,
    TurnEnded,
    TurnStarted,
    TurnSummary,
)
from verifold.protocol.posts import Check, FileEvidence, Result
from verifold.protocol.settings import AtExit, AtTimeLimit
from verifold.protocol.spare import SeatChoice, SeatGrant
from verifold.protocol.usage import Usage
from verifold.runner.agent_loop import AgentSetup
from verifold.runner.environment import harness_environment
from verifold.runner.folders import agent_folder
from verifold.runner.git import GitError, git, own_git
from verifold.runner.jobs import Sweep, sweep
from verifold.runner.messages import DOORBELL, FRESH, GIVEN, RESTARTED, STARTED_AGAIN
from verifold.runner.messages import ON_CALL as ON_CALL_FACT
from verifold.runner.session import _Client
from verifold.runner.start_copy import START_REF
from verifold.server.errors import LabExists, SetupRejected
from verifold.server.lab import Lab
from verifold.server.member import Member
from verifold.server.web import web_app
from verifold.society.attention import update
from verifold.society.fold import fold
from verifold.society.given import PICTURES
from verifold.society.standing import standing
from verifold.society.turns import before as place_of
from verifold.store.errors import RecordChanged
from verifold.store.record_file import RecordFile

events: TypeAdapter[Event] = TypeAdapter(Event)
CATALOG = {'fake': FAKE_HARNESS}
TWO_AGENTS = StartRequest(question='Does it hold?', agents=(AgentChoice(harness='fake', count=2, model='small'),))


def record(project: Path) -> list[Event]:
    path = project / '.verifold' / 'record.jsonl'
    return [events.validate_json(line) for line in path.read_text().splitlines()] if path.exists() else []


def posts(project: Path) -> list[Posted]:
    """Return the agents' posts. The person's question, which opens every lab, is not among them."""
    return [event for event in record(project) if isinstance(event, Posted) and event.post.author != 'person']


def calls(log: Path) -> list[dict[str, str]]:
    # The fake harness appends to the log, so a read can end inside a line. Only the lines that end are whole.
    return [json.loads(line) for line in log.read_text().split('\n')[:-1]] if log.exists() else []


@pytest.fixture
def log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / 'calls.jsonl'
    monkeypatch.setenv('FAKE_ACP_LOG', str(path))
    return path


@pytest.fixture
def project(tmp_path: Path) -> Path:
    path = tmp_path / 'project'
    path.mkdir()
    return path


@asynccontextmanager
async def serving(
    project: Path,
    start: StartRequest | None = None,
    catalog: Mapping[str, HarnessEntry] = CATALOG,
    sweeps: list[Sweep] | None = None,
    options: ServeOptions | None = None,
) -> AsyncGenerator[httpx2.AsyncClient]:
    """Serve the folder, and yield a client of its app API that acts as the person. `sweeps` collects each sweep."""
    ready: asyncio.Future[str] = asyncio.get_running_loop().create_future()
    hooks = ServeHooks(ready=ready.set_result, swept=(sweeps if sweeps is not None else []).append)
    running = asyncio.create_task(serve(project, start, options=options, catalog=catalog, hooks=hooks))
    try:
        async with asyncio.timeout(20):
            base, _, token = (await ready).partition('/#token=')
        headers = {'Authorization': f'Bearer {token}'}
        async with httpx2.AsyncClient(base_url=f'{base}/api', headers=headers, timeout=HTTP_WAIT) as client:
            yield client
    finally:
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running


async def probed_setup(client: httpx2.AsyncClient) -> dict[str, object]:
    """Return the setup view once Verifold has asked every harness what it offers."""
    while True:
        setup = (await client.get('/setup')).json()
        if not any(harness['probing'] for harness in setup['harnesses']):
            return setup
        await asyncio.sleep(0.05)


VERIFOLDS_DEFAULTS = {
    'agents': None,
    'spare_seats': None,
    'auto_mode': True,
    'minutes': 120,
    'budget_tokens': None,
    'budget_dollars': None,
    'findings_record': True,
}
"""Verifold's choices for new labs, as a settings file without saved choices adds up to."""

SEAT = {'role': '', 'on_call': False, 'coordinator': False, 'powers': [], 'family': None}
"""The facts of a seat that the person gave none."""

FAKE_KIND = {'harness': 'fake', 'model': None, 'effort': None, 'mode': None}
"""The one kind of seat of a grant on a computer that has only the fake harness, with that harness's own values."""

FIRST_CHOICES = {
    'agents': [
        {**SEAT, 'harness': 'fake', 'count': 1, 'model': None, 'effort': None, 'mode': None, 'coordinator': True},
        {**SEAT, 'harness': 'fake', 'count': 1, 'model': None, 'effort': None, 'mode': None, 'desk': True},
    ],
    'spare_seats': {'seats': 3, 'choices': [FAKE_KIND]},
    'auto_mode': True,
    'minutes': 120,
    'budget_tokens': None,
    'budget_dollars': None,
    'notes': [],
}
"""What a new lab starts with on a computer that has only the fake harness, without saved choices."""


def named(*values: str) -> list[dict[str, str]]:
    return [{'value': value, 'name': value} for value in values]


async def test_the_person_starts_a_lab_from_the_setup_screen(
    project: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('HOME', str(project.parent))
    async with serving(project) as client:
        before = await probed_setup(client)
        no_lab = await client.get('/lab')
        started = await client.post('/labs', json=TWO_AGENTS.model_dump(mode='json'))
        await until(lambda: len(posts(project)) == 2)
        again = await client.post('/labs', json=TWO_AGENTS.model_dump(mode='json'))

    assert before == {
        'folder': '~/project',
        'harnesses': [
            {
                'name': 'fake',
                'title': 'Fake',
                'family': 'test',
                'available': True,
                'probing': False,
                'offer': {
                    'models': [
                        {'value': 'default', 'name': 'default', 'efforts': named('default', 'low', 'high')},
                        {'value': 'small', 'name': 'small', 'efforts': named('default', 'low')},
                        {'value': 'small-model', 'name': 'small-model', 'efforts': []},
                    ],
                    'efforts': named('default', 'low', 'high'),
                    'modes': [
                        {'value': 'ask', 'name': 'Ask', 'description': 'Asks before each change.'},
                        {'value': 'auto', 'name': 'Auto'},
                    ],
                    'model': 'default',
                    'effort': 'default',
                    'mode': 'ask',
                },
            }
        ],
        'question': None,
        'choices': FIRST_CHOICES,
        'defaults_from': None,
    }
    assert (no_lab.status_code, started.status_code, again.status_code) == (409, 200, 409)
    # The probe runs in the project folder, which the fake agent takes for its name.
    assert [call['event'] for call in calls(log) if call['agent'] == project.name][:1] == ['new_session']
    assert started.json()['question'] == 'Does it hold?'
    assert sorted((entry.post.author, entry.post.text) for entry in posts(project)) == [
        ('agent-1', 'Hello from agent-1.'),
        ('agent-2', 'Hello from agent-2.'),
    ]
    joined = [event.agent for event in record(project) if isinstance(event, AgentJoined)]
    assert [(agent.id, agent.role, agent.model.name) for agent in joined] == [
        ('agent-1', '', 'small'),
        ('agent-2', '', 'small'),
    ]
    assert {call['agent'] for call in calls(log) if call['event'] == 'mode' and call['mode'] == 'auto'} == {
        'agent-1',
        'agent-2',
    }
    first = next(call['text'] for call in calls(log) if call['event'] == 'prompt' and call['agent'] == 'agent-2')
    # Each agent has a name from Verifold's list, and the seat's label holds the model's name from the first, because
    # the setup screen asked the harness what it offers.
    assert first.startswith(
        'Does it hold?\n\nYou are Birch (agent-2) in a Verifold lab. '
        'The other agents got this question at the same moment: Alder (agent-1, fake).'
    )
    assert GIVEN.format(name='Birch', picture=' and a picture') in first
    assert [(agent.name, agent.given_name) for agent in joined] == [
        ('Fake · small', 'Alder'),
        ('Fake · small 2', 'Birch'),
    ]
    assert [agent.given_picture for agent in joined] == list(PICTURES[:2])
    assert 'Thread t-1 on the board holds this question.' in first
    board = fold(record(project))
    question = board.posts[0].post
    assert (board.threads[0].thread.title, question.author, question.text) == (
        'The question',
        'person',
        'Does it hold?',
    )
    assert board.posts[0].seq < board.agents[0].seq
    assert (project / '.verifold' / 'LAB.md').read_text().startswith("# The lab's norms")


async def test_a_resumed_lab_keeps_its_agents_and_the_persons_edits_to_its_norms(project: Path, log: Path) -> None:
    async with serving(project, TWO_AGENTS):
        await until(lambda: len(posts(project)) == 2)
    norms = project / '.verifold' / 'LAB.md'
    norms.write_text('# Our own rules\n')

    def modes() -> list[dict[str, str]]:
        return [call for call in calls(log) if call['event'] == 'mode']

    async with serving(project) as client:
        # Each harness that starts again gets its mode. An agent posts again only when the stop cut its turn off,
        # so the test does not wait for a post.
        await until(lambda: len(modes()) == 4)
        setup = (await client.get('/setup')).json()

    assert setup['question'] == 'Does it hold?'
    assert sum(isinstance(event, AgentJoined) for event in record(project)) == 2
    assert norms.read_text() == '# Our own rules\n'
    resumed = modes()[2:]
    assert sorted(call['agent'] for call in resumed) == ['agent-1', 'agent-2']


async def git_project_with_work(project: Path) -> None:
    """Give the project a commit, a change that no commit holds, a file that Git does not track, and an ignored one."""
    (project / '.gitignore').write_text('*.log\n')
    (project / 'data.csv').write_text('x,y\n1,2\n')
    await git('init', '--quiet', '--initial-branch=main', cwd=project)
    await git('add', '.', cwd=project)
    await git('-c', 'user.name=T', '-c', 'user.email=t@example.com', 'commit', '--quiet', '-m', 'Start', cwd=project)
    (project / 'data.csv').write_text('x,y\n1,2\n3,4\n')
    (project / 'notes.md').write_text('Not tracked.')
    (project / 'run.log').write_text('Ignored.')


async def test_every_agent_starts_from_the_files_at_the_labs_start_also_one_added_later_and_after_a_restart(
    project: Path, log: Path
) -> None:
    await git_project_with_work(project)
    head = await git('rev-parse', 'HEAD', cwd=project)
    agents = project / '.verifold' / 'agents'
    async with serving(project, TWO_AGENTS) as client:
        await until(lambda: len(posts(project)) == 2)
        copy = await git('rev-parse', START_REF, cwd=project)
        # The person goes on working while the lab runs, and then adds an agent.
        (project / 'data.csv').write_text('Later.')
        (project / 'later.txt').write_text('Later.')
        added = await client.post('/agents', json={'harness': 'fake', 'count': 1})
        await until(lambda: len(posts(project)) == 3)
    (agents / 'agent-1' / 'work.txt').write_text('Work of agent 1.')

    def modes() -> int:
        return sum(call['event'] == 'mode' for call in calls(log))

    async with serving(project):
        await until(lambda: modes() == 6)

    assert added.status_code == 200
    for agent in ('agent-1', 'agent-2', 'agent-3'):
        folder = agents / agent
        assert ((folder / 'data.csv').read_text(), (folder / 'notes.md').read_text()) == (
            'x,y\n1,2\n3,4\n',
            'Not tracked.',
        )
        assert not (folder / 'run.log').exists()
        assert not (folder / 'later.txt').exists()
        first = prompts_of(log, agent)[0]
        assert f'Your folder started as a copy of {project.resolve()} at ' in first
        assert f'and the commit {copy} holds the copy.' in first
    # The restart kept each folder as it was, and made no new copy.
    assert (agents / 'agent-1' / 'work.txt').read_text() == 'Work of agent 1.'
    assert await git('rev-parse', START_REF, cwd=project) == copy
    # The person's files, HEAD, and branch are as the person left them, and Git shows nothing of the lab.
    assert await git('status', '--porcelain', cwd=project, strip=False) == ' M data.csv\n?? later.txt\n?? notes.md\n'
    assert (await git('rev-parse', 'HEAD', cwd=project), await git('branch', '--show-current', cwd=project)) == (
        head,
        'main',
    )


async def test_a_start_with_more_files_than_a_copy_holds_is_refused_and_the_record_holds_nothing(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ('a.txt', 'b.txt', 'c.txt'):
        (project / name).write_text('x')
    monkeypatch.setattr('verifold.runner.start_copy.MAX_COPY_FILES', 2)
    async with serving(project) as client:
        refused = await client.post('/labs', json=TWO_AGENTS.model_dump(mode='json'))
        nothing = record(project)
        # A `.gitignore` that names files keeps them out of the copy, and the start goes on.
        (project / '.gitignore').write_text('*.txt\n')
        started = await client.post('/labs', json=TWO_AGENTS.model_dump(mode='json'))
        await until(lambda: len(posts(project)) == 2)

    assert (refused.status_code, started.status_code) == (400, 200)
    assert refused.json()['detail'] == (
        f"Verifold can't copy the project's files for the agents: {project.resolve()} holds 3 files and folders "
        "with 3 bytes in all, without the files that Git ignores. The copy that each agent's folder starts from "
        f'holds at most 2 files and folders and 2 GB. A file that a `.gitignore` file in {project.resolve()} names '
        'is not in the copy.'
    )
    assert nothing == []
    assert (project / '.verifold' / 'agents' / 'agent-1' / '.gitignore').read_text() == '*.txt\n'


async def test_a_lab_that_resumes_keeps_the_auto_mode_that_its_agents_ran_with(project: Path, log: Path) -> None:
    def modes() -> list[object]:
        return [call['mode'] for call in calls(log) if call['event'] == 'mode']

    # The catalog changes between the runs, as when a new Verifold gives the harness another auto mode.
    then = {'fake': FAKE_HARNESS.model_copy(update={'auto_mode': 'ask'})}
    now = {'fake': FAKE_HARNESS.model_copy(update={'auto_mode': 'auto', 'auto_mode_before': 'ask'})}
    async with serving(project, ONE_AGENT, catalog=then):
        await until(lambda: len(posts(project)) == 1)
    joined = next(event for event in record(project) if isinstance(event, AgentJoined))
    async with serving(project, catalog=now):
        await until(lambda: len(modes()) == 2)
    # A record from before Verifold kept the mode with the agent holds none. That lab goes on with the mode from then.
    path = project / '.verifold' / 'record.jsonl'
    path.write_text(path.read_text().replace('"auto_mode":"ask",', '', 1))
    old = next(event for event in record(project) if isinstance(event, AgentJoined))
    async with serving(project, catalog=now):
        await until(lambda: len(modes()) == 3)
    async with serving(project, catalog={'fake': FAKE_HARNESS}):
        await until(lambda: len(modes()) == 4)

    assert (joined.agent.auto_mode, old.agent.auto_mode) == ('ask', None)
    assert modes() == ['ask', 'ask', 'ask', 'auto']


def test_the_built_in_codex_entry_keeps_its_earlier_auto_mode_for_the_labs_from_before() -> None:
    codex = BUILT_IN['codex']
    before = Agent(id='agent-1', name='Agent 1', harness='codex', model=ModelSpec(family='openai'))
    new = _agent(2, codex, AgentChoice(harness='codex'), None, (), auto_mode=True)
    chosen = _agent(3, codex, AgentChoice(harness='codex', mode='read-only'), None, (), auto_mode=True)

    assert (codex.auto_mode, codex.auto_mode_before, new.auto_mode) == ('agent', 'workspace-write', 'agent')
    assert _options(before, codex, auto_mode=True).mode == 'workspace-write'
    assert _options(new, codex, auto_mode=True).mode == 'agent'
    assert _options(chosen, codex, auto_mode=True).mode == 'read-only'
    assert _options(before, codex, auto_mode=False).mode is None
    assert _agent(4, codex, AgentChoice(harness='codex'), None, (), auto_mode=False).auto_mode is None
    # A harness without an earlier mode goes by the catalog, as before.
    assert (
        _options(before.model_copy(update={'harness': 'claude-code'}), BUILT_IN['claude-code'], auto_mode=True).mode
        is None
    )


def turns(project: Path) -> list[TurnEnded]:
    return [event for event in record(project) if isinstance(event, TurnEnded)]


def ended(project: Path) -> int:
    return len(turns(project))


FAST = ServeOptions(quiet=0.05, max_quiet=0.5)
"""A doorbell that rings at once, so that no test waits through the quiet window of a real lab."""

NO_DOORBELL = ServeOptions(quiet=3_600, max_quiet=3_600)
"""A doorbell that does not ring while the test runs, so that a post for an agent still waits at the restart."""


def at_rest(project: Path, agents: tuple[str, ...], after: int = 0) -> bool:
    """
    Return whether each agent ended its last turn by itself, has read event `after`, and has no post that waits for it.

    Nothing more happens for such agents until a new post comes, so a test that waits for this depends on no timing.
    """
    events = record(project)
    if not events:
        return False
    board = fold(events)
    return all(
        (was := place_of(board, agent)).rested is not None
        and was.seen >= after
        and not update(board, agent, was.seen).posts
        for agent in agents
    )


def turns_of(project: Path, agent_id: str) -> int:
    return sum(turn.agent == agent_id for turn in turns(project))


def prompts_of(log: Path, agent_id: str) -> list[str]:
    return [call['text'] for call in calls(log) if call['event'] == 'prompt' and call['agent'] == agent_id]


async def test_after_a_restart_each_agent_keeps_its_conversation_and_waits_where_it_was(
    project: Path, log: Path
) -> None:
    both = ('agent-1', 'agent-2')
    async with serving(project, TWO_AGENTS, options=FAST):
        # Each agent's first post is for the other one. The lab stops only when every such doorbell has rung and
        # its turn is over, so that no post waits for an agent at the restart.
        await until(lambda: at_rest(project, both))
    sessions = {event.agent: event.session for event in record(project) if isinstance(event, TurnStarted)}
    assert sessions == {'agent-1': 'session-agent-1', 'agent-2': 'session-agent-2'}
    rested = (ended(project), len(prompts_of(log, 'agent-1')), turns_of(project, 'agent-1'))

    async with serving(project, options=FAST) as client:
        await until(lambda: sum(call['event'] == 'load_session' for call in calls(log)) == 2)
        # An agent that waits after the restart shows as idle. One that got a message would show as working.
        states: set[str] = set()
        async with asyncio.timeout(20):
            while states != {'idle'}:
                states = {await state_of(client, 'agent-1'), await state_of(client, 'agent-2')}
        # Both agents ended their turns before the restart, so the restart starts no turn.
        assert (ended(project), len(prompts_of(log, 'agent-1'))) == rested[:2]
        ask = {'kind': 'ask', 'text': 'Which layer?', 'thread': 't-1', 'mentions': ['agent-1']}
        asked = await client.post('/posts', json=ask)
        assert asked.status_code == 200
        # The test waits for the answer to this ask and for the end of the turn of the agent that the ask names.
        seen = f'Seen {asked.json()["post"]["id"]}.'
        await until(lambda: any(entry.post.text == seen for entry in posts(project)))
        await until(lambda: turns_of(project, 'agent-1') == rested[2] + 1)

    assert states == {'idle'}
    loaded = [call for call in calls(log) if call['event'] == 'load_session']
    assert sorted(call['session'] for call in loaded) == ['session-agent-1', 'session-agent-2']
    woken = prompts_of(log, 'agent-1')[-1]
    assert woken.startswith(RESTARTED)
    assert woken.endswith(DOORBELL)
    assert f'Your folder is {project / ".verifold" / "agents" / "agent-1"}.' in woken
    assert posts(project)[-1].post.text.startswith('Seen p-')


async def test_an_agent_that_verifold_stopped_stays_stopped_after_a_restart_until_the_person_starts_it(
    project: Path, log: Path
) -> None:
    with RecordFile(project / '.verifold' / 'record.jsonl') as file:
        lab = Lab.create(file, 'Does it hold?')
        for number, harness in ((1, 'fake'), (2, 'fake'), (3, 'lost')):
            fake = Agent(id=f'agent-{number}', name=f'Agent {number}', harness=harness, model=ModelSpec(family='x'))
            await lab.join(fake)
        await lab.start_turn('agent-1', 'session-agent-1', 2)
        for stopped in ('agent-1', 'agent-3'):
            failed = TurnSummary(agent=stopped, seconds=0, usage=Usage(), error='It broke.', seen=2, stopped=True)
            await lab.end_turn(failed)
    lost = FAKE_HARNESS.model_copy(update={'name': 'lost', 'title': 'Lost', 'executable': 'no-such-program'})

    async with serving(project, catalog={'fake': FAKE_HARNESS, 'lost': lost}) as client:
        await until(lambda: len(prompts_of(log, 'agent-2')) == 1)
        await asyncio.sleep(0.3)
        view = (await client.get('/lab')).json()['agents'][0]
        nothing_started = prompts_of(log, 'agent-1')
        other = await client.post('/agents/agent-2/start')
        unknown = await client.post('/agents/agent-9/start')
        missing = await client.post('/agents/agent-3/start')
        # Two requests at once start one harness.
        both = await asyncio.gather(client.post('/agents/agent-1/start'), client.post('/agents/agent-1/start'))
        started, twice = sorted(both, key=lambda response: response.status_code)
        shown = started.json()['agents'][0]['stopped']
        await until(lambda: len(prompts_of(log, 'agent-1')) == 1)
        await asyncio.sleep(0.3)

    assert (view['activity']['state'], view['stopped'], nothing_started) == ('stopped', True, [])
    assert (other.status_code, unknown.status_code, started.status_code) == (400, 404, 200)
    assert other.json()['detail'] == 'Verifold did not stop Agent 2, so it needs no new start.'
    assert (twice.status_code, twice.json()['detail']) == (400, other.json()['detail'].replace('Agent 2', 'Agent 1'))
    assert prompts_of(log, 'agent-1')[0].startswith(STARTED_AGAIN)
    assert (missing.status_code, missing.json()['detail']) == (
        400,
        'This computer does not have Lost, so Agent 3 cannot start.',
    )
    # The row changes when the start is accepted, before the agent's next turn is in the record.
    assert not shown
    assert sum(call['event'] == 'load_session' and call['agent'] == 'agent-1' for call in calls(log)) == 1


async def test_a_lab_starts_with_the_persons_grants_and_a_granted_command_passes(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_COMMAND', './gpu python3 train.py')
    start = StartRequest(question='Does it hold?', agents=(AgentChoice(harness='fake'),), allow=('./gpu',))

    async with serving(project, start):
        await until(lambda: len(posts(project)) == 1)

    assert fold(record(project)).grants == ('./gpu',)
    assert [posted.post.text for posted in posts(project)] == ['Permission: yes.']


async def test_without_auto_mode_the_persons_default_mode_stays_and_minutes_set_the_end(
    project: Path, log: Path
) -> None:
    start = StartRequest(question='Does it hold?', agents=(AgentChoice(harness='fake'),), auto_mode=False, minutes=30)

    async with serving(project, start):
        await until(lambda: len(posts(project)) == 1)

    assert all(call['event'] != 'mode' for call in calls(log))
    opened = fold(record(project)).opened
    assert opened.ends_at == opened.at + timedelta(minutes=30)
    assert 'The lab ends at' in next(call['text'] for call in calls(log) if call['event'] == 'prompt')


async def test_an_unknown_harness_is_refused_before_anything_is_recorded(project: Path) -> None:
    start = StartRequest(question='Q?', agents=(AgentChoice(harness='nope'),))

    with pytest.raises(ExceptionGroup) as refused:
        await serve(project, start, catalog=CATALOG)

    assert refused.group_contains(SetupRejected, match='Unknown harness nope')
    assert record(project) == []


@pytest.mark.usefixtures('log')
async def test_a_question_for_a_folder_with_a_lab_is_refused(project: Path) -> None:
    async with serving(project, TWO_AGENTS):
        await until(lambda: len(posts(project)) == 2)

    with pytest.raises(LabExists, match='Run `verifold` here to resume it'):
        await serve(project, TWO_AGENTS, catalog=CATALOG)


async def test_the_person_adds_an_agent_to_a_lab_that_runs_and_it_starts_like_the_others(
    project: Path, log: Path
) -> None:
    start = StartRequest(question='Is it faster?', agents=(AgentChoice(harness='fake'),))

    async with serving(project, start, {'fake': FAKE_HARNESS}) as client:
        await until(lambda: any(isinstance(event, TurnEnded) for event in record(project)), timeout=60)
        added = await client.post('/agents', json={'harness': 'fake', 'count': 1})
        await until(lambda: len({e.agent for e in record(project) if isinstance(e, TurnEnded)}) == 2, timeout=60)
        unknown = await client.post('/agents', json={'harness': 'nope'})
        too_many = await client.post('/agents', json={'harness': 'fake', 'count': 19})

    assert [view['agent']['id'] for view in added.json()['agents']] == ['agent-1', 'agent-2']
    starts = [call['text'] for call in calls(log) if call['event'] == 'prompt' and call['agent'] == 'agent-2']
    # The added agent gets the next name of Verifold's list. Nobody asked the harness what it offers, so the label of
    # agent 1's seat got its model when its first turn started.
    assert 'You are Birch (agent-2) in a Verifold lab.' in starts[0]
    assert 'The lab is under way, and these agents work in it: Alder (agent-1, fake).' in starts[0]
    board = fold(record(project))
    assert [joined.agent.name for joined in board.agents] == ['Alder', 'Birch']
    assert [board.label(agent) for agent in ('agent-1', 'agent-2')] == ['Fake · default', 'Fake · default 2']
    assert (unknown.status_code, too_many.status_code) == (400, 400)
    # A refused add leaves no agent on the record.
    assert len([event for event in record(project) if isinstance(event, AgentJoined)]) == 2
    assert 'at most 20 agents' in too_many.json()['detail']


def invited_parts(text: str) -> tuple[str, str, Path]:
    """Return the board's address, the token, and the folder that an invitation names."""
    url, token, folder = (
        re.findall(rf'^{label} (.+)$', text, re.MULTILINE)[0]
        for label in ('URL:', 'Header: Authorization: Bearer', 'Your folder:')
    )
    return url, token, Path(folder)


@asynccontextmanager
async def board_of(url: str, token: str) -> AsyncGenerator[Client]:
    """Connect to the lab's board the way that an invited agent's harness does."""
    headers = {'Authorization': f'Bearer {token}'}
    async with (
        httpx2.AsyncClient(headers=headers, timeout=HTTP_WAIT) as http,
        Client(streamable_http_client(url, http_client=http)) as board,
    ):
        yield board


async def state_of(client: httpx2.AsyncClient, agent_id: str) -> str:
    views = (await client.get('/lab')).json()['agents']
    return next(view['activity']['state'] for view in views if view['agent']['id'] == agent_id)


async def test_an_agent_offers_files_for_a_deliverable_and_the_person_reads_the_offered_version_and_accepts_it(
    project: Path, log: Path
) -> None:
    start = StartRequest(
        question='Is it faster?',
        agents=(AgentChoice(harness='fake'),),
        deliverables=('A one-page answer.', 'A script that runs it again.'),
    )

    async with serving(project, start, {'fake': FAKE_HARNESS}) as client:
        await until(lambda: any(isinstance(event, TurnEnded) for event in record(project)), timeout=60)
        invited = (await client.post('/invitations', json={'name': 'Writer'})).json()
        url, token, folder = invited_parts(invited['text'])
        async with board_of(url, token) as board:
            (folder / 'answer.md').write_text('It is 2x faster.\n')
            offered = await board.call_tool(
                'offer', {'deliverable': 'd-1', 'files': ['answer.md'], 'note': 'The answer, without the numbers.'}
            )
            # The agent goes on with the file. The offer keeps the version that the agent offered.
            (folder / 'answer.md').write_text('A draft of the next version.\n')
            assert offered.structured_content is not None
            offer = offered.structured_content['post']['id']
            read = (await client.get(f'/posts/{offer}/file', params={'path': 'answer.md'})).json()
            lab = await client.post('/deliverables/d-1/decision', json={'decision': 'accept', 'offer': offer})
            heard = await board.call_tool('wait', {'timeout_seconds': 5})
            brief = await board.call_tool('brief', {})

    types = [event.type for event in record(project)]
    assert types[: types.index('agent_joined')].count('deliverable_set') == 2
    first = next(call['text'] for call in calls(log) if call['event'] == 'prompt')
    assert 'The person stated 2 deliverables: what the person wants to hold at the end of the lab.' in first
    assert 'The person stated 2 deliverables' in invited['text']
    assert read['text'] == 'It is 2x faster.\n'
    assert [(line['id'], line['state']) for line in lab.json()['deliverables']] == [
        ('d-1', 'accepted'),
        ('d-2', 'none'),
    ]
    assert heard.structured_content is not None
    assert [entry['post']['text'] for entry in heard.structured_content['posts']] == [
        'The person accepted these files for the deliverable d-1.'
    ]
    assert brief.structured_content is not None
    assert [line['state'] for line in brief.structured_content['deliverables']] == ['accepted', 'none']


async def test_the_person_invites_an_agent_that_runs_by_itself_and_the_invitation_holds_after_a_restart(
    project: Path, log: Path
) -> None:
    start = StartRequest(question='Is it faster?', agents=(AgentChoice(harness='fake'),))

    async with serving(project, start, {'fake': FAKE_HARNESS}) as client:
        await until(lambda: any(isinstance(event, TurnEnded) for event in record(project)), timeout=60)
        invited = (await client.post('/invitations', json={'name': 'Reader'})).json()
        url, token, folder = invited_parts(invited['text'])
        before = await state_of(client, 'agent-2')
        async with board_of(url, token) as board:
            brief = await board.call_tool('brief', {})
            # The invited agent takes the coordinator seat, so the person can write to it in the conversation.
            await board.call_tool('profile', {'coordinator': True})
            waiting = asyncio.create_task(board.call_tool('wait', {'timeout_seconds': 1}))
            listening = False
            while not waiting.done():
                listening = listening or await state_of(client, 'agent-2') == 'listening'
                await asyncio.sleep(0.05)
            (folder / 'notes.md').write_text('It is faster.\n')
            posted = await board.call_tool(
                'post', {'kind': 'result', 'text': 'It is faster.', 'thread': 't-1', 'files': ['notes.md']}
            )
            alarm = await board.call_tool('alarm', {'minutes': 5})
        after = await state_of(client, 'agent-2')
        view = next(view for view in (await client.get('/lab')).json()['agents'] if view['agent']['id'] == 'agent-2')
        # The person writes to the invited coordinator while it is not connected.
        await client.post('/posts', json={'kind': 'message', 'text': 'Go on with the tail.', 'conversation': True})

    assert (invited['agent'], invited['name']) == ('agent-2', 'Reader')
    assert 'The lab is under way, and these agents work in it: Alder (agent-1, fake).' in invited['text']
    assert f"{project / '.verifold' / 'LAB.md'} holds the lab's norms" in invited['text']
    assert folder == project / '.verifold' / 'agents' / 'agent-2'
    assert 'So a token or MCP settings in this folder reach those commits and each such agent.' in invited['text']
    assert brief.structured_content is not None
    assert brief.structured_content['you'] == 'agent-2'
    assert (before, listening, after) == ('invited', True, 'here')
    assert posted.structured_content is not None
    assert posted.structured_content['post']['evidence'][0]['path'] == 'notes.md'
    assert alarm.is_error
    # Verifold knows no model and no cost of the agent, and it started no harness for it. The agent has the person's
    # name for it and a picture from Verifold.
    assert (view['agent']['harness'], view['agent']['model']['family']) == ('guest', 'unknown')
    assert ('given_name' not in view['agent'], view['agent']['given_picture']) == (True, PICTURES[1].model_dump())
    assert (view['turns'], view['posts'], view['cost_usd']) == (0, 1, None)
    assert {call['agent'] for call in calls(log)} == {'agent-1'}
    assert len([event for event in record(project) if isinstance(event, AgentJoined)]) == 2
    # The lab's files hold a digest of the token and not the token, and only the person reads the file.
    guests = project / '.verifold' / 'guests.json'
    assert stat.S_IMODE(guests.stat().st_mode) == 0o600
    assert all(token not in path.read_text(errors='replace') for path in (project / '.verifold').glob('*.json*'))

    async with serving(project, catalog={'fake': FAKE_HARNESS}) as client:
        resumed = await state_of(client, 'agent-2')
        async with board_of(url, token) as board:
            unread = (await client.get('/lab')).json()['agents'][1]['heard']
            since = await board.call_tool('wait', {'timeout_seconds': 0})
            again = await board.call_tool('brief', {})
            heard = (await client.get('/lab')).json()['agents'][1]['heard']
        async with board_of(url, f'{token}x') as board:
            wrong = await board.call_tool('brief', {})
        # A new invitation gives the agent a new token, and the old one opens nothing.
        renewed = (await client.post('/invitations/agent-2', json={})).json()
        _, new_token, _ = invited_parts(renewed['text'])
        launched = await client.post('/invitations/agent-1', json={})
        async with board_of(url, token) as board:
            old = await board.call_tool('brief', {})
        async with board_of(url, new_token) as board:
            new = await board.call_tool('brief', {})

    assert resumed == 'here'
    assert again.structured_content is not None
    assert again.structured_content['you'] == 'agent-2'
    # The agent gets what the board got after its own last post, also across the restart.
    assert since.structured_content is not None
    assert 'Go on with the tail.' in [entry['post']['text'] for entry in since.structured_content['posts']]
    # The app's view says that the result of that call carried the person's post whole, and when. Before it, the
    # seat knows only that the agent read up to its own last post.
    steer = next(
        event for event in record(project) if isinstance(event, Posted) and event.post.text.startswith('Go on')
    )
    assert (unread, heard['seq'], heard['whole'], heard['at'] is not None) == (None, steer.seq, True, True)
    assert wrong.is_error
    assert (renewed['agent'], renewed['name'], new_token != token) == ('agent-2', 'Reader', True)
    assert (launched.status_code, old.is_error, new.is_error) == (404, True, False)
    assert {call['agent'] for call in calls(log)} == {'agent-1'}

    # A file that is not valid makes the invitations void for this run, and a new invitation does not overwrite it.
    guests.write_text('{"version": 9}')
    async with serving(project, catalog={'fake': FAKE_HARNESS}) as client:
        shown = await state_of(client, 'agent-2')
        base = str(client.base_url).removesuffix('/api/').removesuffix('/api')
        async with board_of(f'{base}/mcp', new_token) as board:
            void = await board.call_tool('brief', {})
        refused = await client.post('/invitations', json={})
        refused_again = await client.post('/invitations/agent-2', json={})
        kept = guests.read_text()
        # The person deletes the file and invites the agent again.
        guests.unlink()
        back = await client.post('/invitations/agent-2', json={})
        state = await state_of(client, 'agent-2')

    assert (shown, void.is_error) == ('void', True)
    assert (refused.status_code, refused_again.status_code, kept) == (400, 400, '{"version": 9}')
    assert 'is not a valid file of invitations' in refused.json()['detail']
    assert (back.status_code, state) == (200, 'here')
    assert len([event for event in record(project) if isinstance(event, AgentJoined)]) == 2


async def test_a_record_that_another_program_replaces_stops_the_server_and_each_caller_reads_why(
    project: Path, caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    start = StartRequest(question='Is it faster?', agents=(AgentChoice(harness='fake'),))
    path = project / '.verifold' / 'record.jsonl'
    kept = project / '.verifold' / 'record.kept.jsonl'
    reads_ended: list[Host] = []
    end_reads = Host.stop_reads

    def noting(host: Host) -> None:
        reads_ended.append(host)
        end_reads(host)

    monkeypatch.setattr(Host, 'stop_reads', noting)
    ready: asyncio.Future[str] = asyncio.get_running_loop().create_future()
    running = asyncio.create_task(
        serve(project, start, catalog={'fake': FAKE_HARNESS}, hooks=ServeHooks(ready=ready.set_result))
    )
    try:
        async with asyncio.timeout(60):
            base, _, token = (await ready).partition('/#token=')
            headers = {'Authorization': f'Bearer {token}'}
            async with httpx2.AsyncClient(base_url=f'{base}/api', headers=headers, timeout=HTTP_WAIT) as client:
                await until(lambda: any(isinstance(event, TurnEnded) for event in record(project)), timeout=60)
                invited = (await client.post('/invitations', json={'name': 'Reader'})).json()
                url, bearer, _ = invited_parts(invited['text'])
                async with board_of(url, bearer) as board:
                    await board.call_tool('brief', {})
                    written = path.read_bytes()
                    # Another program saves the record with its first line only, and renames its file over it.
                    saved = path.with_name('saved')
                    saved.write_bytes(written.splitlines(keepends=True)[0])
                    saved.replace(path)
                    post = {'kind': 'message', 'text': 'Still there?', 'thread': 't-1'}
                    # Both calls are on their way before the first of them stops the server.
                    from_app, from_agent = await asyncio.gather(
                        client.post('/posts', json=post), board.call_tool('post', post)
                    )
            with pytest.raises(ExceptionGroup) as stopped:
                await running
    finally:
        running.cancel()

    why = f'Another program replaced or removed the record {path}, so Verifold stops. What Verifold wrote is in {kept}.'
    assert stopped.group_contains(RecordChanged, match=re.escape(why))
    assert (from_app.status_code, from_app.json()['detail']) == (500, why)
    assert from_agent.is_error
    assert f'Error executing tool post: {why}' in str(from_agent.content)
    # The copy holds every event that the server wrote, and the record is as the other program left it.
    assert kept.read_bytes() == written
    assert stat.S_IMODE(kept.stat().st_mode) == 0o600
    assert path.read_bytes() == written.splitlines(keepends=True)[0]
    assert harness_pids() == []
    # On this way out too, the server ends the reads of Git objects that run.
    assert len(reads_ended) == 1
    # Nothing logs the error with its traceback: not the web server, and not the library that serves the tools.
    assert 'Traceback' not in caplog.text + capfd.readouterr().err


@pytest.mark.parametrize(
    ('asks', 'auto_mode'),
    [('FAKE_ACP_PERMISSION', False), ('FAKE_ACP_PERMISSION', True), ('FAKE_ACP_QUESTION', False)],
)
async def test_a_request_of_a_harness_that_finds_the_record_replaced_stops_the_server_without_a_traceback(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
    asks: str,
    *,
    auto_mode: bool,
) -> None:
    monkeypatch.setenv(asks, '1')
    start = StartRequest(question='Is it faster?', agents=(AgentChoice(harness='fake'),), auto_mode=auto_mode)
    path = project / '.verifold' / 'record.jsonl'

    def after_another_program_saved_the_record(name: str) -> None:
        answer = getattr(_Client, name)

        async def answered(client: _Client, *given: object, **named: object) -> object:
            # The harness's request is the first to write after this save.
            saved = path.with_name('saved')
            saved.write_bytes(path.read_bytes())
            saved.replace(path)
            return await answer(client, *given, **named)

        monkeypatch.setattr(_Client, name, answered)

    after_another_program_saved_the_record('request_permission')
    after_another_program_saved_the_record('create_elicitation')

    with pytest.raises(ExceptionGroup) as stopped:
        async with asyncio.timeout(60):
            await serve(project, start, catalog={'fake': FAKE_HARNESS})

    assert stopped.group_contains(RecordChanged, match='replaced or removed the record')
    # The library that speaks to the harness logs no error of a request, and nothing else logs one.
    assert 'Traceback' not in caplog.text + capfd.readouterr().err
    assert harness_pids() == []


async def test_an_agent_that_left_stops_for_good_and_an_invited_one_loses_its_token(project: Path) -> None:
    guests = project / '.verifold' / 'guests.json'

    # No doorbell rings before the restart, so each agent has one turn there, and Reader's post waits for agent-1.
    async with serving(project, TWO_AGENTS, options=NO_DOORBELL) as client:
        # Both first turns must be over. An agent that still ran would read Reader's post in that turn, and then no
        # doorbell rings for it after the restart.
        await until(lambda: turns_of(project, 'agent-1') == 1 and turns_of(project, 'agent-2') == 1, timeout=60)
        invited = (await client.post('/invitations', json={'name': 'Reader'})).json()
        url, token, _ = invited_parts(invited['text'])
        async with board_of(url, token) as board:
            # The post names agent-1. A plain message in the question's thread is for nobody, and the wake after the
            # restart would then depend on which agent posted first.
            hello = {'kind': 'message', 'text': 'Reader is here.', 'thread': 't-1', 'mentions': ['agent-1']}
            await board.call_tool('post', hello)
            left = await board.call_tool('leave', {'reason': 'Read it all.'})
            after = await board.call_tool('brief', {})
        await until(lambda: 'agent-3' not in json.loads(guests.read_text())['digests'])
        again = await client.post('/invitations/agent-3', json={})

        removed = await client.delete('/agents/agent-2')
        await until(lambda: len(harness_pids()) == 1)
        views = {view['agent']['id']: view for view in removed.json()['agents']}

    assert (left.is_error, after.is_error) == (False, True)
    assert 'You left this lab' in str(after.content)
    assert (again.status_code, again.json()['detail']) == (
        400,
        'Reader left the lab, and an agent that left does not come back.',
    )
    assert views['agent-1']['left'] is None
    assert (views['agent-2']['left']['by'], views['agent-3']['left']['by']) == ('person', 'agent-3')
    assert views['agent-3']['left']['reason'] == 'Read it all.'

    # After a restart, Verifold starts only the agent that is still in the lab, and the old token opens nothing.
    # The doorbell for Reader's post had not rung when Verifold stopped, so it rings now.
    async with serving(project, options=FAST) as client:
        await until(lambda: turns_of(project, 'agent-1') == 2, timeout=60)
        async with board_of(url, token) as board:
            void = await board.call_tool('brief', {})
        running = len(harness_pids())

    assert (void.is_error, running) == (True, 1)
    assert 'no valid agent token' in str(void.content)
    assert [post.post.author for post in posts(project)].count('agent-2') == 1


async def test_an_agent_that_left_frees_a_place_in_a_full_lab_but_its_number_never_comes_back(tmp_path: Path) -> None:
    full = tmp_path / 'full'
    await asyncio.to_thread(lab_of, full, 20)

    async with serving(full) as client:
        too_many = await client.post('/invitations', json={})
        await client.delete('/agents/agent-7')
        invited = await client.post('/invitations', json={})
        full_again = await client.post('/agents', json={'harness': 'fake'})

    assert (too_many.status_code, invited.status_code, full_again.status_code) == (400, 200, 400)
    # The agents of this record have no names from Verifold's list, so the new one gets the first.
    assert (invited.json()['agent'], invited.json()['name']) == ('agent-21', 'Alder')
    assert 'this one has 20' in full_again.json()['detail']


def lab_of(project: Path, agents: int, harness: str = 'gone', first: int = 1) -> None:
    """Write the record of a lab whose agents this computer cannot start, so that a server only serves it."""
    with RecordFile(project / '.verifold' / 'record.jsonl') as file:
        lab = Lab.create(file, 'Does it hold?')
        for number in range(first, first + agents):
            agent = Agent(id=f'agent-{number}', name=f'Agent {number}', harness=harness, model=ModelSpec(family='x'))
            asyncio.run(lab.join(agent))


async def test_an_invitation_is_refused_in_a_full_lab_without_a_lab_and_when_its_token_cannot_be_kept(
    project: Path, tmp_path: Path
) -> None:
    async with serving(project) as client:
        no_lab = await client.post('/invitations', json={})

    full = tmp_path / 'full'
    await asyncio.to_thread(lab_of, full, 20)
    async with serving(full) as client:
        too_many = await client.post('/invitations', json={})

    # Verifold starts nothing for an invited agent, also when a catalog has a harness with that name.
    blocked = tmp_path / 'blocked'
    await asyncio.to_thread(lab_of, blocked, 1, 'guest')
    (blocked / '.verifold' / 'guests.json').mkdir()
    async with serving(blocked, catalog={'guest': FAKE_HARNESS}) as client:
        unkept = await client.post('/invitations', json={})
        state = await state_of(client, 'agent-1')

    assert (no_lab.status_code, too_many.status_code, unkept.status_code) == (409, 400, 400)
    assert 'at most 20 agents' in too_many.json()['detail']
    assert unkept.json()['detail'].startswith("Can't invite Agent 2:")
    # Verifold holds no digest for the agent that the record has, so only a new invitation lets it join.
    assert state == 'void'
    assert len([event for event in record(blocked) if isinstance(event, AgentJoined)]) == 1


async def test_an_invited_agents_name_cannot_read_as_another_member_or_as_a_name_that_verifold_gives(
    project: Path,
) -> None:
    await asyncio.to_thread(lab_of, project, 2)
    taken = [
        'agent 1', 'AGENT-2', 'Agent', 'checker', 'Blind rerun', 'You', 'person',
        'Agent 7', 'agent-7', 'agent7', 'Checker 3', 'checker-12',
    ]  # fmt: skip

    async with serving(project) as client:
        refused = [(await client.post('/invitations', json={'name': name})).status_code for name in taken]
        reader = (await client.post('/invitations', json={'name': 'Reader'})).json()
        again = [(await client.post('/invitations', json={'name': name})).status_code for name in ('reader', 'READER')]
        # The name that Verifold gives next is free, also when the person types it.
        typed = (await client.post('/invitations', json={'name': 'Agent 4'})).json()
        plain = (await client.post('/invitations', json={})).json()

    assert refused == [400] * len(taken)
    assert again == [400, 400]
    # An agent without the person's name for it gets a name from Verifold's list.
    assert [(made['agent'], made['name']) for made in (reader, typed, plain)] == [
        ('agent-3', 'Reader'),
        ('agent-4', 'Agent 4'),
        ('agent-5', 'Alder'),
    ]


async def test_a_lab_with_an_invitation_takes_its_port_again_only_when_the_port_is_free(project: Path) -> None:
    # The lab's one agent has the ID that the count of agents would give the next one.
    await asyncio.to_thread(lab_of, project, 1, first=2)
    async with serving(project) as client:
        next_one = (await client.post('/invitations', json={})).json()
        url, _, _ = invited_parts(next_one['text'])
    port = int(url.rsplit(':', 1)[1].removesuffix('/mcp'))

    async with serving(project) as client:
        again = client.base_url.port
    with socket.socket() as taken:
        taken.bind(('127.0.0.1', port))
        taken.listen()
        async with serving(project) as client:
            other = client.base_url.port

    assert (next_one['agent'], next_one['name']) == ('agent-3', 'Alder')
    assert again == port
    assert other != port


@pytest.mark.usefixtures('log')
async def test_the_app_reads_a_file_that_backs_a_post_and_the_lab_folder_gets_the_writing_guide(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_RESULT', 'agent-1')
    start = StartRequest(question='Is it faster?', agents=(AgentChoice(harness='fake'),))

    async with serving(project, start, {'fake': FAKE_HARNESS}) as client:
        await until(lambda: any(entry.post.kind == 'result' for entry in posts(project)), timeout=60)
        result = next(entry.post for entry in posts(project) if entry.post.kind == 'result')
        file = await client.get(f'/posts/{result.id}/file', params={'path': 'result.txt'})
        missing = await client.get(f'/posts/{result.id}/file', params={'path': '../secret.txt'})

    assert (file.json()['path'], file.json()['text']) == ('result.txt', '11.8\n')
    assert missing.status_code == 404
    assert (project / '.verifold' / 'WRITING.md').read_text() == WRITING_TEMPLATE


async def test_the_app_shows_a_pinned_file_as_its_commit_holds_it_and_says_why_it_shows_none(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await asyncio.to_thread(lab_of, project, 1)

    async with serving(project) as client:
        invited = (await client.post('/invitations', json={'name': 'Writer'})).json()
        url, token, folder = invited_parts(invited['text'])
        (folder / 'notes.md').write_text('It is faster.\n')
        (folder / 'data.bin').write_bytes(b'\xff\xfe')
        (folder / 'latest').symlink_to('notes.md')
        files = ['notes.md', 'data.bin', 'latest']
        async with board_of(url, token) as board:
            posted = await board.call_tool(
                'post', {'kind': 'result', 'text': 'It is faster.', 'new_thread': 'Speed', 'files': files}
            )
        assert posted.structured_content is not None
        post = posted.structured_content['post']
        commit = post['evidence'][0]['commit']
        # The agent goes on with the file. The app shows the version that the post pins.
        (folder / 'notes.md').write_text('A later draft.\n')

        async def read(path: str) -> tuple[int, str]:
            answer = await client.get(f'/posts/{post["id"]}/file', params={'path': path})
            return answer.status_code, answer.json().get('text') or answer.json()['detail']

        shown, binary, link = await read('notes.md'), await read('data.bin'), await read('latest')
        with monkeypatch.context() as smaller:
            smaller.setattr('verifold.server.pinned.MAX_FILE_BYTES', 5)
            large = await read('notes.md')
        # Verifold's own Git directory loses the file's object. Then it loses every object, and the folder
        # loses its repository.
        own = project / '.verifold' / 'snapshots.git'
        blob = await own_git(project / '.verifold', 'rev-parse', f'{commit}:notes.md')
        (own / 'objects' / blob[:2] / blob[2:]).unlink()
        gone = await read('notes.md')
        shutil.rmtree(own / 'objects')
        (folder / '.git').rename(folder / 'moved')
        no_repository = await read('notes.md')

    assert shown == (200, 'It is faster.\n')
    assert binary == (404, 'data.bin is not a text file.')
    no_file = 'latest is a link in the pinned commit, so the commit has no file latest to read.'
    assert link == (404, f'The app does not show latest at {commit[:8]}: {no_file}')
    assert large == (404, 'notes.md is larger than 5 bytes, so the app does not show it.')
    assert gone == (404, f'notes.md is not in the folder of agent-2 at {commit[:8]}.')
    none = f'Verifold found no repository of the lab that it can read and that has the commit {commit}.'
    assert no_repository == (404, f'The app does not show notes.md at {commit[:8]}: {none}')
    # Git read the objects through Verifold's own Git directory, which is in the lab's folder and in no agent's.
    assert (project / '.verifold' / 'snapshots.git' / 'config').is_file()


async def test_an_agent_reports_a_measure_and_offers_the_dashboard_and_the_app_reads_the_page_and_the_headline(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await asyncio.to_thread(lab_of, project, 1)
    page = '<!doctype html><title>Account</title><style>b{color:red}</style><b>382.24</b><script>1</script>'

    async with serving(project) as client:
        invited = (await client.post('/invitations', json={'name': 'Writer'})).json()
        url, token, folder = invited_parts(invited['text'])
        (folder / 'value.py').write_text('print(382.24)\n')
        (folder / 'value.out').write_text('382.24\n')
        (folder / 'board.html').write_text(page)
        (folder / 'cdn.html').write_text('<script src="https://cdn.example/chart.js"></script>')
        (folder / 'bytes.html').write_bytes(b'\xff\xfe')
        async with board_of(url, token) as board:
            await board.call_tool('post', {'kind': 'plan', 'text': 'I read the account.', 'new_thread': 'Account'})
            measured = await board.call_tool(
                'measure',
                {
                    'label': 'Account value',
                    'value': '382.24',
                    'unit': '$',
                    'script': './value.py',
                    'output': 'value.out',
                    'thread': 't-1',
                },
            )
            offered = await board.call_tool('dashboard', {'file': 'board.html', 'note': 'The account today.'})
            outside = await board.call_tool('dashboard', {'file': 'cdn.html', 'note': 'With a chart.'})
            binary = await board.call_tool('dashboard', {'file': 'bytes.html', 'note': 'Bytes.'})
            with monkeypatch.context() as smaller:
                smaller.setattr('verifold.server.pinned.MAX_PAGE_BYTES', 10)
                large = await board.call_tool('dashboard', {'file': 'board.html', 'note': 'Too large.'})
            # The agent goes on with the file. The app shows the version that the post pins.
            (folder / 'board.html').write_text('<b>A later draft.</b>')
            named = await client.post('/headline', json={'label': 'account value'})
            shown = (await client.get('/dashboard')).json()
            brief = await board.call_tool('brief', {})

    assert measured.structured_content is not None
    post = measured.structured_content['post']
    assert (post['text'], post['script'], post['output'], post['value']) == (
        'Account value: 382.24 $',
        'value.py',
        'value.out',
        '382.24',
    )
    assert offered.structured_content is not None
    assert offered.structured_content['post']['size'] == len(page)
    assert outside.is_error
    assert 'loads https://cdn.example/chart.js with `src` of `<script>`' in str(outside.content)
    assert binary.is_error
    assert 'no UTF-8 text' in str(binary.content)
    assert large.is_error
    assert 'The board takes a page of 10 bytes at most.' in str(large.content)
    view = named.json()
    assert (view['headline_number']['label'], view['headline_number']['named_by']) == ('account value', 'person')
    assert view['headline_number']['measure']['value'] == '382.24'
    assert view['measure_labels'] == ['Account value']
    assert (view['dashboard']['by'], view['dashboard']['path'], view['dashboard']['versions']) == (
        'agent-2',
        'board.html',
        1,
    )
    assert (shown['html'], shown['meta']['post']) == (page, offered.structured_content['post']['id'])
    assert brief.structured_content is not None
    assert brief.structured_content['headline_number']['measure']['post'] == post['id']
    assert brief.structured_content['dashboard']['by'] == 'agent-2'
    # The person's naming tells the lab in the question's thread.
    told = [
        event.post for event in record(project) if isinstance(event, Posted) and event.post.kind == 'headline_number'
    ]
    assert [(item.author, item.thread, item.text) for item in told] == [
        ('person', 't-3', 'The person named "account value" as the lab\'s headline number.')
    ]


async def test_the_app_shows_a_file_that_a_post_pinned_before_verifold_kept_the_snapshots_and_one_from_after(
    project: Path,
) -> None:
    # A lab from before Verifold kept the snapshots in its own Git directory. The commit that its post pins is
    # in the repository of the author's folder.
    author = await agent_folder(project, 'agent-1')
    (author / 'notes.md').write_text('From before.\n')
    old = RecordBuilder().join('agent-1', family='x', harness='gone')
    old.thread('t-1', opened_by='agent-1')
    pinned = await old_pin(author, 'agent-1', ('notes.md',))
    old.post(Result(id='p-1', thread='t-1', author='agent-1', text='It is faster.', evidence=pinned))
    (project / '.verifold' / 'record.jsonl').write_text(''.join(f'{event.model_dump_json()}\n' for event in old.events))

    async with serving(project) as client:
        before = await client.get('/posts/p-1/file', params={'path': 'notes.md'})
        invited = (await client.post('/invitations', json={'name': 'Writer'})).json()
        url, token, folder = invited_parts(invited['text'])
        (folder / 'notes.md').write_text('From after.\n')
        async with board_of(url, token) as board:
            posted = await board.call_tool(
                'post', {'kind': 'result', 'text': 'Still faster.', 'thread': 't-1', 'files': ['notes.md']}
            )
        assert posted.structured_content is not None
        post = posted.structured_content['post']
        # The agent deletes its whole folder. The app still shows the version that the post pins.
        shutil.rmtree(folder)
        after = await client.get(f'/posts/{post["id"]}/file', params={'path': 'notes.md'})

    assert (before.status_code, before.json().get('text')) == (200, 'From before.\n')
    assert (after.status_code, after.json().get('text')) == (200, 'From after.\n')
    # The commit of the earlier post is in the author's repository, and the later one in Verifold's own directory.
    assert await git('cat-file', '-t', pinned[0].commit, cwd=author) == 'commit'
    assert await own_git(project / '.verifold', 'cat-file', '-t', post['evidence'][0]['commit']) == 'commit'


async def test_the_app_reads_a_few_files_at_the_same_time_and_the_others_wait(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await asyncio.to_thread(lab_of, project, 1)
    reading, most, go_on = [], [], threading.Event()

    def held(*_: object) -> bytes:
        # A read that waits, and that notes how many reads run with it.
        reading.append(1)
        most.append(len(reading))
        go_on.wait(30)
        reading.pop()
        return b'text'

    monkeypatch.setattr('verifold.server.pinned.FILE_READS_AT_ONCE', 2)
    monkeypatch.setattr('verifold.server.pinned.file_bytes', held)
    async with serving(project) as client:
        invited = (await client.post('/invitations', json={'name': 'Writer'})).json()
        url, token, folder = invited_parts(invited['text'])
        (folder / 'notes.md').write_text('It is faster.\n')
        async with board_of(url, token) as board:
            posted = await board.call_tool(
                'post', {'kind': 'result', 'text': 'It is faster.', 'new_thread': 'Speed', 'files': ['notes.md']}
            )
        assert posted.structured_content is not None
        place = f'/posts/{posted.structured_content["post"]["id"]}/file'
        reads = [asyncio.create_task(client.get(place, params={'path': 'notes.md'})) for _ in range(5)]
        await until(lambda: len(reading) == 2)
        # No third read starts while two run.
        await asyncio.sleep(0.05)
        waiting = len(reading)
        go_on.set()
        answers = await asyncio.gather(*reads)

    assert waiting == 2
    assert max(most) == 2
    assert [answer.json()['text'] for answer in answers] == ['text'] * 5


async def test_an_agent_of_another_family_takes_a_wanted_rerun_in_a_clean_copy_and_verifold_starts_nothing(
    project: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_RESULT', 'agent-1')
    monkeypatch.setenv('FAKE_ACP_NO_RERUN', '1')
    catalog = {'fake': FAKE_HARNESS, 'other': FAKE_HARNESS.model_copy(update={'name': 'other', 'family': 'other'})}
    # Two agents make a lab without reviewer seats, so the agent of the other harness can take the rerun.
    start = StartRequest(question='Is it faster?', agents=(AgentChoice(harness='fake'), AgentChoice(harness='other')))

    async with serving(project, start, catalog, options=FAST) as client:
        # The person asks when both agents rest, so the request is news for the agent that can take it.
        await until(lambda: any(entry.post.kind == 'result' for entry in posts(project)), timeout=60)
        await until(lambda: at_rest(project, ('agent-1', 'agent-2')))
        claim = next(entry.post.id for entry in posts(project) if entry.post.kind == 'result')
        asked = await client.post('/reruns', json={'post': claim})
        assert asked.status_code == 200
        await until(lambda: any(entry.post.kind == 'check' for entry in posts(project)), timeout=60)
        check = next(entry.post for entry in posts(project) if entry.post.kind == 'check')
        file = await client.get(f'/posts/{check.id}/file', params={'path': 'rerun.txt'})
        lab = LabView.model_validate((await client.get('/lab')).json())

    board = fold(record(project))
    result = next(entry.post for entry in board.posts if entry.post.kind == 'result')
    # The request started no agent and no harness: the lab has the two seats that the person chose.
    assert [entry.agent.id for entry in board.agents] == ['agent-1', 'agent-2']
    assert {call['agent'] for call in calls(log) if call['event'] == 'new_session'} == {'agent-1', 'agent-2'}
    assert [(entry.by, entry.post) for entry in board.reruns] == [('person', result.id)]
    assert [(entry.agent, entry.post) for entry in board.takes] == [('agent-2', result.id)]
    # The clean copy is an export in Verifold's own folder, with the claim's pinned file, and Verifold put nothing
    # for the rerun into the taker's folder. The check's file is the taker's own, pinned from its own folder.
    (copy,) = (path for path in (project / '.verifold' / 'reruns' / result.id).iterdir() if path.is_dir())
    assert (copy / 'result.txt').read_text() == '11.8\n'
    # The record keeps the digest of the manifest that the taker got, and the manifest's file has that digest.
    listed = (copy.parent / f'{copy.name}.manifest').read_bytes()
    assert board.takes[0].manifest == hashlib.sha256(listed).hexdigest()
    assert listed.decode() == f'{hashlib.sha256(b"11.8\n").hexdigest()}  result.txt\n'
    assert not (project / '.verifold' / 'agents' / 'agent-2' / '.verifold').exists()
    assert (project / '.verifold' / 'agents' / 'agent-2' / 'rerun.txt').read_text() == '11.8'
    assert (check.author, check.text, check.model_dump()['take']) == (
        'agent-2',
        'Reran it from a clean copy: 11.8.',
        board.takes[0].seq,
    )
    assert [item.path for item in check.evidence] == ['rerun.txt']
    assert (file.status_code, file.json()['text']) == (200, '11.8')
    # Another model family reran it, so the post is held up, and no rerun is wanted any more.
    assert standing(board, result.id) == 'held_up'
    assert lab.reruns_wanted == ()


async def test_a_rerun_that_no_agent_takes_stays_wanted_and_the_person_can_ask_too(
    project: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_RESULT', 'agent-1')
    start = StartRequest(question='Is it faster?', agents=(AgentChoice(harness='fake'),))

    async with serving(project, start, {'fake': FAKE_HARNESS}, options=FAST) as client:
        await until(lambda: any(isinstance(event, RerunRequested) for event in record(project)), timeout=60)
        result = next(event.post for event in record(project) if isinstance(event, RerunRequested))
        again = await client.post('/reruns', json={'post': result})
        await until(lambda: at_rest(project, ('agent-1',)))
        # Nothing more happens for a rerun that nobody takes.
        await asyncio.sleep(0.3)
        lab = LabView.model_validate((await client.get('/lab')).json())

    events = record(project)
    assert again.status_code == 200
    assert [event.agent.id for event in events if isinstance(event, AgentJoined)] == ['agent-1']
    assert {call['agent'] for call in calls(log) if call['event'] == 'new_session'} == {'agent-1'}
    assert not any(isinstance(event, Posted) and event.post.kind == 'check' for event in events)
    (wanted,) = lab.reruns_wanted
    asked = next(event.at for event in events if isinstance(event, RerunRequested))
    assert (wanted.post, wanted.asked_by, wanted.asked_at, wanted.taken_by) == (
        result,
        ('agent-1', 'person'),
        asked,
        (),
    )


async def test_a_lab_from_before_agents_took_reruns_shows_its_checkers_and_starts_none(
    project: Path, log: Path
) -> None:
    files = (FileEvidence(path='bench.json', commit='c' * 40),)
    old = RecordBuilder().join('agent-1', family='test').join('agent-2', family='test')
    old.thread('t-1', opened_by='agent-1')
    old.post(Result(id='p-1', thread='t-1', author='agent-1', text='11.8x.', evidence=files))
    old.rerun('agent-2', 'p-1').join('checker-7', family='other', checks='p-1', name='Checker 7')
    old.post(
        Check(
            id='p-2', thread='t-1', author='checker-7', text='Holds.', reply_to='p-1', outcome='holds', method='rerun'
        )
    )
    # A request that its checker never answered was open when that version of Verifold stopped.
    old.post(Result(id='p-3', thread='t-1', author='agent-1', text='12.1x.', evidence=files)).rerun('agent-2', 'p-3')
    path = project / '.verifold' / 'record.jsonl'
    path.parent.mkdir()
    path.write_text(''.join(f'{event.model_dump_json()}\n' for event in old.events))

    async with serving(project, catalog={'fake': FAKE_HARNESS}, options=FAST) as client:
        await until(lambda: at_rest(project, ('agent-1', 'agent-2')))
        lab = LabView.model_validate((await client.get('/lab')).json())
        thread = (await client.get('/threads/t-1')).json()

    # The checker and its check show as they were, and the post stands as it stood.
    checker = next(view for view in lab.agents if view.agent.id == 'checker-7')
    assert (checker.agent.name, checker.agent.checks, checker.activity.state) == ('Checker 7', 'p-1', 'idle')
    assert [(item['post']['author'], item['standing']) for item in thread['posts'][:2]] == [
        ('agent-1', 'held_up'),
        ('checker-7', 'open'),
    ]
    # Verifold started the two seats and no checker, also for the request that was still open.
    assert {call['agent'] for call in calls(log) if call['event'] == 'new_session'} == {'agent-1', 'agent-2'}
    assert [event.agent.id for event in record(project) if isinstance(event, AgentJoined)] == [
        'agent-1',
        'agent-2',
        'checker-7',
    ]
    assert [(line.post, line.asked_by, line.taken_by) for line in lab.reruns_wanted] == [('p-3', ('agent-2',), ())]


ONE_AGENT = StartRequest(question='Does it hold?', agents=(AgentChoice(harness='fake'),))


async def save_norms(client: httpx2.AsyncClient, name: str, text: str) -> NormsView:
    """Save a norms file as the page does: with the revision of the file as the page last read it."""
    files = (await client.get('/norms')).json()['files']
    read = next(file['revision'] for file in files if file['name'] == name)
    saved = await client.post('/norms', json={'name': name, 'text': text, 'revision': read})
    assert saved.status_code == 200, saved.text
    return NormsView.model_validate(saved.json())


async def test_the_norms_page_edits_what_a_new_lab_gets_and_a_change_in_a_lab_reaches_the_agents_once(
    project: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab_norms = project / '.verifold' / 'LAB.md'
    async with serving(project, catalog={'fake': FAKE_HARNESS}, options=FAST) as client:
        defaults = (await client.get('/norms')).json()
        first = await save_norms(client, 'LAB.md', '# Our rules\n')
        on_disk = lab_norms.read_text()
        await client.post('/labs', json=ONE_AGENT.model_dump(mode='json'))
        await until(lambda: any(isinstance(event, TurnEnded) for event in record(project)), timeout=60)
        before = len(record(project))
        changed = await save_norms(client, 'LAB.md', '# Our rules\n\n- Be brief.\n')
        same = await save_norms(client, 'LAB.md', '# Our rules\n\n- Be brief.\n')
        # A second change within a minute puts no other post on the board. After the minute, a change posts again.
        soon = await save_norms(client, 'WRITING.md', '# Short answers\n')
        monkeypatch.setattr('verifold.app.NORMS_POST_SECONDS', 0)
        writing = await save_norms(client, 'WRITING.md', '# Shorter answers\n')
        # The post is for every agent, so the agent gets a doorbell and takes another turn.
        await until(lambda: len(prompts_of(log, 'agent-1')) > 1, timeout=60)
        # An agent writes the file. The page says so, and a save from the text that the page read is refused.
        lab_norms.write_text('# Our rules\n\n- Be long.\n')
        outside = (await client.get('/norms')).json()['files'][0]
        stale = await client.post(
            '/norms', json={'name': 'LAB.md', 'text': '# Mine\n', 'revision': changed.files[0].revision}
        )
        kept = lab_norms.read_text()
        # An invited agent says that the lab is done. A post of the person would open the lab again.
        invited = (await client.post('/invitations', json={})).json()
        url, token, _ = invited_parts(invited['text'])
        async with board_of(url, token) as board:
            await board.call_tool('post', {'kind': 'reading', 'text': 'The lab reads it as asked.', 'thread': 't-1'})
            await board.call_tool('post', {'kind': 'close', 'text': 'Done.', 'thread': 't-1'})
        quiet = await save_norms(client, 'LAB.md', '# Our rules\n')
        state = (await client.get('/lab')).json()['state']

    # Before the lab, a file that the folder lacks shows the default, and a save is what the new lab starts with.
    assert [(file['name'], file['saved']) for file in defaults['files']] == [('LAB.md', False), ('WRITING.md', False)]
    assert (defaults['files'][0]['text'], defaults['files'][0]['missing']) == (NORMS_TEMPLATE, [])
    assert (first.told, first.no_post, first.files[0].saved, on_disk) == (
        None,
        'no_lab',
        True,
        '# Our rules\n',
    )
    assert (first.files[0].changed_by, first.files[0].changed_at is not None) == ('page', True)
    assert (project / '.verifold' / 'WRITING.md').read_text() == '# Shorter answers\n'
    # In the lab, a change is one post of the person in the question's thread, which names nobody.
    after = [event.post for event in record(project)[before:] if isinstance(event, Posted)]
    told = [post for post in after if post.author == 'person']
    assert [post.id for post in told] == [changed.told, writing.told]
    assert [(post.thread, post.kind, post.mentions) for post in told] == [('t-1', 'message', ())] * 2
    assert told[0].text == f"The person changed the lab's norms. {lab_norms} holds them."
    assert told[1].text == (
        f'The person changed how the lab writes its answer. {project / ".verifold" / "WRITING.md"} holds the text.'
    )
    assert (changed.no_post, same.told, same.no_post) == (None, None, 'same')
    assert (soon.told, soon.no_post) == (changed.told, 'told_already')
    # The file that an agent wrote stays, and the person sees that it changed outside the page.
    assert (outside['changed_by'], outside['text']) == ('outside', '# Our rules\n\n- Be long.\n')
    assert (stale.status_code, kept) == (409, '# Our rules\n\n- Be long.\n')
    # While a close stands, the file changes and no post goes out, so the lab stays as the agents left it.
    assert (quiet.told, quiet.no_post, lab_norms.read_text(), state) == (None, 'close', '# Our rules\n', 'closing')


async def test_a_lab_keeps_the_norms_file_that_it_has_and_the_page_shows_what_the_default_gained(
    project: Path, log: Path
) -> None:
    folder = project / '.verifold'
    folder.mkdir()
    older = ''.join(line for line in NORMS_TEMPLATE.splitlines(keepends=True) if 'with a rerun' not in line)
    (folder / 'LAB.md').write_text(older)
    (folder / 'WRITING.md').symlink_to(project / 'elsewhere.md')

    async with serving(project, ONE_AGENT, {'fake': FAKE_HARNESS}) as client:
        await until(lambda: any(isinstance(event, TurnEnded) for event in record(project)), timeout=60)
        lab_file, writing = (await client.get('/norms')).json()['files']
        refused = await client.post('/norms', json={'name': 'WRITING.md', 'text': '# Mine\n', 'revision': ''})
        saved = await save_norms(client, 'LAB.md', older + '- One more.\n')

    # Verifold adds nothing to the person's file. The page lists the line that the current default has.
    assert (lab_file['text'], lab_file['saved'], lab_file['changed_by']) == (older, True, None)
    assert len(lab_file['missing']) == 1
    assert lab_file['missing'][0].startswith('What a candidate answer rests on needs an independent rerun.')
    assert (folder / 'LAB.md').read_text() == older + '- One more.\n'
    assert f"{folder / 'LAB.md'} holds the lab's norms" in prompts_of(log, 'agent-1')[0]
    # A file that Verifold can't read shows its own error, and the other file stays readable and editable.
    assert 'is a link' in writing['error']
    assert (writing['text'], writing['revision'], refused.status_code) == ('', '', 400)
    assert 'is a link' in (saved.files[1].error or '')
    # The lab started through no link: nothing is at the place that the link names.
    assert not (project / 'elsewhere.md').exists()


async def test_a_job_that_an_agent_starts_in_a_session_of_its_own_stops_with_the_lab(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_file = tmp_path / 'job.pid'
    monkeypatch.setenv('FAKE_ACP_JOB', str(job_file))
    sweeps: list[Sweep] = []

    async with serving(project, ONE_AGENT, sweeps=sweeps):
        await until(job_file.exists)
        job = int(job_file.read_text())
        assert alive(job)

    assert not alive(job)
    assert [(found.pid, found.agent) for found in sweeps[-1].stopped] == [(job, 'agent-1')]


@pytest.fixture
def leftover(project: Path) -> Iterator[subprocess.Popen[bytes]]:
    """A process that an earlier run of the lab left, which still carries the lab's mark."""
    process = subprocess.Popen(
        [sys.executable, '-c', SLEEP], env=harness_environment(project, 'agent-1'), start_new_session=True
    )
    yield process
    if process.poll() is None:
        process.kill()
        process.wait()


async def test_serving_first_stops_what_an_earlier_run_of_the_lab_left(
    project: Path, leftover: subprocess.Popen[bytes]
) -> None:
    sweeps: list[Sweep] = []

    async with serving(project, sweeps=sweeps):
        assert leftover.poll() is not None

    assert sweeps[0].earlier_run
    assert [found.pid for found in sweeps[0].stopped] == [leftover.pid]
    assert not sweeps[-1].earlier_run


async def test_a_folder_without_a_lab_stops_what_an_earlier_run_left_also_when_its_projects_file_says_keep(
    project: Path, leftover: subprocess.Popen[bytes]
) -> None:
    # Before a lab starts, the settings follow the rule of a new lab: a project's file makes them only stricter.
    write_settings(project, {'at_exit': 'keep'})

    async with serving(project):
        assert leftover.poll() is not None


async def test_the_web_server_leaves_the_stop_signals_to_verifold() -> None:
    handlers = {stop: signal.getsignal(stop) for stop in (signal.SIGINT, signal.SIGTERM)}
    server = WebServer(uvicorn.Config(web_app(), host='127.0.0.1', port=0, log_level='warning'))
    serving = asyncio.create_task(server.serve())

    try:
        await until(lambda: server.started)
        assert {stop: signal.getsignal(stop) for stop in handlers} == handlers
    finally:
        server.should_exit = True
        await serving


def write_settings(folder: Path, jobs: dict[str, str]) -> None:
    """
    Write the job settings into the settings file of `folder`: a project's own, or the person's file for all projects
    with the home folder. A new lab takes a value that lets the agents' processes run longer only from the latter.
    """
    lab = folder / '.verifold'
    lab.mkdir(exist_ok=True)
    (lab / 'settings.json').write_text(json.dumps({'jobs': jobs}))


def paused(pid: int) -> bool:
    return psutil.Process(pid).status() == psutil.STATUS_STOPPED


def harness_pids() -> list[int]:
    pids: list[int] = []
    for child in psutil.Process().children():
        # A child that exited and waits to be collected can't show its command line.
        with suppress(psutil.Error):
            if 'fake_acp_agent.py' in ' '.join(child.cmdline()):
                pids.append(child.pid)
    return pids


@pytest.fixture
def job_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, project: Path) -> Iterator[Path]:
    """Make the fake agent start a job in a session of its own, and stop every process of the lab after the test."""
    path = tmp_path / 'job.pid'
    monkeypatch.setenv('FAKE_ACP_JOB', str(path))
    yield path
    sweep(project, grace=1)


async def test_at_the_time_limit_the_agents_jobs_pause_and_more_time_resumes_them(
    project: Path, job_file: Path
) -> None:
    sweeps: list[Sweep] = []

    async with serving(project, ONE_AGENT, sweeps=sweeps) as client:
        await until(job_file.exists)
        job = int(job_file.read_text())
        await client.post('/time', json={'minutes': 0})
        await until(lambda: paused(job))
        assert harness_pids()
        assert not any(paused(pid) for pid in harness_pids())
        await client.post('/time', json={'minutes': 5})
        await until(lambda: not paused(job))

    assert [found.pid for found in sweeps[1].paused] == [job]


async def test_at_the_budget_the_agents_jobs_pause_and_a_new_budget_resumes_them(project: Path, job_file: Path) -> None:
    async with serving(project, ONE_AGENT) as client:
        await until(job_file.exists)
        job = int(job_file.read_text())
        # Each turn of the fake harness reports 18 tokens, so a budget of one token is spent after the first.
        await until(lambda: bool(turns(project)))
        stopped = (await client.post('/budget', json={'tokens': 1})).json()
        await until(lambda: paused(job))
        assert not any(paused(pid) for pid in harness_pids())
        going = (await client.post('/budget', json={})).json()
        await until(lambda: not paused(job))

    assert (stopped['limit'], going['limit']) == ('tokens', None)


async def test_with_stop_the_time_limit_ends_the_agents_jobs_but_not_their_harnesses(
    project: Path, job_file: Path
) -> None:
    write_settings(project, {'at_time_limit': 'stop'})

    async with serving(project, ONE_AGENT) as client:
        await until(job_file.exists)
        job = int(job_file.read_text())
        await client.post('/time', json={'minutes': 0})
        await until(lambda: not alive(job))
        assert harness_pids()
        assert all(alive(pid) for pid in harness_pids())


async def test_with_finish_the_agents_jobs_run_past_the_time_limit(project: Path, home: Path, job_file: Path) -> None:
    write_settings(home, {'at_time_limit': 'finish'})

    async with serving(project, ONE_AGENT) as client:
        await until(job_file.exists)
        job = int(job_file.read_text())
        await client.post('/time', json={'minutes': 0})
        await until(lambda: any(isinstance(event, TimeRanOut) for event in record(project)))
        await asyncio.sleep(0.3)
        assert alive(job)
        assert not paused(job)


@pytest.mark.parametrize('changed', ['finish', 'stop'])
async def test_a_change_while_the_lab_is_out_of_time_applies_to_its_paused_jobs_at_once(
    project: Path, job_file: Path, monkeypatch: pytest.MonkeyPatch, changed: str
) -> None:
    monkeypatch.setenv('HOME', str(project.parent))
    async with serving(project, ONE_AGENT) as client:
        await until(job_file.exists)
        job = int(job_file.read_text())
        await client.post('/time', json={'minutes': 0})
        await until(lambda: paused(job))
        view = (await client.get('/settings')).json()
        change = {'level': 'project', 'key': 'jobs.at_time_limit', 'value': changed, 'revisions': revisions_of(view)}
        await client.post('/settings', json=change)
        if changed == 'finish':
            await until(lambda: not paused(job))
            await client.post('/time', json={'minutes': 5})
            await asyncio.sleep(0.3)
            assert alive(job)
            assert not paused(job)
        else:
            await until(lambda: not alive(job))


async def test_with_keep_the_agents_jobs_outlive_verifold_and_its_next_start(
    project: Path, home: Path, job_file: Path
) -> None:
    write_settings(home, {'at_exit': 'keep'})

    async with serving(project, ONE_AGENT):
        await until(job_file.exists)
        job = int(job_file.read_text())
    assert alive(job)

    async with serving(project):
        assert alive(job)


async def test_a_lab_follows_the_settings_from_when_it_opened(project: Path) -> None:
    write_settings(project, {'at_time_limit': 'stop'})
    async with serving(project, ONE_AGENT):
        await until(lambda: any(isinstance(event, SettingsSet) for event in record(project)))

    write_settings(project, {'at_time_limit': 'finish'})
    async with serving(project):
        pass

    kept = [event.settings.jobs.at_time_limit for event in record(project) if isinstance(event, SettingsSet)]
    assert kept == [AtTimeLimit.STOP]


@pytest.mark.parametrize('value', ['wait', 'refuse'])
async def test_a_projects_file_says_whether_agents_wait_in_a_lab_that_starts_without_the_setup_screen(
    project: Path, value: str
) -> None:
    # `verifold run` starts a lab like this one, without showing the saved choices. A project's file can still hold
    # either value, because neither lets an answer allow more: a typed yes allows once under both.
    folder = project / '.verifold'
    folder.mkdir(exist_ok=True)
    (folder / 'settings.json').write_text(json.dumps({'permissions': {'while_you_decide': value}}))

    async with serving(project, ONE_AGENT):
        await until(lambda: any(isinstance(event, SettingsSet) for event in record(project)))

    kept = [event.settings.permissions.while_you_decide for event in record(project) if isinstance(event, SettingsSet)]
    assert kept == [value]


async def test_an_agent_whose_harness_this_computer_lacks_shows_as_stopped_with_the_reason(project: Path) -> None:
    async with serving(project, ONE_AGENT, catalog={'fake': FAKE_HARNESS}):
        await until(lambda: len(posts(project)) == 1)

    # The folder is served again on a computer without the harness, so no loop runs the agent.
    async with serving(project, catalog={}) as client:
        (view,) = (await client.get('/lab')).json()['agents']

    assert (view['activity']['state'], view['activity']['detail']) == (
        'stopped',
        'Its harness is not on this computer.',
    )
    assert (view['need'], view['in_turn']) == ('stopped', False)


async def test_a_lab_starts_with_its_reviewer_seats_and_the_settings_page_changes_them(project: Path) -> None:
    folder = project / '.verifold'
    folder.mkdir(exist_ok=True)
    (folder / 'settings.json').write_text(json.dumps({'reviewers': {'seats': 4}}))

    # The start's own number wins over the files, as `verifold run` gives one in place of a project's number.
    async with serving(project, ONE_AGENT.model_copy(update={'reviewer_seats': 2})) as client:
        await until(lambda: any(isinstance(event, SettingsSet) for event in record(project)))
        started = (await client.get('/lab')).json()
        before = (await client.get('/settings')).json()
        change = {'level': 'project', 'key': 'reviewers.seats', 'value': 3, 'revisions': revisions_of(before)}
        after = (await client.post('/settings', json=change)).json()
        removed = (
            await client.post('/settings', json={**change, 'value': None, 'revisions': revisions_of(after)})
        ).json()
        ended = (await client.get('/lab')).json()
        seated = await client.post('/agents/agent-1/seat', json={'reviewer': True})
        unseated = await client.post('/agents/agent-1/seat', json={'reviewer': False})

    assert (started['reviewer_seats'], started['reviewer_seats_set']) == (2, 2)
    assert (before['project']['settings']['reviewers'], before['lab']['reviewers']) == ({'seats': 4}, {'seats': 2})
    assert (after['project']['values'], after['lab']['reviewers']) == ({'reviewers': {'seats': 3}}, {'seats': 3})
    # Without a number, the lab follows its size again: one agent has no reviewer seat.
    assert (removed['project']['values'], removed['lab']['reviewers']) == ({}, {'seats': None})
    assert (ended['reviewer_seats'], ended['reviewer_seats_set']) == (0, None)
    kept = [event.settings.reviewers.seats for event in record(project) if isinstance(event, SettingsSet)]
    assert kept == [2, 3, None]
    # The person gives a reviewer seat to an agent and takes it, whatever the number of seats.
    assert [response.json()['agents'][0]['reviewer'] for response in (seated, unseated)] == [True, False]


async def test_the_persons_change_applies_to_the_running_lab_but_an_agents_edit_does_not(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('HOME', str(project.parent))
    async with serving(project, ONE_AGENT) as client:
        await until(lambda: any(isinstance(event, SettingsSet) for event in record(project)))
        # An agent edits the project's file during the lab. Its edit stays out of the lab.
        write_settings(project, {'at_exit': 'keep'})
        before = (await client.get('/settings')).json()
        change = {
            'level': 'all',
            'key': 'jobs.at_time_limit',
            'value': 'stop',
            'revisions': revisions_of(before),
        }
        after = (await client.post('/settings', json=change)).json()
        stale = await client.post('/settings', json={**change, 'value': 'finish'})
        lab = (await client.get('/lab')).json()

    assert before['project']['values'] == {'jobs': {'at_exit': 'keep'}}
    assert before['all_projects'] == {
        'path': '~/.verifold/settings.json',
        'values': {},
        'revision': '',
        'settings': {
            'version': 1,
            'jobs': {'at_time_limit': 'pause', 'at_exit': 'stop'},
            'permissions': {'while_you_decide': 'auto'},
            'reviewers': {'seats': None},
            'votes': {'reveal_minutes': 10},
            'reruns': {'lease_minutes': 10},
            'tasks': {'lease_minutes': 30},
            'disk': {'limit_gb': 100},
            'pace': {'coordinator_tokens_per_hour': 10_000_000},
        },
        'defaults': VERIFOLDS_DEFAULTS,
    }
    assert after['all_projects']['values'] == {'jobs': {'at_time_limit': 'stop'}}
    assert after['project']['settings']['jobs'] == {'at_time_limit': 'stop', 'at_exit': 'keep'}
    assert after['lab']['jobs'] == {'at_time_limit': 'stop', 'at_exit': 'stop'}
    assert lab['settings'] == after['lab']
    assert stale.status_code == 409
    kept = [event.settings.jobs for event in record(project) if isinstance(event, SettingsSet)]
    assert [(jobs.at_time_limit, jobs.at_exit) for jobs in kept] == [
        (AtTimeLimit.PAUSE, AtExit.STOP),
        (AtTimeLimit.STOP, AtExit.STOP),
    ]


async def test_the_persons_choice_for_permission_requests_applies_to_the_running_lab(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('HOME', str(project.parent))
    async with serving(project, ONE_AGENT) as client:
        await until(lambda: any(isinstance(event, SettingsSet) for event in record(project)))
        before = (await client.get('/settings')).json()
        change = {
            'level': 'all',
            'key': 'permissions.while_you_decide',
            'value': 'refuse',
            'revisions': revisions_of(before),
        }
        after = (await client.post('/settings', json=change)).json()

    assert before['lab']['permissions'] == {'while_you_decide': 'auto'}
    assert after['all_projects']['values'] == {'permissions': {'while_you_decide': 'refuse'}}
    assert after['lab']['permissions'] == {'while_you_decide': 'refuse'}
    assert after['lab']['jobs'] == before['lab']['jobs']


async def test_a_start_can_name_the_reveal_time_and_the_lease_in_place_of_the_files(project: Path) -> None:
    start = ONE_AGENT.model_copy(update={'reveal_minutes': 0, 'lease_minutes': 30})
    async with serving(project, start) as client:
        lab = (await client.get('/lab')).json()

    assert (lab['settings']['votes'], lab['settings']['reruns']) == ({'reveal_minutes': 0}, {'lease_minutes': 30})


async def test_a_start_with_a_budget_and_a_disk_limit_measures_the_lab_and_keeps_no_copy_that_nothing_needs(
    project: Path,
) -> None:
    left = project / '.verifold' / 'reruns' / 'p-7'
    left.mkdir(parents=True)
    old = time.time() - 3_600
    os.utime(left, (old, old))
    start = ONE_AGENT.model_copy(
        update={'budget_tokens': 50_000, 'budget_dollars': 2.5, 'disk_gb': 7, 'coordinator_tokens_per_hour': 9}
    )
    async with serving(project, start) as client:
        await until(lambda: not left.exists())
        lab = (await client.get('/lab')).json()
        while lab['disk'] is None:
            await asyncio.sleep(0.01)
            lab = (await client.get('/lab')).json()

    assert (lab['budget']['tokens'], lab['budget']['dollars'], lab['settings']['disk']) == (
        50_000,
        2.5,
        {'limit_gb': 7},
    )
    assert lab['settings']['pace'] == {'coordinator_tokens_per_hour': 9}
    assert lab['disk']['total'] >= sum(lab['disk']['folders'].values())


async def test_a_new_disk_limit_counts_the_files_as_they_are_after_the_person_freed_space(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A unit of the disk limit is 64 KB here, so that a test file of 8 MB passes a limit of 1 MB.
    monkeypatch.setattr('verifold.society.budget.GB', 64 * 1024)
    bulk = project / '.verifold' / 'reruns' / 'bulk.bin'
    bulk.parent.mkdir(parents=True)
    bulk.write_bytes(os.urandom(8 * 1024**2))
    async with serving(project, ONE_AGENT.model_copy(update={'disk_gb': 16})) as client:
        lab = (await client.get('/lab')).json()
        while lab['limit'] != 'disk':
            await asyncio.sleep(0.01)
            lab = (await client.get('/lab')).json()
        # The person frees the space and sets a limit below what the files took before. The lab measures again.
        bulk.unlink()
        freed = (await client.post('/disk', json={'limit_gb': 64})).json()

    assert (freed['limit'], freed['settings']['disk']['limit_gb']) == (None, 64)
    assert freed['disk']['total'] < 64 * 64 * 1024 < lab['disk']['total']


async def test_the_persons_reveal_time_and_lease_apply_to_the_running_lab(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('HOME', str(project.parent))
    async with serving(project, ONE_AGENT) as client:
        await until(lambda: any(isinstance(event, SettingsSet) for event in record(project)))
        before = (await client.get('/settings')).json()
        reveal = {'level': 'project', 'key': 'votes.reveal_minutes', 'value': 0, 'revisions': revisions_of(before)}
        revealed = (await client.post('/settings', json=reveal)).json()
        lease = {'level': 'all', 'key': 'reruns.lease_minutes', 'value': 25, 'revisions': revisions_of(revealed)}
        leased = (await client.post('/settings', json=lease)).json()
        wrong = await client.post('/settings', json={**lease, 'value': -1, 'revisions': revisions_of(leased)})

    assert (before['lab']['votes'], before['lab']['reruns']) == ({'reveal_minutes': 10}, {'lease_minutes': 10})
    assert revealed['project']['values'] == {'votes': {'reveal_minutes': 0}}
    assert (leased['lab']['votes'], leased['lab']['reruns']) == ({'reveal_minutes': 0}, {'lease_minutes': 25})
    assert wrong.status_code == 400
    kept = [event.settings for event in record(project) if isinstance(event, SettingsSet)]
    assert [(one.votes.reveal_minutes, one.reruns.lease_minutes) for one in kept] == [(10, 10), (0, 10), (0, 25)]


def revisions_of(view: dict[str, dict[str, str]]) -> dict[str, str]:
    return {'project': view['project']['revision'], 'all_projects': view['all_projects']['revision']}


def lab_settings(project: Path) -> list[tuple[AtTimeLimit, AtExit]]:
    kept = [event.settings.jobs for event in record(project) if isinstance(event, SettingsSet)]
    return [(jobs.at_time_limit, jobs.at_exit) for jobs in kept]


async def test_a_change_for_all_projects_skips_a_lab_whose_project_has_its_own_setting(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('HOME', str(project.parent))
    write_settings(project, {'at_exit': 'stop'})
    async with serving(project, ONE_AGENT) as client:
        await until(lambda: any(isinstance(event, SettingsSet) for event in record(project)))
        view = (await client.get('/settings')).json()
        change = {'level': 'all', 'key': 'jobs.at_exit', 'value': 'keep', 'revisions': revisions_of(view)}
        changed = (await client.post('/settings', json=change)).json()

    assert changed['all_projects']['settings']['jobs']['at_exit'] == 'keep'
    assert changed['lab']['jobs']['at_exit'] == 'stop'
    assert lab_settings(project) == [(AtTimeLimit.PAUSE, AtExit.STOP)]


async def test_choosing_the_value_that_the_files_hold_makes_the_lab_follow_it(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('HOME', str(project.parent))
    async with serving(project, ONE_AGENT) as client:
        await until(lambda: any(isinstance(event, SettingsSet) for event in record(project)))
        # Someone edits the file by hand. The lab keeps its copy until the person chooses the value in the app.
        write_settings(project, {'at_time_limit': 'finish'})
        view = (await client.get('/settings')).json()
        change = {'level': 'project', 'key': 'jobs.at_time_limit', 'value': 'finish', 'revisions': revisions_of(view)}
        changed = (await client.post('/settings', json=change)).json()

    assert view['lab']['jobs']['at_time_limit'] == 'pause'
    assert changed['lab']['jobs']['at_time_limit'] == 'finish'
    assert lab_settings(project) == [(AtTimeLimit.PAUSE, AtExit.STOP), (AtTimeLimit.FINISH, AtExit.STOP)]


async def test_saved_choices_for_new_labs_fill_the_setup_and_leave_a_running_lab_alone(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('HOME', str(project.parent))
    saved = {'agents': [{'harness': 'fake', 'count': 3, 'model': 'small', 'mode': None}], 'auto_mode': False}
    async with serving(project) as client:
        view = (await client.get('/settings')).json()
        change = {'level': 'project', 'key': 'setup', 'value': saved, 'revisions': revisions_of(view)}
        changed = (await client.post('/settings', json=change)).json()
        setup = (await client.get('/setup')).json()
        wrong = await client.post('/settings', json={**change, 'value': 'all', 'revisions': revisions_of(changed)})

    written = {
        'agents': [{'harness': 'fake', 'count': 3, 'model': 'small'}],
        'auto_mode': False,
        'minutes': 120,
        'budget_tokens': None,
        'budget_dollars': None,
        'findings_record': True,
        'spare_seats': None,
    }
    assert changed['project']['values'] == {'setup': written}
    # The setup names the file that its first choices come from, which here is the project's own.
    assert setup['defaults_from'] == changed['project']['path']
    seat = {**SEAT, 'effort': None, 'mode': None}
    assert changed['project']['defaults'] == {**written, 'agents': [{**written['agents'][0], **seat}]}
    # The project's seats start with what a project's file gives, and the desk of the first seat's harness.
    desk = {**SEAT, 'harness': 'fake', 'count': 1, 'model': None, 'effort': None, 'mode': None, 'desk': True}
    assert setup['choices']['agents'] == [{**written['agents'][0], **seat}, desk]
    assert (setup['choices']['auto_mode'], setup['choices']['spare_seats']['seats']) == (False, 0)
    assert wrong.status_code == 400
    assert record(project) == []


async def test_saved_choices_change_while_a_lab_runs_without_touching_the_lab(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('HOME', str(project.parent))
    async with serving(project, ONE_AGENT) as client:
        await until(lambda: any(isinstance(event, SettingsSet) for event in record(project)))
        view = (await client.get('/settings')).json()
        saved = {'agents': [{'harness': 'fake', 'count': 2}], 'auto_mode': False}
        change = {'level': 'project', 'key': 'setup', 'value': saved, 'revisions': revisions_of(view)}
        changed = await client.post('/settings', json=change)
        setup = (await client.get('/setup')).json()

    assert changed.status_code == 200
    assert changed.json()['project']['defaults']['auto_mode'] is False
    assert lab_settings(project) == [(AtTimeLimit.PAUSE, AtExit.STOP)]
    # The lab's pages read no saved choices while the lab runs.
    assert setup['choices'] is None


async def test_a_broken_settings_file_still_shows_the_setup_with_verifolds_defaults(project: Path) -> None:
    async with serving(project) as client:
        (project / '.verifold' / 'settings.json').write_text('{not json')
        setup = await client.get('/setup')

    assert setup.status_code == 200
    assert setup.json()['choices'] == FIRST_CHOICES


async def test_settings_can_change_before_a_lab_starts(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('HOME', str(project.parent))
    revisions = {'project': '', 'all_projects': ''}
    change = {'level': 'project', 'key': 'jobs.at_exit', 'value': 'keep', 'revisions': revisions}

    async with serving(project) as client:
        changed = (await client.post('/settings', json=change)).json()

    assert changed['lab'] is None
    assert changed['project']['settings']['jobs']['at_exit'] == 'keep'
    assert record(project) == []


async def test_a_broken_settings_file_refuses_the_start_and_leaves_no_lab(project: Path) -> None:
    async with serving(project) as client:
        (project / '.verifold' / 'settings.json').write_text('{not json')
        refused = await client.post('/labs', json={'question': 'Does it hold?', 'agents': [{'harness': 'fake'}]})

    assert refused.status_code == 400
    assert 'settings.json' in refused.json()['detail']
    assert record(project) == []


async def test_a_repository_that_tracks_lab_files_is_refused_but_its_settings_file_is_not(
    project: Path, home: Path
) -> None:
    # Verifold's own git helper drops the GIT_ variables that a Git hook sets, which would point at another repository.
    await git('init', '--quiet', cwd=project)
    write_settings(project, {'at_exit': 'keep'})
    await git('add', '.verifold/settings.json', cwd=project)
    author = ('-c', 'user.name=Someone', '-c', 'user.email=someone@example.com')
    await git(*author, 'commit', '--quiet', '-m', 'settings', cwd=project)
    async with serving(project):
        pass
    assert (home / '.verifold' / 'npx').is_dir()

    await git('add', '--force', '.verifold/record.jsonl', cwd=project)
    with pytest.raises(SetupRejected, match=r'The repository tracks \.verifold/record\.jsonl\. Verifold keeps its own'):
        await serve(project, hooks=ServeHooks(ready=lambda _: None))


async def test_a_lab_from_before_settings_takes_the_files_on_its_next_run(project: Path) -> None:
    with RecordFile(project / '.verifold' / 'record.jsonl') as file:
        Lab.create(file, 'Does it hold?')
    write_settings(project, {'at_time_limit': 'finish'})

    async with serving(project):
        pass

    kept = [event.settings.jobs.at_time_limit for event in record(project) if isinstance(event, SettingsSet)]
    assert kept == [AtTimeLimit.FINISH]


@pytest.fixture
def orphan(project: Path) -> Iterator[int]:
    """A job that an earlier run of the lab left: it carries the lab's mark, and its parent is gone."""
    pid = start_orphan(harness_environment(project, 'agent-1'))
    yield pid
    with suppress(psutil.NoSuchProcess):
        psutil.Process(pid).kill()


async def test_only_pause_resumes_jobs_so_under_stop_a_paused_job_stays_paused(
    project: Path, home: Path, orphan: int
) -> None:
    write_settings(home, {'at_time_limit': 'stop', 'at_exit': 'keep'})
    os.kill(orphan, signal.SIGSTOP)

    async with serving(project, ONE_AGENT):
        await until(lambda: any(isinstance(event, SettingsSet) for event in record(project)))
        await asyncio.sleep(0.3)
        assert paused(orphan)


async def test_under_pause_a_new_run_resumes_a_paused_job_that_keep_kept(
    project: Path, home: Path, orphan: int
) -> None:
    write_settings(home, {'at_exit': 'keep'})
    os.kill(orphan, signal.SIGSTOP)

    async with serving(project, ONE_AGENT):
        await until(lambda: not paused(orphan))


async def test_a_harness_from_the_persons_settings_shows_in_the_setup_and_runs_a_lab(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('HOME', str(project.parent))
    folder = project.parent / '.verifold'
    folder.mkdir()
    entry = {'command': list(FAKE_HARNESS.command), 'family': 'local', 'title': 'Local agent'}
    (folder / 'settings.json').write_text(json.dumps({'harnesses': {'local': entry}}))
    start = StartRequest(question='Does it hold?', agents=(AgentChoice(harness='local'),))

    async with serving(project, catalog={}) as client:
        setup = (await client.get('/setup')).json()
        started = await client.post('/labs', json=start.model_dump(mode='json'))
        await until(lambda: len(posts(project)) == 1)

    assert [(harness['name'], harness['title'], harness['available']) for harness in setup['harnesses']] == [
        ('local', 'Local agent', True)
    ]
    assert started.status_code == 200
    assert posts(project)[0].post.author == 'agent-1'


async def test_a_mode_from_the_setup_reaches_the_agents_harness_and_its_record(project: Path, log: Path) -> None:
    start = StartRequest(question='Does it hold?', agents=(AgentChoice(harness='fake', mode='ask'),))

    async with serving(project, start):
        await until(lambda: len(posts(project)) == 1)

    joined = next(event.agent for event in record(project) if isinstance(event, AgentJoined))
    assert joined.mode == 'ask'
    assert [call['mode'] for call in calls(log) if call['event'] == 'mode' and call['agent'] == 'agent-1'] == ['ask']


async def test_a_harness_that_fails_its_probe_offers_nothing_and_stops_probing(project: Path) -> None:
    broken = FAKE_HARNESS.model_copy(
        update={'name': 'broken', 'command': (sys.executable, '-c', 'raise SystemExit(1)')}
    )

    async with serving(project, catalog={'broken': broken}) as client:
        setup = await probed_setup(client)

    assert setup['harnesses'] == [
        {'name': 'broken', 'title': 'Fake', 'family': 'test', 'available': True, 'probing': False, 'offer': None}
    ]


SEATS = [
    {'harness': 'fake', 'model': 'small', 'role': 'driver', 'coordinator': True},
    {'harness': 'fake', 'model': 'small-model', 'role': 'direction creator', 'on_call': True, 'family': 'other'},
    {'harness': 'fake', 'count': 2},
]
ON_CALL = StartRequest(
    question='Does it hold?',
    agents=(AgentChoice(harness='fake'), AgentChoice(harness='fake', model='small', on_call=True)),
)


def started(project: Path) -> set[str]:
    """Return the agents that have a turn in the record."""
    return {event.agent for event in record(project) if isinstance(event, TurnStarted)}


async def views(client: httpx2.AsyncClient) -> dict[str, AgentView]:
    return {view.agent.id: view for view in LabView.model_validate((await client.get('/lab')).json()).agents}


async def test_a_lab_starts_with_several_seats_of_one_harness_and_an_on_call_agent_starts_when_a_post_names_it(
    project: Path, log: Path
) -> None:
    async with serving(project, options=FAST) as client:
        await probed_setup(client)
        begun = await client.post('/labs', json={'question': 'Does it hold?', 'agents': SEATS})
        await until(lambda: len(posts(project)) == 3)
        # The person's words that name nobody are for every agent but the one on call.
        steer = await client.post('/posts', json={'kind': 'message', 'text': 'Look at the tail.', 'thread': 't-1'})
        heard = steer.json()['seq']
        await until(lambda: at_rest(project, ('agent-1', 'agent-3', 'agent-4'), after=heard), timeout=60)
        quiet, before = started(project), await views(client)
        prompted = {call['agent'] for call in calls(log) if call['event'] == 'prompt'}
        await client.post(
            '/posts', json={'kind': 'ask', 'text': 'A hard one.', 'thread': 't-1', 'mentions': ['agent-2']}
        )
        await until(lambda: turns_of(project, 'agent-2') == 1, timeout=60)
        after = await views(client)

    assert begun.status_code == 200
    joined = [event.agent for event in record(project) if isinstance(event, AgentJoined)]
    # The harness named its models when the setup asked, so each label holds the model's name from the first. The
    # coordinator and the on-call seat get names from Verifold's list like every other seat.
    assert [agent.name for agent in joined] == [
        'Fake · small',
        'Fake · small-model',
        'Fake · default',
        'Fake · default 2',
    ]
    assert [agent.given_name for agent in joined] == ['Alder', 'Birch', 'Cedar', 'Elm']
    assert [(agent.given_role, agent.model.family) for agent in joined[:3]] == [
        ('driver', 'test'),
        ('direction creator', 'other'),
        ('', 'test'),
    ]
    assert quiet == {'agent-1', 'agent-3', 'agent-4'}
    assert [(before[agent].on_call, before[agent].coordinator) for agent in ('agent-1', 'agent-2')] == [
        (False, True),
        (True, False),
    ]
    # No harness ran for the on-call agent, so it cost nothing, and the app shows it as idle.
    assert (before['agent-2'].turns, before['agent-2'].cost_usd, before['agent-2'].activity.state) == (
        0,
        None,
        'idle',
    )
    assert prompted == quiet
    first = next(call['text'] for call in calls(log) if call['event'] == 'prompt' and call['agent'] == 'agent-2')
    # Its first message holds the facts of the moment that it starts, and its seat.
    assert 'You are Birch (agent-2) in a Verifold lab. The lab is under way' in first
    assert 'The person gave your seat this role: direction creator' in first
    assert 'The person put your seat on call.' in first
    assert posts(project)[-1].post.author == 'agent-2'
    assert after['agent-2'].turns == 1
    start = next(event for event in record(project) if isinstance(event, TurnStarted) and event.agent == 'agent-2')
    assert (start.model, start.model_name) == ('small-model', 'small-model')


async def test_an_on_call_agent_that_was_never_called_has_no_turn_after_a_restart_and_starts_when_its_seat_comes_off_call(
    project: Path,
) -> None:
    async with serving(project, ON_CALL, {'fake': FAKE_HARNESS}):
        await until(lambda: any(isinstance(event, TurnEnded) for event in record(project)), timeout=60)
    first_run = started(project)

    async with serving(project, catalog={'fake': FAKE_HARNESS}) as client:
        await client.post('/posts', json={'kind': 'message', 'text': 'Go on.', 'thread': 't-1'})
        resumed = (await views(client))['agent-2']
        switched = await client.post('/agents/agent-2/seat', json={'on_call': False})
        await until(lambda: 'agent-2' in started(project), timeout=60)
        missing = await client.post('/agents/agent-9/seat', json={'on_call': True})
        coordinator = await client.post('/agents/agent-2/seat', json={'coordinator': True})
        moved = await client.post('/agents/agent-1/seat', json={'coordinator': True})
        other = await client.post('/agents/agent-2/seat', json={'coordinator': False})
        cleared = await client.post('/agents/agent-1/seat', json={'coordinator': False})

    assert first_run == {'agent-1'}
    assert (resumed.on_call, resumed.turns, resumed.activity.state) == (True, 0, 'idle')
    assert (switched.status_code, missing.status_code) == (200, 404)
    holders = [
        [view['agent']['id'] for view in response.json()['agents'] if view['coordinator']]
        for response in (coordinator, moved, other, cleared)
    ]
    # One agent holds the seat at a time, and taking it from an agent that does not hold it changes nothing.
    assert holders == [['agent-2'], ['agent-1'], ['agent-1'], []]
    board = fold(record(project))
    assert not board.on_call('agent-2')
    # Nobody asked the harness for its models before the lab started, so the first turn of agent 1 named its model.
    renamed = [event for event in record(project) if isinstance(event, AgentNamed)]
    assert [(event.agent, event.name) for event in renamed] == [('agent-1', 'Fake · default')]
    assert [board.label(agent) for agent in ('agent-1', 'agent-2')] == ['Fake · default', 'Fake · small']
    # The new label leaves the name that Verifold gave the agent as it was.
    assert [joined.agent.name for joined in board.agents] == ['Alder', 'Birch']
    assert [start.model for start in board.starts if start.agent == 'agent-1'][:1] == ['default']


async def test_an_on_call_agent_that_a_post_names_while_the_lab_is_out_of_time_starts_when_the_lab_has_time(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seated: list[tuple[str, bool]] = []
    seat = Host._seat

    async def watched(host: Host, lab: Lab, agent: Agent, *, under_way: bool) -> tuple[Member, AgentSetup]:
        seated.append((agent.id, lab.board.out_of_time))
        return await seat(host, lab, agent, under_way=under_way)

    monkeypatch.setattr(Host, '_seat', watched)
    async with serving(project, ON_CALL, {'fake': FAKE_HARNESS}) as client:
        await until(lambda: turns_of(project, 'agent-1') == 1, timeout=60)
        await client.post('/time', json={'minutes': 0})
        # The record says that the lab is out of time a moment after the person stops it. The ask comes after that.
        await until(lambda: any(isinstance(event, TimeRanOut) for event in record(project)))
        ask = {'kind': 'ask', 'text': 'A hard one.', 'thread': 't-1', 'mentions': ['agent-2']}
        assert (await client.post('/posts', json=ask)).status_code == 200
        idle = await state_of(client, 'agent-2')
        await client.post('/time', json={'minutes': 5})
        await until(lambda: turns_of(project, 'agent-2') == 1, timeout=60)

    # No harness starts for the agent while no turn can run. It starts once, when the lab has time again.
    assert idle == 'idle'
    assert [out_of_time for agent, out_of_time in seated if agent == 'agent-2'] == [False]


async def test_an_on_call_agent_whose_name_changed_while_it_waited_starts_with_its_name_of_now(
    project: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    labs: list[Lab] = []
    seated: list[str] = []
    seat = Host._seat

    async def watched(host: Host, lab: Lab, agent: Agent, *, under_way: bool) -> tuple[Member, AgentSetup]:
        labs.append(lab)
        seated.append(agent.name)
        return await seat(host, lab, agent, under_way=under_way)

    monkeypatch.setattr(Host, '_seat', watched)
    async with serving(project, ON_CALL, {'fake': FAKE_HARNESS}) as client:
        await until(lambda: turns_of(project, 'agent-1') == 1, timeout=60)
        # The record gives the waiting agent's seat a new label, and the agent a name of its own, before any post
        # calls it.
        renamed = await labs[0].name_by_model('agent-2', 'Fake', 'Small v2')
        await labs[0].set_profile('agent-2', name='Tessel')
        ask = {'kind': 'ask', 'text': 'A hard one.', 'thread': 't-1', 'mentions': ['agent-2']}
        await client.post('/posts', json=ask)
        await until(lambda: turns_of(project, 'agent-2') == 1, timeout=60)

    assert (renamed, seated[-1], labs[0].board.label('agent-2')) == ('Birch', 'Tessel', 'Fake · Small v2')
    assert 'You are Tessel (agent-2) in a Verifold lab.' in prompts_of(log, 'agent-2')[0]


async def test_an_on_call_agent_that_cannot_start_does_not_stop_the_lab_and_the_person_starts_it_again(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    failed: list[str] = []
    seat = Host._seat

    async def broken_once(host: Host, lab: Lab, agent: Agent, *, under_way: bool) -> tuple[Member, AgentSetup]:
        if agent.id == 'agent-2' and not failed:
            failed.append(agent.id)
            raise GitError('fatal: the worktree is gone')
        return await seat(host, lab, agent, under_way=under_way)

    monkeypatch.setattr(Host, '_seat', broken_once)
    async with serving(project, ON_CALL, {'fake': FAKE_HARNESS}) as client:
        await until(lambda: turns_of(project, 'agent-1') == 1, timeout=60)
        ask = {'kind': 'ask', 'text': 'A hard one.', 'thread': 't-1', 'mentions': ['agent-2']}
        await client.post('/posts', json=ask)
        await until(lambda: turns_of(project, 'agent-2') == 1)
        stopped = (await views(client))['agent-2']
        again = await client.post('/agents/agent-2/start')
        # The ask still waits for the agent, so it starts at once.
        await until(lambda: turns_of(project, 'agent-2') == 2, timeout=60)
        started_again = (await views(client))['agent-2']

    entry = next(turn for turn in turns(project) if turn.agent == 'agent-2')
    assert (entry.error, entry.stopped, entry.no_turn) == (
        "Verifold can't start Birch: fatal: the worktree is gone",
        True,
        True,
    )
    # The member list says why, and the person starts the agent again from there.
    assert (stopped.stopped, stopped.error, stopped.activity.state) == (True, entry.error, 'stopped')
    assert (again.status_code, started_again.error, started_again.stopped) == (200, None, False)
    assert 'agent-2' in started(project)


async def test_the_person_adds_an_on_call_seat_and_invites_an_agent_with_the_facts_of_its_seat(project: Path) -> None:
    start = StartRequest(question='Is it faster?', agents=(AgentChoice(harness='fake'),))
    seat = {'harness': 'fake', 'model': 'small', 'effort': 'low', 'role': 'lit review', 'on_call': True}

    async with serving(project, start, {'fake': FAKE_HARNESS}) as client:
        await until(lambda: any(isinstance(event, TurnEnded) for event in record(project)), timeout=60)
        added = await client.post('/agents', json=seat)
        invite = {'name': 'Reader', 'role': 'reads papers', 'family': 'openai', 'coordinator': True, 'on_call': True}
        invited = (await client.post('/invitations', json=invite)).json()
        plain = (await client.post('/invitations', json={})).json()
        lab = await views(client)
        # The person removes the on-call agent before any post called it, so no harness ever starts for it.
        removed = await client.delete('/agents/agent-2')
        await client.post('/posts', json={'kind': 'message', 'text': 'Go on.', 'thread': 't-1'})
        gone = (await views(client))['agent-2']

    assert added.status_code == 200
    assert (removed.status_code, gone.left is not None, gone.turns) == (200, True, 0)
    assert (lab['agent-2'].agent.name, lab['agent-2'].seat, lab['agent-2'].on_call, lab['agent-2'].turns) == (
        'Birch',
        'Fake · small',
        True,
        0,
    )
    assert lab['agent-2'].agent.model == ModelSpec(family='test', name='small', effort='low')
    assert 'agent-2' not in started(project)
    reader = lab['agent-3']
    assert (reader.agent.given_role, reader.agent.model.family) == ('reads papers', 'openai')
    assert (reader.on_call, reader.coordinator) == (True, True)
    _, _, folder = invited_parts(invited['text'])
    assert folder == project / '.verifold' / 'agents' / 'agent-3'
    assert 'The person gave your seat this role: reads papers' in invited['text']
    assert "You hold the lab's coordinator seat." in invited['text']
    # Verifold never starts an invited agent, and its invitation does not say that it does.
    assert ON_CALL_FACT in invited['text']
    assert 'Verifold starts you' not in invited['text']
    # An invitation without facts gives a numbered label, the next name of Verifold's list after the names of agents
    # 1 and 2, and a family that nobody knows. Agent 3 keeps the person's name for it.
    assert (plain['name'], lab['agent-4'].agent.name, lab['agent-4'].agent.model.family, lab['agent-4'].on_call) == (
        'Cedar',
        'Cedar',
        'unknown',
        False,
    )
    assert (reader.agent.name, reader.agent.given_name) == ('Reader', None)


async def test_a_lab_that_is_served_again_asks_the_harnesses_when_the_person_opens_the_form_and_asks_each_once(
    project: Path, log: Path
) -> None:
    start = StartRequest(question='Is it faster?', agents=(AgentChoice(harness='fake'),))

    async with serving(project, start, {'fake': FAKE_HARNESS}) as client:
        await until(lambda: any(isinstance(event, TurnEnded) for event in record(project)), timeout=60)
        before = (await client.get('/setup')).json()['harnesses'][0]
        asking = (await client.post('/offers', json={})).json()['harnesses'][0]
        await probed_setup(client)
        after = (await client.get('/setup')).json()['harnesses']
        again = (await client.post('/offers', json={})).json()['harnesses'][0]
        await asyncio.sleep(0.2)

    assert (before['offer'], before['probing'], asking['probing']) == (None, False, True)
    assert [model['value'] for model in after[0]['offer']['models']] == ['default', 'small', 'small-model']
    assert again['probing'] is False
    # The probe runs in the project folder, which the fake agent takes for its name.
    assert len([call for call in calls(log) if call['agent'] == project.name and call['event'] == 'new_session']) == 1


@pytest.mark.usefixtures('log')
async def test_the_person_opens_the_folders_of_the_labs_agents_and_gets_the_path_when_nothing_opens(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The stand-in for the file manager writes down the folder that it got.
    seen, script = tmp_path / 'opened.txt', tmp_path / 'opener'
    script.write_text(f'#!/bin/sh\necho "$1" >> {seen}\n')
    script.chmod(0o755)
    monkeypatch.setattr('verifold.runner.folders.OPENERS', {sys.platform: str(script)})
    start = StartRequest(question='Is it faster?', agents=(AgentChoice(harness='fake'),))
    agents = project / '.verifold' / 'agents'

    async with serving(project) as client:
        no_lab = await client.post('/folder', json={})
    async with serving(project, start, CATALOG) as client:
        await until(lambda: any(isinstance(event, TurnEnded) for event in record(project)), timeout=60)
        every = (await client.post('/folder', json={})).json()
        one = (await client.post('/folder', json={'agent': 'agent-1'})).json()
        unknown = await client.post('/folder', json={'agent': 'agent-9'})
        monkeypatch.setattr('verifold.runner.folders.OPENERS', {})
        no_opener = (await client.post('/folder', json={'agent': 'agent-1'})).json()
        # A folder that is gone, or that became a link to another place, is not opened, and the lab says which one.
        monkeypatch.setattr('verifold.runner.folders.OPENERS', {sys.platform: str(script)})
        agents.rename(tmp_path / 'moved')
        gone = await client.post('/folder', json={})
        agents.symlink_to(tmp_path / 'moved', target_is_directory=True)
        linked = await client.post('/folder', json={'agent': 'agent-1'})
        agents.unlink()
        (tmp_path / 'moved').rename(agents)
    monkeypatch.setattr('verifold.runner.folders.OPENERS', {sys.platform: str(script)})
    async with serving(project, options=ServeOptions(desktop=False)) as client:
        no_desktop = (await client.post('/folder', json={})).json()

    real = agents.resolve()
    assert no_lab.status_code == 409
    assert every == {'path': str(real), 'opened': True}
    assert one == {'path': str(real / 'agent-1'), 'opened': True}
    assert seen.read_text().splitlines() == [str(real), str(real / 'agent-1')]
    assert (unknown.status_code, unknown.json()['detail']) == (404, 'The lab has no agent with the ID agent-9.')
    assert no_opener == {'path': str(real / 'agent-1'), 'opened': False}
    assert (gone.status_code, gone.json()['detail']) == (404, f'{real} is not a folder on this computer.')
    assert (linked.status_code, linked.json()['detail']) == (
        404,
        f'{real / "agent-1"} is a link to another place, so Verifold does not open it.',
    )
    assert no_desktop == {'path': str(real), 'opened': False}


async def test_an_invited_coordinator_adds_an_agent_under_its_power_and_asks_the_person_for_the_rest(
    project: Path, log: Path
) -> None:
    start = StartRequest(question='Is it faster?', agents=(AgentChoice(harness='fake'),), minutes=60)
    invite = {'name': 'Lead', 'coordinator': True, 'powers': ['agents']}

    async with serving(project, start, {'fake': FAKE_HARNESS}) as client:
        await until(lambda: any(isinstance(event, TurnEnded) for event in record(project)), timeout=60)
        invited = (await client.post('/invitations', json=invite)).json()
        url, token, _ = invited_parts(invited['text'])
        ends_at = fold(record(project)).ends_at
        async with board_of(url, token) as board:
            added = await board.call_tool(
                'request', {'move': 'add_agent', 'text': 'The run needs one more hand.', 'harness': 'fake'}
            )
            asked = await board.call_tool('request', {'move': 'time', 'text': 'The run is long.', 'minutes': 30})
        # The host started the agent that the move added, as it starts an agent that the person adds.
        await until(lambda: any(call['agent'] == 'agent-3' for call in calls(log)), timeout=60)
        waiting = (await client.get('/conversation')).json()
        assert asked.structured_content is not None
        yes = await client.post(f'/requests/{asked.structured_content["post"]["id"]}', json={'yes': True})
        done = yes.json()

    board_now = fold(record(project))
    assert added.structured_content is not None
    assert added.structured_content['decision']['by'] == 'agent-2'
    assert (board_now.powers, board_now.coordinator) == (frozenset({'agents'}), 'agent-2')
    assert [joined.agent.id for joined in board_now.agents] == ['agent-1', 'agent-2', 'agent-3']
    assert ends_at is not None
    assert board_now.ends_at == ends_at + timedelta(minutes=30)
    assert waiting['waits'] == [asked.structured_content['post']['id']]
    assert [(deed['agent'], deed['undo']) for deed in done['deeds']] == [
        (None, 'take_minutes'),
        ('agent-3', 'remove_agent'),
    ]


async def test_a_coordinators_add_inside_the_grant_of_the_start_takes_effect_with_its_mode_and_a_fresh_view(
    project: Path, log: Path
) -> None:
    grant = SeatGrant(seats=1, choices=(SeatChoice(harness='fake', model='small', mode='plan'),))
    start = StartRequest(question='Is it faster?', agents=(AgentChoice(harness='fake'),), minutes=60, spare_seats=grant)
    invite = {'name': 'Lead', 'coordinator': True}
    seat = {'move': 'add_agent', 'text': 'Every line looks alike.', 'harness': 'fake', 'model': 'small'}

    async with serving(project, start, {'fake': FAKE_HARNESS}) as client:
        await until(lambda: any(isinstance(event, TurnEnded) for event in record(project)), timeout=60)
        invited = (await client.post('/invitations', json=invite)).json()
        url, token, _ = invited_parts(invited['text'])
        async with board_of(url, token) as board:
            added = await board.call_tool('request', {**seat, 'mode': 'plan', 'fresh': True})
            past = await board.call_tool('request', {**seat, 'mode': 'plan'})
        # The harness logs other calls before the prompt, so the test waits for the prompt itself.
        await until(
            lambda: any(call['event'] == 'prompt' and call['agent'] == 'agent-3' for call in calls(log)), timeout=60
        )

    board_now = fold(record(project))
    joined = board_now.agent('agent-3')
    assert joined is not None
    assert (joined.agent.mode, joined.agent.fresh, joined.agent.model.name) == ('plan', True, 'small')
    assert added.structured_content is not None
    assert added.structured_content['decision']['by'] == 'agent-2'
    # The grant had one seat, so the next request waits for the person.
    assert past.structured_content is not None
    assert past.structured_content['waits'] is True
    first = next(call['text'] for call in calls(log) if call['event'] == 'prompt' and call['agent'] == 'agent-3')
    assert FRESH in first


async def test_a_lab_from_the_setups_first_choices_has_one_coordinator_that_adds_a_kind_from_its_brief(
    project: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_ADD', 'agent-1')
    async with serving(project) as client:
        choices = (await client.get('/setup')).json()['choices']
        # The app sends the setup's choices as they are, with the person's question.
        start = {key: choices[key] for key in ('agents', 'auto_mode', 'minutes', 'spare_seats')}
        started = await client.post('/labs', json={'question': 'Is it faster?', **start})
        await until(lambda: any(call['agent'] == 'agent-3' for call in calls(log)), timeout=60)

    assert started.status_code == 200
    events = record(project)
    board = fold(events)
    assert (board.coordinator, board.desk, board.powers) == ('agent-1', 'agent-2', frozenset())
    assert [event.grant for event in events if isinstance(event, SeatsGranted)] == [
        SeatGrant(seats=3, choices=(SeatChoice(harness='fake'),))
    ]
    # The coordinator's brief shows the grant, and a request with the values of one of its kinds takes effect.
    (brief,) = (call for call in calls(log) if call['event'] == 'brief')
    assert brief['spare_seats'] == {'left': 3, 'of': 3, 'kinds': [FAKE_KIND]}
    (asked,) = (call for call in calls(log) if call['event'] == 'request')
    assert asked['result']['decision']['by'] == 'agent-1'
    assert [event.agent.id for event in events if isinstance(event, AgentJoined)] == ['agent-1', 'agent-2', 'agent-3']
    # Its start message says that it holds the coordinator seat and works alone, and the desk does none of the work.
    (first,) = prompts_of(log, 'agent-1')[:1]
    assert 'No other agent works here.' in first
    assert "You hold the lab's coordinator seat." in first


async def test_a_start_from_the_app_takes_a_projects_settings_only_where_they_make_the_lab_stricter(
    project: Path,
) -> None:
    folder = project / '.verifold'
    folder.mkdir(exist_ok=True)
    theirs = {
        'reviewers': {'seats': 4},
        'votes': {'reveal_minutes': 0},
        'disk': {'limit_gb': 500},
        'pace': {'coordinator_tokens_per_hour': 5_000},
        'jobs': {'at_time_limit': 'stop', 'at_exit': 'keep'},
    }
    (folder / 'settings.json').write_text(json.dumps(theirs))

    async with serving(project) as client:
        started = await client.post('/labs', json=ONE_AGENT.model_dump(mode='json'))
        lab = (await client.get('/lab')).json()

    assert started.status_code == 200
    # The reviewer seats and the seal of votes have no stricter direction, and the disk limit is higher than the
    # person's. The coordinator's lower limit counts, and so does `stop` at the time limit, which ends the agents'
    # processes sooner than the person's `pause`. `keep` at exit lets them run longer than the person's `stop`.
    assert lab['settings']['reviewers'] == {'seats': None}
    assert lab['settings']['votes'] == {'reveal_minutes': 10}
    assert lab['settings']['disk'] == {'limit_gb': 100}
    assert lab['settings']['pace'] == {'coordinator_tokens_per_hour': 5_000}
    assert lab['settings']['jobs'] == {'at_time_limit': 'stop', 'at_exit': 'stop'}


async def test_a_coordinators_move_adds_a_seat_with_what_the_person_saw_and_nothing_else(
    project: Path, log: Path
) -> None:
    start = StartRequest(question='Is it faster?', agents=(AgentChoice(harness='fake'),), minutes=60)
    invite = {'name': 'Lead', 'coordinator': True, 'powers': ['agents']}
    powered = {'move': 'add_agent', 'text': 'The depth run needs a hand.', 'harness': 'fake'}
    asked = {'move': 'add_agent', 'text': 'The maker side has one agent.', 'harness': 'fake'}

    async with serving(project, start, {'fake': FAKE_HARNESS}) as client:
        await until(lambda: any(isinstance(event, TurnEnded) for event in record(project)), timeout=60)
        invited = (await client.post('/invitations', json=invite)).json()
        url, token, _ = invited_parts(invited['text'])
        async with board_of(url, token) as board:
            # A harness that this computer does not have is refused when the coordinator asks, so it never waits.
            unknown = await board.call_tool('request', {**powered, 'harness': 'nope'})
            # Verifold has not asked the harness what it offers, so the harness lists no model yet.
            first = await board.call_tool('request', {**powered, 'model': 'small', 'role': 'depth run'})
        await until(lambda: any(call['agent'] == 'agent-3' for call in calls(log)), timeout=60)
        # The harness reports the model of the new agent, and the agent's name takes it from the harness.
        await until(lambda: fold(record(project)).label('agent-3') == 'Fake · small', timeout=60)
        await client.post('/offers', json={})
        await probed_setup(client)
        await client.post('/powers', json={'power': 'agents', 'on': False})
        async with board_of(url, token) as board:
            second = await board.call_tool(
                'request', {**asked, 'model': 'small', 'effort': 'low', 'on_call': True, 'role': 'maker side'}
            )
            assert second.structured_content is not None
            waits = second.structured_content['waits']
            await client.post(f'/requests/{second.structured_content["post"]["id"]}', json={'yes': True})
            brief = await board.call_tool('brief', {})

    events = record(project)
    board_now = fold(events)
    joins = {event.agent.id: event.agent for event in events if isinstance(event, AgentJoined)}
    assert unknown.is_error
    assert 'This computer has no harness with the key `nope`. It has: fake.' in str(unknown.content)
    assert first.structured_content is not None
    assert (first.structured_content['decision']['by'], waits) == ('agent-2', True)
    assert list(joins) == ['agent-1', 'agent-2', 'agent-3', 'agent-4']
    for agent_id, role in (('agent-3', 'depth run'), ('agent-4', 'maker side')):
        added = joins[agent_id]
        # The lab's mode and the harness's family, and nothing that a move's seat never holds.
        assert (added.mode, added.auto_mode, added.model.family, added.model.name) == (None, 'auto', 'test', 'small')
        assert (added.given_role, added.recruited_by, added.checks) == ('', None, None)
        assert board_now.given_role(agent_id) == (role, 'agent-2')
        assert (board_now.coordinator, board_now.reviewer(agent_id)) == ('agent-2', False)
    assert (joins['agent-4'].model.effort, board_now.on_call('agent-4'), board_now.on_call('agent-3')) == (
        'low',
        True,
        False,
    )
    # The name holds the model's name only when the harness lists the model. Until then it says so, the ID of
    # the model reserves no name, and the harness's own report names the model later.
    assert (joins['agent-3'].name, joins['agent-3'].model_listed) == ('Fake · model not listed', False)
    assert (joins['agent-4'].name, joins['agent-4'].model_listed) == ('Fake · small 2', True)
    # The role is the coordinator's word: the new agent's start message and `brief` say who gave it.
    starts = [call['text'] for call in calls(log) if call['event'] == 'prompt' and call['agent'] == 'agent-3']
    assert 'agent-2, as the coordinator of the lab, gave your seat this role: depth run' in starts[0]
    assert 'The person gave your seat this role' not in starts[0]
    assert brief.structured_content is not None
    lines = {line['id']: line for line in brief.structured_content['agents']}
    assert (lines['agent-4']['given_role'], lines['agent-4']['given_by']) == ('maker side', 'agent-2')
    assert (lines['agent-3']['given_role'], lines['agent-3']['given_by']) == ('depth run', 'agent-2')


async def test_the_desk_starts_at_the_persons_first_post_in_the_desk_chat_and_answers_there(
    project: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_DESK', 'agent-2')
    start = StartRequest(
        question='Does it hold?', agents=(AgentChoice(harness='fake'), AgentChoice(harness='fake', desk=True))
    )
    async with serving(project, start, {'fake': FAKE_HARNESS}, options=FAST) as client:
        await until(lambda: turns_of(project, 'agent-1') == 1, timeout=60)
        # The person's words to the lab are for every agent of the work, and not for the desk.
        steer = await client.post('/posts', json={'kind': 'message', 'text': 'Look at the tail.', 'thread': 't-1'})
        await until(lambda: at_rest(project, ('agent-1',), after=steer.json()['seq']), timeout=60)
        quiet = turns_of(project, 'agent-2')
        again = await client.post('/agents', json={'harness': 'fake', 'desk': True})
        chat = DeskView.model_validate((await client.get('/desk')).json())
        assert chat.thread is not None
        await client.post('/posts', json={'kind': 'message', 'text': 'Where does it stand?', 'thread': 't-2'})
        await until(lambda: turns_of(project, 'agent-2') == 1, timeout=60)
        answered = DeskView.model_validate((await client.get('/desk')).json())
        lab = await views(client)

    assert (quiet, again.status_code) == (0, 400)
    assert 'has its desk already: agent-2' in again.json()['detail']
    assert (chat.desk, chat.thread.thread.id) == ('agent-2', 't-2')
    assert answered.thread is not None
    assert [item.post.text for item in answered.thread.posts] == ['Where does it stand?', 'The desk agent-2 read you.']
    assert (lab['agent-2'].desk, lab['agent-1'].desk) == (True, False)
    first = prompts_of(log, 'agent-2')[0]
    assert "The person made your seat the lab's desk. The desk chat, thread t-2 on the board" in first
    assert "agent-2) holds the lab's desk seat" in prompts_of(log, 'agent-1')[0]
    # The other agents do not hear the person's words to the desk.
    assert len(prompts_of(log, 'agent-1')) == 2


async def test_the_caller_hears_a_new_labs_start_before_the_record_holds_it_and_a_resumed_lab_not_at_all(
    project: Path,
) -> None:
    heard: list[int] = []

    async def served(start: StartRequest | None) -> None:
        ready: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        hooks = ServeHooks(starting=lambda: heard.append(len(record(project))), ready=ready.set_result)
        running = asyncio.create_task(serve(project, start, catalog=CATALOG, hooks=hooks))
        async with asyncio.timeout(20):
            await ready
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running

    await served(ONE_AGENT)
    await served(None)

    # `verifold run` prints the seats then, so the person reads them before any agent joins.
    assert heard == [0]


async def test_a_new_lab_records_one_desk_in_the_step_of_its_join(project: Path) -> None:
    # The seats as the setup screen and `verifold run` send them: the seats of the work, then the desk.
    start = StartRequest(
        question='Does it hold?', agents=(AgentChoice(harness='fake', count=2), AgentChoice(harness='fake', desk=True))
    )
    async with serving(project, start):
        await until(lambda: len(posts(project)) == 2)

    kept = record(project)
    (desk,) = (event for event in kept if isinstance(event, DeskSet))
    # The event before is the desk's join, and the one after opens the desk chat.
    joined, chat = kept[kept.index(desk) - 1], kept[kept.index(desk) + 1]
    assert isinstance(joined, AgentJoined)
    assert isinstance(chat, ThreadOpened)
    assert (desk.agent, joined.agent.id, chat.thread.desk) == ('agent-3', 'agent-3', True)
    assert fold(kept).desk == 'agent-3'


async def test_a_lab_without_a_desk_resumes_without_one_and_the_person_adds_its_desk_to_it(
    project: Path, log: Path
) -> None:
    def modes() -> list[dict[str, str]]:
        return [call for call in calls(log) if call['event'] == 'mode']

    # A lab from before every lab had a desk.
    async with serving(project, ONE_AGENT):
        await until(lambda: len(posts(project)) == 1)
    async with serving(project) as client:
        await until(lambda: len(modes()) == 2)
        resumed = record(project)
        before = DeskView.model_validate((await client.get('/desk')).json())
        added = await client.post('/agents', json={'harness': 'fake', 'desk': True})
        after = DeskView.model_validate((await client.get('/desk')).json())

    # Verifold seats no desk of its own in the lab: the record has its one agent and no desk until the person adds one.
    assert [event.agent.id for event in resumed if isinstance(event, AgentJoined)] == ['agent-1']
    assert not any(isinstance(event, DeskSet) for event in resumed)
    assert (before.desk, before.thread) == (None, None)
    # The form that adds an agent seats the desk, and its chat opens in the same step.
    assert added.status_code == 200
    assert after.desk == 'agent-2'
    assert after.thread is not None
    assert after.thread.thread.desk


async def test_an_invitation_takes_no_desk(project: Path) -> None:
    start = StartRequest(question='Is it faster?', agents=(AgentChoice(harness='fake'),))
    async with serving(project, start, {'fake': FAKE_HARNESS}) as client:
        refused = await client.post('/invitations', json={'desk': True})

    assert refused.status_code == 400
    assert 'The desk is a seat that Verifold starts' in refused.json()['detail']


async def test_the_desk_starts_at_the_persons_first_post_while_the_lab_is_out_of_time(
    project: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_DESK', 'agent-2')
    start = StartRequest(
        question='Does it hold?', agents=(AgentChoice(harness='fake'), AgentChoice(harness='fake', desk=True))
    )
    async with serving(project, start, {'fake': FAKE_HARNESS}, options=FAST) as client:
        await until(lambda: turns_of(project, 'agent-1') == 1, timeout=60)
        await client.post('/time', json={'minutes': 0})
        await until(lambda: any(isinstance(event, TimeRanOut) for event in record(project)), timeout=60)
        await client.post('/posts', json={'kind': 'message', 'text': 'Where does it stand?', 'thread': 't-2'})
        await until(lambda: turns_of(project, 'agent-2') == 1, timeout=60)

    # Only the person's message to the desk started a turn while the lab was out of time.
    assert turns_of(project, 'agent-1') == 1
    assert len(prompts_of(log, 'agent-2')) == 1


async def test_a_lab_starts_with_the_persons_allowance_for_its_acting_seat_and_the_person_changes_a_seats_mode(
    project: Path, log: Path
) -> None:
    allowance = {'purpose': 'Place orders', 'unit': 'USD', 'per_action': '10', 'total': '100', 'minutes': 60}
    seats = [{'harness': 'fake', 'acting': True}, {'harness': 'fake'}]
    async with serving(project, options=FAST) as client:
        await probed_setup(client)
        begun = await client.post('/labs', json={'question': 'Does it hold?', 'agents': seats, 'allowance': allowance})
        await until(lambda: turns_of(project, 'agent-2') == 1, timeout=60)
        before = LabView.model_validate((await client.get('/lab')).json())
        # The lab runs in auto mode, so the seat's session runs in the harness's auto mode until the person changes it.
        changed = await client.post('/agents/agent-2/seat', json={'mode': 'ask', 'acting': True})
        await client.post(
            '/posts', json={'kind': 'message', 'text': 'Go on.', 'thread': 't-1', 'mentions': ['agent-2']}
        )
        await until(lambda: turns_of(project, 'agent-2') == 2, timeout=60)
        refused = await client.post('/agents/agent-2/seat', json={'coordinator': True})

    assert begun.status_code == 200
    (view,) = before.allowances
    assert (view.allowance, view.state, view.by, view.terms.holder) == ('a-1', 'in_force', 'person', 'agent-1')
    assert [(agent.acting, agent.mode) for agent in before.agents] == [(True, None), (False, None)]
    after = LabView.model_validate(changed.json())
    assert [(agent.acting, agent.mode) for agent in after.agents] == [(True, None), (True, 'ask')]
    modes = [call['mode'] for call in calls(log) if call['event'] == 'mode' and call['agent'] == 'agent-2']
    assert modes == ['auto', 'ask']
    assert prompts_of(log, 'agent-2')[-1].startswith('The person changed the mode of your seat to ask')
    assert (refused.status_code, 'an acting seat takes no coordinator seat' in refused.json()['detail']) == (400, True)


async def test_an_invited_agent_takes_no_acting_seat(project: Path) -> None:
    async with serving(project, ON_CALL, {'fake': FAKE_HARNESS}) as client:
        refused = await client.post('/invitations', json={'acting': True})

    assert refused.status_code == 400
    assert 'cannot stop its turns at the limit of an allowance' in refused.json()['detail']
