"""Single-writer JSONL event store and lock-free reader."""

import fcntl
import os
from contextlib import suppress
from io import FileIO
from pathlib import Path
from types import TracebackType
from typing import Self

from pydantic import ValidationError

from verifold.protocol.events import EVENT_ADAPTER, Event
from verifold.store.errors import CorruptRecord, RecordClosed, RecordLocked, StoreError

__all__ = (
    'RecordFile',
    'read_events',
)


def _parse_complete_lines(path: Path, raw: bytes) -> tuple[Event, ...]:
    if b'\n' not in raw:
        return ()
    complete, _, _ = raw.rpartition(b'\n')
    events: list[Event] = []
    for line_number, line in enumerate(complete.split(b'\n'), start=1):
        try:
            events.append(EVENT_ADAPTER.validate_json(line))
        except ValidationError as error:
            raise CorruptRecord(f'Invalid event at {path}:{line_number}: {error}') from error
    return tuple(events)


def read_events(path: Path) -> tuple[Event, ...]:
    """Read all complete events from `path` without taking a lock or mutating the file."""
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise StoreError(f'Cannot read record file {path}: {error}') from error
    return _parse_complete_lines(path, raw)


class RecordFile:
    """Exclusive append-only JSONL writer for one lab record."""

    def __init__(self, path: Path) -> None:
        """Bind a writer to `path` without touching the disk until `__enter__`."""
        self._path = path
        self._file: FileIO | None = None

    @property
    def path(self) -> Path:
        """Return the path of the underlying JSONL file."""
        return self._path

    def __enter__(self) -> Self:
        """Open and lock the record file, truncating any torn trailing line left by a crash."""
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            file = self._path.open('a+b', buffering=0)
        except OSError as error:
            raise StoreError(f'Cannot open record file {self._path}: {error}') from error

        try:
            fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            file.close()
            raise RecordLocked(f'Another process holds {self._path} open.') from error
        except BaseException:
            file.close()
            raise

        try:
            file.seek(0)
            raw = file.read()
            clean_end = raw.rfind(b'\n') + 1
            if len(raw) != clean_end:
                file.truncate(clean_end)
                os.fsync(file.fileno())
            file.seek(0, os.SEEK_END)
        except OSError as error:
            file.close()
            raise StoreError(f'Cannot recover record file {self._path}: {error}') from error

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

    def read(self) -> tuple[Event, ...]:
        """Validate and return all committed events currently stored in the open file."""
        file = self._require_open()
        try:
            file.seek(0)
            raw = file.read()
            file.seek(0, os.SEEK_END)
        except OSError as error:
            raise StoreError(f'Cannot read record file {self._path}: {error}') from error
        return _parse_complete_lines(self._path, raw)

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
            raise StoreError(f'Cannot append to record file {self._path}: {error}') from error

    def _require_open(self) -> FileIO:
        if self._file is None:
            raise RecordClosed(f'RecordFile {self._path} is not open.')
        return self._file
