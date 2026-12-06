import ast
import os
from collections.abc import Buffer
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pytest_mock import MockerFixture

import verifold.store as store_pkg
from verifold.protocol import (
    PERSON,
    AgentJoined,
    AgentLeft,
    Ask,
    Check,
    Event,
    LabClosed,
    LabOpened,
    MapUpdated,
    Message,
    NotesUpdated,
    Objection,
    Plan,
    Posted,
    Proposal,
    Result,
    RuledOut,
    Task,
    TaskClaimed,
)
from verifold.store import CorruptRecord, RecordClosed, RecordFile, RecordLocked, StoreError, read_events

START = datetime(2026, 12, 6, 20, 0, tzinfo=UTC)
COMMIT_A = '1' * 40
COMMIT_B = '2' * 40


def _sample_20_event_trace() -> tuple[Event, ...]:
    at = lambda step: START + timedelta(minutes=step)
    return (
        LabOpened(seq=1, at=at(1), question='Build a fast exact solver for sparse bipartite matching.'),
        AgentJoined(
            seq=2,
            at=at(2),
            agent='claude-1',
            harness='claude-code',
            model='opus',
            family='anthropic',
            starting_angle='Hopcroft-Karp with cache-friendly CSR layout',
            is_steward=True,
        ),
        AgentJoined(
            seq=3,
            at=at(3),
            agent='codex-1',
            harness='codex',
            model='gpt-6.2-astra',
            family='openai',
            starting_angle='Push-relabel with gap + global relabeling heuristics',
        ),
        AgentJoined(
            seq=4,
            at=at(4),
            agent='claude-2',
            harness='claude-code',
            model='sonnet',
            family='anthropic',
            starting_angle='Greedy Karp-Sipser degree-1 peeling preprocessing',
        ),
        Posted(
            seq=5,
            at=at(5),
            title='CSR Hopcroft-Karp baseline',
            post=Plan(id='p-5', thread='t-5', author='claude-1', text='Build CSR graph representation + HK baseline'),
        ),
        Posted(
            seq=6,
            at=at(6),
            title='Push-relabel front',
            post=Plan(id='p-6', thread='t-6', author='codex-1', text='Test FIFO push-relabel with gap heuristic'),
        ),
        Posted(
            seq=7,
            at=at(7),
            title='Karp-Sipser kernelization',
            post=Plan(id='p-7', thread='t-7', author='claude-2', text='Implement linear-time degree-1/2 peeling'),
        ),
        Posted(
            seq=8,
            at=at(8),
            post=RuledOut(
                id='p-8',
                thread='t-6',
                author='codex-1',
                text='Pure FIFO push-relabel thrashes cache on high-diameter power-law graphs (3.1x slower)',
            ),
        ),
        Posted(
            seq=9,
            at=at(9),
            post=Result(
                id='p-9',
                thread='t-7',
                author='claude-2',
                text='Karp-Sipser peels 78% of edges on power-law graphs in 4 ms',
                commit=COMMIT_A,
                files=('src/peel.py', 'bench/powerlaw.json'),
                builds_on=('p-7',),
            ),
        ),
        Posted(
            seq=10,
            at=at(10),
            post=Task(
                id='p-10',
                thread='t-6',
                author='claude-1',
                text='Chain claude-2 Karp-Sipser peeler before push-relabel on residual core',
                builds_on=('p-8', 'p-9'),
            ),
        ),
        TaskClaimed(seq=11, at=at(11), task='p-10', agent='codex-1'),
        Posted(
            seq=12,
            at=at(12),
            post=Ask(
                id='p-12', thread='t-7', author='codex-1', reply_to='p-9', text='Does peel.py preserve vertex IDs?'
            ),
        ),
        Posted(
            seq=13,
            at=at(13),
            post=Message(
                id='p-13',
                thread='t-7',
                author='claude-2',
                reply_to='p-12',
                text='Yes, returns compact_to_orig index array.',
            ),
        ),
        Posted(
            seq=14,
            at=at(14),
            post=Result(
                id='p-14',
                thread='t-6',
                author='codex-1',
                reply_to='p-10',
                text='Peeling + push-relabel beats standalone HK by 5.4x across all power-law graphs',
                commit=COMMIT_B,
                files=('src/hybrid_solver.py', 'bench/hybrid.json'),
                builds_on=('p-8', 'p-9'),
            ),
        ),
        Posted(
            seq=15,
            at=at(15),
            post=Objection(
                id='p-15',
                thread='t-6',
                author='claude-1',
                reply_to='p-14',
                text='Check correctness on disconnected components with odd cycles',
            ),
        ),
        Posted(
            seq=16,
            at=at(16),
            post=Check(
                id='p-16',
                thread='t-6',
                author='claude-1',
                reply_to='p-14',
                method='challenge',
                outcome='holds',
                text='Verified exact maximum cardinality on 200 random planted-component bipartite graphs',
                body='Generated 200 adversarial bipartite instances with isolated chains; 200/200 match exact LP.',
                commit=COMMIT_B,
                files=('bench/challenge_adversarial.py',),
            ),
        ),
        MapUpdated(
            seq=17,
            at=at(17),
            author='claude-1',
            section='architecture',
            content='Winning pipeline: Karp-Sipser peel (`peel.py`) -> Push-Relabel (`hybrid_solver.py`) at '
            + COMMIT_B,
            rev=1,
        ),
        NotesUpdated(seq=18, at=at(18), agent='codex-1', content='All tasks handed back and verified.'),
        Posted(
            seq=19,
            at=at(19),
            post=Proposal(
                id='p-19',
                thread='t-5',
                author='claude-1',
                text='Ship hybrid Karp-Sipser + Push-Relabel solver (5.4x speedup, 200/200 adversarial check)',
                commit=COMMIT_B,
                files=('src/hybrid_solver.py',),
                builds_on=('p-9', 'p-14', 'p-16'),
            ),
        ),
        LabClosed(seq=20, at=at(20), by=PERSON, proposal='p-19', summary='Accepted hybrid solver.'),
    )


def test_end_to_end_multi_agent_trace_lock_and_crash_recovery(tmp_path: Path) -> None:
    record_path = tmp_path / '.verifold' / 'record.jsonl'
    trace = _sample_20_event_trace()

    with RecordFile(record_path) as writer:
        assert writer.path == record_path
        assert writer.read() == ()
        assert read_events(record_path) == ()

        # Exclusive writer lock blocks a second writer while allowing lock-free readers.
        with pytest.raises(RecordLocked), RecordFile(record_path):
            pass

        writer.append(*trace[:10])
        writer.append(*trace[10:19])
        assert read_events(record_path) == trace[:19]

    # Append final event + AgentLeft in a second session to verify clean reopen.
    extra_leave = AgentLeft(seq=21, at=START + timedelta(minutes=21), agent='claude-2', reason='Done')
    with RecordFile(record_path) as writer:
        assert writer.read() == trace[:19]
        writer.append(trace[19], extra_leave)

    expected = (*trace, extra_leave)
    size_before_crash = record_path.stat().st_size

    # Simulate an unclean crash leaving a half-written trailing JSON line with no newline.
    with record_path.open('ab') as raw_file:
        raw_file.write(b'{"type":"notes_updated","seq":22,"at":"2026-12-06T20:22')

    # Lock-free reader ignores torn trailing bytes without mutating the file.
    assert read_events(record_path) == expected
    assert record_path.stat().st_size > size_before_crash

    # Reopening RecordFile truncates the torn tail on disk and preserves all 21 committed events.
    with RecordFile(record_path) as recovered:
        assert record_path.stat().st_size == size_before_crash
        assert recovered.read() == expected


def test_crash_on_first_line_truncates_back_to_empty_file(tmp_path: Path) -> None:
    record_path = tmp_path / 'record.jsonl'
    record_path.write_bytes(b'{"type":"lab_opened","seq":1')

    assert read_events(record_path) == ()
    with RecordFile(record_path) as writer:
        assert record_path.stat().st_size == 0
        assert writer.read() == ()


def test_closed_record_and_empty_append_behaviors(tmp_path: Path) -> None:
    record_path = tmp_path / 'record.jsonl'
    record = RecordFile(record_path)

    with pytest.raises(RecordClosed):
        record.read()
    with pytest.raises(RecordClosed):
        record.append()

    with record:
        record.append()
        assert record.read() == ()


def test_corrupt_complete_line_reports_exact_line_number(tmp_path: Path) -> None:
    record_path = tmp_path / 'record.jsonl'
    first = LabOpened(seq=1, at=START, question='Valid line 1')
    with RecordFile(record_path) as writer:
        writer.append(first)

    with record_path.open('ab') as raw_file:
        raw_file.write(b'{"type":"unknown_event","seq":2}\n')

    with pytest.raises(CorruptRecord, match=r'record\.jsonl:2:'):
        read_events(record_path)

    with RecordFile(record_path) as writer, pytest.raises(CorruptRecord, match=r'record\.jsonl:2:'):
        writer.read()


def test_append_rolls_back_partial_bytes_on_os_error(tmp_path: Path, mocker: MockerFixture) -> None:
    record_path = tmp_path / 'record.jsonl'
    first = LabOpened(seq=1, at=START, question='Survives failed second write')
    second = LabClosed(seq=2, at=START + timedelta(minutes=5), by=PERSON)

    with RecordFile(record_path) as writer:
        writer.append(first)
        clean_size = record_path.stat().st_size

        real_write = os.write

        def partial_then_fail(fd: int, data: Buffer) -> int:
            raw = bytes(data)
            real_write(fd, raw[:10])
            raise OSError('Simulated disk full')

        mocker.patch('verifold.store.record_file.os.write', side_effect=partial_then_fail)
        with pytest.raises(StoreError, match='Simulated disk full'):
            writer.append(second)

    assert record_path.stat().st_size == clean_size
    assert read_events(record_path) == (first,)


def test_missing_or_directory_paths_raise_store_error(tmp_path: Path) -> None:
    with pytest.raises(StoreError):
        read_events(tmp_path / 'missing.jsonl')

    directory_path = tmp_path / 'a_directory'
    directory_path.mkdir()
    with pytest.raises(StoreError), RecordFile(directory_path):
        pass


def test_store_package_does_not_import_society() -> None:
    store_dir = Path(store_pkg.__file__).parent
    imported_roots: set[str] = set()
    for py_file in store_dir.glob('*.py'):
        tree = ast.parse(py_file.read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_roots.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                imported_roots.add(node.module)
    assert not any(name == 'verifold.society' or name.startswith('verifold.society.') for name in imported_roots)
