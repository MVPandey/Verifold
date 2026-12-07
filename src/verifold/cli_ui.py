"""Implementation of `verifold view` (static HTML) and `verifold ui` (live localhost UI)."""

import argparse
import asyncio
import json
import secrets
import signal
import socket
import threading
import webbrowser
from contextlib import suppress
from pathlib import Path

import uvicorn

from verifold.server.ui_app import create_ui_app
from verifold.server.ui_html import render_ui_html
from verifold.server.ui_payload import build_ui_snapshot

__all__ = ('run_ui', 'run_view')


def run_view(args: argparse.Namespace, project_dir: Path) -> int:
    """Write a self-contained `.html` snapshot of a Verifold lab and optionally open it."""
    snapshot = build_ui_snapshot(project_dir, args.run_id)
    out_path = (args.out_path if args.out_path is not None else project_dir / '.verifold' / 'view.html').resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_ui_html(snapshot), encoding='utf-8')
    if args.open_browser:
        webbrowser.open(out_path.as_uri())
    if args.as_json:
        print(json.dumps({'html_path': str(out_path), 'seq': snapshot.seq, 'state': snapshot.state}))
    else:
        print(f'Wrote visual report to {out_path}')
    return 0


async def run_ui(
    args: argparse.Namespace,
    project_dir: Path,
    *,
    stop_event: asyncio.Event | None = None,
) -> int:
    """Serve the live localhost Verifold UI on `127.0.0.1` until interrupted."""
    ui_token = secrets.token_urlsafe(24)
    app = create_ui_app(project_dir, ui_token)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(('127.0.0.1', int(args.port)))
    bound_port = int(sock.getsockname()[1])
    url = f'http://127.0.0.1:{bound_port}'

    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=bound_port, log_level='error', lifespan='on'))
    waiter = stop_event if stop_event is not None else asyncio.Event()
    installed_sigs: list[signal.Signals] = []
    loop = asyncio.get_running_loop()
    if stop_event is None and threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGINT, signal.SIGTERM):
            with suppress(NotImplementedError):
                loop.add_signal_handler(sig, waiter.set)
                installed_sigs.append(sig)

    serve_task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        while not server.started and not serve_task.done():
            await asyncio.sleep(0.01)
        if not args.no_open:
            await asyncio.to_thread(webbrowser.open, url)
        if args.as_json:
            print(json.dumps({'url': url, 'port': bound_port}), flush=True)
        else:
            print(f'Verifold UI listening on {url} (Ctrl+C to stop)', flush=True)
        done_wait = asyncio.create_task(waiter.wait())
        await asyncio.wait({serve_task, done_wait}, return_when=asyncio.FIRST_COMPLETED)
        done_wait.cancel()
        await asyncio.gather(done_wait, return_exceptions=True)
    finally:
        for sig in installed_sigs:
            with suppress(NotImplementedError):
                loop.remove_signal_handler(sig)
        server.should_exit = True
        try:
            async with asyncio.timeout(5.0):
                await serve_task
        except TimeoutError:
            server.force_exit = True
            serve_task.cancel()
            await asyncio.gather(serve_task, return_exceptions=True)
        finally:
            sock.close()
    return 0
