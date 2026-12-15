"""Seat specification parser (`claude-code/opus:2,codex:2`) and starting angles."""

import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import cycle, islice
from typing import Final

from verifold.harnesses import HARNESS_CATALOG, HarnessSpec, is_harness_installed, resolve_harness
from verifold.protocol.ids import SeatId
from verifold.runner.errors import RunnerError

__all__ = (
    'SeatAssignment',
    'default_seat_spec',
    'parse_seat_assignments',
)

_DEFAULT_ANGLES: Final = (
    'Identify the main uncertainty. Test it and combine useful findings from peers.',
    'Reproduce the baseline and test the simplest explanation.',
    'Try a different approach and compare it with the baseline.',
    'Challenge an assumption with a counterexample or fresh data.',
)
_SLUG_RE = re.compile(r'[^a-z0-9-]+')
_SINGLE_FAMILY_DEFAULT_SEATS: Final = 3
_MULTI_FAMILY_DEFAULT_SEATS: Final = 4
_MAX_SEATS_PER_GROUP: Final = 16


@dataclass(frozen=True, slots=True)
class SeatAssignment:
    """Configuration for one coding-agent seat launched by `LabSupervisor`."""

    seat: SeatId
    harness: HarnessSpec
    model: str = 'default'
    starting_angle: str = ''


def _seat_prefix(harness_name: str) -> str:
    base = harness_name.removesuffix('-code').lower()
    cleaned = _SLUG_RE.sub('-', base).strip('-')
    return cleaned or 'seat'


def _split_part(part: str) -> tuple[str, str, int]:
    if '/' not in part:
        harness_name, sep, raw_count = part.partition(':')
        model_part = ''
    else:
        harness_name, _, rest = part.partition('/')
        left, c_sep, right = rest.rpartition(':')
        if c_sep and (not right or right.lstrip('-').isdigit()):
            model_part, sep, raw_count = left, c_sep, right
        else:
            model_part, sep, raw_count = rest, '', ''

    count = 1
    if sep:
        if not raw_count.isdigit() or int(raw_count) < 1 or int(raw_count) > _MAX_SEATS_PER_GROUP:
            raise RunnerError(f'Invalid seat count in {part!r}. Expected 1..{_MAX_SEATS_PER_GROUP}.')
        count = int(raw_count)
    return harness_name.strip(), model_part.strip() or 'default', count


def default_seat_spec(
    custom: Mapping[str, HarnessSpec] | None = None,
    *,
    auto_seats_limit: int | None = None,
    is_ready: Callable[[HarnessSpec], bool] = is_harness_installed,
) -> str:
    """Choose a default `--seats` specification from ready harnesses across distinct families."""
    if auto_seats_limit is not None and auto_seats_limit < 1:
        raise RunnerError('auto_seats_limit must be at least 1.')
    selected: dict[str, str] = {}
    for spec in {**HARNESS_CATALOG, **(custom or {})}.values():
        if is_ready(spec):
            selected.setdefault(spec.family.strip().casefold(), spec.name)
    if not selected:
        raise RunnerError(
            'No ready ACP harness found. Install a supported CLI and adapter, run verifold doctor, or pass --seats.'
        )
    default_total = _SINGLE_FAMILY_DEFAULT_SEATS if len(selected) == 1 else _MULTI_FAMILY_DEFAULT_SEATS
    total = min(default_total, auto_seats_limit) if auto_seats_limit is not None else default_total
    counts = Counter(islice(cycle(selected.values()), total))
    return ','.join(f'{name}:{count}' for name, count in counts.items())


def parse_seat_assignments(
    spec_str: str,
    *,
    custom: Mapping[str, HarnessSpec] | None = None,
    existing_ids: Sequence[str] = (),
    angle_overrides: Mapping[str, str] | None = None,
    default_angle: str = '',
) -> tuple[SeatAssignment, ...]:
    """Parse `harness[/model][:count],...` into distinct `SeatAssignment` entries."""
    taken = set(existing_ids)
    counters: dict[str, int] = {}
    items: list[SeatAssignment] = []
    overrides = angle_overrides or {}

    parts = [part.strip() for part in spec_str.split(',') if part.strip()]
    if not parts:
        raise RunnerError('Seat specification must not be empty.')

    for part in parts:
        harness_name, model, count = _split_part(part)
        harness = resolve_harness(harness_name, custom=custom)
        prefix = _seat_prefix(harness.name)

        for _ in range(count):
            idx = counters.get(prefix, 0) + 1
            while f'{prefix}-{idx}' in taken:
                idx += 1
            counters[prefix] = idx
            seat_id = f'{prefix}-{idx}'
            taken.add(seat_id)
            pos = len(items)
            angle = (
                overrides.get(seat_id)
                or overrides.get(str(pos + 1))
                or default_angle
                or _DEFAULT_ANGLES[pos % len(_DEFAULT_ANGLES)]
            )
            items.append(SeatAssignment(seat=seat_id, harness=harness, model=model, starting_angle=angle))
    return tuple(items)
