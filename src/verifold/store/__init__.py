"""Durable JSONL event record storage."""

from verifold.store.errors import CorruptRecord, LegacyRecord, RecordClosed, RecordLocked, StoreError
from verifold.store.record_file import RecordFile, read_events
from verifold.store.runs_index import register_project, registered_projects, resolve_record_path
from verifold.store.server_file import (
    ServerInfo,
    remove_server_file,
    running_server,
    write_bytes_atomic,
    write_server_file,
)
from verifold.store.settings_file import (
    LabSettings,
    PreflightMode,
    ProjectSettings,
    SettingValue,
    load_settings,
    save_settings_patch,
)

__all__ = (
    'CorruptRecord',
    'LabSettings',
    'LegacyRecord',
    'PreflightMode',
    'ProjectSettings',
    'RecordClosed',
    'RecordFile',
    'RecordLocked',
    'ServerInfo',
    'SettingValue',
    'StoreError',
    'load_settings',
    'read_events',
    'register_project',
    'registered_projects',
    'remove_server_file',
    'resolve_record_path',
    'running_server',
    'save_settings_patch',
    'write_bytes_atomic',
    'write_server_file',
)
