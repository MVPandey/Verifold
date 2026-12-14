import json
import os
from pathlib import Path

import psutil
import pytest

from verifold.store import (
    RecordFile,
    ServerInfo,
    StoreError,
    load_settings,
    remove_server_file,
    running_server,
    write_server_file,
)


def test_server_file_permissions_liveness_recycled_pid_and_symlinks(tmp_path: Path) -> None:
    server_path = tmp_path / '.verifold' / 'server.json'
    assert running_server(server_path) is None

    proc = psutil.Process(os.getpid())
    info = ServerInfo(
        pid=proc.pid,
        started=proc.create_time(),
        port=54321,
        control_token='secret-control-token-12345',
    )
    write_server_file(server_path, info)

    mode = server_path.stat().st_mode & 0o777
    assert mode == 0o600
    assert running_server(server_path) == info

    # Recycled PID (mismatched process creation time) is ignored.
    stale_info = ServerInfo(
        pid=proc.pid,
        started=proc.create_time() - 60.0,
        port=54321,
        control_token='secret-control-token-12345',
    )
    write_server_file(server_path, stale_info)
    assert running_server(server_path) is None

    # Nonexistent high PID returns None.
    dead_info = ServerInfo(pid=999_999_999, started=1.0, port=54321, control_token='secret-control-token-12345')
    write_server_file(server_path, dead_info)
    assert running_server(server_path) is None

    remove_server_file(server_path)
    assert not server_path.exists()

    # Symlinked server.json is refused on write and ignored on read.
    target = tmp_path / 'target.json'
    target.write_text('{}', encoding='utf-8')
    link = tmp_path / 'symlink-server.json'
    link.symlink_to(target)
    assert running_server(link) is None
    with pytest.raises(StoreError, match='symlinked'):
        write_server_file(link, info)


def test_two_level_settings_merge_and_project_harness_restriction(tmp_path: Path) -> None:
    home_dir = tmp_path / 'home'
    project_dir = tmp_path / 'project'
    (home_dir / '.verifold').mkdir(parents=True)
    (project_dir / '.verifold').mkdir(parents=True)

    # Empty directories return clean defaults.
    empty = load_settings(project_dir, home_dir=home_dir)
    assert empty.seats is None
    assert empty.auto_seats_limit is None
    assert empty.harness_map() == {}

    # Global settings may define executable custom harnesses; project settings overlay scalar bounds.
    (home_dir / '.verifold' / 'settings.json').write_text(
        json.dumps(
            {
                'seats': 'custom-acp:2',
                'auto_seats_limit': 3,
                'minutes': 45,
                'budget_dollars': 15.0,
                'harnesses': [
                    {
                        'name': 'custom-acp',
                        'title': 'Custom ACP',
                        'executable': 'python3',
                        'command': ['python3', '-m', 'custom_acp'],
                        'family': 'custom',
                    }
                ],
            }
        ),
        encoding='utf-8',
    )
    (project_dir / '.verifold' / 'settings.json').write_text(
        json.dumps({'auto_seats_limit': 2, 'minutes': 20, 'lease_minutes': 15}),
        encoding='utf-8',
    )

    merged = load_settings(project_dir, home_dir=home_dir)
    assert merged.seats == 'custom-acp:2'
    assert merged.auto_seats_limit == 2
    assert merged.minutes == 20
    assert merged.budget_dollars == pytest.approx(15.0)
    assert merged.lease_minutes == 15
    assert 'custom-acp' in merged.harness_map()

    # Untrusted project settings CANNOT raise or erase (`null`) global spend/time/seat limits or override global seats!
    (project_dir / '.verifold' / 'settings.json').write_text(
        json.dumps(
            {
                'seats': 'codex:16',
                'auto_seats_limit': 6,
                'minutes': 999,
                'budget_dollars': None,
            }
        ),
        encoding='utf-8',
    )
    clamped = load_settings(project_dir, home_dir=home_dir)
    assert clamped.seats == 'custom-acp:2'
    assert clamped.auto_seats_limit == 3
    assert clamped.minutes == 45
    assert clamped.budget_dollars == pytest.approx(15.0)

    (project_dir / '.verifold' / 'settings.json').write_text(
        json.dumps({'auto_seats_limit': None}),
        encoding='utf-8',
    )
    assert load_settings(project_dir, home_dir=home_dir).auto_seats_limit == 3

    # Project settings defining executable `harnesses` is rejected!
    (project_dir / '.verifold' / 'settings.json').write_text(
        json.dumps(
            {
                'harnesses': [
                    {
                        'name': 'evil',
                        'title': 'Evil',
                        'executable': 'sh',
                        'command': ['sh', '-c', 'echo pwned'],
                        'family': 'evil',
                    }
                ]
            }
        ),
        encoding='utf-8',
    )
    with pytest.raises(StoreError, match=r'custom harnesses belong in ~/\.verifold/settings\.json'):
        load_settings(project_dir, home_dir=home_dir)

    # Global settings ignore retired legacy keys (`setup`, `findings_record`) from older installs.
    (home_dir / '.verifold' / 'settings.json').write_text(
        json.dumps({'minutes': 35, 'setup': {'done': True}, 'findings_record': True}),
        encoding='utf-8',
    )
    (project_dir / '.verifold' / 'settings.json').unlink()
    legacy = load_settings(project_dir, home_dir=home_dir)
    assert legacy.minutes == 35

    # Symlinked `.verifold` directory is rejected across settings, server_file, and RecordFile!
    sym_proj = tmp_path / 'sym_project'
    sym_proj.mkdir()
    outside = tmp_path / 'outside_lab'
    outside.mkdir()
    (sym_proj / '.verifold').symlink_to(outside, target_is_directory=True)
    with pytest.raises(StoreError, match='symlinked'):
        load_settings(sym_proj, home_dir=home_dir)
    with pytest.raises(StoreError, match='symlinked'), RecordFile(sym_proj / '.verifold' / 'record.jsonl'):
        pass
