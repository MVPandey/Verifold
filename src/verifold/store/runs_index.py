"""Project registry and record path lookup for active and archived lab runs."""

from contextlib import suppress
from pathlib import Path

from pydantic import ValidationError

from verifold.protocol.posts import Record
from verifold.store.errors import StoreError
from verifold.store.server_file import write_bytes_atomic

__all__ = (
    'register_project',
    'registered_projects',
    'resolve_record_path',
)


class _ProjectRegistry(Record):
    projects: tuple[str, ...] = ()


def register_project(project_dir: Path, *, home_dir: Path | None = None) -> None:
    """Record `project_dir` in `~/.verifold/projects.json` for global session discovery."""
    resolved_home = (home_dir if home_dir is not None else Path.home()).resolve()
    reg_path = resolved_home / '.verifold' / 'projects.json'
    if reg_path.parent.is_symlink() or reg_path.is_symlink():
        return
    canonical = str(project_dir.resolve())
    existing: tuple[str, ...] = ()
    if reg_path.is_file():
        with suppress(OSError, ValidationError):
            existing = _ProjectRegistry.model_validate_json(reg_path.read_bytes()).projects
    if canonical in existing:
        return
    updated = _ProjectRegistry(projects=(*existing, canonical))
    with suppress(StoreError):
        write_bytes_atomic(reg_path, updated.model_dump_json(indent=2).encode('utf-8') + b'\n', prefix='.projects-')


def registered_projects(*, home_dir: Path | None = None, extra_projects: tuple[Path, ...] = ()) -> tuple[Path, ...]:
    """Return existing project directories from `~/.verifold/projects.json` plus `extra_projects`."""
    resolved_home = (home_dir if home_dir is not None else Path.home()).resolve()
    reg_path = resolved_home / '.verifold' / 'projects.json'
    paths: dict[str, Path] = {str(p.resolve()): p.resolve() for p in extra_projects if p.is_dir()}
    if not reg_path.parent.is_symlink() and not reg_path.is_symlink() and reg_path.is_file():
        with suppress(OSError, ValidationError):
            for entry in _ProjectRegistry.model_validate_json(reg_path.read_bytes()).projects:
                candidate = Path(entry)
                if candidate.is_dir():
                    resolved = candidate.resolve()
                    paths[str(resolved)] = resolved
    return tuple(paths.values())


def resolve_record_path(project_dir: Path, run_id: str | None = None) -> Path:
    """Resolve `None` / `'active'` or an archive run ID/prefix to its JSONL path."""
    lab_dir = project_dir.resolve() / '.verifold'
    if run_id is None or run_id == 'active':
        return lab_dir / 'record.jsonl'
    archive_dir = lab_dir / 'archive'
    if archive_dir.is_symlink() or not archive_dir.is_dir():
        raise StoreError(f'Unknown run {run_id!r} (no archived runs in {lab_dir}).')
    candidates = [p for p in sorted(archive_dir.glob('*.jsonl')) if not p.is_symlink()]
    exact = [p for p in candidates if p.stem == run_id]
    if len(exact) == 1:
        return exact[0]
    prefixed = [p for p in candidates if p.stem.startswith(run_id)]
    if len(prefixed) == 1:
        return prefixed[0]
    if len(prefixed) > 1:
        names = ', '.join(p.stem for p in prefixed[:5])
        raise StoreError(f'Ambiguous run prefix {run_id!r}. Matches: {names}.')
    raise StoreError(f'Unknown run {run_id!r} in {archive_dir}.')
