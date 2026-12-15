from datetime import UTC, datetime, timedelta

import pytest

from verifold.harnesses import (
    HarnessSpec,
    UnknownHarness,
    is_harness_installed,
    resolve_harness,
)
from verifold.protocol import (
    AgentJoined,
    LabOpened,
    Plan,
    Posted,
    Task,
    TaskClaimed,
    TurnEnded,
    TurnStarted,
)
from verifold.society import (
    AdmissionRefused,
    admit,
    apply,
    budget_stop_reason,
    fold,
    task_views,
    wakeup_prompt,
)

T0 = datetime(2026, 12, 6, 19, 0, tzinfo=UTC)


def test_harness_catalog_lookup_custom_override_and_install_check() -> None:
    assert resolve_harness('antigravity').command == ('agy', 'acp')
    assert resolve_harness('gemini').command == ('gemini', '--acp')
    assert resolve_harness('antigravity').family == resolve_harness('gemini').family == 'google'
    claude = resolve_harness('claude-code')
    assert claude.family == 'anthropic'

    custom_spec = HarnessSpec(
        name='local-acp',
        title='Local ACP',
        executable='python3',
        command=('python3', '-V'),
        family='local',
    )
    assert resolve_harness('local-acp', custom={'local-acp': custom_spec}) == custom_spec
    assert is_harness_installed(custom_spec) is True

    missing_spec = HarnessSpec(
        name='missing',
        title='Missing',
        executable='definitely-not-installed-binary-xyz',
        command=('definitely-not-installed-binary-xyz',),
        family='none',
    )
    assert is_harness_installed(missing_spec) is False

    missing_adapter_spec = HarnessSpec(
        name='missing-adapter',
        title='Missing Adapter',
        executable='python3',
        command=('definitely-not-installed-adapter-xyz',),
        family='local',
    )
    assert is_harness_installed(missing_adapter_spec) is False

    missing_cli_spec = HarnessSpec(
        name='missing-cli',
        title='Missing CLI',
        executable='definitely-not-installed-cli-xyz',
        command=('python3', '-V'),
        family='local',
    )
    assert is_harness_installed(missing_cli_spec) is False

    with pytest.raises(UnknownHarness, match='Unknown harness'):
        resolve_harness('unknown-harness')


def test_turn_events_protect_active_task_leases_and_track_budgets() -> None:
    board = fold(
        (
            LabOpened(
                seq=1,
                at=T0,
                question='Optimize allocator',
                lease_minutes=15,
                ends_at=T0 + timedelta(minutes=60),
                budget_tokens=500,
                budget_dollars=1.0,
            ),
            AgentJoined(
                seq=2,
                at=T0 + timedelta(minutes=1),
                agent='claude-1',
                harness='claude-code',
                model='opus',
                family='anthropic',
                starting_angle='Slab arena',
            ),
            AgentJoined(
                seq=3,
                at=T0 + timedelta(minutes=1),
                agent='codex-1',
                harness='codex',
                model='gpt',
                family='openai',
            ),
            Posted(
                seq=4,
                at=T0 + timedelta(minutes=2),
                title='Tasks',
                post=Task(id='p-4', thread='t-4', author='claude-1', text='Run 30-min stress suite'),
            ),
            TaskClaimed(seq=5, at=T0 + timedelta(minutes=3), task='p-4', agent='codex-1'),
        )
    )

    # Turn 1 wakeup prompt includes question and starting angle.
    first_prompt = wakeup_prompt(board, 'claude-1', last_seen_seq=0)
    assert first_prompt is not None
    assert 'Slab arena' in first_prompt

    # Start codex-1's turn at t=5 (while its 15m lease until t=18 is standing).
    start_turn = TurnStarted(seq=6, at=T0 + timedelta(minutes=5), agent='codex-1')
    admit(board, start_turn)
    board = apply(board, start_turn)

    with pytest.raises(AdmissionRefused, match='already in an active turn'):
        admit(board, TurnStarted(seq=7, at=T0 + timedelta(minutes=6), agent='codex-1'))
    with pytest.raises(AdmissionRefused, match='no active turn to end'):
        admit(board, TurnEnded(seq=7, at=T0 + timedelta(minutes=6), agent='claude-1'))

    # Even at t=30 (past initial t=18 lease), codex-1's active turn protects its task claim!
    assert task_views(board, T0 + timedelta(minutes=30))[0].holder == 'codex-1'
    assert wakeup_prompt(board, 'codex-1', last_seen_seq=0) is None  # in_turn seats are not re-woken

    end_turn = TurnEnded(
        seq=7,
        at=T0 + timedelta(minutes=31),
        agent='codex-1',
        tokens=300,
        cost_dollars=0.4,
        stop_reason='end_turn',
    )
    admit(board, end_turn)
    board = apply(board, end_turn)
    assert board.total_tokens == 300
    assert board.total_cost_dollars == pytest.approx(0.4)
    assert budget_stop_reason(board, T0 + timedelta(minutes=31)) is None
    assert budget_stop_reason(board, T0 + timedelta(minutes=61)) == 'time_limit_reached'

    # Peer post triggers doorbell for codex-1, while own post does not wake author.
    peer_plan = Posted(
        seq=8,
        at=T0 + timedelta(minutes=32),
        post=Plan(id='p-8', thread='t-4', author='claude-1', text='Try thread-local magazine'),
    )
    board = apply(board, peer_plan)
    assert wakeup_prompt(board, 'claude-1', last_seen_seq=7) is None
    doorbell = wakeup_prompt(board, 'codex-1', last_seen_seq=7)
    assert doorbell is not None
    assert '1 peer update(s)' in doorbell

    # Exceeding token or dollar limits triggers budget_stop_reason.
    board_tokens = apply(
        board,
        TurnEnded(seq=9, at=T0 + timedelta(minutes=33), agent='codex-1', tokens=250, cost_dollars=0.1),
    )
    assert budget_stop_reason(board_tokens, T0 + timedelta(minutes=33)) == 'token_budget_reached'

    board_dollars = apply(
        board,
        TurnEnded(seq=9, at=T0 + timedelta(minutes=33), agent='codex-1', tokens=10, cost_dollars=0.7),
    )
    assert budget_stop_reason(board_dollars, T0 + timedelta(minutes=33)) == 'dollar_budget_reached'
