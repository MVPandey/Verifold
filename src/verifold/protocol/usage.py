"""What agents' turns cost, what the lab's files take on disk, and the usage limits of the seats' providers."""

from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StringConstraints

from verifold.protocol.ids import AgentId
from verifold.protocol.record import Record


class Usage(Record):
    """Tokens that a turn used. `input_tokens` includes the cached ones."""

    input_tokens: int = Field(default=0, ge=0)
    cached_input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)


class DiskUse(Record):
    """
    The bytes that the lab's files take on disk, as Verifold measured them at the end of a turn.

    It is no part of the record: it describes this computer at one moment.
    """

    at: AwareDatetime
    folders: dict[AgentId, int] = Field(default_factory=dict)
    """Each agent's folder that Verifold measured, by agent."""
    reruns: int = Field(default=0, ge=0)
    """The clean copies for reruns."""
    snapshots: int = Field(default=0, ge=0)
    """Verifold's own Git directory, which holds the snapshots of the agents' folders."""
    project_repository: int = Field(default=0, ge=0)
    """
    Verifold's own repository for a folder without Git, which holds the copy of the project's files and the agents'
    commits. A Git project has none, because the project's repository holds them.
    """
    total: int = Field(default=0, ge=0)
    """All of them together."""


type LimitStatus = Literal['allowed', 'warning', 'reached']
"""
The status of a provider's usage limit. The harness reports it in its own words, and the harness's entry gives
Verifold's word for each: the provider takes the seat's requests, it takes them and warns that a limit is near, or it
refuses them.
"""

type WindowLabel = Annotated[str, StringConstraints(min_length=1, max_length=40)]
"""The name of a limit's window in the words that the person reads after "of the", such as "5-hour" or "weekly"."""


class LimitWindow(Record):
    """One window of a provider's usage limit: how much of it the seat's account used, and when it starts again."""

    label: WindowLabel
    used_percent: float = Field(ge=0, le=100)
    resets_at: AwareDatetime | None = None
    """When the window starts again from zero. `None` when the harness reports no time."""


class SeatLimits(Record):
    """
    The usage limits of the provider behind a seat, as its harness reported them last.

    The windows are the account's, so the seats of one account show the same windows. A harness that reports no
    limits gives its seat none.
    """

    windows: tuple[LimitWindow, ...] = ()
    status: LimitStatus | None = None
    """The provider's status, when the harness reports one."""


type FieldPath = Annotated[str, StringConstraints(max_length=200)]
"""A place in a JSON value, as the names of its fields with dots between them. An empty path is the value itself."""


class MetaLimits(Record):
    """
    A harness that reports its provider's usage limits by itself, in the `_meta` of its ACP session updates.

    Verifold sends the harness no message to learn them. The value under `key` holds the windows. Each path of
    `windows` leads to one window, or to an object whose every value is a window under the window's name. The other
    fields name a field of a window, or of the value for `status`. An empty name means that the harness reports no
    such field.
    """

    source: Literal['meta'] = 'meta'
    """The one place where Verifold reads a harness's limits. An entry can leave it out."""
    key: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    windows: tuple[FieldPath, ...] = ('',)
    name: FieldPath = ''
    """The field of a window that names it. A window under an object has its key there as its name."""
    minutes: FieldPath = ''
    """The field of a window with its length in minutes, which names a window that has no other name."""
    used: FieldPath = Field(min_length=1)
    """The field with how much of the window the account used."""
    scale: float = Field(default=100, gt=0)
    """What `used` counts as all of the window: 1 for a share such as 0.62, and 100 for a percent."""
    resets: FieldPath = ''
    """The field with the time when the window starts again: Unix seconds, or an ISO time."""
    status: FieldPath = ''
    statuses: dict[str, LimitStatus] = Field(default_factory=dict)
    """The harness's words for its status, each with Verifold's word. A word that is not here sets no status."""
    labels: dict[str, WindowLabel] = Field(default_factory=dict)
    """The harness's names of windows, each with the words that the person reads. Another name is its own label."""
