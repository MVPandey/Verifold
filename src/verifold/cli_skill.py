"""Installer and reader for the bundled Verifold agent skill (`SKILL.md`)."""

import argparse
import json
from importlib.resources import files
from pathlib import Path

from verifold.store.errors import StoreError

__all__ = (
    'install_skill_files',
    'read_bundled_skill',
    'run_skill',
)


def read_bundled_skill() -> str:
    """Return the UTF-8 contents of the packaged `verifold/SKILL.md` file."""
    return files('verifold').joinpath('SKILL.md').read_text(encoding='utf-8')


def _ensure_not_symlinked(root: Path, leaf: Path) -> None:
    current = leaf
    while True:
        if current.is_symlink():
            raise StoreError(f'Refusing to write skill through symlinked path {current}.')
        if current in {root, current.parent}:
            break
        current = current.parent


def install_skill_files(*, target_dir: Path | None = None, home_dir: Path | None = None) -> tuple[Path, ...]:
    """Write `verifold/SKILL.md` into `target_dir` or standard user agent skill folders."""
    content = read_bundled_skill()
    resolved_home = (home_dir if home_dir is not None else Path.home()).resolve()
    roots = (
        (target_dir.resolve(),)
        if target_dir is not None
        else (resolved_home / '.claude' / 'skills', resolved_home / '.agents' / 'skills')
    )

    written: list[Path] = []
    for skills_root in roots:
        skill_dir = skills_root / 'verifold'
        skill_file = skill_dir / 'SKILL.md'
        anchor = target_dir.resolve() if target_dir is not None else resolved_home
        _ensure_not_symlinked(anchor, skill_file)
        try:
            skill_dir.mkdir(parents=True, exist_ok=True)
            skill_file.write_text(content, encoding='utf-8')
        except OSError as error:
            raise StoreError(f'Cannot write skill file {skill_file}: {error}') from error
        written.append(skill_file)
    return tuple(written)


def run_skill(args: argparse.Namespace) -> int:
    """Execute `verifold skill` (`--print` or install to agent skill directories)."""
    if args.print_skill:
        text = read_bundled_skill()
        print(json.dumps({'skill': text}) if args.as_json else text, end='' if not args.as_json else '\n')
        return 0

    installed = install_skill_files(target_dir=args.skill_dir)
    if args.as_json:
        print(json.dumps({'installed': [str(path) for path in installed]}))
    else:
        for path in installed:
            print(f'Installed Verifold skill: {path}')
        print('Ask Claude Code, Codex, or any skill-enabled agent to run Verifold on a repo or question.')
    return 0
