import json
import sys
from pathlib import Path

import pytest

from verifold.cli import main
from verifold.cli_doctor import build_doctor_report, format_doctor_report


def test_doctor_ready_and_missing_states(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home_dir = tmp_path / 'home'
    proj_dir = tmp_path / 'proj'
    home_dir.mkdir()
    proj_dir.mkdir()
    monkeypatch.setenv('HOME', str(home_dir))

    # 1. When no agent CLI is on PATH, doctor returns 1 with clear next step.
    monkeypatch.setattr('shutil.which', lambda name: '/usr/bin/git' if name == 'git' else None)
    assert main(['-C', str(proj_dir), 'doctor']) == 1
    out = capsys.readouterr().out
    assert 'action needed' in out
    assert 'Next step: install and sign in' in out

    # 2. Missing git branch + missing adapter runner branch in format_doctor_report.
    monkeypatch.setattr('shutil.which', lambda name: '/usr/bin/claude' if name == 'claude' else None)
    report = build_doctor_report(proj_dir, home_dir=home_dir)
    assert report.ok is False
    rendered = format_doctor_report(report)
    assert 'missing adapter runner' in rendered
    assert 'install Git' in rendered

    # 3. With a ready custom harness + installed skill, doctor returns 0 and emits clean JSON!
    assert main(['skill']) == 0
    capsys.readouterr()
    (home_dir / '.verifold').mkdir(parents=True, exist_ok=True)
    (home_dir / '.verifold' / 'settings.json').write_text(
        json.dumps(
            {
                'harnesses': [
                    {
                        'name': 'claude-code',
                        'title': 'Claude Code',
                        'executable': sys.executable,
                        'command': [sys.executable, '-V'],
                        'family': 'anthropic',
                        'auto_mode': 'auto',
                    }
                ]
            }
        ),
        encoding='utf-8',
    )
    monkeypatch.setattr('shutil.which', lambda _name: sys.executable)

    assert main(['-C', str(proj_dir), '--json', 'doctor']) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload['ok'] is True
    assert len(payload['skills_installed']) == 2
    assert payload['auto_seats_limit'] is None
    assert payload['recommended_seats'] == 'claude-code:2,codex:1,gemini:1'

    assert main(['-C', str(proj_dir), 'doctor']) == 0
    ready_text = capsys.readouterr().out
    assert 'Verifold doctor: ready' in ready_text
    assert 'Recommended seats: claude-code:2,codex:1,gemini:1' in ready_text
    assert 'Agent skill: installed' in ready_text


def test_doctor_json_recommended_seats_with_effective_cap_and_no_harness(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home_dir = tmp_path / 'home'
    proj_dir = tmp_path / 'proj'
    (home_dir / '.verifold').mkdir(parents=True)
    (proj_dir / '.verifold').mkdir(parents=True)
    monkeypatch.setenv('HOME', str(home_dir))

    (home_dir / '.verifold' / 'settings.json').write_text(json.dumps({'auto_seats_limit': 3}), encoding='utf-8')
    (proj_dir / '.verifold' / 'settings.json').write_text(json.dumps({'auto_seats_limit': 2}), encoding='utf-8')

    # No ready harness: recommended_seats is null while effective cap is still reported.
    monkeypatch.setattr('shutil.which', lambda name: '/usr/bin/git' if name == 'git' else None)
    assert main(['-C', str(proj_dir), '--json', 'doctor']) == 1
    no_harness = json.loads(capsys.readouterr().out)
    assert no_harness['ok'] is False
    assert no_harness['auto_seats_limit'] == 2
    assert no_harness['recommended_seats'] is None

    # Ready harnesses respect effective cap (project tightened global 3 -> 2).
    monkeypatch.setattr(
        'shutil.which', lambda name: f'/bin/{name}' if name in {'git', 'claude', 'codex', 'gemini', 'npx'} else None
    )
    assert main(['-C', str(proj_dir), '--json', 'doctor']) == 0
    capped = json.loads(capsys.readouterr().out)
    assert capped['ok'] is True
    assert capped['auto_seats_limit'] == 2
    assert capped['recommended_seats'] == 'claude-code:1,codex:1'

    # Project cannot raise above global cap (global=2, project=4 -> effective=2).
    (home_dir / '.verifold' / 'settings.json').write_text(json.dumps({'auto_seats_limit': 2}), encoding='utf-8')
    (proj_dir / '.verifold' / 'settings.json').write_text(json.dumps({'auto_seats_limit': 4}), encoding='utf-8')
    assert main(['-C', str(proj_dir), '--json', 'doctor']) == 0
    clamped = json.loads(capsys.readouterr().out)
    assert clamped['auto_seats_limit'] == 2
    assert clamped['recommended_seats'] == 'claude-code:1,codex:1'

    # Missing npx leaves only native gemini ready, capped to 2.
    monkeypatch.setattr(
        'shutil.which', lambda name: f'/bin/{name}' if name in {'git', 'claude', 'codex', 'gemini'} else None
    )
    assert main(['-C', str(proj_dir), '--json', 'doctor']) == 0
    native_only = json.loads(capsys.readouterr().out)
    assert native_only['recommended_seats'] == 'gemini:2'
    assert main(['-C', str(proj_dir), 'doctor']) == 0
    assert 'Recommended seats: gemini:2 (auto_seats_limit=2)' in capsys.readouterr().out
