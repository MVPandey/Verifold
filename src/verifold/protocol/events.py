"""Append-only event schemas for the durable society record."""

from typing import Annotated, Final, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    Field,
    StringConstraints,
    TypeAdapter,
    field_validator,
    model_validator,
)

from verifold.protocol.ids import AuthorId, PostId, SeatId, SectionKey
from verifold.protocol.posts import Post, Record, single_line

__all__ = (
    'EVENT_ADAPTER',
    'MAX_NOTES_CHARS',
    'MAX_QUESTION_CHARS',
    'MAX_SECTION_CHARS',
    'MAX_TITLE_CHARS',
    'RECORD_VERSION',
    'AgentJoined',
    'AgentLeft',
    'Event',
    'EventBase',
    'LabClosed',
    'LabOpened',
    'MapUpdated',
    'NotesUpdated',
    'OneLine',
    'Posted',
    'TaskClaimed',
)

RECORD_VERSION: Final = 1
MAX_QUESTION_CHARS: Final = 4_000
MAX_TITLE_CHARS: Final = 120
MAX_SECTION_CHARS: Final = 1_500
MAX_NOTES_CHARS: Final = 4_000

type OneLine = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TITLE_CHARS),
    AfterValidator(single_line),
]


class EventBase(Record):
    """Sequence number and UTC timestamp shared by every record event."""

    seq: int = Field(ge=1)
    at: AwareDatetime


class LabOpened(EventBase):
    """Initializes a lab record with its question and resource bounds."""

    type: Literal['lab_opened'] = 'lab_opened'
    version: int = RECORD_VERSION
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION_CHARS)]
    lease_minutes: int = Field(default=30, ge=1, le=1_440)
    ends_at: AwareDatetime | None = None
    budget_tokens: int | None = Field(default=None, ge=1)
    budget_dollars: float | None = Field(default=None, gt=0)

    @field_validator('version')
    @classmethod
    def _check_version(cls, value: int) -> int:
        if value != RECORD_VERSION:
            raise ValueError(f'Unsupported record version {value}. Expected {RECORD_VERSION}.')
        return value


class LabClosed(EventBase):
    """Marks the terminal close of a lab."""

    type: Literal['lab_closed'] = 'lab_closed'
    by: AuthorId
    proposal: PostId | None = None
    summary: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1_000)] = ''


class AgentJoined(EventBase):
    """Seats a coding agent harness in the lab."""

    type: Literal['agent_joined'] = 'agent_joined'
    agent: SeatId
    harness: OneLine
    model: OneLine
    family: OneLine
    starting_angle: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ''
    is_steward: bool = False


class AgentLeft(EventBase):
    """Records that a seat permanently left the lab."""

    type: Literal['agent_left'] = 'agent_left'
    agent: SeatId
    reason: Annotated[
        str,
        StringConstraints(strip_whitespace=True, max_length=280),
        AfterValidator(single_line),
    ] = ''


class Posted(EventBase):
    """Records a post in an existing thread or opens a new thread when `title` is set."""

    type: Literal['posted'] = 'posted'
    post: Post
    title: OneLine | None = None

    @model_validator(mode='after')
    def _validate_new_thread(self) -> Self:
        if self.title is not None and self.post.reply_to is not None:
            raise ValueError('A post opening a new thread with title cannot set reply_to.')
        return self


class TaskClaimed(EventBase):
    """Starts, renews, or releases a seat's lease on a task."""

    type: Literal['task_claimed'] = 'task_claimed'
    task: PostId
    agent: SeatId
    released: bool = False


class MapUpdated(EventBase):
    """Replaces one keyed synthesis section at its next revision number."""

    type: Literal['map_updated'] = 'map_updated'
    author: AuthorId
    section: SectionKey
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_SECTION_CHARS)]
    rev: int = Field(ge=1)


class NotesUpdated(EventBase):
    """Replaces a seat's private compaction scratchpad."""

    type: Literal['notes_updated'] = 'notes_updated'
    agent: SeatId
    content: Annotated[str, StringConstraints(max_length=MAX_NOTES_CHARS)]


type Event = Annotated[
    LabOpened | LabClosed | AgentJoined | AgentLeft | Posted | TaskClaimed | MapUpdated | NotesUpdated,
    Field(discriminator='type'),
]

EVENT_ADAPTER: Final[TypeAdapter[Event]] = TypeAdapter(Event)
