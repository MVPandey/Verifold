import asyncio
import json
import sys
from importlib.metadata import version
from pathlib import Path

import pytest

from verifold import DISTRIBUTION
from verifold.cli import main
from verifold.cli_parser import normalize_argv
from verifold.cli_skill import read_bundled_skill
from verifold.cli_start import load_board_if_exists
from verifold.runner import PIN_REF_PREFIX, run_git

FAKE_AGENT_SCRIPT = Path(__file__).resolve().parents[1] / 'fakes' / 'fake_acp_agent.py'


def _write_home_settings(home_dir: Path, *, ask_human: bool) -> None:
    (home_dir / '.verifold').mkdir(parents=True, exist_ok=True)
    claude_cmd = [sys.executable, str(FAKE_AGENT_SCRIPT), *(('--ask-human',) if ask_human else ())]
    (home_dir / '.verifold' / 'settings.json').write_text(
        json.dumps(
            {
                'seats': 'claude-code:1,codex:1',
                'harnesses': [
                    {
                        'name': 'claude-code',
                        'title': 'Claude Code',
                        'executable': sys.executable,
                        'command': claude_cmd,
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


def test_version_matches_package(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(['--version'])

    assert caught.value.code == 0
    assert capsys.readouterr().out.strip() == f'verifold {version(DISTRIBUTION)}'


def test_no_args_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert 'usage: verifold' in capsys.readouterr().out


async def test_cli_detached_and_foreground_full_lifecycle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home_dir = tmp_path / 'home'
    _write_home_settings(home_dir, ask_human=True)
    monkeypatch.setenv('HOME', str(home_dir))

    monkeypatch.chdir(tmp_path)
    project = tmp_path / 'research project'
    project.mkdir()
    await run_git('init', '-b', 'main', cwd=project)
    (project / 'README.md').write_text('# CLI Test\n', encoding='utf-8')
    await run_git('add', 'README.md', cwd=project)
    await run_git('commit', '-m', 'Init', cwd=project)

    def run_cli(*cli_args: str) -> tuple[int, str, str]:
        code = main(['-C', project.name, *cli_args])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    # 1. Start detached daemon!
    code, out, err = await asyncio.to_thread(run_cli, 'start', 'Build fast_solve', '--detach', '--minutes', '20')
    assert code == 0, err
    assert 'Started Verifold daemon' in out

    try:
        assert (project / '.verifold' / 'record.jsonl').is_file()
        assert not (project / project.name).exists()
        # 2. Wait event-driven for the agent's Ask via `status --wait --until ask --since 0 --json`.
        code, out, err = await asyncio.to_thread(
            run_cli, 'status', '--wait', '--until', 'ask', '--since', '0', '--timeout', '10', '--json'
        )
        assert code == 0, err
        snap = json.loads(out)
        assert snap['woke_on'] == 'ask'
        ask_id = snap['unanswered_asks'][0].split()[0]

        code, out, err = await asyncio.to_thread(
            run_cli, 'status', '--handoff', '--wait', '--until', 'progress', '--since', '0', '--timeout', '2'
        )
        assert code == 0, err
        handoff = json.loads(out)
        assert handoff['daemon_pid'] == snap['daemon_pid']
        assert handoff['unanswered_asks'][0]['id'] == ask_id
        assert handoff['woke_on'] == 'ask'
        assert all(s['active'] for s in handoff['seats'])

        # 3. Answer the Ask via `verifold say --to <ask_id>`, inspect `thread`, `map`, `watch`, and `steer`.
        code, out, err = await asyncio.to_thread(run_cli, 'say', 'Optimize for batch=64', '--to', ask_id)
        assert code == 0, err
        assert 'Posted p-' in out

        code, out, _ = await asyncio.to_thread(run_cli, 'steer', '--minutes', '+10', '--budget', '15.0')
        assert code == 0
        assert 'Steered lab' in out

        code, out, _ = await asyncio.to_thread(run_cli, 'thread')
        assert code == 0
        assert 't-' in out

        code, out, _ = await asyncio.to_thread(run_cli, 'map')
        assert code == 0

        code, out, _ = await asyncio.to_thread(run_cli, 'watch', '--no-follow')
        assert code == 0
        assert 'Optimize for batch=64' in out
        code, out, _ = await asyncio.to_thread(run_cli, 'watch', '--since', '0', '--no-follow')
        assert code == 0
        assert 'opened' in out

        code, out, err = await asyncio.to_thread(run_cli, 'status', '--handoff', '--since', str(handoff['seq']))
        assert code == 0, err
        delta = json.loads(out)
        assert delta['unanswered_asks'] == []
        assert delta['budget_dollars'] == 15
        assert any(event['post'].get('reply_to') == ask_id for event in delta['posts'])

        # 4. Pause daemon with `verifold stop` (keeps lab open!).
        code, out, err = await asyncio.to_thread(run_cli, 'stop')
        assert code == 0, err
        assert 'Paused daemon' in out
    finally:
        await asyncio.to_thread(run_cli, 'stop')

    # 5. Offline `say`, `steer`, `status`, `diff`, `apply`, resume, and `close` work with zero running daemon!
    record = project / '.verifold' / 'record.jsonl'
    before = load_board_if_exists(record)
    assert before.budget_dollars == 15.0
    code, _, err = await asyncio.to_thread(run_cli, 'steer', '--budget', 'off')
    assert code == 0, err
    after = load_board_if_exists(record)
    assert after.budget_dollars is None
    assert after.ends_at == before.ends_at
    assert after.total_cost_dollars == before.total_cost_dollars

    code, out, err = await asyncio.to_thread(run_cli, 'say', 'Offline note while paused')
    assert code == 0, err

    code, out, err = await asyncio.to_thread(
        run_cli, 'steer', '--remove', 'codex-1', '--minutes', '+15', '--budget', '20.0'
    )
    assert code == 0, err

    code, out, _ = await asyncio.to_thread(run_cli, 'status')
    assert code == 0
    assert 'Lab: open' in out

    code, out, _ = await asyncio.to_thread(run_cli, 'status', '--json')
    assert code == 0
    offline_snap = json.loads(out)
    assert offline_snap['results'][0].split()[0].startswith('p-')

    # Zero-arg `diff` and `apply` pick the standing commit automatically!
    code, out, err = await asyncio.to_thread(run_cli, 'diff', '--stat')
    assert code == 0, err
    assert 'fast_solver.py' in out

    code, out, err = await asyncio.to_thread(run_cli, 'apply')
    assert code == 0, err
    assert (project / 'src' / 'fast_solver.py').is_file()

    # Resume the open lab without passing a question or --seats (`_resolve_seats` resume path -> quiescent)!
    _write_home_settings(home_dir, ask_human=False)
    code, out, err = await asyncio.to_thread(run_cli, 'start', '--minutes', '25', '--stop-when-idle')
    assert code == 0, err
    assert 'Lab stopped (quiescent)' in out

    # Trying to start a new question while open fails cleanly.
    code, _out, err = await asyncio.to_thread(run_cli, 'start', 'Should fail while open')
    assert code == 1
    assert 'An open lab exists' in err

    code, out, err = await asyncio.to_thread(run_cli, 'close', '--summary', 'Landed fast_solver.py')
    assert code == 0, err
    assert 'Closed lab' in out

    # Watch on a closed lab replays and exits automatically at LabClosed.
    code, out, err = await asyncio.to_thread(run_cli, 'watch', '--since', '0')
    assert code == 0, err
    assert 'closed' in out

    # Invalid flag on a closed lab fails BEFORE archiving record.jsonl!
    code, _out, err = await asyncio.to_thread(run_cli, 'start', 'Bad seats', '--seats', 'no-such-harness:1')
    assert code == 1
    assert 'Unknown harness' in err
    assert (project / '.verifold' / 'record.jsonl').is_file()
    assert not (project / '.verifold' / 'archive').exists()

    # 6. Bare `verifold "Question..."` shorthand archives closed record.jsonl, streams live events, and runs cleanly!
    await run_git('update-ref', f'{PIN_REF_PREFIX}/p-999', 'HEAD', cwd=project)
    code, out, err = await asyncio.to_thread(
        run_cli,
        'Second lab run',
        '--seats',
        'claude-code:1',
        '--angle',
        '1=Focus on second run',
        '--stop-when-idle',
    )
    assert code == 0, err
    assert 'opened     Second lab run' in out
    assert 'Lab stopped (quiescent)' in out
    archives = list((project / '.verifold' / 'archive').glob('*.jsonl'))
    assert len(archives) == 1
    pins = (await run_git('for-each-ref', '--format=%(refname)', PIN_REF_PREFIX, cwd=project)).splitlines()
    assert f'{PIN_REF_PREFIX}/p-999' not in pins


async def test_module_entrypoint() -> None:
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        '-m',
        'verifold',
        '--version',
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, _ = await proc.communicate()
    assert proc.returncode == 0
    assert stdout.decode('utf-8').strip().startswith('verifold ')


def test_cli_offline_error_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    empty_dir = tmp_path / 'empty'
    empty_dir.mkdir()
    assert main(['-C', str(empty_dir), 'start']) == 1
    assert 'Pass a question' in capsys.readouterr().err

    assert main(['-C', str(empty_dir), 'stop']) == 1
    assert 'No running Verifold daemon' in capsys.readouterr().err

    assert main(['-C', str(empty_dir), 'close']) == 1
    assert 'Cannot close lab' in capsys.readouterr().err

    assert main(['-C', str(empty_dir), 'steer']) == 1
    assert 'at least one' in capsys.readouterr().err

    assert main(['-C', str(empty_dir), 'start', 'Bad angle', '--angle', 'missing-equals']) == 1
    assert 'Invalid --angle' in capsys.readouterr().err

    assert main(['-C', str(empty_dir), 'diff']) == 1
    assert 'No standing proposal or result' in capsys.readouterr().err

    fresh_dir = tmp_path / 'fresh_typo'
    fresh_dir.mkdir()
    with pytest.raises(SystemExit) as bad_cmd:
        main(['-C', str(fresh_dir), 'foobar'])
    assert bad_cmd.value.code == 2
    assert not (fresh_dir / '.verifold').exists()
    capsys.readouterr()


def test_legacy_v011_record_surfaces_clear_error_and_auto_archives_on_new_question(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home_dir = tmp_path / 'home'
    _write_home_settings(home_dir, ask_human=False)
    monkeypatch.setenv('HOME', str(home_dir))

    project = tmp_path / 'legacy_proj'
    (project / '.verifold').mkdir(parents=True)
    legacy_lines = (
        '{"seq":1,"at":"2026-12-04T06:14:56Z","type":"lab_opened","version":1,"question":"Old v0.11 lab"}\n'
        '{"seq":2,"at":"2026-12-04T06:14:56Z","type":"settings_set","settings":{"version":1}}\n'
    )
    (project / '.verifold' / 'record.jsonl').write_text(legacy_lines, encoding='utf-8')

    # Read-only status and resume-without-question give actionable migration messages.
    assert main(['-C', str(project), 'status']) == 1
    assert 'Legacy pre-0.12 record' in capsys.readouterr().err
    assert main(['-C', str(project), 'start']) == 1
    assert 'Legacy pre-0.12 record' in capsys.readouterr().err

    # Starting a new question automatically rotates the legacy v0.11 record into .verifold/archive/!
    code = main(['-C', str(project), 'New v0.12 question', '--seats', 'claude-code:1', '--stop-when-idle'])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    archives = list((project / '.verifold' / 'archive').glob('*.jsonl'))
    assert len(archives) == 1
    assert archives[0].read_text(encoding='utf-8') == legacy_lines


def test_skill_command_and_normalize_argv(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo_skill = Path(__file__).resolve().parents[2] / 'skills' / 'verifold' / 'SKILL.md'
    bundled = read_bundled_skill()
    assert repo_skill.read_text(encoding='utf-8') == bundled
    assert 'verifold' in bundled

    assert normalize_argv(['Fix deadlock']) == ['start', 'Fix deadlock']
    assert normalize_argv(['foobar']) == ['foobar']
    assert normalize_argv(['list']) == ['list']
    assert normalize_argv(['-C', '/tmp/x', '--json', 'Fix deadlock']) == [
        '-C',
        '/tmp/x',
        '--json',
        'start',
        'Fix deadlock',
    ]
    assert normalize_argv(['--project=/tmp/x', 'status']) == ['--project=/tmp/x', 'status']
    assert normalize_argv(['--bad-flag']) == ['--bad-flag']

    home_dir = tmp_path / 'home'
    home_dir.mkdir()
    monkeypatch.setenv('HOME', str(home_dir))

    assert main(['skill', '--print']) == 0
    assert 'name: verifold' in capsys.readouterr().out

    assert main(['skill']) == 0
    out = capsys.readouterr().out
    assert 'Installed Verifold skill' in out
    assert (home_dir / '.claude' / 'skills' / 'verifold' / 'SKILL.md').read_text(encoding='utf-8') == bundled
    assert (home_dir / '.agents' / 'skills' / 'verifold' / 'SKILL.md').read_text(encoding='utf-8') == bundled

    custom_dir = tmp_path / 'custom_skills'
    assert main(['--json', 'skill', '--dir', str(custom_dir)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload == {'installed': [str((custom_dir / 'verifold' / 'SKILL.md').resolve())]}

    # Symlinked skill folder is refused!
    outside = tmp_path / 'outside'
    outside.mkdir()
    sym_root = tmp_path / 'sym_skills'
    sym_root.mkdir()
    (sym_root / 'verifold').symlink_to(outside, target_is_directory=True)
    assert main(['skill', '--dir', str(sym_root)]) == 1
    assert 'symlinked' in capsys.readouterr().err
