import asyncio
import json
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from verifold.cli import main
from verifold.cli_start import load_board_if_exists
from verifold.harnesses import HARNESS_CATALOG, HarnessSpec
from verifold.runner import RunnerError, default_seat_spec, parse_seat_assignments, run_git

FAKE_AGENT_SCRIPT = Path(__file__).resolve().parents[2] / 'fakes' / 'fake_acp_agent.py'


def _fake_which(available: set[str]) -> Callable[[str], str | None]:
    def _lookup(cmd: str) -> str | None:
        return f'/bin/{cmd}' if cmd in available else None

    return _lookup


@pytest.mark.parametrize(
    ('available', 'limit', 'expected'),
    [
        ({'claude', 'npx'}, None, 'claude-code:3'),
        ({'claude', 'npx'}, 1, 'claude-code:1'),
        ({'claude', 'npx'}, 2, 'claude-code:2'),
        ({'claude', 'npx'}, 5, 'claude-code:3'),
        ({'claude', 'codex', 'gemini'}, None, 'gemini:3'),
        ({'agy', 'gemini'}, None, 'antigravity:3'),
        ({'claude', 'codex', 'agy', 'gemini', 'npx'}, None, 'claude-code:2,codex:1,antigravity:1'),
        ({'claude', 'codex', 'npx'}, None, 'claude-code:2,codex:2'),
        ({'claude', 'codex', 'npx'}, 1, 'claude-code:1'),
        ({'claude', 'codex', 'npx'}, 2, 'claude-code:1,codex:1'),
        ({'claude', 'codex', 'npx'}, 3, 'claude-code:2,codex:1'),
        ({'claude', 'codex', 'npx'}, 6, 'claude-code:2,codex:2'),
        ({'claude', 'codex', 'gemini', 'npx'}, None, 'claude-code:2,codex:1,gemini:1'),
        ({'claude', 'codex', 'gemini', 'npx'}, 1, 'claude-code:1'),
        ({'claude', 'codex', 'gemini', 'npx'}, 2, 'claude-code:1,codex:1'),
        ({'claude', 'codex', 'gemini', 'npx'}, 3, 'claude-code:1,codex:1,gemini:1'),
        ({'claude', 'codex', 'gemini', 'npx'}, 4, 'claude-code:2,codex:1,gemini:1'),
    ],
)
def test_default_seat_spec_ready_filtering_diversity_and_cap(
    monkeypatch: pytest.MonkeyPatch,
    available: set[str],
    limit: int | None,
    expected: str,
) -> None:
    monkeypatch.setattr('shutil.which', _fake_which(available))
    spec = default_seat_spec(auto_seats_limit=limit)
    assert spec == expected
    assignments = parse_seat_assignments(spec)
    if limit is not None:
        assert len(assignments) <= limit


def test_default_seat_spec_deduplicates_families_and_keeps_deterministic_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    custom = {
        'claude-alt': HarnessSpec(
            name='claude-alt',
            title='Claude Alt',
            executable='claude-alt',
            command=('claude-alt', '--acp'),
            family='Anthropic',
        ),
        'local-acp': HarnessSpec(
            name='local-acp',
            title='Local ACP',
            executable='local-acp',
            command=('local-acp', '--acp'),
            family='local',
        ),
    }

    # Same-family duplicate custom harness is skipped in favor of distinct family `gemini`.
    monkeypatch.setattr('shutil.which', _fake_which({'claude', 'npx', 'claude-alt', 'gemini'}))
    assert default_seat_spec(custom) == 'claude-code:2,gemini:2'

    # Unready catalog harness in a family does not block a ready custom harness of that family.
    monkeypatch.setattr('shutil.which', _fake_which({'codex', 'npx', 'claude-alt'}))
    assert default_seat_spec(custom) == 'codex:2,claude-alt:2'

    # Four distinct ready families receive one seat each when uncapped.
    monkeypatch.setattr('shutil.which', _fake_which({'claude', 'codex', 'gemini', 'npx', 'local-acp'}))
    spec = default_seat_spec(custom)
    assert spec == 'claude-code:1,codex:1,gemini:1,local-acp:1'
    parsed = parse_seat_assignments(spec, custom=custom)
    assert [item.harness.family for item in parsed] == ['anthropic', 'openai', 'google', 'local']


def test_default_seat_spec_error_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr('shutil.which', _fake_which({'claude', 'codex'}))  # missing npx adapter
    with pytest.raises(RunnerError, match='No ready ACP harness'):
        default_seat_spec()

    monkeypatch.setattr('shutil.which', _fake_which({'gemini'}))
    with pytest.raises(RunnerError, match='auto_seats_limit'):
        default_seat_spec(auto_seats_limit=0)
    with pytest.raises(RunnerError, match='auto_seats_limit'):
        default_seat_spec(auto_seats_limit=-2)


async def test_cli_start_auto_seats_limit_overrides_and_resume_preservation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home_dir = tmp_path / 'home'
    (home_dir / '.verifold').mkdir(parents=True)
    (home_dir / '.verifold' / 'settings.json').write_text(
        json.dumps(
            {
                'harnesses': [
                    {
                        'name': item.name,
                        'title': item.title,
                        'executable': sys.executable,
                        'command': [sys.executable, str(FAKE_AGENT_SCRIPT)],
                        'family': item.family,
                        'auto_mode': 'auto',
                    }
                    for item in HARNESS_CATALOG.values()
                ]
            }
        ),
        encoding='utf-8',
    )
    monkeypatch.setenv('HOME', str(home_dir))

    project = tmp_path / 'auto_seats_lab'
    project.mkdir()
    await run_git('init', '-b', 'main', cwd=project)
    (project / 'README.md').write_text('# Lab\n', encoding='utf-8')
    await run_git('add', 'README.md', cwd=project)
    await run_git('commit', '-m', 'init', cwd=project)

    async def invoke(*cli_args: str) -> None:
        code = await asyncio.to_thread(main, ['-C', str(project), *cli_args])
        assert code == 0, capsys.readouterr().err

    def active_ids() -> list[str]:
        board = load_board_if_exists(project / '.verifold' / 'record.jsonl')
        return [seat.id for seat in board.seats if seat.active]

    await invoke('config', 'auto_seats_limit=2')
    await invoke('start', 'Capped auto run', '--detach', '--minutes', '1')
    try:
        assert active_ids() == ['claude-1', 'codex-1']
    finally:
        await invoke('close')

    await invoke('config', 'auto_seats_limit=1')
    await invoke('start', 'Explicit seats', '--seats', 'codex:1,gemini:2', '--stop-when-idle')
    assert active_ids() == ['codex-1', 'gemini-1', 'gemini-2']
    await invoke('start', '--stop-when-idle')
    assert active_ids() == ['codex-1', 'gemini-1', 'gemini-2']
    await invoke('close')

    await invoke('config', 'seats=codex:2')
    await invoke('start', 'Configured seats', '--stop-when-idle')
    assert active_ids() == ['codex-1', 'codex-2']
