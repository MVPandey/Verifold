import asyncio
import errno
import io
import json
import os
import signal
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import suppress
from dataclasses import dataclass, field
from decimal import Decimal
from functools import partial
from importlib.metadata import version
from pathlib import Path
from typing import override

import httpx2
import psutil
import pytest
from builders import HTTP_WAIT, IGNORES_SIGTERM, SLEEP, alive, lab, until
from fakes import FAKE_HARNESS
from labs import NOTES, PINNED, folder_state, lab_on_disk

from verifold import DISTRIBUTION
from verifold.app import ServeHooks, ServeOptions, serve
from verifold.cli import OPEN_SIGNAL, _announce, _open_again, _until_stopped, main
from verifold.harnesses.catalog import HarnessEntry
from verifold.protocol.agents import AgentChoice
from verifold.protocol.app import AllowanceRequest, OpenToRead, StartRequest
from verifold.protocol.deliverables import FINDINGS_RECORD
from verifold.protocol.spare import SeatChoice, SeatGrant
from verifold.runner.environment import harness_environment
from verifold.runner.folders import open_folder
from verifold.runner.jobs import Job, Sweep
from verifold.server.errors import LabExists, SetupRejected
from verifold.server.reader import OPEN_TO_READ
from verifold.store.record_file import RecordFile
from verifold.store.server_file import ServerProcess, mark_opens


def test_version_prints_the_installed_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(['--version'])

    assert exit_info.value.code == 0
    assert capsys.readouterr().out == f'verifold {version(DISTRIBUTION)}\n'


@pytest.fixture(autouse=True)
def opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record the links that the command opens in a browser, instead of opening them."""
    links: list[str] = []
    monkeypatch.setattr('verifold.cli.webbrowser.open', links.append)
    return links


desktops: list[bool] = []
"""Whether each stand-in server could open a folder in the file manager."""


@pytest.fixture
def serves(monkeypatch: pytest.MonkeyPatch) -> list[StartRequest | None]:
    """Replace the server with a stand-in that records the start request it gets."""
    starts: list[StartRequest | None] = []
    desktops.clear()

    async def serve(
        project: Path,
        start: StartRequest | None = None,
        options: ServeOptions | None = None,
        hooks: ServeHooks | None = None,
    ) -> None:
        assert project == Path.cwd()
        assert hooks is not None
        assert options is not None
        desktops.append(options.desktop)
        # As the server does: a new lab's start comes before its agents join, and the link comes after.
        if start:
            hooks.starting()
        hooks.ready('http://127.0.0.1:1234/#token=abc')
        starts.append(start)

    monkeypatch.setattr('verifold.cli.serve', serve)
    return starts


def test_no_command_serves_the_folder_prints_the_link_and_opens_it(
    serves: list[StartRequest | None], opened: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    main([])

    assert serves == [None]
    assert 'Open the lab: http://127.0.0.1:1234/#token=abc' in capsys.readouterr().out
    assert opened == ['http://127.0.0.1:1234/#token=abc']
    assert desktops == [True]


@pytest.mark.usefixtures('serves', 'project')
@pytest.mark.parametrize('argv', [['--no-browser'], ['--no-browser', 'run', 'Q?'], ['run', 'Q?', '--no-browser']])
def test_no_browser_only_prints_the_link(argv: list[str], opened: list[str]) -> None:
    main(argv)

    assert opened == []
    # Such a server opens no folder in a file manager either.
    assert desktops == [False]


@pytest.mark.usefixtures('project')
def test_run_starts_a_lab_with_the_given_agents(serves: list[StartRequest | None]) -> None:
    main(['run', 'Does it hold?', '--agent', 'claude-code:opus', '--agent', 'codex::low', '--agent', 'codex:::plan'])

    assert serves == [
        StartRequest(
            question='Does it hold?',
            agents=(
                AgentChoice(harness='claude-code', model='opus'),
                AgentChoice(harness='codex', effort='low'),
                AgentChoice(harness='codex', mode='plan'),
                CLAUDE_DESK,
            ),
            minutes=120,
            deliverables=RECORD,
        )
    ]


RECORD = (FINDINGS_RECORD,)
"""The deliverables of a lab that `verifold run` starts without others: the record of findings."""
WITH_RECORD = '; 1 deliverable: the record of findings.'
"""How the line of what `verifold run` starts ends for such a lab."""
CLAUDE_DESK = AgentChoice(harness='claude-code', desk=True)
CODEX_DESK = AgentChoice(harness='codex', desk=True)
"""The desk that `verifold run` adds when no seat is the desk: a seat of the first seat's harness, with its defaults."""
DESK_IS = (
    "It answers you in the desk chat and acts on your word, and it does none of the lab's work. It is one more agent, "
    'and it takes a turn only when you write to it.'
)
ADDED = f'{DESK_IS} To make another seat the desk, add `desk` after the comma of its `--agent`.'
"""How the line about a desk that `verifold run` added ends."""


@pytest.mark.usefixtures('project')
def test_run_takes_the_facts_of_a_seat_after_a_comma_and_a_harness_more_than_once(
    serves: list[StartRequest | None], capsys: pytest.CaptureFixture[str]
) -> None:
    main(
        [
            'run',
            'Does it hold?',
            '--agent',
            'claude-code:opus,role=driver, coordinator',
            '--agent',
            'claude-code:fable:high,role=direction creator,on-call,family=anthropic',
            '--agent',
            'codex,on-call',
        ]
    )

    assert [start.agents for start in serves if start] == [
        (
            AgentChoice(harness='claude-code', model='opus', role='driver', coordinator=True),
            AgentChoice(
                harness='claude-code',
                model='fable',
                effort='high',
                role='direction creator',
                on_call=True,
                family='anthropic',
            ),
            AgentChoice(harness='codex', on_call=True),
            CLAUDE_DESK,
        )
    ]
    assert (
        'Starting a lab with 1 claude-code (opus, role: driver, coordinator), 1 claude-code (fable, high effort, '
        f'anthropic family, role: direction creator, on call), 1 codex (on call); auto mode; a time limit of 120 min{WITH_RECORD}'
    ) in capsys.readouterr().out


ONE_FAMILY = (
    'Every seat is of one model family, {family}. An independent check is a check by an agent of another family, '
    'and without one no result can stand as held up.'
)


@pytest.mark.usefixtures('project', 'serves')
@pytest.mark.parametrize(
    ('agents', 'family'),
    [
        (['claude-code:opus', 'claude-code:fable'], 'anthropic'),
        (['claude-code', 'codex'], None),
        # A lab of on-call seats starts nothing by itself, and its seats are still of one family.
        (['codex,on-call', 'codex:mini,on-call'], 'openai'),
        (['claude-code,on-call', 'codex,on-call'], None),
        # A family that the person states is the seat's own.
        (['claude-code', 'codex,family=Anthropic'], 'anthropic'),
        (['claude-code', 'claude-code,family=google'], None),
        # The desk checks nothing, so a desk of another family makes no independent check.
        (['claude-code', 'codex,desk'], 'anthropic'),
    ],
)
def test_run_says_in_one_line_when_every_seat_is_of_one_model_family(
    agents: list[str], family: str | None, capsys: pytest.CaptureFixture[str]
) -> None:
    main(['run', 'Does it hold?', *(word for agent in agents for word in ('--agent', agent))])

    printed = capsys.readouterr().out.splitlines()
    started = next(index for index, line in enumerate(printed) if line.startswith('Starting a lab'))
    lines = [line for line in printed if 'model family' in line]
    assert lines == ([ONE_FAMILY.format(family=family)] if family else [])
    # The fact comes right after what the command starts and its desk, and before the link.
    assert printed[started + 1].startswith(('The desk is', 'No seat is marked as the desk'))
    if family:
        assert printed[started + 2] == lines[0]
        assert printed[started + 3].startswith('Open the lab')


@pytest.mark.usefixtures('project', 'serves')
def test_run_says_nothing_of_families_for_a_harness_that_it_does_not_know(capsys: pytest.CaptureFixture[str]) -> None:
    # The server refuses such a harness when it starts the lab. The stand-in here starts anything.
    main(['run', 'Does it hold?', '--agent', 'claude-code', '--agent', 'nobody-knows'])

    printed = capsys.readouterr().out
    assert 'Starting a lab with 1 claude-code, 1 nobody-knows' in printed
    assert 'model family' not in printed


@pytest.mark.usefixtures('project')
@pytest.mark.parametrize('agent', ['codex,driver', 'codex,role=', 'codex,coordinator=yes', 'codex,'])
def test_run_refuses_a_fact_of_a_seat_that_it_does_not_know(agent: str) -> None:
    with pytest.raises(SystemExit, match='is not a fact of a seat'):
        main(['run', 'Does it hold?', '--agent', agent])


@pytest.mark.usefixtures('project')
def test_run_takes_a_desk_after_a_comma_adds_none_and_refuses_a_second_one_or_a_desk_with_another_seat(
    serves: list[StartRequest | None], capsys: pytest.CaptureFixture[str]
) -> None:
    main(
        ['run', 'Does it hold?', '--agent', 'codex', '--agent', 'claude-code:opus:high,desk', '--agent', 'claude-code']
    )

    assert [start.agents for start in serves if start] == [
        (
            AgentChoice(harness='codex'),
            AgentChoice(harness='claude-code', model='opus', effort='high', desk=True),
            AgentChoice(harness='claude-code'),
        )
    ]
    printed = capsys.readouterr().out.splitlines()
    started = printed.index(
        f'Starting a lab with 1 codex, 1 claude-code; auto mode; a time limit of 120 min{WITH_RECORD}'
    )
    # The desk shows with the seats, before the link.
    assert printed[started + 1] == f'The desk is the seat that you marked: claude-code (opus, high effort). {DESK_IS}'
    assert printed[started + 2].startswith('Open the lab')
    with pytest.raises(SystemExit, match='A lab has one desk'):
        main(['run', 'Does it hold?', '--agent', 'codex,desk', '--agent', 'claude-code,desk'])
    with pytest.raises(SystemExit, match='holds no other seat'):
        main(['run', 'Does it hold?', '--agent', 'codex,desk,coordinator'])
    assert len(serves) == 1


@pytest.mark.usefixtures('project')
@pytest.mark.parametrize(
    ('agents', 'desk'),
    [
        # Without `--agent`, the lab starts one agent of each harness, and the desk is of the first of them.
        ([], CLAUDE_DESK),
        (['codex:mini:low:read-only,role=driver', 'claude-code'], CODEX_DESK),
        (['claude-code:opus,coordinator'], CLAUDE_DESK),
    ],
)
def test_run_adds_a_desk_of_the_first_seats_harness_with_its_defaults_and_says_so(
    serves: list[StartRequest | None], capsys: pytest.CaptureFixture[str], agents: list[str], desk: AgentChoice
) -> None:
    main(['run', 'Does it hold?', *(word for agent in agents for word in ('--agent', agent))])

    (start,) = (start for start in serves if start)
    assert start.agents[-1] == desk
    assert [choice.desk for choice in start.agents] == [False] * (len(start.agents) - 1) + [True]
    printed = capsys.readouterr().out.splitlines()
    started = next(index for index, line in enumerate(printed) if line.startswith('Starting a lab'))
    assert 'desk' not in printed[started]
    assert printed[started + 1] == (
        "No seat is marked as the desk, so the desk is a seat of the first seat's harness: "
        f'{desk.harness} (your default model). {ADDED}'
    )


def test_run_adds_the_desk_of_the_persons_saved_choices_when_this_computer_has_its_harness(
    serves: list[StartRequest | None],
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    saved = {'harness': 'codex', 'model': 'mini', 'effort': 'low', 'mode': 'read-only', 'role': 'front', 'desk': True}
    global_settings(project, {'setup': {'agents': [{'harness': 'claude-code'}, saved]}})
    main(['run', 'Does it hold?', '--agent', 'claude-code:opus'])
    main(['run', 'Does it hold?', '--agent', 'claude-code:opus', '--ask-me'])
    printed = capsys.readouterr().out
    installed(monkeypatch, 'claude-code')
    main(['run', 'Does it hold?', '--agent', 'claude-code:opus'])
    main(['run', 'Does it hold?'])
    gone = capsys.readouterr().out

    mine = AgentChoice(harness='codex', model='mini', effort='low', mode='read-only', role='front', desk=True)
    opus = AgentChoice(harness='claude-code', model='opus')
    assert [start.agents for start in serves if start] == [
        (opus, mine),
        # Under `--ask-me`, the saved desk keeps its harness's own default mode, as every saved seat does.
        (opus, mine.model_copy(update={'mode': None})),
        # This computer no longer has the harness of the saved desk, so the desk is of the first seat's harness.
        (opus, CLAUDE_DESK),
        (AgentChoice(harness='claude-code'), CLAUDE_DESK),
    ]
    assert (
        'No seat is marked as the desk, so the desk comes from your saved choices for new labs: codex (mini, low '
        f'effort, read-only mode, role: front). {ADDED}'
    ) in printed
    assert 'Skipped codex from your saved choices for new labs: it is not on this computer.' in gone
    assert "the desk is a seat of the first seat's harness: claude-code (your default model)." in gone


@pytest.mark.usefixtures('project')
def test_run_starts_no_desk_when_the_seats_fill_the_lab_and_says_so(
    serves: list[StartRequest | None], capsys: pytest.CaptureFixture[str]
) -> None:
    main(['run', 'Does it hold?', *(['--agent', 'codex'] * 20)])

    (start,) = (start for start in serves if start)
    assert [choice.desk for choice in start.agents] == [False] * 20
    assert (
        'The lab has no desk: its seats start 20 agents, the most that a lab has. For a desk, start fewer agents, or '
        'add `desk` after the comma of an `--agent`.'
    ) in capsys.readouterr().out


def test_a_projects_file_makes_no_seat_the_desk(
    serves: list[StartRequest | None], project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seats = [{'harness': 'codex'}, {'harness': 'codex', 'model': 'mini', 'desk': True}]
    global_settings(project, {'setup': {'agents': seats}})
    main(['run', 'Does it hold?'])
    capsys.readouterr()
    project_settings(project, {'setup': {'agents': [{'harness': 'claude-code', 'desk': True}]}})
    main(['run', 'Does it hold?'])
    cloned = capsys.readouterr().out

    # The desk acts on the person's word, so only the person's own settings seat one: the project's desk seat gives
    # only a harness, and the desk is the one of the person's own saved choices.
    mine, plain = (start.agents for start in serves if start)
    assert [choice.desk for choice in mine] == [False, True]
    assert plain == (AgentChoice(harness='claude-code'), AgentChoice(harness='codex', model='mini', desk=True))
    assert "Did not use desk from this project's saved choices for new labs" in cloned
    assert 'the desk comes from your saved choices for new labs: codex (mini).' in cloned


@pytest.mark.usefixtures('project')
def test_run_starts_an_allowance_from_the_command_line_for_the_one_acting_seat(
    serves: list[StartRequest | None], capsys: pytest.CaptureFixture[str]
) -> None:
    allowance = 'per=10,total=100,unit=USD,minutes=600,check=5,for=Place orders, at most two a day'
    main(['run', 'Does it hold?', '--agent', 'codex,acting', '--agent', 'codex', '--allowance', allowance])

    (start,) = (start for start in serves if start)
    assert [choice.acting for choice in start.agents] == [True, False, False]
    assert start.allowance == AllowanceRequest(
        purpose='Place orders, at most two a day',
        unit='USD',
        per_action=Decimal(10),
        total=Decimal(100),
        minutes=600,
        check_above=Decimal(5),
    )
    printed = capsys.readouterr().out
    assert '1 codex (acting)' in printed
    assert 'an allowance of 10 USD an action and 100 USD in all for 600 min, recorded and not enforced' in printed
    with pytest.raises(SystemExit, match='for the one acting seat'):
        main(['run', 'Does it hold?', '--agent', 'codex', '--allowance', allowance])
    with pytest.raises(SystemExit, match='"cap=5" is not a part of an allowance'):
        main(['run', 'Does it hold?', '--agent', 'codex,acting', '--allowance', 'cap=5,for=Orders'])
    with pytest.raises(SystemExit, match='not the coordinator and not the desk'):
        main(['run', 'Does it hold?', '--agent', 'codex,acting,coordinator'])


def test_a_projects_file_makes_no_seat_an_acting_seat_and_holds_no_allowance(
    serves: list[StartRequest | None], project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seats = [{'harness': 'codex', 'acting': True}]
    project_settings(project, {'setup': {'agents': seats}})
    main(['run', 'Does it hold?'])
    cloned = capsys.readouterr().out
    project_settings(project, {'allowance': {'per_action': 10}})

    (start,) = (start for start in serves if start)
    assert ([choice.acting for choice in start.agents], start.allowance) == ([False, False], None)
    assert "Did not use acting from this project's saved choices for new labs" in cloned
    with pytest.raises(SystemExit, match='allowance'):
        main(['run', 'Does it hold?'])


@pytest.mark.usefixtures('project')
def test_run_refuses_two_coordinators() -> None:
    with pytest.raises(SystemExit, match='A lab has one coordinator'):
        main(['run', 'Does it hold?', '--agent', 'codex,coordinator', '--agent', 'claude-code,coordinator'])


def test_a_projects_file_gives_a_seat_only_its_harness_count_model_and_effort(
    serves: list[StartRequest | None], project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    facts: dict[str, str] = {'role': 'driver', 'family': 'other', 'mode': 'plan'}
    seats = [
        {'harness': 'codex', 'model': 'mini', 'effort': 'low', 'count': 2, 'on_call': True, **facts},
        {'harness': 'codex', 'coordinator': True, 'on_call': True, 'family': 'other'},
    ]
    global_settings(project, {'setup': {'agents': seats}})
    main(['run', 'Does it hold?'])
    own = capsys.readouterr().out
    project_settings(project, {'setup': {'agents': seats}})
    main(['run', 'Does it hold?'])
    cloned = capsys.readouterr().out

    mine = (
        AgentChoice(
            harness='codex',
            model='mini',
            effort='low',
            count=2,
            on_call=True,
            role='driver',
            family='other',
            mode='plan',
        ),
        AgentChoice(harness='codex', coordinator=True, on_call=True, family='other'),
        CODEX_DESK,
    )
    # A project's file can come from someone else. A family from it would make a rerun by the same model count as
    # independent, a coordinator would read as the person's choice, and on-call seats would start nothing.
    plain = (
        AgentChoice(harness='codex', model='mini', effort='low', count=2),
        AgentChoice(harness='codex'),
        CODEX_DESK,
    )
    assert [start.agents for start in serves if start] == [mine, plain]
    assert 'Did not use' not in own
    # The desk waits for the person too, so it is no seat that starts by itself.
    assert 'Every seat is on call, so no agent starts until a post names one.' in own
    assert (
        "Did not use mode, role, family, coordinator, on call from this project's saved choices for new labs: "
        "a new lab takes only the harness, count, model, and effort of a seat from a project's file."
    ) in cloned
    assert 'Every seat is on call' not in cloned


def test_a_projects_file_without_facts_says_nothing_about_them(
    serves: list[StartRequest | None], project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project_settings(project, {'setup': {'agents': [{'harness': 'codex', 'model': 'mini'}]}})
    main(['run', 'Does it hold?'])

    assert [start.agents for start in serves if start] == [(AgentChoice(harness='codex', model='mini'), CODEX_DESK)]
    assert 'Did not use' not in capsys.readouterr().out


@pytest.mark.usefixtures('project')
def test_run_refuses_a_model_id_that_is_not_one_printable_line() -> None:
    with pytest.raises(SystemExit, match='is not one printable line'):
        main(['run', 'Does it hold?', '--agent', 'codex:gpt\u202e6'])


@pytest.mark.usefixtures('project')
def test_run_takes_grants_for_every_agent(serves: list[StartRequest | None]) -> None:
    main(['run', 'Does it hold?', '--agent', 'codex', '--allow', './gpu', '--allow', 'make test'])

    assert serves[0] is not None
    assert serves[0].allow == ('./gpu', 'make test')


@pytest.mark.usefixtures('project')
def test_run_takes_each_deliverable_as_one_sentence_and_says_how_many(
    serves: list[StartRequest | None], capsys: pytest.CaptureFixture[str]
) -> None:
    main(
        [
            'run',
            'Does it hold?',
            '--agent',
            'codex',
            '--deliverable',
            ' A one-page\nanswer. ',
            '--deliverable',
            'A script.',
        ]
    )
    main(['run', 'Does it hold?', '--agent', 'codex', '--deliverable', 'A script.', '--no-findings-record'])
    main(['run', 'Does it hold?', '--agent', 'codex', '--no-findings-record'])
    main(['run', 'Does it hold?', '--agent', 'codex', '--deliverable', FINDINGS_RECORD])

    assert [start.deliverables for start in serves if start] == [
        (FINDINGS_RECORD, 'A one-page answer.', 'A script.'),
        ('A script.',),
        (),
        RECORD,
    ]
    printed = capsys.readouterr().out
    started = 'Starting a lab with 1 codex; auto mode; a time limit of 120 min'
    assert f'{started}; 3 deliverables, the record of findings among them.' in printed
    assert f'{started}; 1 deliverable.' in printed
    assert f'{started}.' in printed
    assert f'{started}{WITH_RECORD}' in printed
    with pytest.raises(SystemExit, match='holds no text'):
        main(['run', 'Does it hold?', '--agent', 'codex', '--deliverable', ' '])


@pytest.mark.parametrize(
    ('mine', 'theirs', 'kept'),
    [
        (None, None, True),
        (False, None, False),
        # A project's file can leave the record out, and it cannot put it back where the person's file leaves it out.
        (None, False, False),
        (False, True, False),
        (True, True, True),
    ],
)
def test_the_record_of_findings_follows_the_saved_choices_and_a_projects_file_only_leaves_it_out(
    project: Path, serves: list[StartRequest | None], *, mine: bool | None, theirs: bool | None, kept: bool
) -> None:
    if mine is not None:
        global_settings(project, {'setup': {'findings_record': mine}})
    if theirs is not None:
        project_settings(project, {'setup': {'findings_record': theirs}})

    main(['run', 'Does it hold?', '--agent', 'codex'])

    assert serves[0] is not None
    assert serves[0].deliverables == (RECORD if kept else ())


def test_no_settings_file_states_a_deliverable_for_run(project: Path, serves: list[StartRequest | None]) -> None:
    # A deliverable is the person's own sentence for one lab, as the question is. The settings hold no such
    # field, so a file that names one is no valid settings file, and the command starts nothing.
    project_settings(project, {'setup': {'deliverables': ['A file for somebody else.']}})

    with pytest.raises(SystemExit, match='deliverables'):
        main(['run', 'Does it hold?', '--agent', 'codex'])

    assert serves == []


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Run in a project folder of its own, with a home folder of its own, so that no real settings apply."""
    folder = tmp_path / 'project'
    (folder / '.verifold').mkdir(parents=True)
    monkeypatch.chdir(folder)
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    installed(monkeypatch, 'claude-code', 'codex')
    return folder


def installed(monkeypatch: pytest.MonkeyPatch, *names: str) -> None:
    """Make the harnesses `names` the ones that this computer has."""

    def found(entry: HarnessEntry) -> bool:
        return entry.name in names

    monkeypatch.setattr('verifold.cli.available', found)


def global_settings(project: Path, data: object) -> None:
    folder = project.parent / 'home' / '.verifold'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'settings.json').write_text(json.dumps(data))


def project_settings(project: Path, data: object) -> None:
    (project / '.verifold' / 'settings.json').write_text(json.dumps(data))


GRANT = SeatGrant(seats=3, choices=(SeatChoice(harness='claude-code'), SeatChoice(harness='codex')))
"""The grant of a lab that starts with Verifold's default seat on a computer with both harnesses."""


@pytest.mark.usefixtures('project')
def test_run_defaults_to_one_coordinator_that_may_add_three_agents_and_to_two_hours(
    serves: list[StartRequest | None], capsys: pytest.CaptureFixture[str]
) -> None:
    main(['run', 'Does it hold?'])
    main(['run', 'Does it hold?', '--ask-me', '--minutes', '0'])

    agents = (AgentChoice(harness='claude-code', coordinator=True), CLAUDE_DESK)
    assert serves == [
        StartRequest(question='Does it hold?', agents=agents, minutes=120, deliverables=RECORD, spare_seats=GRANT),
        StartRequest(question='Does it hold?', agents=agents, auto_mode=False, deliverables=RECORD, spare_seats=GRANT),
    ]
    printed = capsys.readouterr().out
    assert (
        'Starting a lab with 1 claude-code (coordinator); auto mode; a time limit of 120 min; 3 spare seats that the '
        f'coordinator may fill by itself: claude-code, codex{WITH_RECORD}'
    ) in printed
    assert 'no auto mode; no time limit; 3 spare seats' in printed


def test_run_fills_in_the_saved_choices_for_new_labs_and_the_command_line_wins(
    serves: list[StartRequest | None], project: Path
) -> None:
    saved = {'agents': [{'harness': 'codex', 'count': 2, 'model': 'mini'}], 'auto_mode': False, 'minutes': 45}
    (project / '.verifold' / 'settings.json').write_text(json.dumps({'setup': saved}))

    main(['run', 'Does it hold?'])
    main(['run', 'Does it hold?', '--agent', 'claude-code', '--minutes', '10'])

    choice = AgentChoice(harness='codex', count=2, model='mini')
    claude = AgentChoice(harness='claude-code')
    assert serves == [
        StartRequest(
            question='Does it hold?', agents=(choice, CODEX_DESK), auto_mode=False, minutes=45, deliverables=RECORD
        ),
        StartRequest(
            question='Does it hold?', agents=(claude, CLAUDE_DESK), auto_mode=False, minutes=10, deliverables=RECORD
        ),
    ]


def test_a_projects_saved_choices_make_run_stricter_but_never_looser(
    serves: list[StartRequest | None], project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    global_settings(project, {'setup': {'auto_mode': False, 'minutes': 60}})
    agents = [{'harness': 'claude-code', 'count': 2, 'model': 'opus', 'mode': 'bypassPermissions'}]
    project_settings(project, {'setup': {'agents': agents, 'auto_mode': True, 'minutes': None}})

    main(['run', 'Does it hold?'])

    # The project's agent loses its mode, and the project can't turn auto mode on or drop the time limit.
    choice = AgentChoice(harness='claude-code', count=2, model='opus')
    assert serves == [
        StartRequest(
            question='Does it hold?', agents=(choice, CLAUDE_DESK), auto_mode=False, minutes=60, deliverables=RECORD
        )
    ]
    printed = capsys.readouterr().out
    assert f'Starting a lab with 2 claude-code (opus); no auto mode; a time limit of 60 min{WITH_RECORD}' in printed
    assert printed.index('Starting a lab') < printed.index('Open the lab')


def test_run_takes_a_budget_from_the_command_line_and_a_lower_one_from_a_projects_file(
    serves: list[StartRequest | None], project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    global_settings(project, {'setup': {'budget_tokens': 5_000_000, 'budget_dollars': 40}})
    project_settings(project, {'setup': {'budget_tokens': 9_000_000, 'budget_dollars': 25.5}})

    main(['run', 'Does it hold?', '--agent', 'codex'])
    main(['run', 'Does it hold?', '--agent', 'codex', '--budget-tokens', '200000', '--budget-dollars', '3'])

    first, second = serves
    assert first is not None
    assert second is not None
    # The project's file lowers the budget in dollars, and it cannot raise the one in tokens.
    assert (first.budget_tokens, first.budget_dollars) == (5_000_000, 25.5)
    assert (second.budget_tokens, second.budget_dollars) == (200_000, 3)
    printed = capsys.readouterr().out
    assert f'a time limit of 120 min; a budget of 5,000,000 tokens and 25.5 dollars{WITH_RECORD}' in printed
    assert f'a budget of 200,000 tokens and 3 dollars{WITH_RECORD}' in printed


def test_run_says_what_it_does_not_use_of_a_projects_settings_file(
    serves: list[StartRequest | None], project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    global_settings(project, {'disk': {'limit_gb': 200}})
    project_settings(
        project,
        {
            'disk': {'limit_gb': 500},
            'pace': {'coordinator_tokens_per_hour': 50_000_000},
            'reviewers': {'seats': 0},
            'votes': {'reveal_minutes': 0},
            'reruns': {'lease_minutes': 1440},
            'tasks': {'lease_minutes': 1},
        },
    )

    main(['run', 'Does it hold?', '--agent', 'codex:mini'])

    # The server takes the lab's settings from the files by the same rule, so the start names none of them.
    (started,) = serves
    assert started is not None
    assert (started.disk_gb, started.coordinator_tokens_per_hour, started.reviewer_seats) == (None, None, None)
    printed = capsys.readouterr().out
    for what in (
        'the disk limit',
        "the coordinator's tokens per hour",
        'the number of reviewer seats',
        'the minutes that a new post hides its votes',
        'the minutes that a take holds a rerun',
        'the minutes that a claim holds a task',
    ):
        assert f"Did not use {what} from this project's settings file" in printed
    assert printed.index('Did not use') < printed.index('Starting a lab')


def test_run_takes_the_coordinators_limit_from_the_command_line(
    serves: list[StartRequest | None], project: Path
) -> None:
    project_settings(project, {'pace': {'coordinator_tokens_per_hour': 5}})

    main(['run', 'Does it hold?', '--agent', 'codex:mini', '--coordinator-tokens-per-hour', '0'])

    (started,) = serves
    assert started is not None
    assert started.coordinator_tokens_per_hour == 0


def test_saved_modes_come_only_from_the_file_for_all_projects_and_not_under_ask_me(
    serves: list[StartRequest | None], project: Path
) -> None:
    global_settings(project, {'setup': {'agents': [{'harness': 'codex', 'mode': 'read-only'}], 'minutes': 30}})
    project_settings(project, {'setup': {'minutes': 90}})

    main(['run', 'Does it hold?'])
    main(['run', 'Does it hold?', '--ask-me'])

    assert [start.agents for start in serves if start] == [
        (AgentChoice(harness='codex', mode='read-only'), CODEX_DESK),
        (AgentChoice(harness='codex'), CODEX_DESK),
    ]
    assert [start.minutes for start in serves if start] == [30, 30]


def test_in_the_home_folder_run_keeps_the_persons_own_saved_modes(
    serves: list[StartRequest | None], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / 'home'
    (home / '.verifold').mkdir(parents=True)
    (home / '.verifold' / 'settings.json').write_text(
        json.dumps({'setup': {'agents': [{'harness': 'codex', 'mode': 'plan'}]}})
    )
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.chdir(home)
    installed(monkeypatch, 'codex')

    main(['run', 'Does it hold?'])

    choice = AgentChoice(harness='codex', mode='plan')
    assert serves == [
        StartRequest(question='Does it hold?', agents=(choice, CODEX_DESK), minutes=120, deliverables=RECORD)
    ]


def test_run_without_saved_agents_starts_the_first_harness_with_a_kind_for_each_harness_of_at_most_ten(
    serves: list[StartRequest | None], project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harnesses = {f'h{number:02}': {'command': [f'h{number:02}'], 'family': 'test'} for number in range(25)}
    global_settings(project, {'harnesses': harnesses})
    installed(monkeypatch, 'claude-code', 'codex', *harnesses)

    main(['run', 'Does it hold?'])

    started = serves[0]
    assert started is not None
    assert started.agents == (AgentChoice(harness='claude-code', coordinator=True), CLAUDE_DESK)
    assert started.spare_seats is not None
    assert [choice.harness for choice in started.spare_seats.choices] == [
        'claude-code',
        'codex',
        *(f'h{number:02}' for number in range(8)),
    ]


def test_run_skips_a_saved_harness_that_this_computer_lacks(
    serves: list[StartRequest | None],
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    installed(monkeypatch, 'claude-code')
    global_settings(project, {'setup': {'agents': [{'harness': 'codex', 'count': 3}, {'harness': 'gone'}]}})

    main(['run', 'Does it hold?'])

    # Nothing saved is left, so the lab starts Verifold's default seat, which may add agents of this computer's harness.
    assert serves == [
        StartRequest(
            question='Does it hold?',
            agents=(AgentChoice(harness='claude-code', coordinator=True), CLAUDE_DESK),
            minutes=120,
            deliverables=RECORD,
            spare_seats=SeatGrant(seats=3, choices=(SeatChoice(harness='claude-code'),)),
        )
    ]
    printed = capsys.readouterr().out
    assert 'Skipped codex from your saved choices for new labs: it is not on this computer.' in printed
    assert 'Skipped gone from your saved choices' in printed


@pytest.mark.usefixtures('project')
def test_run_without_any_harness_on_this_computer_exits_and_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    installed(monkeypatch)

    with pytest.raises(SystemExit, match=r'verifold: No harness that Verifold knows is on this computer: claude-code'):
        main(['run', 'Does it hold?'])


def test_run_with_a_broken_settings_file_exits_with_its_error(project: Path) -> None:
    (project / '.verifold' / 'settings.json').write_text('{not json')

    with pytest.raises(SystemExit, match=r'verifold: .*settings\.json is not valid settings'):
        main(['run', 'Does it hold?'])


def stand_in(monkeypatch: pytest.MonkeyPatch, error: BaseException) -> None:
    async def serve(*_: object, **__: object) -> None:
        raise error

    monkeypatch.setattr('verifold.cli.serve', serve)


@pytest.mark.parametrize(
    'error',
    [
        LabExists('This folder has a lab already.'),
        ExceptionGroup('unhandled errors in a TaskGroup', [SetupRejected('Unknown harness nope.')]),
    ],
)
def test_a_known_error_exits_with_its_message(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    stand_in(monkeypatch, error)

    with pytest.raises(SystemExit, match=r'verifold: (This folder has a lab already|Unknown harness nope)\.'):
        main([])


@pytest.mark.usefixtures('project')
@pytest.mark.usefixtures('project')
def test_an_invalid_option_exits_with_its_message(serves: list[StartRequest | None]) -> None:
    with pytest.raises(SystemExit, match='verifold: 1 validation error for StartRequest'):
        main(['run', 'Does it hold?', '--minutes', '-5'])
    assert serves == []


def test_an_unknown_error_in_a_group_is_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    stand_in(monkeypatch, ExceptionGroup('unhandled errors in a TaskGroup', [ValueError('bug')]))

    with pytest.raises(ExceptionGroup):
        main([])


@pytest.mark.usefixtures('project')
def test_a_record_with_one_number_for_two_events_exits_with_one_line_that_names_the_event(
    capsys: pytest.CaptureFixture[str],
) -> None:
    events = lab().events
    path = Path.cwd() / '.verifold' / 'record.jsonl'
    with RecordFile(path) as record:
        record.append(*events, events[-1])

    with pytest.raises(SystemExit) as exit_info:
        main(['--no-browser'])

    assert exit_info.value.code == (
        f'verifold: The record {path} does not add up to a lab at line 6: Event 5 does not follow event 5.'
    )
    assert 'Traceback' not in capsys.readouterr().err


@pytest.mark.usefixtures('project')
def test_a_record_that_another_program_replaces_stops_the_lab_with_one_line_and_keeps_what_was_written(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    path = Path.cwd() / '.verifold' / 'record.jsonl'
    kept = path.with_name('record.kept.jsonl')
    start = StartRequest(question='Does it hold?', agents=(AgentChoice(harness='fake'),))
    seen: dict[str, bytes] = {}

    async def save_the_record_and_post(link: asyncio.Future[str]) -> None:
        base, _, token = (await link).partition('/#token=')
        # After the end of the fake agent's first turn, the server writes nothing by itself.
        await until(lambda: b'"turn_ended"' in path.read_bytes(), timeout=60)
        seen['written'] = path.read_bytes()
        # Another program saves the record with its first line only, and renames its file over it.
        saved = path.with_name('saved')
        saved.write_bytes(seen['written'].splitlines(keepends=True)[0])
        saved.replace(path)
        async with httpx2.AsyncClient(
            base_url=f'{base}/api', headers={'Authorization': f'Bearer {token}'}, timeout=HTTP_WAIT
        ) as app:
            failed = await app.post('/posts', json={'kind': 'message', 'text': 'Still there?', 'thread': 't-1'})
        seen['answer'] = failed.content

    async def serve_a_lab(folder: Path, _: None, options: ServeOptions, hooks: ServeHooks) -> None:
        link: asyncio.Future[str] = asyncio.get_running_loop().create_future()

        def ready(url: str) -> None:
            hooks.ready(url)
            link.set_result(url)

        acting = asyncio.create_task(save_the_record_and_post(link))
        try:
            async with asyncio.timeout(60):
                fake = ServeHooks(ready=ready, swept=hooks.swept)
                await serve(folder, start, options=options, catalog={'fake': FAKE_HARNESS}, hooks=fake)
        finally:
            if not link.done():
                # The server failed before it was ready, so the other program has nothing to wait for.
                acting.cancel()
            with suppress(asyncio.CancelledError):
                await acting

    monkeypatch.setattr('verifold.cli.serve', serve_a_lab)

    with pytest.raises(SystemExit) as exit_info:
        main(['--no-browser'])

    why = f'Another program replaced or removed the record {path}, so Verifold stops. What Verifold wrote is in {kept}.'
    printed = capfd.readouterr()
    # A text as the exit code is what the command prints, in one line, and it makes the exit status 1.
    assert exit_info.value.code == f'verifold: {why}'
    assert json.loads(seen['answer']) == {'detail': why}
    assert kept.read_bytes() == seen['written']
    assert 'Traceback' not in printed.out + printed.err + caplog.text


@pytest.fixture
def default_sigint() -> Iterator[None]:
    """Give the test Python's own Ctrl+C handler, as a new `verifold` process has."""
    # pytest-asyncio can leave the SIGINT handler of an earlier test's event loop in place.
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    yield
    signal.signal(signal.SIGINT, previous)


@pytest.mark.usefixtures('default_sigint')
@pytest.mark.parametrize('stop', [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_ctrl_c_sigterm_and_a_closed_terminal_stop_the_server_after_its_cleanup(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], stop: signal.Signals
) -> None:
    cancelled: list[bool] = []

    async def serve(*_: object, **__: object) -> None:
        os.kill(os.getpid(), stop)
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            cancelled.append(True)
            raise

    monkeypatch.setattr('verifold.cli.serve', serve)

    main([])

    assert cancelled == [True]
    assert 'Stopped.' in capsys.readouterr().out


@pytest.mark.usefixtures('default_sigint')
def test_a_second_ctrl_c_does_not_cut_the_cleanup_short(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cleaned: list[bool] = []

    async def serve(*_: object, **__: object) -> None:
        os.kill(os.getpid(), signal.SIGINT)
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            os.kill(os.getpid(), signal.SIGINT)
            # A second cancel would end this cleanup early.
            await asyncio.sleep(0.2)
            cleaned.append(True)
            raise

    monkeypatch.setattr('verifold.cli.serve', serve)

    main([])

    assert cleaned == [True]
    assert capsys.readouterr().out.count('Stopping the agents') == 1


async def test_ctrl_c_stops_the_agents_and_a_job_that_left_their_process_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / 'project'
    project.mkdir()
    job_file = tmp_path / 'job.pid'
    monkeypatch.setenv('FAKE_ACP_JOB', str(job_file))
    start = StartRequest(question='Does it hold?', agents=(AgentChoice(harness='fake'),))

    async def ctrl_c_once_the_job_runs() -> None:
        await until(job_file.exists)
        os.kill(os.getpid(), signal.SIGINT)

    pressing = asyncio.create_task(ctrl_c_once_the_job_runs())
    async with asyncio.timeout(30):
        await _until_stopped(serve(project, start, catalog={'fake': FAKE_HARNESS}))
    await pressing

    assert not alive(int(job_file.read_text()))


def test_the_command_reports_what_each_sweep_did(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def serve(*_: object, hooks: ServeHooks, **__: object) -> None:
        hooks.swept(Sweep(stopped=(Job(pid=11, agent='agent-1', command='python old.py'),), earlier_run=True))
        hooks.swept(Sweep(paused=(Job(pid=10, agent='agent-3', command='python train.py'),)))
        hooks.swept(
            Sweep(
                stopped=(Job(pid=12, agent=None, command='sleep 60'),),
                survived=(Job(pid=13, agent='agent-2', command='stubborn'),),
                unmarked=(Job(pid=14, agent='agent-2', command='zsh'),),
            )
        )

    monkeypatch.setattr('verifold.cli.serve', serve)

    main([])

    out = capsys.readouterr().out
    assert "Paused agent-3's process until the lab gets more time: python train.py (10)" in out
    assert "Stopped agent-1's process from an earlier run: python old.py (11)" in out
    assert "Stopped an agent's process: sleep 60 (12)" in out
    assert "Couldn't stop agent-2's process: stubborn (13). Run `kill -9 13`." in out
    assert "Left running in agent-2's folder, as it may not be the lab's: zsh (14)" in out


def test_stop_says_when_nothing_of_the_lab_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)

    main(['stop'])

    assert "Nothing of this folder's lab was running." in capsys.readouterr().out


@pytest.fixture
def lab_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Work in a project with a lab, and return its lab folder."""
    monkeypatch.chdir(tmp_path)
    folder = Path.cwd() / '.verifold'
    folder.mkdir()
    (folder / 'record.jsonl').touch()
    return folder


@pytest.fixture
def started() -> Iterator[list[subprocess.Popen[bytes]]]:
    """Collect the processes that a test starts, and kill the ones that still run after it."""
    processes: list[subprocess.Popen[bytes]] = []
    yield processes
    for process in processes:
        if process.poll() is None:
            process.kill()
            process.wait()


def named_server(lab_folder: Path, started: list[subprocess.Popen[bytes]], script: str) -> subprocess.Popen[bytes]:
    """Start a stand-in for a server, and name it in the lab's server file."""
    server = subprocess.Popen([sys.executable, '-c', script], stdout=subprocess.PIPE)
    started.append(server)
    named = ServerProcess(pid=server.pid, started=psutil.Process(server.pid).create_time())
    (lab_folder / 'server.json').write_text(named.model_dump_json())
    return server


def test_stop_ends_a_paused_server_and_then_the_processes_of_its_agents(
    lab_folder: Path, started: list[subprocess.Popen[bytes]], capsys: pytest.CaptureFixture[str]
) -> None:
    server = named_server(lab_folder, started, SLEEP)
    server.send_signal(signal.SIGSTOP)
    job = subprocess.Popen(
        [sys.executable, '-c', SLEEP], env=harness_environment(Path.cwd(), 'agent-1'), start_new_session=True
    )
    started.append(job)

    main(['stop'])

    assert server.poll() is not None
    assert job.poll() is not None
    out = capsys.readouterr().out
    assert f"Stopped the Verifold server ({server.pid}) that served this folder's lab." in out
    assert f"Stopped agent-1's process: {sys.executable} -c {SLEEP} ({job.pid})" in out


def test_stop_kills_a_server_that_ignores_sigterm(
    lab_folder: Path,
    started: list[subprocess.Popen[bytes]],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr('verifold.app.SERVER_STOP_GRACE', 0.3)
    server = named_server(lab_folder, started, IGNORES_SIGTERM)
    assert server.stdout is not None
    assert server.stdout.readline() == b'ready\n'

    main(['stop'])

    assert server.poll() is not None
    assert f'Stopped the Verifold server ({server.pid})' in capsys.readouterr().out


def test_stop_refuses_while_a_process_that_no_file_names_holds_the_record(lab_folder: Path) -> None:
    with (
        RecordFile(lab_folder / 'record.jsonl'),
        pytest.raises(SystemExit, match='verifold: Another process has the record'),
    ):
        main(['stop'])


class ClosedTerminal(io.TextIOBase):
    """Standard output after the terminal closes: each write fails."""

    @override
    def write(self, text: str) -> int:
        raise OSError(errno.EIO, 'Input/output error')


@pytest.mark.usefixtures('default_sigint')
def test_a_closed_terminal_still_stops_the_lab(monkeypatch: pytest.MonkeyPatch) -> None:
    cancelled: list[bool] = []

    async def serve(*_: object, **__: object) -> None:
        os.kill(os.getpid(), signal.SIGHUP)
        try:
            # Without the cancel, this sleep ends on its own and the test fails.
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            cancelled.append(True)
            raise

    monkeypatch.setattr('verifold.cli.serve', serve)
    monkeypatch.setattr('sys.stdout', ClosedTerminal())

    main([])

    assert cancelled == [True]


def test_a_signal_that_nohup_ignores_stays_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    during: list[object] = []

    async def serve(*_: object, **__: object) -> None:
        during.append(signal.getsignal(signal.SIGHUP))

    monkeypatch.setattr('verifold.cli.serve', serve)
    previous = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        main([])
        after = signal.getsignal(signal.SIGHUP)
    finally:
        signal.signal(signal.SIGHUP, previous)

    assert during == [signal.SIG_IGN]
    assert after is signal.SIG_IGN


def test_open_says_when_no_server_runs_for_the_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)

    with pytest.raises(SystemExit, match='No Verifold server runs for this folder'):
        main(['open'])


def test_open_refuses_a_server_that_would_stop_on_the_signal(
    lab_folder: Path, started: list[subprocess.Popen[bytes]]
) -> None:
    server = named_server(lab_folder, started, 'import time; time.sleep(60)')

    with pytest.raises(SystemExit, match='older Verifold'):
        main(['open'])

    assert server.poll() is None


def test_open_asks_the_server_to_open_the_lab(
    lab_folder: Path, started: list[subprocess.Popen[bytes]], capsys: pytest.CaptureFixture[str]
) -> None:
    # The stand-in writes with `os.write`. The signal can arrive while `print` still flushes "ready", and a handler
    # that prints then fails with a reentrant call on the buffer.
    script = (
        'import os, signal, time\n'
        "signal.signal(signal.SIGUSR1, lambda *_: (os.write(1, b'opened\\n'), os._exit(0)))\n"
        "os.write(1, b'ready\\n')\n"
        'time.sleep(60)'
    )
    server = named_server(lab_folder, started, script)
    assert server.stdout is not None
    assert server.stdout.readline() == b'ready\n'
    mark_opens(lab_folder / 'server.json')

    main(['open'])

    assert server.stdout.readline() == b'opened\n'
    assert 'Asked the server to show the lab again' in capsys.readouterr().out


def test_open_says_when_the_server_cannot_be_reached(
    lab_folder: Path, started: list[subprocess.Popen[bytes]], monkeypatch: pytest.MonkeyPatch
) -> None:
    named_server(lab_folder, started, 'import time; time.sleep(60)')
    mark_opens(lab_folder / 'server.json')

    def refuse(*_: int) -> None:
        raise PermissionError('not yours')

    # The patch ends before the fixture kills the stand-in, which uses the same call.
    with monkeypatch.context() as patch:
        patch.setattr('verifold.cli.os.kill', refuse)
        with pytest.raises(SystemExit, match="Can't reach the server"):
            main(['open'])


async def test_the_server_opens_the_lab_again_on_the_open_signal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / '.verifold'
    folder.mkdir()
    this = psutil.Process()
    (folder / 'server.json').write_text(ServerProcess(pid=this.pid, started=this.create_time()).model_dump_json())
    opened: list[str] = []
    monkeypatch.setattr('verifold.cli.webbrowser.open', opened.append)
    links: list[str] = []

    async def serving() -> None:
        _announce(links, 'http://127.0.0.1:1/#token=t', open_browser=False)
        os.kill(os.getpid(), OPEN_SIGNAL)
        await asyncio.sleep(0.05)

    await _until_stopped(serving(), partial(_open_again, links, open_browser=True))

    assert opened == ['http://127.0.0.1:1/#token=t']
    assert capsys.readouterr().out.count('Open the lab: http://127.0.0.1:1/#token=t') == 2
    assert ServerProcess.model_validate_json((folder / 'server.json').read_text()).opens


def test_marking_a_missing_server_file_does_nothing(tmp_path: Path) -> None:
    mark_opens(tmp_path / 'server.json')

    assert not (tmp_path / 'server.json').exists()


def test_a_server_without_a_browser_only_prints_the_link_again(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    opened: list[str] = []
    monkeypatch.setattr('verifold.cli.webbrowser.open', opened.append)

    _open_again(['http://127.0.0.1:1/#token=t'], open_browser=False)

    assert opened == []
    assert 'Open the lab: http://127.0.0.1:1/#token=t' in capsys.readouterr().out


def test_marking_leaves_no_half_written_server_file(tmp_path: Path) -> None:
    path = tmp_path / 'server.json'
    path.write_text(ServerProcess(pid=1, started=2.0).model_dump_json())

    mark_opens(path)

    assert ServerProcess.model_validate_json(path.read_text()).opens
    assert [entry.name for entry in tmp_path.iterdir()] == ['server.json']


@pytest.fixture
def folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """A project with the folders of two agents, and the folders that the command opens, instead of opening them."""
    for name in ('agent-1', 'agent-2'):
        (tmp_path / '.verifold' / 'agents' / name).mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    shown: list[Path] = []
    monkeypatch.setattr('verifold.cli.open_folder', shown.append)
    return shown


@pytest.mark.parametrize(('argv', 'folder'), [(['folder'], ''), (['folder', 'agent-2'], 'agent-2')])
def test_folder_prints_where_the_agents_work_and_opens_it(
    argv: list[str], folder: str, folders: list[Path], capsys: pytest.CaptureFixture[str]
) -> None:
    main(argv)

    path = Path.cwd() / '.verifold' / 'agents' / folder
    assert capsys.readouterr().out == f'{path}\n'
    assert folders == [path]


def test_folder_without_a_browser_or_a_file_manager_still_prints_the_path(
    folders: list[Path], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    path = Path.cwd() / '.verifold' / 'agents'

    main(['--no-browser', 'folder'])
    # The real opener finds no command, because the tests take it away.
    monkeypatch.setattr('verifold.cli.open_folder', open_folder)
    main(['folder'])

    said = capsys.readouterr()
    assert folders == []
    assert said.out == f'{path}\n{path}\n'
    assert (
        said.err == 'verifold: This computer has no command that opens a folder in a file manager. The path is above.\n'
    )


@pytest.mark.usefixtures('folders')
def test_folder_takes_only_the_folder_of_an_agent_of_this_lab(tmp_path: Path) -> None:
    for name in ('agent-9', '..', '../..', str(tmp_path)):
        with pytest.raises(SystemExit, match=r'No agent of this lab has the folder .* The folders: agent-1, agent-2\.'):
            main(['folder', name])


def test_folder_refuses_an_agents_folder_that_is_a_link_to_another_place(tmp_path: Path, folders: list[Path]) -> None:
    program = tmp_path / 'Calculator.app'
    program.mkdir()
    (tmp_path / '.verifold' / 'agents' / 'agent-3').symlink_to(program, target_is_directory=True)

    with pytest.raises(SystemExit, match='agent-3 is a link to another place, so Verifold does not open it'):
        main(['folder', 'agent-3'])
    assert folders == []


def test_folder_says_when_the_project_has_no_lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)

    with pytest.raises(SystemExit, match='No agent has a folder here yet'):
        main(['folder'])


def test_run_grants_spare_seats_from_the_command_line_or_the_persons_own_settings(
    serves: list[StartRequest | None], project: Path
) -> None:
    saved = {'seats': 1, 'choices': [{'harness': 'codex', 'model': 'mini', 'mode': 'plan'}, {'harness': 'gone'}]}
    global_settings(project, {'setup': {'spare_seats': saved}})
    flags = ['--spare-seats', '2', '--spare-seat', 'codex:mini', '--spare-seat', 'claude-code:opus:high:plan']

    main(['run', 'Does it hold?', '--agent', 'codex:mini,coordinator', *flags])
    main(['run', 'Does it hold?', '--agent', 'codex:mini,coordinator'])
    main(['run', 'Does it hold?', '--agent', 'codex:mini,coordinator', '--ask-me'])
    global_settings(project, {'setup': {'spare_seats': {'seats': 0}}})
    main(['run', 'Does it hold?'])

    given, mine, asked, none = (start.spare_seats for start in serves if start)
    assert given == SeatGrant(
        seats=2,
        choices=(
            SeatChoice(harness='codex', model='mini'),
            SeatChoice(harness='claude-code', model='opus', effort='high', mode='plan'),
        ),
    )
    # The saved grant keeps the kinds that this computer has, and under `--ask-me` no kind has a mode.
    assert mine == SeatGrant(seats=1, choices=(SeatChoice(harness='codex', model='mini', mode='plan'),))
    assert asked == SeatGrant(seats=1, choices=(SeatChoice(harness='codex', model='mini'),))
    # A saved grant of no seats takes Verifold's default grant back.
    assert none is None


def test_a_projects_file_holds_no_grant_of_spare_seats(serves: list[StartRequest | None], project: Path) -> None:
    project_settings(project, {'setup': {'spare_seats': {'seats': 2, 'choices': [{'harness': 'codex'}]}}})

    with pytest.raises(SystemExit, match="A project's file can come from someone else"):
        main(['run', 'Does it hold?', '--agent', 'codex:mini,coordinator'])

    assert serves == []


@pytest.mark.parametrize(
    ('flags', 'refusal'),
    [
        (['--spare-seats', '2'], 'Give both.'),
        (['--spare-seat', 'codex'], 'Give both.'),
        (['--spare-seats', '1', '--spare-seat', 'nope:mini'], 'unknown harness nope'),
    ],
)
@pytest.mark.usefixtures('project')
def test_run_refuses_a_grant_without_its_number_its_kinds_or_a_known_harness(
    serves: list[StartRequest | None], flags: list[str], refusal: str
) -> None:
    with pytest.raises(SystemExit, match=refusal):
        main(['run', 'Does it hold?', '--agent', 'codex:mini', *flags])
    assert serves == []


@dataclass
class Reads:
    """What the stand-in server of a lab that is open to read saw, and how it says that the lab is open."""

    folders: list[Path] = field(default_factory=list)
    opened: OpenToRead = field(default_factory=lambda: OpenToRead.model_validate({'at': '2026-11-28T12:00:00Z'}))


@pytest.fixture
def reads(monkeypatch: pytest.MonkeyPatch) -> Reads:
    """Replace the server of a lab that is open to read with a stand-in, and make any start of a lab fail the test."""
    seen = Reads()

    async def serve_to_read(project: Path, ready: Callable[[str, OpenToRead], None], **_: object) -> None:
        seen.folders.append(project)
        ready('http://127.0.0.1:1234/#token=abc', seen.opened)

    async def serve(*_: object, **__: object) -> None:
        raise AssertionError('verifold read started a lab.')

    monkeypatch.setattr('verifold.cli.serve_to_read', serve_to_read)
    monkeypatch.setattr('verifold.cli.serve', serve)
    monkeypatch.setattr('verifold.cli._start', serve)
    return seen


@pytest.mark.usefixtures('project')
def test_read_serves_the_folders_lab_to_read_prints_the_link_and_opens_it(
    reads: Reads, opened: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    main(['read'])

    out = capsys.readouterr().out
    assert reads.folders == [Path.cwd()]
    assert f'Reading the lab in {Path.cwd()}. Nothing can be sent from here, and no agent starts from here.' in out
    assert 'Open the lab to read: http://127.0.0.1:1234/#token=abc' in out
    assert 'Stopped. `verifold read` wrote nothing in this folder.' in out
    assert 'Another Verifold' not in out
    assert opened == ['http://127.0.0.1:1234/#token=abc']


@pytest.mark.usefixtures('project')
@pytest.mark.parametrize('argv', [['--no-browser', 'read'], ['read', '--no-browser']])
def test_read_without_a_browser_only_prints_the_link(reads: Reads, argv: list[str], opened: list[str]) -> None:
    main(argv)

    assert reads.folders == [Path.cwd()]
    assert opened == []


@pytest.mark.usefixtures('project')
def test_read_says_when_another_verifold_serves_the_lab_and_when_the_record_ends_inside_an_event(
    reads: Reads, capsys: pytest.CaptureFixture[str]
) -> None:
    reads.opened = reads.opened.model_copy(update={'served_elsewhere': True, 'cut': 1234})

    main(['read'])

    out = capsys.readouterr().out
    assert reads.folders == [Path.cwd()]
    assert 'Another Verifold serves this lab now' in out
    assert '`verifold open` opens the running lab.' in out
    assert 'The record ends inside an event: 1,234 bytes come after its last whole line.' in out


@pytest.mark.parametrize(
    ('record', 'refusal'), [(None, 'This folder has no lab to read'), ('{"type": "lab_opened"}\n', 'not a valid event')]
)
def test_read_refuses_a_folder_without_a_lab_or_with_a_record_that_does_not_add_up_and_makes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, record: str | None, refusal: str
) -> None:
    monkeypatch.chdir(tmp_path)
    if record is not None:
        (tmp_path / '.verifold').mkdir()
        (tmp_path / '.verifold' / 'record.jsonl').write_text(record)
    before = folder_state(tmp_path)

    with pytest.raises(SystemExit, match=refusal):
        main(['read'])

    assert folder_state(tmp_path) == before


def test_read_says_why_it_cannot_use_the_temporary_folder_and_makes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / 'project'
    (project / '.verifold').mkdir(parents=True)
    (project / '.verifold' / 'record.jsonl').write_text(
        '{"type": "lab_opened", "seq": 1, "at": "2026-11-28T12:00:00Z", "question": "Does it hold?"}\n'
    )
    monkeypatch.chdir(project)
    monkeypatch.setenv('TMPDIR', str(tmp_path / 'gone'))
    before = folder_state(project)

    with pytest.raises(SystemExit, match=r'^verifold: `verifold read` cannot make its Git directory in the temporary'):
        main(['read'])

    assert folder_state(project) == before


TRIPWIRES = """
import os, sys
from verifold import app, cli
from verifold.runner import agent_loop, jobs, session
from verifold.server import join, lab, member, timekeeper
from verifold.store import record_file

def trip(name):
    def tripped(*args, **kwargs):
        os.write(2, f'TRIPPED {name}\\n'.encode())
        os._exit(3)
    return tripped

for owner, name in [
    (record_file.RecordFile, '__enter__'),
    (record_file.RecordFile, 'append'),
    (lab.Lab, '__init__'),
    (app.Host, '__init__'),
    (member.Member, '__init__'),
    (agent_loop.AgentLoop, '__init__'),
    (session.AgentSession, '__init__'),
]:
    setattr(owner, name, trip(f'{owner.__name__}.{name}'))
for module, name in [
    (cli, 'serve'), (cli, '_start'), (app, 'serve'), (join, 'join_server'), (jobs, 'sweep'), (jobs, 'keep_jobs'),
    (session, '_connected'), (session, 'offer_of'),
    (timekeeper, 'keep_time'), (timekeeper, 'keep_rounds'), (timekeeper, 'keep_claims'),
]:
    setattr(module, name, trip(f'{module.__name__}.{name}'))
cli.main(['read', '--no-browser'])
"""
"""Runs `verifold read` with a trip on each way to write the record or to start an agent, its harness, or a timer."""


async def test_read_in_a_process_of_its_own_starts_nothing_writes_nothing_and_stops_on_ctrl_c(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / 'project'
    project.mkdir()
    facts = await lab_on_disk(project)
    before = folder_state(project)
    monkeypatch.chdir(project)
    process = await asyncio.create_subprocess_exec(
        sys.executable, '-c', TRIPWIRES, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        assert process.stdout is not None
        link = ''
        async with asyncio.timeout(30):
            while not link:
                line = (await process.stdout.readline()).decode()
                assert line, (await process.communicate())[1].decode()
                link = line.removeprefix('Open the lab to read: ').strip() if line.startswith('Open the lab') else ''
        base, _, token = link.partition('/#token=')
        async with httpx2.AsyncClient(
            base_url=f'{base}/api', headers={'Authorization': f'Bearer {token}'}, timeout=HTTP_WAIT
        ) as client:
            view = (await client.get('/lab')).json()
            shown = (await client.get(f'/posts/{facts.result}/file', params={'path': PINNED})).json()
            sent = await client.post('/posts', json={'kind': 'message', 'text': 'Go on.', 'thread': facts.thread})
            decided = await client.post(f'/actions/{facts.action}/decision', json={'yes': True})
        await until(lambda: psutil.Process(process.pid).children(recursive=True) == [])
        process.send_signal(signal.SIGINT)
        out, err = await asyncio.wait_for(process.communicate(), 30)
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()

    assert process.returncode == 0, err.decode()
    assert 'TRIPPED' not in err.decode()
    assert 'Stopped. `verifold read` wrote nothing in this folder.' in out.decode()
    assert view['open_to_read'] is not None
    assert {agent['activity']['state'] for agent in view['agents']} == {'unknown'}
    assert shown['text'] == NOTES
    assert (sent.status_code, decided.status_code) == (403, 403)
    assert sent.json()['detail'] == OPEN_TO_READ
    assert folder_state(project) == before


@pytest.mark.usefixtures('project', 'default_sigint')
def test_read_stops_on_ctrl_c_without_a_word_about_agents_that_it_never_started(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def serve_to_read(*_: object, **__: object) -> None:
        os.kill(os.getpid(), signal.SIGINT)
        await asyncio.sleep(60)

    monkeypatch.setattr('verifold.cli.serve_to_read', serve_to_read)

    main(['read'])

    out = capsys.readouterr().out
    assert 'agents' not in out
    assert out.splitlines() == ['Stopping the server.', 'Stopped. `verifold read` wrote nothing in this folder.']


@pytest.mark.usefixtures('project')
def test_read_stops_quietly_on_a_ctrl_c_that_comes_before_the_server_listens(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def serve_to_read(*_: object, **__: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr('verifold.cli.serve_to_read', serve_to_read)

    main(['read'])

    assert 'Stopped. `verifold read` wrote nothing in this folder.' in capsys.readouterr().out
