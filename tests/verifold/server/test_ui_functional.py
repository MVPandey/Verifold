import argparse
import asyncio
import json
import sys
import urllib.request
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from verifold.cli import main
from verifold.cli_ui import run_ui
from verifold.runner import run_git
from verifold.server import ServerError, create_ui_app

FAKE_AGENT_SCRIPT = Path(__file__).resolve().parents[2] / 'fakes' / 'fake_acp_agent.py'


def _write_fake_harnesses(home_dir: Path) -> None:
    (home_dir / '.verifold').mkdir(parents=True, exist_ok=True)
    (home_dir / '.verifold' / 'settings.json').write_text(
        json.dumps(
            {
                'seats': 'claude-code:1',
                'harnesses': [
                    {
                        'name': 'claude-code',
                        'title': 'Claude Code',
                        'executable': sys.executable,
                        'command': [sys.executable, str(FAKE_AGENT_SCRIPT)],
                        'family': 'anthropic',
                        'auto_mode': 'auto',
                    }
                ],
            }
        ),
        encoding='utf-8',
    )


def _exercise_ui_app(proj: Path, tmp_path: Path, home_dir: Path) -> None:
    with pytest.raises(ServerError, match='must not be empty'):
        create_ui_app(proj, '   ', home_dir=home_dir)

    token = 'test-ui-secret-token'
    app = create_ui_app(proj, token, home_dir=home_dir)
    headers = {'X-Verifold-Token': token}

    # DNS-rebinding Host header is rejected with 400 before GET / executes!
    with TestClient(app, base_url='http://evil.example') as rebound_client:
        assert rebound_client.get('/').status_code == 400

    with TestClient(app, base_url='http://127.0.0.1') as client:
        index = client.get('/')
        assert index.status_code == 200
        assert token in index.text

        assert client.get('/api/snapshot').status_code == 401
        assert client.get('/api/snapshot', headers={'X-Verifold-Token': 'wrong'}).status_code == 401
        assert client.get('/api/snapshot', headers={**headers, 'Origin': 'http://evil.example'}).status_code == 403

        unregistered = tmp_path / 'unregistered_secret'
        unregistered.mkdir()
        bad_proj = client.get('/api/snapshot', params={'project': str(unregistered)}, headers=headers)
        assert bad_proj.status_code == 400

        # Empty/whitespace map content is rejected cleanly with 422 (never 500!).
        bad_map = client.post(
            '/api/map',
            json={'project_dir': str(proj), 'section': 'hypotheses', 'content': '   '},
            headers=headers,
        )
        assert bad_map.status_code == 422

        map_resp = client.post(
            '/api/map',
            json={'project_dir': str(proj), 'section': 'hypotheses', 'content': 'Angle A holds under N=64.'},
            headers=headers,
        )
        assert map_resp.status_code == 200
        assert any(s['key'] == 'hypotheses' for s in map_resp.json()['sections'])

        say_resp = client.post(
            '/api/say',
            json={'project_dir': str(proj), 'text': 'Check boundary N=128 next'},
            headers=headers,
        )
        assert say_resp.status_code == 200
        assert any(p['text'] == 'Check boundary N=128 next' for p in say_resp.json()['posts'])

        cfg_resp = client.post(
            '/api/config',
            json={
                'project_dir': str(proj),
                'is_global': False,
                'preflight': 'auto',
                'deep_research': True,
                'sandbox': False,
                'seats': 'claude-code:1',
                'deliverable': 'Paper + reproduction script',
            },
            headers=headers,
        )
        assert cfg_resp.status_code == 200
        assert cfg_resp.json()['settings']['preflight'] == 'auto'
        assert cfg_resp.json()['settings']['deep_research'] is True


async def test_view_static_html_xss_escaping_and_ui_app_mutations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home_dir = tmp_path / 'home'
    _write_fake_harnesses(home_dir)
    monkeypatch.setenv('HOME', str(home_dir))

    proj = tmp_path / 'ui_lab'
    proj.mkdir()
    await run_git('init', '-b', 'main', cwd=proj)
    (proj / 'README.md').write_text('# UI Lab\n', encoding='utf-8')
    await run_git('add', 'README.md', cwd=proj)
    await run_git('commit', '-m', 'init', cwd=proj)

    loop = asyncio.get_running_loop()
    opened_urls: list[str] = []
    browser_opened = asyncio.Event()

    def _fake_open(url: str) -> bool:
        opened_urls.append(url)
        loop.call_soon_threadsafe(browser_opened.set)
        return True

    monkeypatch.setattr('verifold.cli_ui.webbrowser.open', _fake_open)

    # 1. Start detached daemon to verify live ControlClient forwarding from `ui_app`!
    code = await asyncio.to_thread(
        main,
        [
            '-C',
            str(proj),
            'start',
            'Investigate </script><script>alert(1)</script> & __VF_LIVE_JSON__',
            '--deliverable',
            'Clean proof report',
            '--detach',
        ],
    )
    assert code == 0
    capsys.readouterr()

    try:

        def _live_forward() -> None:
            app = create_ui_app(proj, 'live-tok', home_dir=home_dir)
            with TestClient(app, base_url='http://127.0.0.1') as client:
                hdr = {'X-Verifold-Token': 'live-tok', 'Origin': 'http://127.0.0.1:9999'}
                r1 = client.post(
                    '/api/map',
                    json={'project_dir': str(proj), 'section': 'live-sec', 'content': 'Via live daemon'},
                    headers=hdr,
                )
                assert r1.status_code == 200
                r2 = client.post(
                    '/api/say',
                    json={'project_dir': str(proj), 'text': 'Live say message'},
                    headers=hdr,
                )
                assert r2.status_code == 200

        await asyncio.to_thread(_live_forward)
    finally:
        await asyncio.to_thread(main, ['-C', str(proj), 'stop'])
        capsys.readouterr()

    # 2. Static `verifold view` writes single-file HTML with escaped `<`, `>`, and `&`!
    assert await asyncio.to_thread(main, ['-C', str(proj), '--json', 'view', '--open']) == 0
    view_info = json.loads(capsys.readouterr().out)
    html_path = Path(view_info['html_path'])
    assert html_path.is_file()
    assert opened_urls
    assert opened_urls[0].startswith('file://')

    rendered = html_path.read_text(encoding='utf-8')
    assert '</script><script>alert(1)' not in rendered
    assert '\\u003c/script\\u003e\\u003cscript\\u003ealert(1)' in rendered
    assert '{"token": null}' in rendered

    custom_out = tmp_path / 'custom_report.html'
    assert await asyncio.to_thread(main, ['-C', str(proj), 'view', '--out', str(custom_out)]) == 0
    assert custom_out.is_file()
    assert 'Wrote visual report' in capsys.readouterr().out

    sym_out = tmp_path / 'sym_report.html'
    sym_out.symlink_to(custom_out)
    assert await asyncio.to_thread(main, ['-C', str(proj), 'view', '--out', str(sym_out)]) == 1
    assert 'symlinked' in capsys.readouterr().err

    assert await asyncio.to_thread(main, ['-C', str(proj), 'ui', '--port', '70000', '--no-open']) == 1
    assert 'Cannot bind' in capsys.readouterr().err

    # 3. `create_ui_app` offline mutations, Host/Origin/Token security, and 422 validation!
    await asyncio.to_thread(_exercise_ui_app, proj, tmp_path, home_dir)

    # 4. Event-driven `run_ui` TCP server startup & graceful stop on 127.0.0.1!
    stop_ev = asyncio.Event()
    ui_args = argparse.Namespace(port=0, no_open=False, as_json=True)
    opened_urls.clear()
    browser_opened.clear()
    ui_task = asyncio.create_task(run_ui(ui_args, proj, stop_event=stop_ev))
    try:
        async with asyncio.timeout(5.0):
            await browser_opened.wait()
        assert opened_urls
        assert opened_urls[0].startswith('http://127.0.0.1:')
        body = await asyncio.to_thread(lambda: urllib.request.urlopen(opened_urls[0], timeout=5).read().decode('utf-8'))
        assert 'verifold' in body
    finally:
        stop_ev.set()
        assert await ui_task == 0
    capsys.readouterr()
