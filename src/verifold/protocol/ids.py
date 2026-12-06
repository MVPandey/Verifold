"""Validated identifiers and path primitives for the society record."""

from typing import Annotated, Final, Literal

from pydantic import AfterValidator, StringConstraints

__all__ = (
    'PERSON',
    'AuthorId',
    'CommitId',
    'PostId',
    'RelativePath',
    'SeatId',
    'SectionKey',
    'ThreadId',
)

PERSON: Final = 'person'


def _not_person(value: str) -> str:
    if value == PERSON:
        raise ValueError("Seat ID cannot be the reserved author 'person'.")
    return value


def _clean_relative_path(value: str) -> str:
    if '\x00' in value or '\\' in value:
        raise ValueError('Give a clean POSIX path relative to the workspace.')
    parts = value.split('/')
    if any(part in {'', '.', '..'} for part in parts):
        raise ValueError('Relative path must not contain empty, ".", or ".." segments.')
    return value


type SeatId = Annotated[
    str,
    StringConstraints(pattern=r'^[a-z][a-z0-9-]{0,39}$'),
    AfterValidator(_not_person),
]
type AuthorId = SeatId | Literal['person']
type ThreadId = Annotated[str, StringConstraints(pattern=r'^t-[1-9][0-9]*$')]
type PostId = Annotated[str, StringConstraints(pattern=r'^p-[1-9][0-9]*$')]
type SectionKey = Annotated[str, StringConstraints(pattern=r'^[a-z][a-z0-9_-]{0,39}$')]
type CommitId = Annotated[str, StringConstraints(pattern=r'^(?:[0-9a-f]{40}|[0-9a-f]{64})$')]
type RelativePath = Annotated[
    str,
    StringConstraints(min_length=1, max_length=1_024),
    AfterValidator(_clean_relative_path),
]
