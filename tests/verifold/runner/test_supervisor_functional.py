import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

import acp
import pytest
from acp import schema

from verifold.harnesses import HarnessSpec
from verifold.protocol import AgentJoined, LabOpened, Posted, Result, Task, TaskClaimed, TurnStarted
from verifold.runner import (
    GitWorkspace,
    LabRunConfig,
    LabSupervisor,
    RunnerError,
    SeatAssignment,
    SeatLaunch,
    open_acp_seat,
    parse_seat_assignments,
    run_git,
    serve_localhost,
    wrap_sandbox_command,
)
from verifold.runner.acp_client import SeatAcpClient
from verifold.server import LabHub, create_mcp_server
from verifold.society import fold, standings, task_views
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


async def test_two_seat_acp_society_shares_git_commits_via_doorbell_and_reaches_quiescence(
    tmp_path: Path,
) -> None:
    project = tmp_path / 'project'
    project.mkdir()
    await run_git('init', '-b', 'main', cwd=project)
    (project / 'README.md').write_text('# Collaborative Lab\n', encoding='utf-8')
    await run_git('add', 'README.md', cwd=project)
    await run_git('commit', '-m', 'Seed repo', cwd=project)

    workspace = await GitWorkspace.open_or_init(project)
    seats = (
        SeatAssignment(
            seat='claude-1',
            harness=_fake_spec('claude-code', 'anthropic', '--record-model'),
            model='opus',
            starting_angle='Build linear-time fast_solve',
        ),
        SeatAssignment(
            seat='codex-1',
            harness=_fake_spec('codex', 'openai', '--record-model'),
            model='gpt',
            starting_angle='Verify and stress-test peer implementations',
        ),
    )

    record_path = workspace.lab_dir / 'record.jsonl'
    with RecordFile(record_path) as record:
        supervisor = LabSupervisor(workspace=workspace, record=record, seats=seats)
        stop_reason = await supervisor.run(
            LabRunConfig(question='Build and verify fast_solve.', stop_when_idle=True, quiet_seconds=0.02)
        )
        final_board = supervisor.hub.board

    assert stop_reason == 'quiescent'
    assert final_board == fold(read_events(record_path))
    assert final_board.total_tokens >= 400
    assert final_board.total_cost_dollars > 0.0
    for seat in seats:
        assert (workspace.lab_dir / 'seats' / seat.seat / 'selected-model').read_text() == seat.model

    codex_wt = workspace.lab_dir / 'seats' / 'codex-1'
    assert (codex_wt / 'src' / 'fast_solver.py').is_file()

    result_entries = [entry for entry in final_board.posts if isinstance(entry.post, Result)]
    assert len(result_entries) == 1
    assert standings(final_board)[result_entries[0].post.id] == 'upheld'


async def test_crash_recovery_turn_timeout_lease_release_permission_and_sandbox(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = tmp_path / 'recover_project'
    project.mkdir()
    workspace = await GitWorkspace.open_or_init(project)
    record_path = workspace.lab_dir / 'record.jsonl'

    # 1. Seed an orphaned TurnStarted + claimed task, then verify per-turn timeout clears `in_turn` so lease expires!
    t0 = datetime(2026, 12, 6, 20, 0, tzinfo=UTC)
    with RecordFile(record_path) as seed_record:
        seed_record.append(
            LabOpened(seq=1, at=t0, question='Recover crash', lease_minutes=1, budget_tokens=150),
            AgentJoined(seq=2, at=t0, agent='claude-1', harness='claude-code', model='opus', family='anthropic'),
            Posted(seq=3, at=t0, title='T1', post=Task(id='p-3', thread='t-3', author='claude-1', text='Task 1')),
            TaskClaimed(seq=4, at=t0, task='p-3', agent='claude-1'),
            TurnStarted(seq=5, at=t0, agent='claude-1'),
        )

    seats = (SeatAssignment(seat='claude-1', harness=_fake_spec('claude-code', 'anthropic')),)
    with RecordFile(record_path) as record:
        supervisor = LabSupervisor(workspace=workspace, record=record, seats=seats)
        reason = await supervisor.run(LabRunConfig(question='Recover crash', budget_tokens=150, quiet_seconds=0.0))
        board = supervisor.hub.board

    assert reason == 'token_budget_reached'
    c1 = board.seat('claude-1')
    assert c1 is not None
    assert c1.in_turn is False
    assert c1.turns_completed == 2
    assert task_views(board, datetime.now(UTC))[0].status == 'open'

    # 2. Exercise permission request (denied vs allowed) and turn timeout on open_acp_seat directly.
    wt = await workspace.ensure_seat_worktree('claude-1')
    with RecordFile(tmp_path / 'direct.jsonl') as direct_record:
        hub = LabHub(direct_record, tokens={'claude-1': 'tok-1'})
        await hub.commit(lambda _b, seq, at: LabOpened(seq=seq, at=at, question='Direct ACP seat test'))
        await hub.commit(
            lambda _b, seq, at: AgentJoined(seq=seq, at=at, agent='claude-1', harness='c', model='m', family='f')
        )
        async with serve_localhost(create_mcp_server(hub).streamable_http_app()) as port:
            mcp_url = f'http://127.0.0.1:{port}/mcp'
            async with open_acp_seat(
                SeatLaunch(
                    seat='claude-1',
                    harness=_fake_spec('claude-code', 'anthropic', '--ask-permission'),
                    worktree=wt,
                    common_dir=workspace.common_dir,
                    mcp_url=mcp_url,
                    bearer_token='tok-1',
                    allow_permissions=False,
                )
            ) as denied_session:
                denied = await denied_session.run_turn('Run denied permission check')
                assert denied.tokens == 10

            async with open_acp_seat(
                SeatLaunch(
                    seat='claude-1',
                    harness=_fake_spec('claude-code', 'anthropic', '--hang'),
                    worktree=wt,
                    common_dir=workspace.common_dir,
                    mcp_url=mcp_url,
                    bearer_token='tok-1',
                )
            ) as hung_session:
                timed_out = await hung_session.run_turn('Hang until timeout', timeout=0.05)
                assert timed_out.stop_reason == 'turn_timeout'

    # 3. Verify sandbox fail-closed behavior on unsupported OS, colon-bearing model specs, and missing binary error.
    assert wrap_sandbox_command(('echo', 'ok'), worktree=wt, common_dir=workspace.common_dir, enabled=False) == (
        'echo',
        'ok',
    )
    monkeypatch.setattr(sys, 'platform', 'linux')
    with pytest.raises(RunnerError, match='not available on linux'):
        wrap_sandbox_command(('echo', 'ok'), worktree=wt, common_dir=workspace.common_dir, enabled=True)

    colon_custom = {'ollama': _fake_spec('ollama', 'local')}
    parsed = parse_seat_assignments('ollama/qwen3:32b:2', custom=colon_custom)
    assert len(parsed) == 2
    assert parsed[0].model == 'qwen3:32b'
    single_colon = parse_seat_assignments('ollama/qwen3:32b', custom=colon_custom)
    assert len(single_colon) == 1
    assert single_colon[0].model == 'qwen3:32b'

    client = SeatAcpClient(allow_permissions=True)
    allowed_resp = await client.request_permission(
        's-1',
        schema.ToolCallUpdate(toolCallId='t-1'),
        [schema.PermissionOption(optionId='ok', name='OK', kind='allow_once')],
    )
    assert isinstance(allowed_resp.outcome, schema.AllowedOutcome)
    with pytest.raises(acp.RequestError):
        await client.read_text_file('s-1', 'a.txt')

    missing_harness = HarnessSpec(
        name='missing',
        title='Missing',
        executable='/nonexistent/verifold-no-such-bin',
        command=('/nonexistent/verifold-no-such-bin',),
        family='none',
    )
    with pytest.raises(RunnerError, match='Failed to start harness'):
        async with open_acp_seat(
            SeatLaunch(
                seat='claude-1',
                harness=missing_harness,
                worktree=wt,
                common_dir=workspace.common_dir,
                mcp_url='http://127.0.0.1:9/mcp',
                bearer_token='tok-1',
            )
        ):
            pass


async def test_supervisor_live_seat_steering_cancellation_and_harness_crash(tmp_path: Path) -> None:
    ws1 = await GitWorkspace.open_or_init(tmp_path / 'steer_lab')
    custom = {
        'claude-code': _fake_spec('claude-code', 'anthropic', '--hang'),
        'codex': _fake_spec('codex', 'openai', '--hang'),
    }
    seats = (SeatAssignment(seat='claude-1', harness=custom['claude-code']),)
    with RecordFile(ws1.lab_dir / 'record.jsonl') as rec1:
        sup = LabSupervisor(workspace=ws1, record=rec1, seats=seats, custom_harnesses=custom)
        run_task = asyncio.create_task(sup.run(LabRunConfig(question='Live steering', quiet_seconds=0.0)))
        await sup.hub.wait_until(lambda b: (s := b.seat('claude-1')) is not None and s.in_turn, timeout=5.0)

        added = await sup.add_seats('codex:1', starting_angle='Explore alternative')
        assert added == ('codex-1',)
        await sup.hub.wait_until(lambda b: (s := b.seat('codex-1')) is not None and s.in_turn, timeout=5.0)

        await sup.remove_seat('claude-1')
        c1 = sup.hub.board.seat('claude-1')
        assert c1 is not None
        assert not c1.active
        assert not c1.in_turn
        assert not (ws1.lab_dir / 'seats' / 'claude-1').exists()

        with pytest.raises(RunnerError, match='not active'):
            await sup.remove_seat('claude-1')

        sup.request_stop()
        assert await run_task == 'stopped'

    # Crashing harness records AgentLeft and stops cleanly with 'all_seats_left' instead of hanging.
    ws2 = await GitWorkspace.open_or_init(tmp_path / 'crash_lab')
    crashing = HarnessSpec(
        name='crasher',
        title='Crasher',
        executable=sys.executable,
        command=(sys.executable, '-c', 'import sys; sys.exit(2)'),
        family='test',
    )
    with RecordFile(ws2.lab_dir / 'record.jsonl') as rec2:
        sup2 = LabSupervisor(
            workspace=ws2,
            record=rec2,
            seats=(SeatAssignment(seat='crasher-1', harness=crashing),),
        )
        reason = await sup2.run(LabRunConfig(question='Crash test', stop_when_idle=True, quiet_seconds=0.0))
        crashed_seat = sup2.hub.board.seat('crasher-1')
    assert reason == 'all_seats_left'
    assert crashed_seat is not None
    assert not crashed_seat.active
