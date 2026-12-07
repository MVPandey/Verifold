"""Single-writer JSONL event store and lock-free reader."""

import asyncio
import fcntl
import os
from contextlib import suppress
from io import FileIO
from pathlib import Path
from types import TracebackType
from typing import Final, Self

from pydantic import ConfigDict, ValidationError

from verifold.protocol.events import EVENT_ADAPTER, Event
from verifold.protocol.posts import Record
from verifold.store.errors import CorruptRecord, LegacyRecord, RecordClosed, RecordLocked, StoreError

__all__ = (
    'RecordFile',
    'read_events',
)

_LEGACY_EVENT_TYPES: Final = frozenset(
    {'settings_set', 'seats_granted', 'thread_opened', 'turn_finished', 'finding_posted'}
)


class _EventHeader(Record):
    model_config = ConfigDict(frozen=True, extra='ignore')
    type: str


def _is_legacy_line(line: bytes) -> bool:
    try:
        return _EventHeader.model_validate_json(line).type in _LEGACY_EVENT_TYPES
    except ValidationError:
        return False


def _parse_complete_lines(path: Path, raw: bytes) -> tuple[Event, ...]:
    if b'\n' not in raw:
        return ()
    complete, _, _ = raw.rpartition(b'\n')
    events: list[Event] = []
    for line_number, line in enumerate(complete.split(b'\n'), start=1):
        try:
            events.append(EVENT_ADAPTER.validate_json(line))
        except ValidationError as error:
            if _is_legacy_line(line):
                raise LegacyRecord(
                    f'Legacy pre-0.12 record at {path}. Run verifold "<question>" to archive it and open a new lab.'
                ) from error
            raise CorruptRecord(f'Invalid event at {path}:{line_number}: {error}') from error
    return tuple(events)


def read_events(path: Path) -> tuple[Event, ...]:
    """Read all complete events from `path` without taking a lock or mutating the file."""
    if path.parent.is_symlink() or path.is_symlink():
        raise StoreError(f'Refusing to read symlinked record path {path}.')
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise StoreError(f'Cannot read record file {path}: {error}') from error
    return _parse_complete_lines(path, raw)


class RecordFile:
    """Exclusive append-only JSONL writer for one lab record."""

    def __init__(self, path: Path) -> None:
        """Bind a writer to `path` without touching the disk until `__enter__`."""
        self.path: Final = path
        self._file: FileIO | None = None

    def __enter__(self) -> Self:
        """Open and lock the record file, truncating any torn trailing line left by a crash."""
        if self.path.parent.is_symlink() or self.path.is_symlink():
            raise StoreError(f'Refusing to open symlinked record path {self.path}.')
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            file = self.path.open('a+b', buffering=0)
        except OSError as error:
            raise StoreError(f'Cannot open record file {self.path}: {error}') from error

        try:
            fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            file.seek(0)
            raw = file.read()
            clean_end = raw.rfind(b'\n') + 1
            if len(raw) != clean_end:
                file.truncate(clean_end)
                os.fsync(file.fileno())
        except BlockingIOError as error:
            file.close()
            raise RecordLocked(f'Another process holds {self.path} open.') from error
        except OSError as error:
            file.close()
            raise StoreError(f'Cannot lock or recover record file {self.path}: {error}') from error
        except BaseException:
            file.close()
            raise

        self._file = file
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the file descriptor and release its advisory lock."""
        if self._file is not None:
            self._file.close()
            self._file = None

    async def __aenter__(self) -> Self:
        """Open and lock `self.path` on a worker thread."""
        return await asyncio.to_thread(self.__enter__)

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close `self.path` and release its lock on a worker thread."""
        await asyncio.to_thread(self.__exit__, exc_type, exc_value, traceback)

    def read(self) -> tuple[Event, ...]:
        """Validate and return all committed events currently stored in the open file."""
        file = self._require_open()
        try:
            file.seek(0)
            raw = file.read()
        except OSError as error:
            raise StoreError(f'Cannot read record file {self.path}: {error}') from error
        return _parse_complete_lines(self.path, raw)

    def append(self, *events: Event) -> None:
        """Serialize, write, and fsync `events` atomically, rolling back on write failure."""
        file = self._require_open()
        if not events:
            return
        payload = b''.join(event.model_dump_json(exclude_none=True).encode('utf-8') + b'\n' for event in events)
        try:
            file.seek(0, os.SEEK_END)
            end = file.tell()
            fd = file.fileno()
            view = memoryview(payload)
            while view:
                written = os.write(fd, view)
                view = view[written:]
            os.fsync(fd)
        except OSError as error:
            with suppress(OSError):
                file.truncate(end)
            raise StoreError(f'Cannot append to record file {self.path}: {error}') from error

    def _require_open(self) -> FileIO:
        if self._file is None:
            raise RecordClosed(f'RecordFile {self.path} is not open.')
        return self._file
