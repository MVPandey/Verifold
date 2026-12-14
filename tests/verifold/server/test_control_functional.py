import asyncio
from datetime import UTC, datetime
from pathlib import Path

import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import TextContent
from pydantic import ValidationError

from verifold.cli_watch import format_event_line
from verifold.protocol import (
    PERSON,
    AgentJoined,
    AgentLeft,
    Check,
    LabClosed,
    LabOpened,
    LabUpdated,
    MapUpdated,
    NotesUpdated,
    Plan,
    Posted,
    Proposal,
    Result,
    RuledOut,
    SeatId,
    Task,
    TaskClaimed,
    TurnEnded,
    TurnStarted,
)
from verifold.runner import serve_localhost
from verifold.server import (
    CloseRequest,
    ControlClient,
    LabHub,
    SayRequest,
    ServerError,
    SteerRequest,
    build_status_snapshot,
    create_daemon_app,
    format_status,
)
from verifold.society import fold, milestone_since
from verifold.store import RecordFile

T0 = datetime(2026, 12, 6, 21, 0, tzinfo=UTC)
CONTROL_TOK = 'ctrl-secret-token-999999'
SEAT_TOK = 'seat-secret-token-111111'


class _FakeController:
    def __init__(self, hub: LabHub) -> None:
        self._hub = hub
        self.stopped = False
        self.idle = False

    async def add_seats(self, spec: str, starting_angle: str = '') -> tuple[SeatId, ...]:
        await self._hub.commit(
            lambda _b, seq, at: AgentJoined(
                seq=seq,
                at=at,
                agent='codex-2',
                harness='codex',
                model='gpt',
                family='openai',
                starting_angle=starting_angle or spec,
            )
        )
        return ('codex-2',)

    async def remove_seat(self, seat: SeatId) -> None:
        await self._hub.commit(lambda _b, seq, at: AgentLeft(seq=seq, at=at, agent=seat, reason='Steered out'))

    def request_stop(self) -> None:
        self.stopped = True


async def test_pausing_an_open_lab_releases_a_waiting_host(tmp_path: Path) -> None:
    with RecordFile(tmp_path / 'record.jsonl') as record:
        hub = LabHub(record)
        await hub.commit(lambda _b, seq, at: LabOpened(seq=seq, at=at, question='Follow the lab'))
        controller = _FakeController(hub)
        app = create_daemon_app(hub, CONTROL_TOK, controller=controller)
        async with serve_localhost(app) as port:
            client = ControlClient(port, CONTROL_TOK)
            follow = asyncio.create_task(asyncio.to_thread(client.wait, since=1, until='progress', timeout=1.0))
            await asyncio.to_thread(client.close, CloseRequest(mode='stop'))
            response = await follow
            assert response.woke_on == 'stopped'
            assert response.state == 'open'
            assert response.seq == 1


async def test_control_and_mcp_token_isolation_wait_milestones_and_steering(tmp_path: Path) -> None:
    with RecordFile(tmp_path / 'record.jsonl') as record:
        hub = LabHub(record, tokens={'claude-1': SEAT_TOK})
        await hub.commit(lambda _b, seq, at: LabOpened(seq=seq, at=at, question='Test control plane'))
        await hub.commit(
            lambda _b, seq, at: AgentJoined(
                seq=seq, at=at, agent='claude-1', harness='claude-code', model='opus', family='anthropic'
            )
        )
        controller = _FakeController(hub)

        with pytest.raises(ServerError, match='must not be empty'):
            create_daemon_app(hub, '   ')

        app = create_daemon_app(hub, CONTROL_TOK, controller=controller)
        async with serve_localhost(app) as port:
            base_url = f'http://127.0.0.1:{port}'

            # 1. Token isolation: seat token fails on /control/*; control token fails on /mcp.
            async with httpx2.AsyncClient() as http:
                no_tok = await http.get(f'{base_url}/control/wait')
                seat_on_ctrl = await http.get(
                    f'{base_url}/control/wait', headers={'Authorization': f'Bearer {SEAT_TOK}'}
                )
                ctrl_on_mcp = await http.post(
                    f'{base_url}/mcp',
                    headers={'Authorization': f'Bearer {CONTROL_TOK}'},
                    json={'jsonrpc': '2.0', 'id': 1, 'method': 'ping'},
                )
            assert no_tok.status_code == 401
            assert seat_on_ctrl.status_code == 401
            assert ctrl_on_mcp.status_code == 401

            # 2. Member MCP works with SEAT_TOK while ControlClient works with CONTROL_TOK on the same port!
            ctrl = ControlClient(port, CONTROL_TOK)
            async with (
                httpx2.AsyncClient(headers={'Authorization': f'Bearer {SEAT_TOK}'}) as seat_http,
                Client(streamable_http_client(f'{base_url}/mcp', http_client=seat_http)) as mcp_client,
            ):
                # Start a blocking /control/wait in a worker thread while claude-1 posts an Ask over MCP.
                wait_task = asyncio.create_task(
                    asyncio.to_thread(ctrl.wait, since=hub.board.seq, until='ask', timeout=5.0)
                )
                post_res = await mcp_client.call_tool(
                    'post',
                    {'kind': 'ask', 'title': 'Schema question', 'text': 'Use float32 or bfloat16?'},
                )
                first_block = post_res.content[0]
                assert isinstance(first_block, TextContent)
                ask_id = first_block.text.split()[1]

                woke = await wait_task
                assert woke.woke_on == 'ask'

                # Person replies via /control/say, clearing the unanswered ask!
                say_resp = await asyncio.to_thread(ctrl.say, SayRequest(text='Use bfloat16.', reply_to=ask_id))
                assert say_resp.seq > woke.seq

                # Timeout when no new ask arrives.
                timed_out = await asyncio.to_thread(ctrl.wait, since=hub.board.seq, until='ask', timeout=0.05)
                assert timed_out.woke_on == 'timeout'

                cursor = hub.board.seq
                await mcp_client.call_tool(
                    'post', {'kind': 'result', 'title': 'First measurement', 'text': 'The effect disappeared.'}
                )
                evidence = await asyncio.to_thread(ctrl.wait, since=cursor, until='progress', timeout=1.0)
                assert evidence.woke_on == 'progress'
                assert evidence.seq > cursor
                assert (
                    await asyncio.to_thread(ctrl.wait, since=cursor, until='any', timeout=0.02)
                ).woke_on == 'timeout'

                # Steer adds codex-2, updates limits, then removes codex-2, then closes lab.
                steered = await asyncio.to_thread(
                    ctrl.steer,
                    SteerRequest(add_spec='codex:1', angle='Test bf16', set_minutes=25, budget_dollars=9.5),
                )
                assert steered.added == ('codex-2',)
                steered2 = await asyncio.to_thread(
                    ctrl.steer,
                    SteerRequest(remove_seat='codex-2', add_minutes=10, budget_tokens=50_000),
                )
                assert steered2.removed == 'codex-2'
                assert hub.board.budget_dollars == 9.5
                deadline = hub.board.ends_at
                await asyncio.to_thread(ctrl.steer, SteerRequest(budget_dollars='off'))
                assert hub.board.budget_dollars is None
                assert hub.board.budget_tokens == 50_000
                assert hub.board.ends_at == deadline

                closed = await asyncio.to_thread(ctrl.close, CloseRequest(mode='close', summary='Done'))
                assert closed.state == 'closed'
                assert controller.stopped is True

                # Error translation: invalid post reply_to or closing already-closed lab returns HTTP 400 -> ServerError.
                with pytest.raises(ServerError, match='Daemon refused request'):
                    await asyncio.to_thread(ctrl.say, SayRequest(text='Bad reply', reply_to='p-999'))
                with pytest.raises(ServerError, match='Cannot close lab'):
                    await asyncio.to_thread(ctrl.close, CloseRequest(mode='close'))

    with pytest.raises(ValidationError, match='at least one'):
        SteerRequest()
    with pytest.raises(ValidationError, match='Cannot set both'):
        SteerRequest(add_minutes=5, set_minutes=10)

    # Unreachable daemon raises ServerError cleanly.
    dead_ctrl = ControlClient(1, CONTROL_TOK)
    with pytest.raises(ServerError, match='Cannot reach Verifold daemon'):
        await asyncio.to_thread(dead_ctrl.say, SayRequest(text='Offline'))


def test_cli_views_format_all_events_and_status_sections() -> None:
    assert format_status(fold(()), T0) == 'No lab opened yet in this directory.'
    sha = 'a' * 40
    events = (
        LabOpened(seq=1, at=T0, question='Test status view', ends_at=T0, budget_dollars=10.0, budget_tokens=5_000),
        LabUpdated(seq=2, at=T0, by=PERSON, budget_dollars=12.0),
        AgentJoined(seq=3, at=T0, agent='claude-1', harness='claude-code', model='opus', family='anthropic'),
        Posted(seq=4, at=T0, title='Main', post=Plan(id='p-4', thread='t-4', author='claude-1', text='Plan 1')),
        Posted(seq=5, at=T0, post=RuledOut(id='p-5', thread='t-4', author='claude-1', text='Dead end 1')),
        Posted(seq=6, at=T0, post=Task(id='p-6', thread='t-4', author='claude-1', text='Task 1')),
        TaskClaimed(seq=7, at=T0, task='p-6', agent='claude-1'),
        Posted(
            seq=8,
            at=T0,
            post=Result(id='p-8', thread='t-4', author='claude-1', builds_on=('p-5',), commit=sha, text='Win 1'),
        ),
        Posted(
            seq=9,
            at=T0,
            post=Proposal(id='p-9', thread='t-4', author='claude-1', commit=sha, text='Ship Win 1'),
        ),
        MapUpdated(seq=10, at=T0, author='claude-1', section='arch', content='Clean arch', rev=1),
        NotesUpdated(seq=11, at=T0, agent='claude-1', content='Private note'),
        TurnStarted(seq=12, at=T0, agent='claude-1'),
        TurnEnded(seq=13, at=T0, agent='claude-1', tokens=300, cost_dollars=0.12, stop_reason='end_turn'),
        AgentLeft(seq=14, at=T0, agent='claude-1', reason='Finished'),
        LabClosed(seq=15, at=T0, by=PERSON, proposal='p-9', summary='Accepted'),
    )
    for ev in events:
        line = format_event_line(ev)
        assert f'#{ev.seq}]' in line

    open_board = fold(events[:-2])
    rendered = format_status(open_board, T0, daemon_pid=1234, woke_on='proposal')
    assert 'daemon pid 1234' in rendered
    assert 'woke=proposal' in rendered
    assert 'Proposals & standing results:' in rendered
    assert 'Ruled-out dead ends (1):' in rendered
    assert 'Map: arch@r1' in rendered

    snap = build_status_snapshot(open_board, T0, daemon_pid=1234, woke_on='proposal')
    assert snap.seq == 13
    assert len(snap.proposals) == 1
    assert milestone_since(open_board, 8, 'proposal') == 'proposal'

    upheld_board = fold(
        (
            *events[:-2],
            AgentJoined(seq=14, at=T0, agent='codex-1', harness='codex', model='gpt', family='openai'),
            Posted(
                seq=15,
                at=T0,
                post=Check(
                    id='p-15',
                    thread='t-4',
                    author='codex-1',
                    reply_to='p-9',
                    method='rerun',
                    outcome='holds',
                    text='Verified',
                ),
            ),
        )
    )
    assert milestone_since(upheld_board, 10, 'proposal') == 'proposal'
    assert milestone_since(fold(events), 0, 'closed') == 'closed'
