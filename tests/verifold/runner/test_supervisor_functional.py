import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

import acp
import pytest
from acp import schema

from verifold.harnesses import HarnessSpec
from verifold.protocol import AgentJoined, LabOpened, Result, TurnStarted
from verifold.runner import (
    GitWorkspace,
    LabRunConfig,
    LabSupervisor,
    RunnerError,
    SeatAssignment,
    SeatLaunch,
    open_acp_seat,
    run_git,
    serve_localhost,
    wrap_sandbox_command,
)
from verifold.runner.acp_client import SeatAcpClient
from verifold.server import LabHub, create_mcp_server
from verifold.society import fold, standings
from verifold.store import RecordFile, read_events

FAKE_AGENT_SCRIPT = Path(__file__).resolve().parents[2] / 'fakes' / 'fake_acp_agent.py'


def _fake_spec(name: str, family: str) -> HarnessSpec:
    return HarnessSpec(
        name=name,
        title=name,
        executable=sys.executable,
        command=(sys.executable, str(FAKE_AGENT_SCRIPT)),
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
            harness=_fake_spec('claude-code', 'anthropic'),
            model='opus',
            starting_angle='Build linear-time fast_solve',
            is_steward=True,
        ),
        SeatAssignment(
            seat='codex-1',
            harness=_fake_spec('codex', 'openai'),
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

    # claude-1 committed fast_solver.py, codex-1 cherry-picked it into its own worktree and upheld the result!
    codex_wt = workspace.lab_dir / 'seats' / 'codex-1'
    assert (codex_wt / 'src' / 'fast_solver.py').is_file()

    result_entries = [entry for entry in final_board.posts if isinstance(entry.post, Result)]
    assert len(result_entries) == 1
    assert standings(final_board)[result_entries[0].post.id] == 'upheld'


async def test_crash_recovery_budget_stop_timeout_permission_and_sandbox_helpers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = tmp_path / 'recover_project'
    project.mkdir()
    workspace = await GitWorkspace.open_or_init(project)
    record_path = workspace.lab_dir / 'record.jsonl'

    # 1. Seed an orphaned TurnStarted to simulate an unclean daemon crash, then run with tight token budget.
    t0 = datetime(2026, 12, 6, 20, 0, tzinfo=UTC)
    with RecordFile(record_path) as seed_record:
        seed_record.append(
            LabOpened(seq=1, at=t0, question='Recover crash', budget_tokens=150),
            AgentJoined(seq=2, at=t0, agent='claude-1', harness='claude-code', model='opus', family='anthropic'),
            TurnStarted(seq=3, at=t0, agent='claude-1'),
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
    assert c1.turns_completed == 2  # 1 recovered_crash + 1 real turn hitting >= 150 tokens

    # 2. Exercise permission request (allowed vs denied) and turn timeout cancellation on open_acp_seat directly.
    wt = await workspace.ensure_seat_worktree('claude-1')
    with RecordFile(tmp_path / 'direct.jsonl') as direct_record:
        hub = LabHub(direct_record, tokens={'claude-1': 'tok-1'})
        await hub.commit(lambda _b, seq, at: LabOpened(seq=seq, at=at, question='Direct ACP seat test'))
        await hub.commit(
            lambda _b, seq, at: AgentJoined(seq=seq, at=at, agent='claude-1', harness='c', model='m', family='f')
        )
        async with serve_localhost(create_mcp_server(hub).streamable_http_app()) as port:
            mcp_url = f'http://127.0.0.1:{port}/mcp'
            monkeypatch.setenv('FAKE_ACP_ASK_PERMISSION', '1')
            async with open_acp_seat(
                SeatLaunch(
                    seat='claude-1',
                    harness=_fake_spec('claude-code', 'anthropic'),
                    worktree=wt,
                    repo_dir=workspace.repo_dir,
                    mcp_url=mcp_url,
                    bearer_token='tok-1',
                    allow_permissions=False,
                )
            ) as denied_session:
                denied = await denied_session.run_turn('Run denied permission check')
                assert denied.tokens == 10

            monkeypatch.delenv('FAKE_ACP_ASK_PERMISSION', raising=False)
            monkeypatch.setenv('FAKE_ACP_HANG', '1')
            async with open_acp_seat(
                SeatLaunch(
                    seat='claude-1',
                    harness=_fake_spec('claude-code', 'anthropic'),
                    worktree=wt,
                    repo_dir=workspace.repo_dir,
                    mcp_url=mcp_url,
                    bearer_token='tok-1',
                )
            ) as hung_session:
                timed_out = await hung_session.run_turn('Hang until timeout', timeout=0.05)
                assert timed_out.stop_reason == 'turn_timeout'

    # 3. Verify sandbox command wrapper and SeatAcpClient unsupported RPC methods.
    plain_cmd = wrap_sandbox_command(('echo', 'ok'), worktree=wt, repo_dir=workspace.repo_dir, enabled=False)
    assert plain_cmd == ('echo', 'ok')
    sandboxed_cmd = wrap_sandbox_command(('echo', 'ok'), worktree=wt, repo_dir=workspace.repo_dir, enabled=True)
    if sys.platform == 'darwin':
        assert sandboxed_cmd[0] == 'sandbox-exec'

    client = SeatAcpClient(allow_permissions=True)
    allowed_resp = await client.request_permission(
        's-1',
        schema.ToolCallUpdate(toolCallId='t-1'),
        [schema.PermissionOption(optionId='ok', name='OK', kind='allow_once')],
    )
    assert isinstance(allowed_resp.outcome, schema.AllowedOutcome)
    for call in (
        lambda: client.read_text_file('s-1', 'a.txt'),
        lambda: client.write_text_file('s-1', 'a.txt', 'x'),
        lambda: client.create_terminal('s-1', 'sh'),
        lambda: client.terminal_output('s-1', 'term-1'),
        lambda: client.release_terminal('s-1', 'term-1'),
        lambda: client.wait_for_terminal_exit('s-1', 'term-1'),
        lambda: client.kill_terminal('s-1', 'term-1'),
        lambda: client.ext_method('custom/x', {}),
    ):
        with pytest.raises(acp.RequestError):
            await call()
    elicited = await client.create_elicitation(
        'Question?',
        schema.ElicitationFormRequestMode(requestId='req-1', requestedSchema=schema.ElicitationSchema(properties={})),
    )
    assert isinstance(elicited, schema.CancelElicitationResponse)
    await client.complete_elicitation('e-1')
    await client.ext_notification('custom/note', {})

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
                repo_dir=workspace.repo_dir,
                mcp_url='http://127.0.0.1:9/mcp',
                bearer_token='tok-1',
            )
        ):
            pass


async def test_supervisor_live_seat_steering_cancellation_and_harness_crash(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Live seat add, mid-turn seat removal (cancellation), and graceful request_stop.
    monkeypatch.setenv('FAKE_ACP_HANG', '1')
    ws1 = await GitWorkspace.open_or_init(tmp_path / 'steer_lab')
    custom = {
        'claude-code': _fake_spec('claude-code', 'anthropic'),
        'codex': _fake_spec('codex', 'openai'),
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

        with pytest.raises(RunnerError, match='not active'):
            await sup.remove_seat('claude-1')

        sup.request_stop()
        assert await run_task == 'stopped'

    monkeypatch.delenv('FAKE_ACP_HANG', raising=False)

    # 2. Crashing harness records AgentLeft and stops cleanly with 'all_seats_left' instead of hanging.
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
