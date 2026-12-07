"""Two-level settings loader merging `~/.verifold/settings.json` with `.verifold/settings.json`."""

import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, StringConstraints, ValidationError

from verifold.harnesses.catalog import HarnessSpec
from verifold.protocol.posts import Record
from verifold.store.errors import StoreError

__all__ = (
    'LabSettings',
    'PreflightMode',
    'SettingValue',
    'load_settings',
    'save_settings_patch',
)

type _SeatSpecStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
type _DeliverableStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1_000)]
type PreflightMode = Literal['confirm', 'auto']
type SettingValue = str | int | float | bool | None


class _ProjectSettings(Record):
    seats: _SeatSpecStr | None = None
    minutes: int | None = Field(default=None, ge=1, le=10_080)
    budget_dollars: float | None = Field(default=None, gt=0)
    budget_tokens: int | None = Field(default=None, ge=1)
    lease_minutes: int | None = Field(default=None, ge=1, le=1_440)
    deliverable: _DeliverableStr | None = None
    deep_research: bool | None = None
    sandbox: bool | None = None
    preflight: PreflightMode | None = None


class LabSettings(_ProjectSettings):
    """Merged default settings for launching a Verifold lab."""

    model_config = ConfigDict(frozen=True, extra='ignore')
    harnesses: tuple[HarnessSpec, ...] = ()

    def harness_map(self) -> dict[str, HarnessSpec]:
        """Return custom harness definitions keyed by harness name."""
        return {spec.name: spec for spec in self.harnesses}


def _read_bytes_safe(path: Path) -> bytes | None:
    if path.parent.is_symlink() or path.is_symlink():
        raise StoreError(f'Refusing to read symlinked settings path {path}.')
    if not path.is_file():
        return None
    try:
        return path.read_bytes()
    except OSError as error:
        raise StoreError(f'Cannot read settings file {path}: {error}') from error


def _clamp_limit[N: (int, float)](global_val: N | None, project_val: N | None) -> N | None:
    if global_val is not None and project_val is not None:
        return min(global_val, project_val)
    return project_val if project_val is not None else global_val


def load_settings(project_dir: Path, *, home_dir: Path | None = None) -> LabSettings:
    """Load global settings from `home_dir` and safely merge untrusted project settings."""
    resolved_home = home_dir if home_dir is not None else Path.home()
    global_path = resolved_home / '.verifold' / 'settings.json'
    project_path = project_dir / '.verifold' / 'settings.json'

    base = LabSettings()
    if (global_raw := _read_bytes_safe(global_path)) is not None:
        try:
            base = LabSettings.model_validate_json(global_raw)
        except ValidationError as error:
            raise StoreError(f'Invalid global settings {global_path}: {error}') from error

    if (project_raw := _read_bytes_safe(project_path)) is not None:
        try:
            overlay = _ProjectSettings.model_validate_json(project_raw)
        except ValidationError as error:
            raise StoreError(
                f'Invalid project settings {project_path} (custom harnesses belong in ~/.verifold/settings.json): {error}'
            ) from error
        base = LabSettings(
            seats=base.seats if base.seats is not None else overlay.seats,
            minutes=_clamp_limit(base.minutes, overlay.minutes),
            budget_dollars=_clamp_limit(base.budget_dollars, overlay.budget_dollars),
            budget_tokens=_clamp_limit(base.budget_tokens, overlay.budget_tokens),
            lease_minutes=_clamp_limit(base.lease_minutes, overlay.lease_minutes),
            deliverable=overlay.deliverable if overlay.deliverable is not None else base.deliverable,
            deep_research=overlay.deep_research if overlay.deep_research is not None else base.deep_research,
            sandbox=True if base.sandbox else (overlay.sandbox if overlay.sandbox is not None else base.sandbox),
            preflight=overlay.preflight if overlay.preflight is not None else base.preflight,
            harnesses=base.harnesses,
        )

    return base


def _write_json_atomic(path: Path, payload: bytes) -> None:
    if path.parent.is_symlink() or path.is_symlink():
        raise StoreError(f'Refusing to write symlinked settings path {path}.')
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, raw_tmp = tempfile.mkstemp(dir=path.parent, prefix='.settings-', suffix='.tmp')
        tmp_path = Path(raw_tmp)
        try:
            os.fchmod(fd, 0o600)
            os.write(fd, payload)
            os.fsync(fd)
        finally:
            os.close(fd)
        tmp_path.replace(path)
    except OSError as error:
        raise StoreError(f'Cannot write settings file {path}: {error}') from error


def save_settings_patch(
    project_dir: Path,
    updates: Mapping[str, SettingValue],
    *,
    is_global: bool = False,
    home_dir: Path | None = None,
) -> tuple[Path, LabSettings]:
    """Validate and persist `updates` into global (`~/.verifold/`) or project (`.verifold/`) settings."""
    resolved_home = home_dir if home_dir is not None else Path.home()
    target = (resolved_home if is_global else project_dir) / '.verifold' / 'settings.json'
    schema_cls: type[_ProjectSettings] = LabSettings if is_global else _ProjectSettings

    current = schema_cls()
    if (existing_raw := _read_bytes_safe(target)) is not None:
        try:
            current = schema_cls.model_validate_json(existing_raw)
        except ValidationError as error:
            raise StoreError(f'Invalid existing settings {target}: {error}') from error

    merged_data = {**current.model_dump(mode='json', exclude_none=True), **updates}
    cleaned = {key: val for key, val in merged_data.items() if val is not None}
    try:
        validated = schema_cls.model_validate(cleaned)
    except ValidationError as error:
        raise StoreError(f'Invalid settings update for {target}: {error}') from error

    _write_json_atomic(target, validated.model_dump_json(indent=2, exclude_none=True).encode('utf-8') + b'\n')
    return target, load_settings(project_dir, home_dir=resolved_home)
