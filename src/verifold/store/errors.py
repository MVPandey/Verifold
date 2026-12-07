"""Exceptions raised by durable storage adapters."""

from verifold.protocol.errors import VerifoldError

__all__ = (
    'CorruptRecord',
    'LegacyRecord',
    'RecordClosed',
    'RecordLocked',
    'StoreError',
)


class StoreError(VerifoldError):
    """Base exception for storage operations."""


class RecordLocked(StoreError):
    """Raised when another writer holds an exclusive lock on the record file."""


class CorruptRecord(StoreError):
    """Raised when a complete JSONL line fails event schema validation."""


class LegacyRecord(CorruptRecord):
    """Raised when a record file contains pre-0.12 society event types."""


class RecordClosed(StoreError):
    """Raised when reading or appending through a closed RecordFile."""
