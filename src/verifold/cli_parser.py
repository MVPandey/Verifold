"""Argument parser for the `verifold` command-line interface."""

import argparse
from collections.abc import Sequence
from importlib.metadata import version
from pathlib import Path
from typing import Final

from verifold import DISTRIBUTION

__all__ = (
    'KNOWN_COMMANDS',
    'build_parser',
    'normalize_argv',
    'parse_angle_flags',
)

type _SubParsers = argparse._SubParsersAction[argparse.ArgumentParser]


def normalize_argv(argv: Sequence[str]) -> list[str]:
    """Insert `'start'` when the first positional argument is a multi-word question."""
    items = list(argv)
    idx = 0
    while idx < len(items):
        token = items[idx]
        if token in {'-h', '--help', '--version'}:
            return items
        if token in {'-C', '--project'}:
            idx += 2
            continue
        if token.startswith(('-C=', '--project=')) or token == '--json':
            idx += 1
            continue
        if token.startswith('-'):
            return items
        is_question = token not in KNOWN_COMMANDS and any(ch.isspace() for ch in token.strip())
        return [*items[:idx], 'start', *items[idx:]] if is_question else items
    return items


def parse_angle_flags(entries: list[str] | None) -> dict[str, str]:
    """Parse repeatable `SEAT_OR_INDEX=TEXT` `--angle` flags."""
    result: dict[str, str] = {}
    for raw in entries or []:
        key, sep, text = raw.partition('=')
        if not sep or not key.strip() or not text.strip():
            raise ValueError(f'Invalid --angle {raw!r}. Expected SEAT_OR_INDEX=TEXT.')
        result[key.strip()] = text.strip()
    return result


def _register_lifecycle_commands(sub: _SubParsers, common: argparse.ArgumentParser) -> None:
    start = sub.add_parser('start', parents=[common], help='Start a new lab or resume an open lab.')
    start.add_argument('question', nargs='?', default=None, help='Problem statement for a new lab.')
    start.add_argument('--deliverable', default=None, help='Concrete target deliverable for the lab.')
    start.add_argument(
        '--deep-research',
        action=argparse.BooleanOptionalAction,
        default=None,
        help='Enable or disable an opening literature and prior-work sweep.',
    )
    start.add_argument('--seats', default=None, help='Seat spec, e.g. claude-code:2,codex:2.')
    start.add_argument('--angle', action='append', default=[], help='Starting angle override SEAT=TEXT.')
    start.add_argument('--minutes', type=int, default=None, help='Wall-clock run limit in minutes.')
    start.add_argument('--budget', type=float, default=None, help='Spend ceiling in USD.')
    start.add_argument('--tokens', type=int, default=None, help='Total token ceiling.')
    start.add_argument('--lease-minutes', type=int, default=None, help='Task claim lease minutes.')
    start.add_argument('--detach', action='store_true', help='Run daemon in the background.')
    start.add_argument('--stop-when-idle', action='store_true', help='Exit automatically when all seats go quiescent.')
    start.add_argument('--sandbox', action='store_true', help='Enable OS write-confinement sandbox.')
    start.add_argument('--daemon-child', action='store_true', help=argparse.SUPPRESS)

    sub.add_parser('stop', parents=[common], help='Pause the running daemon while keeping the lab open.')

    close = sub.add_parser('close', parents=[common], help='Close the lab permanently and stop any daemon.')
    close.add_argument('--proposal', default=None, help='Winning proposal PostId, e.g. p-24.')
    close.add_argument('--summary', default='', help='Closing summary.')


def _register_board_commands(sub: _SubParsers, common: argparse.ArgumentParser) -> None:
    status = sub.add_parser('status', parents=[common], help='Show lab status or wait on a milestone.')
    status.add_argument('--run', dest='run_id', default=None, help='Inspect an archived run ID or prefix.')
    status.add_argument('--wait', action='store_true', help='Block until an ask, proposal, or close arrives.')
    status.add_argument('--until', choices=('any', 'ask', 'proposal', 'closed'), default='any')
    status.add_argument('--since', type=int, default=None, help='Sequence cursor for --wait.')
    status.add_argument('--timeout', type=float, default=300.0, help='Max wait seconds for --wait.')

    watch = sub.add_parser('watch', parents=[common], help='Stream committed society events.')
    watch.add_argument('--since', type=int, default=None, help='Replay events after seq.')
    watch.add_argument('--no-follow', action='store_true', help='Print committed events and exit.')

    thread = sub.add_parser('thread', parents=[common], help='List threads or inspect one thread.')
    thread.add_argument('id', nargs='?', default=None, help='Optional ThreadId, e.g. t-5.')
    thread.add_argument('--run', dest='run_id', default=None, help='Inspect an archived run ID or prefix.')
    thread.add_argument('--since', type=int, default=0, help='Filter posts after seq.')
    thread.add_argument('--full', action='store_true', help='Include full Markdown bodies.')

    map_cmd = sub.add_parser('map', parents=[common], help='List, read, or edit shared map sections.')
    map_cmd.add_argument('section', nargs='?', default=None, help='Optional map section key.')
    map_cmd.add_argument('--run', dest='run_id', default=None, help='Read map from an archived run ID or prefix.')
    map_cmd.add_argument('--set', dest='set_content', default=None, help='Write or replace section text as person.')
    map_cmd.add_argument('--file', dest='content_file', type=Path, default=None, help='Write section text from file.')

    say = sub.add_parser('say', parents=[common], help='Publish a board post as person.')
    say.add_argument('text', help='One-line post headline.')
    say.add_argument('--to', dest='reply_to', default=None, help='PostId to reply to.')
    say.add_argument('--thread', default=None, help='Existing ThreadId.')
    say.add_argument('--title', default=None, help='Title to open a new thread.')
    say.add_argument(
        '--kind',
        choices=('message', 'ask', 'task', 'ruled_out', 'plan', 'proposal', 'result', 'objection'),
        default='message',
    )
    say.add_argument('--body', default='', help='Optional detailed Markdown body.')
    say.add_argument('--builds-on', nargs='*', default=(), help='Referenced PostIds.')

    steer = sub.add_parser('steer', parents=[common], help='Add/remove seats or update time/budget limits.')
    steer.add_argument('--add', dest='add_spec', default=None, help='Seat spec to add, e.g. codex:1.')
    steer.add_argument('--angle', default='', help='Starting angle for added seats.')
    steer.add_argument('--remove', dest='remove_seat', default=None, help='Active SeatId to remove.')
    steer.add_argument('--minutes', default=None, help='Minutes limit (N from now, or +N extension).')
    steer.add_argument('--budget', type=float, default=None, help='Updated dollar ceiling.')
    steer.add_argument('--tokens', type=int, default=None, help='Updated token ceiling.')


def _register_git_and_setup_commands(sub: _SubParsers, common: argparse.ArgumentParser) -> None:
    diff = sub.add_parser('diff', parents=[common], help='Show cumulative Git diff for the winning or named target.')
    diff.add_argument('target', nargs='?', default=None, help='Optional PostId (p-12), SeatId (claude-1), or commit.')
    diff.add_argument('--stat', action='store_true', help='Show diffstat summary only.')
    diff.add_argument('paths', nargs='*', default=(), help='Optional file paths.')

    apply_cmd = sub.add_parser('apply', parents=[common], help='Safely apply the winning or named target to checkout.')
    apply_cmd.add_argument(
        'target', nargs='?', default=None, help='Optional PostId (p-12), SeatId (claude-1), or commit.'
    )
    apply_cmd.add_argument('--branch', default=None, help='Create local branch at target commit instead of patching.')
    apply_cmd.add_argument('--check', action='store_true', help='Verify clean applicability without modifying files.')
    apply_cmd.add_argument('--allow-disputed', action='store_true', help='Override disputed/conceded standing guard.')
    apply_cmd.add_argument('paths', nargs='*', default=(), help='Optional file paths.')

    skill_cmd = sub.add_parser('skill', parents=[common], help='Install the Verifold skill for Claude Code and Codex.')
    skill_cmd.add_argument('--dir', dest='skill_dir', type=Path, default=None, help='Custom skills root directory.')
    skill_cmd.add_argument('--print', dest='print_skill', action='store_true', help='Print SKILL.md to stdout.')

    runs_cmd = sub.add_parser(
        'runs',
        aliases=['list'],
        parents=[common],
        help='List Verifold sessions in this folder or globally.',
    )
    runs_cmd.add_argument('--all', dest='all_projects', action='store_true', help='List runs across all folders.')
    runs_cmd.add_argument('--limit', type=int, default=25, help='Max runs to display.')

    cfg_cmd = sub.add_parser('config', parents=[common], help='View or update project and global Verifold settings.')
    cfg_cmd.add_argument('entries', nargs='*', default=(), help='Optional KEY=VALUE updates (e.g. preflight=auto).')
    cfg_cmd.add_argument('--global', dest='is_global', action='store_true', help='Write to ~/.verifold/settings.json.')

    sub.add_parser('doctor', parents=[common], help='Check local Git, Node/npx, agent harnesses, and skill setup.')

    view_cmd = sub.add_parser('view', parents=[common], help='Write a self-contained HTML snapshot of a lab.')
    view_cmd.add_argument('--run', dest='run_id', default=None, help='Inspect an archived run ID or prefix.')
    view_cmd.add_argument('--out', dest='out_path', type=Path, default=None, help='Output HTML path.')
    view_cmd.add_argument('--open', dest='open_browser', action='store_true', help='Open HTML in default browser.')

    ui_cmd = sub.add_parser('ui', parents=[common], help='Start the local browser UI on 127.0.0.1.')
    ui_cmd.add_argument('--port', type=int, default=0, help='Localhost TCP port (0 picks an open port).')
    ui_cmd.add_argument('--no-open', action='store_true', help='Do not open a browser tab automatically.')


def _build_with_commands() -> tuple[argparse.ArgumentParser, frozenset[str]]:
    sub_common = argparse.ArgumentParser(add_help=False)
    sub_common.add_argument('-C', '--project', type=Path, default=argparse.SUPPRESS, help='Target project directory.')
    sub_common.add_argument('--json', action='store_true', dest='as_json', default=argparse.SUPPRESS, help='Emit JSON.')

    parser = argparse.ArgumentParser(prog='verifold', description='Run coding agents as a collaborative society.')
    parser.add_argument('-C', '--project', type=Path, default=None, help='Target project directory.')
    parser.add_argument('--json', action='store_true', dest='as_json', default=False, help='Emit JSON.')
    parser.add_argument('--version', action='version', version=f'%(prog)s {version(DISTRIBUTION)}')
    sub = parser.add_subparsers(dest='command')
    _register_lifecycle_commands(sub, sub_common)
    _register_board_commands(sub, sub_common)
    _register_git_and_setup_commands(sub, sub_common)
    return parser, frozenset(sub.choices)


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level and subcommand `argparse.ArgumentParser`."""
    return _build_with_commands()[0]


KNOWN_COMMANDS: Final[frozenset[str]] = _build_with_commands()[1]
