import json
import sys
from pathlib import Path

import pytest

from verifold.cli import main
from verifold.cli_doctor import DoctorReport, check_harnesses, format_doctor_report
from verifold.harnesses import HARNESS_CATALOG, HarnessSpec
from verifold.store import LabSettings

FAKE = Path(__file__).resolve().parents[1] / 'fakes' / 'fake_acp_agent.py'


def _settings(**flags: str) -> LabSettings:
    harnesses = tuple(
        HarnessSpec(
            name=spec.name,
            title=spec.title,
            executable=sys.executable,
            command=(sys.executable, str(FAKE), flags.get(spec.name, '--no-http')),
            family=spec.family,
        )
        for spec in HARNESS_CATALOG.values()
    )
    return LabSettings(harnesses=harnesses, auto_seats_limit=3)


def test_missing_prerequisites(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setattr('shutil.which', lambda name: '/usr/bin/git' if name == 'git' else None)
    assert main(['-C', str(tmp_path), 'doctor', '--json']) == 1
    report = json.loads(capsys.readouterr().out)
    assert report['ok'] is False
    assert report['recommended_seats'] is None
    assert main(['-C', str(tmp_path), 'start', 'No working harness']) == 1
    assert 'Run verifold doctor' in capsys.readouterr().err
    assert not (tmp_path / '.verifold').exists()
    assert main(['-C', str(tmp_path), 'doctor']) == 1
    assert 'Next step: install and sign in' in capsys.readouterr().out
    monkeypatch.setattr('shutil.which', lambda name: '/usr/bin/claude' if name == 'claude' else None)
    assert main(['-C', str(tmp_path), 'doctor']) == 1
    text = capsys.readouterr().out
    assert 'missing adapter runner' in text
    assert 'install Git' in text


def test_doctor_opens_board_without_a_prompt_and_start_uses_the_same_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    home = tmp_path / 'home'
    project = tmp_path / 'project'
    (home / '.verifold').mkdir(parents=True)
    (project / '.verifold').mkdir(parents=True)
    monkeypatch.setenv('HOME', str(home))
    settings = _settings(codex='--auth-required', antigravity='--reject-board', gemini='--probe')
    (home / '.verifold/settings.json').write_text(settings.model_dump_json())
    (project / '.verifold/settings.json').write_text('{"auto_seats_limit": 1}')
    assert main(['skill']) == 0
    capsys.readouterr()
    assert main(['-C', str(project), 'doctor', '--json']) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload['ok'] is True
    assert len(payload['skills_installed']) == 2
    assert payload['auto_seats_limit'] == 1
    assert payload['recommended_seats'] == 'gemini:1'
    checks = {item['name']: item for item in payload['harnesses']}
    assert 'HTTP MCP' in checks['claude-code']['error']
    assert 'Sign in' in checks['codex']['error']
    assert '-32602' in checks['antigravity']['error']
    assert 'Bearer' not in str(payload)
    assert [name for name, item in checks.items() if item['ready']] == ['gemini']
    assert checks['gemini']['models'] == ['base', 'gpt', 'opus']
    assert not (home / 'unexpected-prompt').exists()
    assert not (project / '.verifold/record.jsonl').exists()
    assert not (project / '.git').exists()
    text = format_doctor_report(DoctorReport.model_validate(payload))
    assert 'models: base, gpt, opus' in text
    assert 'Recommended seats: gemini:1 (auto_seats_limit=1)' in text

    assert main(['-C', str(project), 'start', 'Test the fallback', '--stop-when-idle']) == 0
    assert (project / '.verifold/seats/gemini-1').is_dir()
    assert (home / 'unexpected-prompt').exists()


async def test_auto_skips_a_redundant_harness_and_doctor_bounds_startup() -> None:
    settings = _settings(antigravity='--no-selector', gemini='--probe')
    checks, spec = await check_harnesses(settings, automatic=True)
    assert spec == 'antigravity:3'
    assert checks[-1].name == 'antigravity'
    assert checks[-1].ready
    assert checks[-1].models == ()
    checks, spec = await check_harnesses(settings, timeout=0.001)
    assert spec is None
    assert all(not check.ready and 'timed out' in (check.error or '') for check in checks)
