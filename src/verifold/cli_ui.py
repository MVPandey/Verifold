"""Implementation of `verifold view` (static HTML) and `verifold ui` (live localhost UI)."""

import argparse
import asyncio
import json
import secrets
import signal
import threading
import webbrowser
from contextlib import suppress
from pathlib import Path

from verifold.runner import serve_localhost
from verifold.server import build_ui_snapshot, create_ui_app, render_ui_html
from verifold.store import StoreError

__all__ = ('run_ui', 'run_view')


def run_view(args: argparse.Namespace, project_dir: Path) -> int:
    """Write a self-contained `.html` snapshot of a Verifold lab and optionally open it."""
    snapshot = build_ui_snapshot(project_dir, args.run_id)
    out_path = args.out_path if args.out_path is not None else project_dir / '.verifold' / 'view.html'
    if out_path.parent.is_symlink() or out_path.is_symlink():
        raise StoreError(f'Refusing to write symlinked HTML path {out_path}.')
    resolved_out = out_path.resolve()
    try:
        resolved_out.parent.mkdir(parents=True, exist_ok=True)
        resolved_out.write_text(render_ui_html(snapshot), encoding='utf-8')
    except OSError as error:
        raise StoreError(f'Cannot write HTML view {resolved_out}: {error}') from error
    if args.open_browser:
        webbrowser.open(resolved_out.as_uri())
    if args.as_json:
        print(json.dumps({'html_path': str(resolved_out), 'seq': snapshot.seq, 'state': snapshot.state}))
    else:
        print(f'Wrote visual report to {resolved_out}')
    return 0


async def run_ui(
    args: argparse.Namespace,
    project_dir: Path,
    *,
    stop_event: asyncio.Event | None = None,
) -> int:
    """Serve the live localhost Verifold UI on `127.0.0.1` until interrupted."""
    app = create_ui_app(project_dir, secrets.token_urlsafe(24))
    waiter = stop_event if stop_event is not None else asyncio.Event()
    installed_sigs: list[signal.Signals] = []
    loop = asyncio.get_running_loop()
    if stop_event is None and threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGINT, signal.SIGTERM):
            with suppress(NotImplementedError):
                loop.add_signal_handler(sig, waiter.set)
                installed_sigs.append(sig)
    try:
        async with serve_localhost(app, port=int(args.port)) as bound_port:
            url = f'http://127.0.0.1:{bound_port}'
            if not args.no_open:
                await asyncio.to_thread(webbrowser.open, url)
            if args.as_json:
                print(json.dumps({'url': url, 'port': bound_port}), flush=True)
            else:
                print(f'Verifold UI listening on {url} (Ctrl+C to stop)', flush=True)
            await waiter.wait()
    finally:
        for sig in installed_sigs:
            with suppress(NotImplementedError):
                loop.remove_signal_handler(sig)
    return 0
