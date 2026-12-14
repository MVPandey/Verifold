"""Implementation of `verifold runs` and `verifold config` commands."""

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError

from verifold.server import RunSummary, clip, list_global_runs, list_project_runs
from verifold.store import ProjectSettings, SettingValue, StoreError, load_settings, save_settings_patch

__all__ = (
    'format_runs',
    'parse_config_assignment',
    'run_config',
    'run_runs',
)


def format_runs(runs: Sequence[RunSummary], *, show_project: bool = False) -> str:
    """Render a compact table of lab runs for terminal reading."""
    if not runs:
        return 'No Verifold runs recorded yet.'
    lines: list[str] = []
    for item in runs:
        stamp = item.last_at.strftime('%Y-%m-%d %H:%M') if item.last_at is not None else 'unknown-time'
        proj = f' [{Path(item.project_dir).name}]' if show_project else ''
        tag = item.run_id if item.run_id == 'active' else item.run_id[:22]
        spend = f'${item.total_cost_dollars:.2f}'
        meta = f'{item.state:<6} seq={item.seq:<4} props={item.proposals} upheld={item.upheld} {spend}'
        lines.append(f'{tag:<22} {stamp}{proj} | {meta} | {clip(item.question, 60)}')
        if item.deliverable:
            lines.append(f'  deliverable: {clip(item.deliverable, 84)}')
        if item.closed_summary:
            lines.append(f'  outcome:     {clip(item.closed_summary, 84)}')
    return '\n'.join(lines)


def run_runs(args: argparse.Namespace, project_dir: Path) -> int:
    """Execute `verifold runs` for `project_dir` or globally with `--all`."""
    runs = list_global_runs(extra_projects=(project_dir,)) if args.all_projects else list_project_runs(project_dir)
    limited = runs[: max(1, args.limit)]
    if args.as_json:
        print(json.dumps({'runs': [item.model_dump(mode='json') for item in limited]}))
    else:
        print(format_runs(limited, show_project=bool(args.all_projects)))
    return 0


def parse_config_assignment(raw: str) -> tuple[str, SettingValue]:
    """Parse one `key=value` setting assignment using `ProjectSettings` validation."""
    key, sep, raw_val = raw.partition('=')
    clean_key = key.strip()
    if not sep or clean_key not in ProjectSettings.model_fields:
        known = ', '.join(sorted(ProjectSettings.model_fields))
        raise StoreError(f'Invalid config assignment {raw!r}. Expected KEY=VALUE with key in: {known}.')
    val = raw_val.strip()
    if val.lower() in {'none', 'null', ''}:
        return clean_key, None
    try:
        validated = ProjectSettings.model_validate({clean_key: val})
    except ValidationError as error:
        raise StoreError(f'Invalid value for {clean_key}: {error}') from error
    parsed = validated.model_dump().get(clean_key)
    if not isinstance(parsed, (str, int, float, bool)) and parsed is not None:
        raise StoreError(f'Unsupported config value for {clean_key}.')
    return clean_key, parsed


def run_config(args: argparse.Namespace, project_dir: Path) -> int:
    """Show effective settings or apply `key=value` updates to project/global settings."""
    tokens = [tok for tok in args.entries if tok not in {'show', 'set'}]
    written_path: Path | None = None
    if tokens:
        updates = dict(parse_config_assignment(tok) for tok in tokens)
        written_path, merged = save_settings_patch(project_dir, updates, is_global=bool(args.is_global))
    else:
        merged = load_settings(project_dir)

    effective: dict[str, SettingValue | list[str]] = {
        'seats': merged.seats or '(auto-detect)',
        'auto_seats_limit': merged.auto_seats_limit,
        'minutes': merged.minutes,
        'budget_dollars': merged.budget_dollars,
        'budget_tokens': merged.budget_tokens,
        'lease_minutes': merged.lease_minutes or 30,
        'deliverable': merged.deliverable or '',
        'deep_research': bool(merged.deep_research),
        'sandbox': bool(merged.sandbox),
        'preflight': merged.preflight or 'confirm',
        'custom_harnesses': [h.name for h in merged.harnesses],
    }
    if args.as_json:
        out = {'written': str(written_path), 'effective': effective} if written_path else {'effective': effective}
        print(json.dumps(out))
    else:
        if written_path is not None:
            print(f'Updated {written_path}')
        print('\n'.join(f'{k}: {v}' for k, v in effective.items()))
    return 0
