"""Write a read-only HTML report from one lab's public record."""

import argparse
import json
import webbrowser
from datetime import UTC, datetime
from html import escape
from pathlib import Path

from verifold.cli_start import load_board_if_exists
from verifold.server import format_map, format_status, format_thread
from verifold.store import StoreError, resolve_record_path, running_server
from verifold.store.server_file import write_bytes_atomic

__all__ = ('run_view',)


def run_view(args: argparse.Namespace, project_dir: Path) -> int:
    """Export a point-in-time snapshot without a server, scripts or private notes."""
    lab_dir = project_dir / '.verifold'
    record = resolve_record_path(project_dir, args.run_id)
    board = load_board_if_exists(record)
    if board.state == 'unopened':
        raise StoreError('No lab opened yet in this directory.')
    live = running_server(lab_dir / 'server.json') if args.run_id in {None, 'active'} else None
    now = datetime.now(UTC)
    status = format_status(board, now, daemon_pid=live.pid if live else None)
    sections = [f'Exported {now.isoformat(timespec="seconds")} at seq {board.seq}', status, board.closed_summary]
    sections.extend(format_map(board, section.key) for section in board.sections)
    sections.extend(format_thread(board, thread.id, full=True) for thread in board.threads)
    content = ''.join(f'<pre>{escape(section)}</pre>' for section in sections if section)
    report = (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>Verifold lab report</title><style>body{max-width:80ch;margin:2em auto;padding:0 1em;'
        'font:16px/1.5 system-ui}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;'
        'border-top:1px solid #aaa;padding-top:1em}</style>'
        f'<h1>{escape(board.question or "Verifold lab report")}</h1>{content}</html>'
    )
    path = args.out_path or lab_dir / 'view.html'
    if '.verifold' in path.resolve().parts and path.suffix.lower() not in {'.html', '.htm'}:
        raise StoreError('Choose an HTML report path to protect lab records and settings.')
    write_bytes_atomic(path, report.encode('utf-8'))
    out = path.resolve()
    if args.open_browser:
        webbrowser.open(out.as_uri())
    if args.as_json:
        print(json.dumps({'html_path': str(out), 'seq': board.seq, 'state': board.state}))
    else:
        print(f'Wrote lab report to {out}')
    return 0
