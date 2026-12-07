"""Live daemon discovery file (`server.json`) and atomic `0o600` file writes."""

import os
import tempfile
from contextlib import suppress
from pathlib import Path

import psutil
from pydantic import Field, ValidationError

from verifold.protocol.posts import Record
from verifold.store.errors import StoreError

__all__ = (
    'ServerInfo',
    'remove_server_file',
    'running_server',
    'write_bytes_atomic',
    'write_server_file',
)


class ServerInfo(Record):
    """Connection and process-identity metadata for a running lab daemon."""

    pid: int = Field(ge=1)
    started: float
    port: int = Field(ge=1, le=65_535)
    control_token: str = Field(min_length=16)


def write_bytes_atomic(path: Path, payload: bytes, *, prefix: str = '.tmp-') -> None:
    """Atomically write `payload` to `path` with `0o600` owner-only permissions."""
    if path.parent.is_symlink() or path.is_symlink():
        raise StoreError(f'Refusing to write symlinked path {path}.')
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=prefix, dir=path.parent, suffix='.tmp')
    except OSError as error:
        raise StoreError(f'Cannot create temporary file in {path.parent}: {error}') from error
    tmp_path = Path(tmp_name)
    closed = False
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, payload)
        os.fsync(fd)
        os.close(fd)
        closed = True
        tmp_path.replace(path)
    except OSError as error:
        if not closed:
            with suppress(OSError):
                os.close(fd)
        with suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        raise StoreError(f'Cannot write {path}: {error}') from error


def write_server_file(path: Path, info: ServerInfo) -> None:
    """Atomically write `info` to `path` with `0o600` owner-only permissions."""
    write_bytes_atomic(path, (info.model_dump_json() + '\n').encode('utf-8'), prefix='.server-')


def remove_server_file(path: Path) -> None:
    """Remove `path` if present without raising when already absent."""
    with suppress(OSError):
        if not path.parent.is_symlink() and not path.is_symlink():
            path.unlink(missing_ok=True)


def running_server(path: Path) -> ServerInfo | None:
    """Return `ServerInfo` when `path` names a live daemon process with matching `create_time`."""
    if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        return None
    try:
        info = ServerInfo.model_validate_json(path.read_bytes())
    except (OSError, ValidationError):
        return None
    try:
        proc = psutil.Process(info.pid)
        if not proc.is_running() or proc.status() == psutil.STATUS_ZOMBIE:
            return None
        if abs(proc.create_time() - info.started) > 1.0:
            return None
    except psutil.Error:
        return None
    return info
