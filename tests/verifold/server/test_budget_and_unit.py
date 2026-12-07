import asyncio
import json
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from pytest_mock import MockerFixture

from verifold.protocol import (
    AgentJoined,
    Event,
    LabOpened,
    MapUpdated,
    NotesUpdated,
    Plan,
    Posted,
    Proposal,
    Result,
    RuledOut,
    Task,
    TaskClaimed,
)
from verifold.server import (
    INSTRUCTIONS,
    CheckDraft,
    LabHub,
    PostDraft,
    ServerError,
    create_mcp_server,
    format_brief,
    format_map,
    format_thread,
    format_threads,
)
from verifold.society import AdmissionRefused, fold
from verifold.store import RecordFile, StoreError, read_events

T0 = datetime(2026, 12, 6, 18, 0, tzinfo=UTC)
SHA = 'd' * 40


async def test_static_and_scale_token_budget_gates(tmp_path: Path) -> None:
    with RecordFile(tmp_path / 'record.jsonl') as record:
        hub = LabHub(record)
        server = create_mcp_server(hub)
        tools = await server.list_tools()

    tool_names = [tool.name for tool in tools]
    assert tool_names == ['brief', 'thread', 'post', 'check', 'claim', 'map', 'notes']
    for tool in tools:
        assert tool.output_schema is None
        if tool.name in {'post', 'check'}:
            assert tool.input_schema['properties']['text']['maxLength'] == 280
    assert ';' not in INSTRUCTIONS

    serialized_tools = json.dumps([tool.model_dump(exclude_none=True) for tool in tools])
    static_chars = len(INSTRUCTIONS) + len(serialized_tools)
    assert static_chars <= 5_000

    events: list[Event] = [
        LabOpened(
            seq=1,
            at=T0,
            question='Design a lock-free work-stealing scheduler with deterministic replay under high contention ' * 2,
            lease_minutes=30,
        )
    ]
    seq = 1
    seats = [f'seat-{idx}' for idx in range(1, 9)]
    for idx, seat_id in enumerate(seats):
        seq += 1
        events.append(
            AgentJoined(
                seq=seq,
                at=T0 + timedelta(seconds=seq),
                agent=seat_id,
                harness='claude-code' if idx % 2 == 0 else 'codex',
                model='frontier',
                family='anthropic' if idx % 2 == 0 else 'openai',
                starting_angle=f'Explore angle {idx} with padded deque slots and adaptive stealing thresholds',
            )
        )

    seq += 1
    root_tid = f't-{seq}'
    events.append(
        Posted(
            seq=seq,
            at=T0 + timedelta(seconds=seq),
            title='Core scheduler experiments',
            post=Plan(
                id=f'p-{seq}', thread=root_tid, author='seat-1', text='Establish baseline throughput at 64 cores'
            ),
        )
    )

    for post_idx in range(1, 500):
        seq += 1
        seat_id = seats[post_idx % len(seats)]
        at = T0 + timedelta(seconds=seq)
        pid = f'p-{seq}'
        long_headline = f'Step {post_idx}: measured throughput delta +14.2% under bursty producer skew ' + ('x' * 120)
        mod = post_idx % 5
        if mod == 0:
            post = Result(id=pid, thread=root_tid, author=seat_id, text=long_headline, commit=SHA, files=('src/q.py',))
        elif mod == 1:
            post = RuledOut(id=pid, thread=root_tid, author=seat_id, text=long_headline)
        elif mod == 2:
            post = Task(id=pid, thread=root_tid, author=seat_id, text=long_headline)
        elif mod == 3:
            post = Proposal(id=pid, thread=root_tid, author=seat_id, text=long_headline, commit=SHA)
        else:
            post = Plan(id=pid, thread=root_tid, author=seat_id, text=long_headline)
        events.append(Posted(seq=seq, at=at, post=post))
        if mod == 2 and post_idx < 25:
            seq += 1
            events.append(TaskClaimed(seq=seq, at=T0 + timedelta(seconds=seq), task=pid, agent=seat_id))

    for sec_idx in range(12):
        seq += 1
        events.append(
            MapUpdated(
                seq=seq,
                at=T0 + timedelta(seconds=seq),
                author=seats[sec_idx % len(seats)],
                section=f'section-{sec_idx}',
                content=('Detailed synthesis paragraph covering verified findings and caveats. ' * 15).strip(),
                rev=1,
            )
        )

    seq += 1
    events.append(NotesUpdated(seq=seq, at=T0 + timedelta(seconds=seq), agent='seat-1', content='n' * 1_200))

    scale_board = fold(events)
    now = T0 + timedelta(seconds=seq + 10)
    brief_text = format_brief(scale_board, 'seat-1', now, since=0)
    assert len(brief_text) <= 4_000
    assert static_chars + len(brief_text) <= 9_000
    assert ';' not in brief_text
    assert '(+920 chars, call notes())' in brief_text

    delta_brief = format_brief(scale_board, 'seat-1', now, since=10)
    assert 'Recent posts (newest 8,' in delta_brief
    assert static_chars + len(delta_brief) <= 9_800


async def test_hub_disk_failure_cancellation_shield_and_clock_clamping(
    tmp_path: Path,
    mocker: MockerFixture,
) -> None:
    record_path = tmp_path / 'record.jsonl'
    current_time = T0 + timedelta(minutes=10)

    with RecordFile(record_path) as record:
        hub = LabHub(record, clock=lambda: current_time)
        await hub.commit(lambda _b, seq, at: LabOpened(seq=seq, at=at, question='Test atomicity'))
        await hub.commit(
            lambda _b, seq, at: AgentJoined(seq=seq, at=at, agent='claude-1', harness='c', model='m', family='f')
        )

        # Backward clock jump is clamped to board.last_at.
        current_time = T0 - timedelta(minutes=5)
        assert hub.now() == T0 + timedelta(minutes=10)

        snapshot_before_failure = hub.board
        real_append = record.append
        mocker.patch.object(record, 'append', side_effect=StoreError('Disk full'))
        with pytest.raises(StoreError, match='Disk full'):
            await hub.update_notes('claude-1', 'Must not mutate in-memory board')
        assert hub.board == snapshot_before_failure

        # Restore real append wrapped with a thread sync barrier to simulate CancelledError mid-write.
        entered_write = asyncio.Event()
        release_write = threading.Event()
        loop = asyncio.get_running_loop()

        def blocking_append(*events: Event) -> None:
            loop.call_soon_threadsafe(entered_write.set)
            release_write.wait(timeout=5)
            real_append(*events)

        mocker.patch.object(record, 'append', side_effect=blocking_append)
        commit_task = asyncio.create_task(hub.update_notes('claude-1', 'Persisted despite client disconnect'))
        await entered_write.wait()
        commit_task.cancel()
        release_write.set()
        with pytest.raises(asyncio.CancelledError):
            await commit_task

        # Shielded commit completes disk write and folds hub.board so seq invariants never diverge!
        assert hub.board == fold(read_events(record_path))
        seat = hub.board.seat('claude-1')
        assert seat is not None
        assert seat.notes == 'Persisted despite client disconnect'


async def test_hub_token_and_boundary_validation_errors(tmp_path: Path) -> None:
    with RecordFile(tmp_path / 'record.jsonl') as record:
        with pytest.raises(ServerError, match='must not be empty'):
            LabHub(record, tokens={'claude-1': '   '})

        hub = LabHub(record, tokens={'claude-1': 'valid-secret'})
        assert await hub.verify_token('') is None
        assert await hub.verify_token('valid-secret') is not None
        hub.revoke_seat_token('claude-1')
        assert await hub.verify_token('valid-secret') is None
        hub.set_seat_token('claude-1', 'valid-secret')

        await hub.commit(lambda _b, seq, at: LabOpened(seq=seq, at=at, question='Validation checks'))
        await hub.commit(
            lambda _b, seq, at: AgentJoined(seq=seq, at=at, agent='claude-1', harness='c', model='m', family='f')
        )

        assert format_threads(hub.board) == 'No threads yet.'
        assert 'Map is empty' in format_map(hub.board, None)
        with pytest.raises(ServerError, match='Unknown thread'):
            format_thread(hub.board, 't-99')
        with pytest.raises(ServerError, match='Unknown map section'):
            format_map(hub.board, 'missing')

        # Pydantic ValidationError inside LabHub is translated into ServerError (never leaked raw).
        with pytest.raises(ServerError, match='files requires a commit SHA'):
            await hub.record_post('claude-1', PostDraft(kind='result', title='T1', text='Missing sha', files=('a.py',)))
        with pytest.raises(ServerError, match='Invalid input'):
            await hub.update_map('claude-1', 'arch', '   ', expected_rev=0)

        with pytest.raises(AdmissionRefused, match='either thread or title'):
            await hub.record_post('claude-1', PostDraft(kind='plan', text='x', thread='t-1', title='Both'))
        with pytest.raises(AdmissionRefused, match='cannot set reply_to'):
            await hub.record_post('claude-1', PostDraft(kind='message', text='x', title='New', reply_to='p-1'))
        with pytest.raises(AdmissionRefused, match='Unknown reply_to'):
            await hub.record_post('claude-1', PostDraft(kind='message', text='x', reply_to='p-99'))
        with pytest.raises(AdmissionRefused, match='Pass title to open a thread'):
            await hub.record_post('claude-1', PostDraft(kind='plan', text='x'))
        with pytest.raises(AdmissionRefused, match='Unknown target post'):
            await hub.record_check(
                'claude-1',
                CheckDraft(target='p-99', method='code_read', outcome='holds', text='Missing'),
            )
        with pytest.raises(AdmissionRefused, match='rev must be 0'):
            await hub.update_map('claude-1', 'arch', 'body', expected_rev=-1)

        server = create_mcp_server(hub)
        with pytest.raises(ToolError, match='Missing authenticated seat token'):
            await server.call_tool('brief', {})
