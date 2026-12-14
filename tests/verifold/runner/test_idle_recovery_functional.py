import asyncio
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from verifold.harnesses import HarnessSpec
from verifold.protocol import Proposal
from verifold.runner import GitWorkspace, LabRunConfig, LabSupervisor, SeatAssignment, run_git
from verifold.society import active_proposals, fold, standings, task_views, unanswered_asks
from verifold.store import RecordFile, read_events

FAKE_AGENT_SCRIPT = Path(__file__).resolve().parents[2] / 'fakes' / 'fake_acp_agent.py'


def _fake_spec(name: str, family: str, *flags: str) -> HarnessSpec:
    return HarnessSpec(
        name=name,
        title=name,
        executable=sys.executable,
        command=(sys.executable, str(FAKE_AGENT_SCRIPT), *flags),
        family=family,
        auto_mode='auto',
    )


async def _init_repo(project: Path) -> GitWorkspace:
    project.mkdir()
    await run_git('init', '-b', 'main', cwd=project)
    (project / 'README.md').write_text('# Idle Recovery Lab\n', encoding='utf-8')
    await run_git('add', 'README.md', cwd=project)
    await run_git('commit', '-m', 'Seed repo', cwd=project)
    return await GitWorkspace.open_or_init(project)


def _prompt_lines(workspace: GitWorkspace, seat: str) -> list[str]:
    log_path = workspace.lab_dir / 'seats' / seat / 'prompts.log'
    return log_path.read_text(encoding='utf-8').splitlines() if log_path.is_file() else []


async def test_abandoned_task_lease_expiry_nudges_one_peer_once_to_upheld_proposal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = await _init_repo(tmp_path / 'abandoned_task_lab')
    seats = (
        SeatAssignment(
            seat='alpha-1',
            harness=_fake_spec('alpha', 'fam-a', '--idle-task-owner', '--record-prompts'),
        ),
        SeatAssignment(
            seat='beta-1',
            harness=_fake_spec('beta', 'fam-b', '--idle-task-abandoner', '--record-prompts'),
        ),
    )

    offset = timedelta(0)

    def shifted_clock() -> datetime:
        return datetime.now(UTC) + offset

    record_path = workspace.lab_dir / 'record.jsonl'
    with RecordFile(record_path) as record:
        supervisor = LabSupervisor(workspace=workspace, record=record, seats=seats)
        monkeypatch.setattr(supervisor.hub, '_clock', shifted_clock)

        config = LabRunConfig(
            question='Implement and verify recovered_solver.',
            lease_minutes=1,
            ends_at=shifted_clock() + timedelta(minutes=20),
            stop_when_idle=False,
            quiet_seconds=0.02,
        )
        run_task = asyncio.create_task(supervisor.run(config))
        try:
            # Wait until beta-1 has claimed the task and both seats have gone completely idle.
            await supervisor.hub.wait_until(
                lambda b: (
                    len(b.claims) >= 1
                    and all(s.turns_completed >= 1 for s in b.seats)
                    and not any(s.in_turn for s in b.seats)
                ),
                timeout=15.0,
            )
            assert task_views(supervisor.hub.board, supervisor.hub.now())[0].status == 'claimed'

            # Shift clock to 50ms before the 1-minute lease expires and append a private note so workers
            # re-enter `_wait_for_board_or_lease`, arm the exact `next_idle_wakeup` timer, and wake on real timeout.
            claim_at = supervisor.hub.board.claims[0].at
            offset = (claim_at + timedelta(seconds=59.95)) - datetime.now(UTC)
            await supervisor.hub.update_notes('beta-1', 'idle before lease expiry')

            await supervisor.hub.wait_until(
                lambda b: (
                    any(p.standing == 'upheld' for p in active_proposals(b)) and not any(s.in_turn for s in b.seats)
                ),
                timeout=15.0,
            )
            # Confirm no follow-up nudges fire after reaching an upheld standing proposal.
            await asyncio.sleep(0.06)
            final_board = supervisor.hub.board
        finally:
            supervisor.request_stop()
            stop_reason = await run_task

    assert stop_reason == 'stopped'
    assert final_board == fold(read_events(record_path))
    assert (workspace.lab_dir / 'seats' / 'beta-1' / 'src' / 'recovered_solver.py').is_file()
    assert task_views(final_board, shifted_clock())[0].status == 'done'

    alpha_prompts = _prompt_lines(workspace, 'alpha-1')
    beta_prompts = _prompt_lines(workspace, 'beta-1')
    assert sum(line.startswith('Idle recovery: task ') for line in alpha_prompts) == 1
    assert sum(line.startswith('Idle recovery:') for line in beta_prompts) == 0


async def test_inconclusive_check_without_peer_activity_nudges_author_once(tmp_path: Path) -> None:
    workspace = await _init_repo(tmp_path / 'inconclusive_lab')
    seats = (
        SeatAssignment(
            seat='alpha-1',
            harness=_fake_spec('alpha', 'fam-a', '--idle-inconclusive-author', '--record-prompts'),
        ),
        SeatAssignment(
            seat='beta-1',
            harness=_fake_spec('beta', 'fam-b', '--idle-inconclusive-checker', '--record-prompts'),
        ),
    )

    record_path = workspace.lab_dir / 'record.jsonl'
    with RecordFile(record_path) as record:
        supervisor = LabSupervisor(workspace=workspace, record=record, seats=seats)
        run_task = asyncio.create_task(
            supervisor.run(
                LabRunConfig(
                    question='Calibrate solver across noisy trials.',
                    ends_at=datetime.now(UTC) + timedelta(minutes=10),
                    stop_when_idle=False,
                    quiet_seconds=0.02,
                )
            )
        )
        try:
            await supervisor.hub.wait_until(
                lambda b: (
                    any(isinstance(e.post, Proposal) and standings(b)[e.post.id] == 'upheld' for e in b.posts)
                    and not any(s.in_turn for s in b.seats)
                ),
                timeout=15.0,
            )
            await asyncio.sleep(0.06)
            board = supervisor.hub.board
        finally:
            supervisor.request_stop()
            reason = await run_task

    assert reason == 'stopped'
    assert board == fold(read_events(record_path))
    assert (workspace.lab_dir / 'seats' / 'beta-1' / 'src' / 'calibrated_solver.py').is_file()

    alpha_prompts = _prompt_lines(workspace, 'alpha-1')
    beta_prompts = _prompt_lines(workspace, 'beta-1')
    assert sum(line.startswith('Idle recovery: post ') for line in alpha_prompts) == 1
    assert sum(line.startswith('Idle recovery:') for line in beta_prompts) == 0


async def test_unchanged_state_nudges_only_once_and_unanswered_ask_blocks_nudges(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Single seat posts an inconclusive Result on turn 1, makes no board progress on turn 2 (nudged),
    # and never receives a second nudge for that unchanged state before time_limit_reached.
    ws_once = await _init_repo(tmp_path / 'once_lab')
    seat_once = SeatAssignment(
        seat='alpha-1',
        harness=_fake_spec('alpha', 'fam-a', '--idle-noop-after-result', '--record-prompts'),
    )
    offset = timedelta(0)

    def clock() -> datetime:
        return datetime.now(UTC) + offset

    with RecordFile(ws_once.lab_dir / 'record.jsonl') as rec_once:
        sup_once = LabSupervisor(workspace=ws_once, record=rec_once, seats=(seat_once,))
        monkeypatch.setattr(sup_once.hub, '_clock', clock)
        run_once = asyncio.create_task(
            sup_once.run(
                LabRunConfig(
                    question='Probe weak signal.',
                    ends_at=clock() + timedelta(minutes=5),
                    stop_when_idle=False,
                    quiet_seconds=0.01,
                )
            )
        )
        await sup_once.hub.wait_until(
            lambda b: (s := b.seat('alpha-1')) is not None and s.turns_completed >= 2 and not s.in_turn,
            timeout=10.0,
        )
        await asyncio.sleep(0.06)
        seat_after = sup_once.hub.board.seat('alpha-1')
        assert seat_after is not None
        assert seat_after.turns_completed == 2

        # Exhaust time budget and confirm no late nudge fires after budget exhaustion.
        offset = timedelta(minutes=6)
        sup_once.hub.notify()
        assert await run_once == 'time_limit_reached'

    prompts_once = _prompt_lines(ws_once, 'alpha-1')
    assert len(prompts_once) == 2
    assert prompts_once[0].startswith('Lab question:')
    assert prompts_once[1].startswith('Idle recovery: post ')

    # 2. Standing unanswered Ask blocks all idle nudges while waiting for the person.
    ws_ask = await _init_repo(tmp_path / 'ask_lab')
    seat_ask = SeatAssignment(
        seat='alpha-1',
        harness=_fake_spec('alpha', 'fam-a', '--idle-noop-after-result', '--ask-human', '--record-prompts'),
    )
    with RecordFile(ws_ask.lab_dir / 'record.jsonl') as rec_ask:
        sup_ask = LabSupervisor(workspace=ws_ask, record=rec_ask, seats=(seat_ask,))
        run_ask = asyncio.create_task(
            sup_ask.run(
                LabRunConfig(
                    question='Probe with human gate.',
                    ends_at=datetime.now(UTC) + timedelta(minutes=5),
                    stop_when_idle=False,
                    quiet_seconds=0.01,
                )
            )
        )
        try:
            await sup_ask.hub.wait_until(
                lambda b: bool(unanswered_asks(b)) and not any(s.in_turn for s in b.seats),
                timeout=10.0,
            )
            await asyncio.sleep(0.06)
            seat_waiting = sup_ask.hub.board.seat('alpha-1')
            assert seat_waiting is not None
            assert seat_waiting.turns_completed == 1
        finally:
            sup_ask.request_stop()
            assert await run_ask == 'stopped'

    prompts_ask = _prompt_lines(ws_ask, 'alpha-1')
    assert len(prompts_ask) == 1
    assert not any(line.startswith('Idle recovery:') for line in prompts_ask)
