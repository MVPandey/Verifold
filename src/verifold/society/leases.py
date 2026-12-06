"""Expiring lease calculation over an ordered sequence of hold steps."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

__all__ = (
    'Hold',
    'Span',
    'Step',
    'span',
)

type Hold = Literal['start', 'keep', 'end']
type Step = tuple[int, datetime, Hold]


@dataclass(frozen=True, slots=True)
class Span:
    """A lease started by `started` at `since` that expires at `until` unless renewed."""

    started: int
    since: datetime
    until: datetime

    def stands(self, now: datetime) -> bool:
        """Return True while `now` is strictly before `until`."""
        return now < self.until


def span(steps: Iterable[Step], now: datetime, lease_minutes: int) -> Span | None:
    """Return the latest unended lease started at or before `now`, or None."""
    started: int | None = None
    since: datetime | None = None
    until: datetime | None = None
    duration = timedelta(minutes=lease_minutes)
    for seq, at, hold in steps:
        if at > now:
            continue
        if hold == 'end':
            started = since = until = None
            continue
        standing = since is not None and until is not None and at < until
        if hold == 'keep' and not standing:
            continue
        if not standing:
            started, since = seq, at
        until = at + duration
    if started is not None and since is not None and until is not None:
        return Span(started=started, since=since, until=until)
    return None
