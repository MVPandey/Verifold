"""
A lab's record, read as the file holds it, for a lab that is open to read.

The read opens the file only to read. It takes no lock and writes nothing, so no byte, no length, and no time of
modification of the file changes. A last line that a crash cut short stays in the file, and the copy leaves it out.
`RecordFile` is the one object that writes a record, and nothing here uses it.
"""

import os
import stat
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from verifold.protocol.events import Event
from verifold.society.board import Board
from verifold.society.errors import RejectedEvent
from verifold.society.fold import apply, fold
from verifold.store.errors import CorruptRecord, NoRecord

RECORD_FILE = 'record.jsonl'
"""The name of a lab's record in the lab folder."""

_READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
"""How the record opens: to read only, through no link, and with no wait for a pipe."""

EVENTS: TypeAdapter[Event] = TypeAdapter(Event)
"""Reads and writes one event as a line of JSON."""


@dataclass(frozen=True, slots=True)
class RecordCopy:
    """The events of a record as the file held them at one read, and the bytes after its last whole line."""

    events: tuple[Event, ...]
    cut: int
    """How many bytes came after the record's last newline. The copy leaves them out."""


def read_record(path: Path) -> RecordCopy:
    """
    Return the events of the record at `path`, as the file holds them now.

    Raises:
        NoRecord: The path holds nothing, a link, something other than a regular file, or no whole event.
        CorruptRecord: A whole line is not a valid event. The message gives the line.

    """
    try:
        descriptor = os.open(path, _READ)
    except (FileNotFoundError, NotADirectoryError) as error:
        raise NoRecord(f'{path} does not exist.') from error
    except OSError as error:
        raise NoRecord(f'{path} is a link or a file that Verifold cannot read: {error.strerror}.') from error
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise NoRecord(f'{path} is not a regular file.')
    with os.fdopen(descriptor, 'rb') as file:
        content = file.read()
    cut = len(content) - (content.rfind(b'\n') + 1)
    lines = content[: len(content) - cut].splitlines()
    if not lines:
        raise NoRecord(f'The record {path} holds no whole event yet.')
    return RecordCopy(events=tuple(event_of(path, number, line) for number, line in enumerate(lines, start=1)), cut=cut)


def board_of(events: Sequence[Event], path: Path) -> Board:
    """
    Return the board that a record's events add up to.

    Raises:
        CorruptRecord: The events do not add up to a board. The message gives the line of the first event that does
            not fit.

    """
    line = 1
    try:
        board = fold(events[:1])
        for event in events[1:]:
            line += 1
            board = apply(board, event)
    except RejectedEvent as error:
        raise CorruptRecord(f'The record {path} does not add up to a lab at line {line}: {error}') from error
    return board


def event_of(path: Path, number: int, line: bytes) -> Event:
    """
    Return the event of line `number` of the record at `path`.

    Raises:
        CorruptRecord: The line is not a valid event.

    """
    try:
        return EVENTS.validate_json(line)
    except ValidationError as error:
        raise CorruptRecord(
            f'Line {number} of the record {path} is not a valid event. Another program can have written it, or a '
            'newer version of Verifold.'
        ) from error
