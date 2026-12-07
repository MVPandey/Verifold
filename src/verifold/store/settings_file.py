"""Two-level settings loader merging `~/.verifold/settings.json` with `.verifold/settings.json`."""

from pathlib import Path
from typing import Annotated

from pydantic import ConfigDict, Field, StringConstraints, ValidationError

from verifold.harnesses.catalog import HarnessSpec
from verifold.protocol.posts import Record
from verifold.store.errors import StoreError

__all__ = (
    'LabSettings',
    'load_settings',
)

type _SeatSpecStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]


class _ProjectSettings(Record):
    seats: _SeatSpecStr | None = None
    minutes: int | None = Field(default=None, ge=1, le=10_080)
    budget_dollars: float | None = Field(default=None, gt=0)
    budget_tokens: int | None = Field(default=None, ge=1)
    lease_minutes: int | None = Field(default=None, ge=1, le=1_440)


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
            harnesses=base.harnesses,
        )

    return base
