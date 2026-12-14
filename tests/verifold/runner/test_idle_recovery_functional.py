import asyncio
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from verifold.harnesses import HarnessSpec
from verifold.protocol import LabUpdated
from verifold.runner import GitWorkspace, LabRunConfig, LabSupervisor, SeatAssignment, run_git
from verifold.server import ControlClient, SayRequest, create_daemon_app
from verifold.society import active_proposals, fold, task_views, unanswered_asks
from verifold.store import RecordFile, read_events

FAKE_AGENT_SCRIPT = Path(__file__).resolve().parents[2] / 'fakes' / 'fake_acp_agent.py'


def _worker(name: str, *flags: str) -> SeatAssignment:
    harness = HarnessSpec(
        name=name,
        title=name,
        executable=sys.executable,
        family=name,
        auto_mode='auto',
        command=(sys.executable, str(FAKE_AGENT_SCRIPT), '--record-prompts', *flags),
    )
    return SeatAssignment(seat=f'{name}-1', harness=harness)


@pytest.fixture
async def workspace(tmp_path: Path) -> GitWorkspace:
    await run_git('init', '-b', 'main', cwd=tmp_path)
    (tmp_path / 'README.md').write_text('# Idle Recovery Lab\n', encoding='utf-8')
    await run_git('add', 'README.md', cwd=tmp_path)
    await run_git('commit', '-m', 'Seed repo', cwd=tmp_path)
    return await GitWorkspace.open_or_init(tmp_path)


@pytest.mark.parametrize(
    ('owner', 'peer', 'filename', 'target'),
    [
        ('--idle-task-owner', '--idle-task-abandoner', 'recovered_solver.py', 'task'),
        ('--idle-inconclusive-author', '--idle-inconclusive-checker', 'calibrated_solver.py', 'post'),
    ],
)
async def test_idle_follow_up_reaches_independently_checked_proposal(
    workspace: GitWorkspace,
    monkeypatch: pytest.MonkeyPatch,
    owner: str,
    peer: str,
    filename: str,
    target: str,
) -> None:
    seats = (_worker('alpha', owner), _worker('beta', peer))
    offset = timedelta(0)

    def shifted_clock() -> datetime:
        return datetime.now(UTC) + offset

    record_path = workspace.lab_dir / 'record.jsonl'
    with RecordFile(record_path) as record:
        supervisor = LabSupervisor(workspace=workspace, record=record, seats=seats)
        hub = supervisor.hub
        monkeypatch.setattr(hub, '_clock', shifted_clock)
        config = LabRunConfig(
            question='Check the solver.',
            lease_minutes=1,
            ends_at=shifted_clock() + timedelta(minutes=20),
            quiet_seconds=0.02,
        )
        running = asyncio.create_task(supervisor.run(config))
        try:
            if target == 'task':
                await hub.wait_until(
                    lambda b: bool(b.claims) and all(s.turns_completed and not s.in_turn for s in b.seats),
                    timeout=10,
                )
                lease = task_views(hub.board, hub.now())[0].lease
                assert lease is not None
                assert not supervisor.idle
                # Re-arm the supervisor timer just before expiry without waking a worker.
                offset = lease.until - datetime.now(UTC) - timedelta(milliseconds=50)
                await hub.update_notes('beta-1', 'idle before lease expiry')

            await hub.wait_until(
                lambda b: (
                    any(p.standing == 'upheld' for p in active_proposals(b)) and not any(s.in_turn for s in b.seats)
                ),
                timeout=10,
            )
        finally:
            supervisor.request_stop()
            assert await running == 'stopped'
        assert hub.board == fold(read_events(record_path))
        if target == 'task':
            assert task_views(hub.board, hub.now())[0].status == 'done'

    workers = workspace.lab_dir / 'seats'
    assert (workers / 'beta-1' / 'src' / filename).is_file()
    assert (workers / 'alpha-1' / 'prompts.log').read_text().count(f'Idle recovery: {target} ') == 1
    assert 'Idle recovery:' not in (workers / 'beta-1' / 'prompts.log').read_text()


@pytest.mark.parametrize(('flags', 'turns'), [((), 2), (('--ask-human',), 1), (('--fresh-result',), 2)])
async def test_idle_wakeup_bound_and_deadline_release_the_host(
    workspace: GitWorkspace,
    flags: tuple[str, ...],
    turns: int,
) -> None:
    seat = _worker('alpha', '--idle-noop-after-result', *flags)
    with RecordFile(workspace.lab_dir / 'record.jsonl') as record:
        supervisor = LabSupervisor(workspace=workspace, record=record, seats=(seat,))
        hub = supervisor.hub
        token = 'control-test-token'
        ports: list[int] = []
        config = LabRunConfig(
            question='Probe weak signal.', ends_at=hub.now() + timedelta(minutes=5), quiet_seconds=0.01
        )
        running = asyncio.create_task(
            supervisor.run(
                config,
                app_factory=lambda h: create_daemon_app(h, token, controller=supervisor),
                on_listening=ports.append,
            )
        )
        try:
            await hub.wait_until(
                lambda b: (s := b.seat(seat.seat)) is not None and s.turns_completed >= turns and not s.in_turn,
                timeout=10,
            )
            assert bool(unanswered_asks(hub.board)) == ('--ask-human' in flags)
            client = ControlClient(ports[0], token)
            cursor = hub.board.seq
            evidence = await asyncio.to_thread(client.wait, since=0, until='progress', timeout=1)
            assert evidence.woke_on == ('ask' if '--ask-human' in flags else 'progress')
            quiet = await asyncio.to_thread(client.wait, since=cursor, until='progress', timeout=0.02)
            assert quiet.woke_on == 'idle'
            assert quiet.seq == cursor
            other = await asyncio.to_thread(client.wait, since=cursor, until='any', timeout=0.02)
            assert other.woke_on == 'timeout'
            assert hub.board.seq == cursor
            deadline = await hub.commit(
                lambda _b, seq, at: LabUpdated(seq=seq, at=at, ends_at=at + timedelta(milliseconds=160))
            )
            response = await asyncio.to_thread(
                client.wait,
                since=deadline.seq,
                until='progress',
                timeout=3,
            )
            assert response.woke_on == 'stopped'
            assert await asyncio.wait_for(running, timeout=5) == 'time_limit_reached'
        finally:
            supervisor.request_stop()
            await running
        assert hub.board.seats[0].turns_completed == turns
        assert not supervisor.idle


async def test_host_can_start_one_new_test_after_a_quiet_lab(workspace: GitWorkspace) -> None:
    seat = _worker('alpha', '--idle-noop-after-result')
    with RecordFile(workspace.lab_dir / 'record.jsonl') as record:
        supervisor = LabSupervisor(workspace=workspace, record=record, seats=(seat,))
        hub = supervisor.hub
        ports: list[int] = []
        token = 'control-test-token'
        running = asyncio.create_task(
            supervisor.run(
                LabRunConfig(question='Test the signal.', quiet_seconds=0.2),
                app_factory=lambda h: create_daemon_app(h, token, controller=supervisor),
                on_listening=ports.append,
            )
        )
        try:
            first = await hub.wait_until(lambda b: bool(b.seats and b.seats[0].turns_completed), timeout=10)
            client = ControlClient(ports[0], token)
            quiet = await asyncio.to_thread(client.wait, since=first.seq, until='progress', timeout=0.02)
            assert quiet.woke_on == 'idle'
            new_task = await asyncio.to_thread(
                client.say,
                SayRequest(kind='task', text='Test on a fresh split.', builds_on=(first.posts[0].post.id,)),
            )
            queued = await asyncio.to_thread(client.wait, since=new_task.seq, until='progress', timeout=0.02)
            assert queued.woke_on == 'timeout'
            second = await hub.wait_until(lambda b: b.seats[0].turns_completed == 2, timeout=10)
            quiet = await asyncio.to_thread(client.wait, since=second.seq, until='progress', timeout=0.02)
            assert quiet.woke_on == 'idle'
            assert quiet.seq == second.seq
            assert task_views(hub.board, hub.now())[0].status == 'open'
        finally:
            supervisor.request_stop()
            await running
