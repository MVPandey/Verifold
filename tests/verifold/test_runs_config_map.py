import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from verifold.cli import main
from verifold.protocol import AgentJoined, LabOpened
from verifold.runner import run_git
from verifold.server import format_brief
from verifold.society import fold, wakeup_prompt
from verifold.store import StoreError, resolve_record_path

FAKE_AGENT_SCRIPT = Path(__file__).resolve().parents[1] / 'fakes' / 'fake_acp_agent.py'


def _write_fake_harnesses(home_dir: Path) -> None:
    (home_dir / '.verifold').mkdir(parents=True, exist_ok=True)
    (home_dir / '.verifold' / 'settings.json').write_text(
        json.dumps(
            {
                'seats': 'claude-code:1,codex:1',
                'harnesses': [
                    {
                        'name': 'claude-code',
                        'title': 'Claude Code',
                        'executable': sys.executable,
                        'command': [sys.executable, str(FAKE_AGENT_SCRIPT)],
                        'family': 'anthropic',
                        'auto_mode': 'auto',
                    },
                    {
                        'name': 'codex',
                        'title': 'Codex',
                        'executable': sys.executable,
                        'command': [sys.executable, str(FAKE_AGENT_SCRIPT)],
                        'family': 'openai',
                        'auto_mode': 'auto',
                    },
                ],
            }
        ),
        encoding='utf-8',
    )


def test_deliverable_and_deep_research_in_domain_prompt_and_brief() -> None:
    t0 = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
    board = fold(
        (
            LabOpened(
                seq=1,
                at=t0,
                question='Prove causal identifiability',
                deliverable='Markdown paper + CSV tables + pytest suite',
                deep_research=True,
            ),
            AgentJoined(seq=2, at=t0, agent='claude-1', harness='claude-code', model='opus', family='anthropic'),
        )
    )
    prompt = wakeup_prompt(board, 'claude-1', 0)
    assert prompt is not None
    assert 'Deliverable: Markdown paper + CSV tables + pytest suite' in prompt
    assert 'Deep research enabled:' in prompt

    brief_text = format_brief(board, 'claude-1', t0, since=0)
    assert 'Deliverable: Markdown paper + CSV tables + pytest suite' in brief_text


def test_config_cli_global_project_clamping_and_validation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home_dir = tmp_path / 'home'
    proj_dir = tmp_path / 'proj'
    home_dir.mkdir()
    proj_dir.mkdir()
    monkeypatch.setenv('HOME', str(home_dir))

    # Global write with preflight=confirm, sandbox=true, budget_dollars=12.5
    assert (
        main(
            [
                '-C',
                str(proj_dir),
                '--json',
                'config',
                '--global',
                'preflight=confirm',
                'sandbox=true',
                'auto_seats_limit=2',
                'budget_dollars=12.5',
                'minutes=30',
            ]
        )
        == 0
    )
    global_out = json.loads(capsys.readouterr().out)
    assert global_out['effective']['preflight'] == 'confirm'
    assert global_out['effective']['sandbox'] is True
    assert global_out['effective']['auto_seats_limit'] == 2

    # Project overlay cannot weaken global preflight=confirm, sandbox=True, auto_seats_limit=2, or budget_dollars=12.5!
    assert (
        main(
            [
                '-C',
                str(proj_dir),
                'config',
                'preflight=auto',
                'deep_research=true',
                'sandbox=false',
                'auto_seats_limit=4',
                'budget_dollars=50',
                'deliverable=Paper with plots',
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert 'Updated' in out
    assert 'preflight: confirm' in out
    assert 'deep_research: True' in out
    assert 'sandbox: True' in out
    assert 'auto_seats_limit: 2' in out
    assert 'budget_dollars: 12.5' in out
    assert 'deliverable: Paper with plots' in out

    # Clearing a project key with =none works cleanly and returns consistent effective schema.
    assert main(['-C', str(proj_dir), '--json', 'config', 'deliverable=none']) == 0
    cleared = json.loads(capsys.readouterr().out)
    assert cleared['effective']['deliverable'] == ''

    # Plain `verifold config` reads effective values.
    assert main(['-C', str(proj_dir), '--json', 'config']) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown['effective']['deep_research'] is True

    # Error branches for bad key, bad bool, bad int, bad float.
    assert main(['-C', str(proj_dir), 'config', 'unknown_key=1']) == 1
    capsys.readouterr()
    assert main(['-C', str(proj_dir), 'config', 'deep_research=maybe']) == 1
    capsys.readouterr()
    assert main(['-C', str(proj_dir), 'config', 'minutes=abc']) == 1
    capsys.readouterr()
    assert main(['-C', str(proj_dir), 'config', 'budget_dollars=xyz']) == 1
    capsys.readouterr()
    assert main(['-C', str(proj_dir), 'config', 'auto_seats_limit=0']) == 1
    capsys.readouterr()
    assert main(['-C', str(proj_dir), 'config', 'auto_seats_limit=17']) == 1
    capsys.readouterr()
    assert main(['-C', str(proj_dir), 'config', 'auto_seats_limit=abc']) == 1
    capsys.readouterr()


async def test_runs_history_global_index_archived_inspection_and_live_map_editing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home_dir = tmp_path / 'home'
    _write_fake_harnesses(home_dir)
    monkeypatch.setenv('HOME', str(home_dir))

    proj_a = tmp_path / 'alpha_lab'
    proj_b = tmp_path / 'beta_lab'
    for proj in (proj_a, proj_b):
        proj.mkdir()
        await run_git('init', '-b', 'main', cwd=proj)
        (proj / 'README.md').write_text('# Lab\n', encoding='utf-8')
        await run_git('add', 'README.md', cwd=proj)
        await run_git('commit', '-m', 'init', cwd=proj)

    def invoke(proj: Path, *cli_args: str) -> tuple[int, str, str]:
        code = main(['-C', str(proj), *cli_args])
        cap = capsys.readouterr()
        return code, cap.out, cap.err

    # Empty folder reports no runs cleanly.
    code, out, _ = await asyncio.to_thread(invoke, proj_a, 'runs')
    assert code == 0
    assert 'No Verifold runs recorded yet' in out

    # Run 1 in proj_a (detached) -> test live `verifold map <sec> --set ...` over /control/map!
    code, out, err = await asyncio.to_thread(
        invoke,
        proj_a,
        'start',
        'First alpha question',
        '--deliverable',
        'Benchmark report',
        '--deep-research',
        '--seats',
        'claude-code:1',
        '--detach',
    )
    assert code == 0, err

    try:
        code, out, err = await asyncio.to_thread(
            invoke, proj_a, 'map', 'prior-work', '--set', 'Seeded by person while daemon is live.'
        )
        assert code == 0, err
        assert 'prior-work@r1' in out
    finally:
        await asyncio.to_thread(invoke, proj_a, 'close', '--summary', 'Completed alpha run 1')

    # Offline `verifold map --file` updates prior-work@r2? Closed lab rejects writes; test offline write on open proj_b!
    note_file = tmp_path / 'map_note.md'
    note_file.write_text('Loaded from markdown file.', encoding='utf-8')

    # Start Run 2 in proj_a (archives Run 1!), pause it, and edit map offline!
    code, _, err = await asyncio.to_thread(
        invoke, proj_a, 'start', 'Second alpha question', '--seats', 'claude-code:1', '--stop-when-idle'
    )
    assert code == 0, err

    code, out, err = await asyncio.to_thread(invoke, proj_a, 'map', 'context', '--file', str(note_file), '--json')
    assert code == 0, err
    assert json.loads(out)['rev'] == 1

    # Missing section, missing file, archived --run write, or passing both --set and --file fails cleanly.
    code, _, _ = await asyncio.to_thread(invoke, proj_a, 'map', '--set', 'no-section')
    assert code == 1
    code, _, _ = await asyncio.to_thread(invoke, proj_a, 'map', 'context', '--run', 'old', '--set', 'x')
    assert code == 1
    code, _, _ = await asyncio.to_thread(invoke, proj_a, 'map', 'context', '--file', str(tmp_path / 'missing.md'))
    assert code == 1
    code, _, _ = await asyncio.to_thread(invoke, proj_a, 'map', 'context', '--set', 'x', '--file', str(note_file))
    assert code == 1

    # Also seed a legacy v0.11 archive in proj_a to verify legacy archive visibility!
    (proj_a / '.verifold' / 'archive' / '20261204T061456Z-legacy.jsonl').write_text(
        '{"seq":1,"at":"2026-12-04T06:14:56Z","type":"lab_opened","version":1,"question":"Legacy Dec 4 lab"}\n'
        '{"seq":2,"at":"2026-12-04T06:14:56Z","type":"settings_set","settings":{"version":1}}\n',
        encoding='utf-8',
    )

    # Run 1 in proj_b!
    code, _, err = await asyncio.to_thread(
        invoke, proj_b, 'Beta project question', '--seats', 'codex:1', '--stop-when-idle'
    )
    assert code == 0, err

    # `verifold runs` and `verifold list` in proj_a show active + archived Run 1 + legacy archive!
    code, out, err = await asyncio.to_thread(invoke, proj_a, 'runs')
    assert code == 0, err
    code_list, out_list, err_list = await asyncio.to_thread(invoke, proj_a, 'list')
    assert code_list == 0, err_list
    assert out_list == out
    assert 'Second alpha question' in out
    assert 'First alpha question' in out
    assert 'Benchmark report' in out
    assert 'Completed alpha run 1' in out
    assert 'Legacy Dec 4 lab' in out

    # `verifold runs --all --json` lists runs across BOTH alpha_lab and beta_lab!
    code, out, err = await asyncio.to_thread(invoke, proj_a, 'runs', '--all', '--json')
    assert code == 0, err
    all_runs = json.loads(out)['runs']
    questions = {item['question'] for item in all_runs}
    assert {'Second alpha question', 'First alpha question', 'Legacy Dec 4 lab', 'Beta project question'} <= questions

    # Inspect archived Run 1 via `--run <prefix>` on status, thread, and map!
    archived_id = next(item['run_id'] for item in all_runs if item['question'] == 'First alpha question')
    prefix = archived_id[:12]
    code, out, err = await asyncio.to_thread(invoke, proj_a, 'status', '--run', prefix)
    assert code == 0, err
    assert 'First alpha question' in out
    assert 'Deliverable: Benchmark report' in out

    code, out, err = await asyncio.to_thread(invoke, proj_a, 'map', 'prior-work', '--run', archived_id)
    assert code == 0, err
    assert 'Seeded by person while daemon is live.' in out

    code, _, err = await asyncio.to_thread(invoke, proj_a, 'thread', '--run', archived_id)
    assert code == 0, err

    with pytest.raises(StoreError, match='Unknown run'):
        resolve_record_path(proj_a, 'nonexistent-run-id')
    (proj_a / '.verifold' / 'archive' / '20261204T061456Z-second.jsonl').write_text('', encoding='utf-8')
    with pytest.raises(StoreError, match='Ambiguous run prefix'):
        resolve_record_path(proj_a, '20261204T061456Z')
