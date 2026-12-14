"""Append-only event schemas for the durable society record."""

from typing import Annotated, Final, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    Field,
    PositiveFloat,
    StringConstraints,
    TypeAdapter,
    model_validator,
)

from verifold.protocol.ids import PERSON, AuthorId, PostId, SeatId, SectionKey
from verifold.protocol.posts import Post, Record, single_line

__all__ = (
    'EVENT_ADAPTER',
    'RECORD_VERSION',
    'AgentJoined',
    'AgentLeft',
    'Event',
    'LabClosed',
    'LabOpened',
    'LabUpdated',
    'MapContent',
    'MapUpdated',
    'NotesUpdated',
    'OneLine',
    'Posted',
    'TaskClaimed',
    'TurnEnded',
    'TurnStarted',
)

RECORD_VERSION: Final = 1

type OneLine = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=120),
    AfterValidator(single_line),
]
type MapContent = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1_500)]


class _EventBase(Record):
    seq: int = Field(ge=1)
    at: AwareDatetime


class LabOpened(_EventBase):
    """Initializes a lab record with its question, deliverable target, and resource bounds."""

    type: Literal['lab_opened'] = 'lab_opened'
    version: Literal[1] = RECORD_VERSION
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4_000)]
    deliverable: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1_000)] = ''
    deep_research: bool = False
    lease_minutes: int = Field(default=30, ge=1, le=1_440)
    ends_at: AwareDatetime | None = None
    budget_tokens: int | None = Field(default=None, ge=1)
    budget_dollars: float | None = Field(default=None, gt=0)


class LabClosed(_EventBase):
    """Marks the terminal close of a lab."""

    type: Literal['lab_closed'] = 'lab_closed'
    by: AuthorId
    proposal: PostId | None = None
    summary: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1_000)] = ''


class LabUpdated(_EventBase):
    """Updates time or spend bounds on an open lab."""

    type: Literal['lab_updated'] = 'lab_updated'
    by: AuthorId = PERSON
    ends_at: AwareDatetime | None = None
    budget_tokens: int | None = Field(default=None, ge=1)
    budget_dollars: PositiveFloat | Literal['off'] | None = None

    @model_validator(mode='after')
    def _require_limit(self) -> Self:
        if self.ends_at is None and self.budget_tokens is None and self.budget_dollars is None:
            raise ValueError('LabUpdated requires at least one limit field.')
        return self


class AgentJoined(_EventBase):
    """Seats a coding agent harness in the lab."""

    type: Literal['agent_joined'] = 'agent_joined'
    agent: SeatId
    harness: OneLine
    model: OneLine
    family: OneLine
    starting_angle: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ''


class AgentLeft(_EventBase):
    """Records that a seat permanently left the lab."""

    type: Literal['agent_left'] = 'agent_left'
    agent: SeatId
    reason: Annotated[
        str,
        StringConstraints(strip_whitespace=True, max_length=280),
        AfterValidator(single_line),
    ] = ''


class Posted(_EventBase):
    """Records a post in an existing thread or opens a new thread when `title` is set."""

    type: Literal['posted'] = 'posted'
    post: Post
    title: OneLine | None = None

    @model_validator(mode='after')
    def _validate_new_thread(self) -> Self:
        if self.title is not None and self.post.reply_to is not None:
            raise ValueError('A post opening a new thread with title cannot set reply_to.')
        return self


class TaskClaimed(_EventBase):
    """Starts, renews, or releases a seat's lease on a task."""

    type: Literal['task_claimed'] = 'task_claimed'
    task: PostId
    agent: SeatId
    released: bool = False


class MapUpdated(_EventBase):
    """Replaces one keyed synthesis section at its next revision number."""

    type: Literal['map_updated'] = 'map_updated'
    author: AuthorId
    section: SectionKey
    content: MapContent
    rev: int = Field(ge=1)


class NotesUpdated(_EventBase):
    """Replaces a seat's private compaction scratchpad."""

    type: Literal['notes_updated'] = 'notes_updated'
    agent: SeatId
    content: Annotated[str, StringConstraints(max_length=4_000)]


class TurnStarted(_EventBase):
    """Records that a seat entered an active ACP turn."""

    type: Literal['turn_started'] = 'turn_started'
    agent: SeatId


class TurnEnded(_EventBase):
    """Records that a seat finished its turn along with token and dollar usage."""

    type: Literal['turn_ended'] = 'turn_ended'
    agent: SeatId
    tokens: int = Field(default=0, ge=0)
    cost_dollars: float = Field(default=0.0, ge=0.0)
    stop_reason: Annotated[
        str,
        StringConstraints(strip_whitespace=True, max_length=120),
        AfterValidator(single_line),
    ] = ''


type Event = Annotated[
    LabOpened
    | LabClosed
    | LabUpdated
    | AgentJoined
    | AgentLeft
    | Posted
    | TaskClaimed
    | MapUpdated
    | NotesUpdated
    | TurnStarted
    | TurnEnded,
    Field(discriminator='type'),
]

EVENT_ADAPTER: Final[TypeAdapter[Event]] = TypeAdapter(Event)
