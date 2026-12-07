"""Immutable in-memory state folded from the society event record."""

from dataclasses import dataclass
from datetime import datetime
from typing import Final, Literal

from verifold.protocol.ids import AuthorId, PostId, SeatId, SectionKey, ThreadId
from verifold.protocol.posts import Post

__all__ = (
    'MAX_MAP_SECTIONS',
    'Board',
    'ClaimStep',
    'LabState',
    'MapSection',
    'PostEntry',
    'Seat',
    'Thread',
)

MAX_MAP_SECTIONS: Final = 12

type LabState = Literal['unopened', 'open', 'closed']


@dataclass(frozen=True, slots=True)
class Seat:
    """One coding agent harness seated in the lab."""

    id: SeatId
    harness: str
    model: str
    family: str
    starting_angle: str = ''
    active: bool = True
    left_reason: str = ''
    left_seq: int = 0
    left_at: datetime | None = None
    notes: str = ''
    in_turn: bool = False
    turn_started_at: datetime | None = None
    turns_completed: int = 0
    tokens_used: int = 0
    cost_dollars: float = 0.0


@dataclass(frozen=True, slots=True)
class Thread:
    """One discussion and work thread on the board."""

    id: ThreadId
    title: str


@dataclass(frozen=True, slots=True)
class PostEntry:
    """One committed post paired with its event sequence number and timestamp."""

    seq: int
    at: datetime
    post: Post


@dataclass(frozen=True, slots=True)
class ClaimStep:
    """One recorded claim, renewal, or release action on a task."""

    seq: int
    at: datetime
    task: PostId
    agent: SeatId
    released: bool


@dataclass(frozen=True, slots=True)
class MapSection:
    """One keyed prose synthesis block with optimistic revision tracking."""

    key: SectionKey
    content: str
    rev: int
    author: AuthorId
    updated_seq: int


@dataclass(frozen=True, slots=True)
class Board:
    """Complete immutable snapshot of a lab after folding its committed events."""

    state: LabState = 'unopened'
    seq: int = 0
    opened_at: datetime | None = None
    last_at: datetime | None = None
    question: str = ''
    deliverable: str = ''
    deep_research: bool = False
    lease_minutes: int = 30
    ends_at: datetime | None = None
    budget_tokens: int | None = None
    budget_dollars: float | None = None
    total_tokens: int = 0
    total_cost_dollars: float = 0.0
    closed_by: AuthorId | None = None
    closed_proposal: PostId | None = None
    closed_summary: str = ''
    seats: tuple[Seat, ...] = ()
    threads: tuple[Thread, ...] = ()
    posts: tuple[PostEntry, ...] = ()
    claims: tuple[ClaimStep, ...] = ()
    sections: tuple[MapSection, ...] = ()

    def seat(self, seat_id: str) -> Seat | None:
        """Return the seat matching `seat_id`, or None when unknown."""
        return next((item for item in self.seats if item.id == seat_id), None)

    def thread(self, thread_id: ThreadId) -> Thread | None:
        """Return the thread matching `thread_id`, or None when unknown."""
        return next((item for item in self.threads if item.id == thread_id), None)

    def post_entry(self, post_id: PostId) -> PostEntry | None:
        """Return the post entry matching `post_id`, or None when unknown."""
        return next((item for item in self.posts if item.post.id == post_id), None)

    def section(self, key: SectionKey) -> MapSection | None:
        """Return the map section matching `key`, or None when unknown."""
        return next((item for item in self.sections if item.key == key), None)
