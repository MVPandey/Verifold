"""The person's settings: what Verifold does by default, at two levels, for all projects and for one project."""

from enum import StrEnum
from typing import Literal

from pydantic import Field, field_validator

from verifold.protocol.agents import GUEST, AgentChoices, Label
from verifold.protocol.record import Record
from verifold.protocol.spare import SeatGrant
from verifold.protocol.usage import MetaLimits

MAX_MINUTES = 7 * 24 * 60
"""The longest time that the person can give a lab at once: one week."""


MAX_BUDGET_TOKENS = 10**12
"""The largest budget in tokens that the person can give a lab."""

MAX_BUDGET_DOLLARS = 1_000_000.0
"""The largest budget in US dollars that the person can give a lab."""


class AtTimeLimit(StrEnum):
    """What happens to the processes that agents left running when the lab's time ends, or the person stops it."""

    PAUSE = 'pause'
    """Pause them until the person gives the lab more time."""
    STOP = 'stop'
    FINISH = 'finish'
    """Let them run to the end."""


class AtExit(StrEnum):
    """What happens to the processes that agents left running when Verifold exits."""

    STOP = 'stop'
    KEEP = 'keep'
    """Leave them for the next run, which pauses or resumes them with the lab's time."""


class SettingsLevel(StrEnum):
    """Where a setting lives: in the file for all projects, or in one project's file, which wins."""

    PROJECT = 'project'
    ALL = 'all'


class JobSettings(Record):
    """What Verifold does with the processes that agents start on their own, such as a script in the background."""

    at_time_limit: AtTimeLimit = AtTimeLimit.PAUSE
    at_exit: AtExit = AtExit.STOP


class WhileYouDecide(StrEnum):
    """What an agent's harness gets while its permission request waits for the person's answer on the board."""

    AUTO = 'auto'
    """As the lab's auto mode: `refuse` in a lab that the person started in auto mode, and `wait` in any other."""
    WAIT = 'wait'
    """The request waits for the answer, as it does when the person runs the harness by hand."""
    REFUSE = 'refuse'
    """Verifold refuses the request at once, and the answer applies when the agent asks for the same again."""


class PermissionSettings(Record):
    """What Verifold does with a permission request of a harness that the person has to decide."""

    while_you_decide: WhileYouDecide = WhileYouDecide.AUTO


MAX_REVIEWER_SEATS = 20
"""The most reviewer seats that the person can give a lab: one for each agent that a lab can have."""


class ReviewerSettings(Record):
    """How many reviewer seats a lab has."""

    seats: int | None = Field(default=None, ge=0, le=MAX_REVIEWER_SEATS)
    """
    The number of reviewer seats. `None` follows the size of the lab: one seat for every five agents, and one seat
    in a lab of three or four. Zero means that the lab has no reviewer seats, and then a check takes none.
    """


MAX_BOARD_MINUTES = 24 * 60
"""The longest reveal time of votes and the longest lease of a rerun that the person can set: one day."""


class VoteSettings(Record):
    """How long the votes on a new post stay sealed for an agent that has not voted on it."""

    reveal_minutes: int = Field(default=10, ge=0, le=MAX_BOARD_MINUTES)
    """
    The minutes after a post was written in which the board shows an agent no votes on it until it votes on it
    itself. The post's author and the person see them at once. Zero means that no vote is sealed. A post keeps the
    minutes that the lab followed when it was written.
    """


class RerunSettings(Record):
    """How long one agent holds a wanted rerun that it took."""

    lease_minutes: int = Field(default=10, ge=0, le=MAX_BOARD_MINUTES)
    """
    The minutes of the lease that a take of a rerun gives its agent, and that a renewal starts again. While the
    lease stands, the board refuses the take of the same rerun from another agent. Zero means that a take gives no
    lease. A lease keeps the minutes that the lab followed when it was taken or renewed.
    """


class TaskSettings(Record):
    """How long one agent holds a task that it claimed."""

    lease_minutes: int = Field(default=30, ge=1, le=MAX_BOARD_MINUTES)
    """
    The minutes of the lease that a claim of a task gives its agent, and that each post of the holder starts again.
    While the lease stands, the board refuses a claim of the task from another agent, and at its end the task is open
    again. The author of the version of the dashboard that stands holds the page for as long. A lease keeps the
    minutes that the lab followed when it started or started again.
    """


MAX_DISK_GB = 100_000
"""The largest disk limit that the person can set, in gigabytes."""

DEFAULT_DISK_GB = 100
"""The disk limit of a lab while the person sets none, in gigabytes."""


class DiskSettings(Record):
    """How much disk the lab's files may take before Verifold stops the agents."""

    limit_gb: int = Field(default=DEFAULT_DISK_GB, ge=0, le=MAX_DISK_GB)
    """
    The most gigabytes that the agents' folders, the clean copies for reruns, the snapshots, and in a folder without
    Git the repository with the copy of the project's files may take together. When Verifold measures more at the
    end of a turn, the agents stop as at the time limit, until the person raises the limit. Zero means no limit.
    """


DEFAULT_COORDINATOR_TOKENS = 10_000_000
"""The tokens that the coordinator's seat may spend in one hour while the person sets no other number."""


class PaceSettings(Record):
    """How fast the coordinator's own seat may spend."""

    coordinator_tokens_per_hour: int = Field(default=DEFAULT_COORDINATOR_TOKENS, ge=0, le=MAX_BUDGET_TOKENS)
    """
    The most tokens that the turns of the coordinator's seat may spend in one hour of the clock, input and output
    together. When its turns that ended in this hour reach it, the coordinator's next turn waits for the next hour.
    Zero means no such limit.
    """


class Settings(Record):
    """
    The person's settings, with Verifold's defaults for anything they leave out.

    A project's settings override the person's global ones. A lab keeps a copy of the settings from the time it
    opened, so an agent that edits the files can't change the rules of a running lab.
    """

    version: Literal[1] = 1
    jobs: JobSettings = JobSettings()
    permissions: PermissionSettings = PermissionSettings()
    reviewers: ReviewerSettings = ReviewerSettings()
    votes: VoteSettings = VoteSettings()
    reruns: RerunSettings = RerunSettings()
    tasks: TaskSettings = TaskSettings()
    disk: DiskSettings = DiskSettings()
    pace: PaceSettings = PaceSettings()


class HarnessSettings(Record):
    """
    A harness that the person adds, or that replaces a built-in harness of the same name.

    Any agent that speaks ACP can be one. Verifold finds its model, effort, and mode options by their ACP category, so
    an entry needs only the command and the model family.
    """

    command: tuple[str, ...] = Field(min_length=1)
    """The command that starts the harness's ACP agent."""
    family: Label
    """The model family of the harness's default models. An independent rerun by another model needs an agent of another family."""
    title: Label | None = None
    """The name that people know the harness by. Default: the harness's key in the settings."""
    executable: str | None = None
    """The harness's own command, when `command` starts an adapter for it. Default: the first word of `command`."""
    auto_mode: str | None = None
    """The ID of the harness's own auto mode, which Verifold sets when the person allows auto mode."""
    names_mcp_server: bool = False
    """
    Whether the harness itself writes the MCP server's name into a tool call's input, as `server`, beside `tool`.

    Verifold then knows a call to the lab's own board and allows it without a question. Where the model writes the
    input, the name proves nothing, so the default is off.
    """
    limits: MetaLimits | None = None
    """Where the harness reports its provider's usage limits by itself over ACP. `None` means that it reports none."""

    @field_validator('limits', mode='before')
    @classmethod
    def _no_command(cls, limits: object) -> object:
        # An entry from before can name a command that Verifold sent to read the limits. It sends none now.
        if isinstance(limits, dict) and limits.get('source') == 'command':
            raise ValueError(
                'Verifold sends no command to a harness to read its usage limits. Remove `limits` from this harness, '
                'or give the place where the harness reports them by itself, with `"source": "meta"`.'
            )
        return limits


DEFAULT_MINUTES = 120
"""How long the agents of a new lab may work while the person saved no other time limit."""

DEFAULT_SPARE_SEATS = 3
"""How many agents the coordinator of a new lab may add by itself while the person saved no seats and no grant."""


class SetupDefaults(Record):
    """What a new lab starts with unless the person chooses otherwise: in the setup, and for `verifold run`."""

    agents: AgentChoices | None = None
    """
    The seats that a new lab starts with. A harness can have several, such as two models of it. `None` starts one
    agent of the first harness that this computer has, with the person's own settings for that harness, in the
    coordinator's seat with no power on.
    """
    spare_seats: SeatGrant | None = None
    """
    The grant of spare seats that a new lab gives its coordinator. Only the file for all projects holds one. `None`
    grants none, except to a lab that starts with Verifold's default seat: it gets `DEFAULT_SPARE_SEATS` seats, with
    one kind for each harness that this computer has, each with the harness's own model, effort, and mode.
    """
    auto_mode: bool = True
    minutes: int | None = Field(default=DEFAULT_MINUTES, ge=1, le=MAX_MINUTES)
    """How long the agents may work. `None` means no time limit."""
    budget_tokens: int | None = Field(default=None, ge=1, le=MAX_BUDGET_TOKENS)
    """The lab's budget in tokens, input and output together. `None` means no budget in tokens."""
    budget_dollars: float | None = Field(default=None, gt=0, le=MAX_BUDGET_DOLLARS)
    """The lab's budget in US dollars, as the harnesses report their cost. `None` means no budget in dollars."""
    findings_record: bool = True
    """
    Whether a new lab starts with the record of findings among its deliverables. A project's file can leave it out
    and cannot put it back, and no file changes its sentence.
    """


class SettingsFile(Record):
    """
    What a settings file holds: the settings that a lab follows, how new labs start, and this computer's harnesses.

    A lab records only its settings. It reads the harnesses again at each start, because they describe this computer.
    """

    version: Literal[1] = 1
    jobs: JobSettings = JobSettings()
    permissions: PermissionSettings = PermissionSettings()
    reviewers: ReviewerSettings = ReviewerSettings()
    votes: VoteSettings = VoteSettings()
    reruns: RerunSettings = RerunSettings()
    tasks: TaskSettings = TaskSettings()
    disk: DiskSettings = DiskSettings()
    pace: PaceSettings = PaceSettings()
    setup: SetupDefaults = SetupDefaults()
    harnesses: dict[Label, HarnessSettings] = Field(default_factory=dict)

    @field_validator('harnesses')
    @classmethod
    def _no_harness_is_the_guest(cls, harnesses: dict[str, HarnessSettings]) -> dict[str, HarnessSettings]:
        if GUEST in harnesses:
            raise ValueError(
                f'A harness cannot have the name `{GUEST}`. Verifold uses that name for the agents that you invite, '
                'which it does not start. Give the harness another name.'
            )
        return harnesses

    def lab_settings(self) -> Settings:
        """Return the settings that a new lab records and follows."""
        return Settings(
            version=self.version,
            jobs=self.jobs,
            permissions=self.permissions,
            reviewers=self.reviewers,
            votes=self.votes,
            reruns=self.reruns,
            tasks=self.tasks,
            disk=self.disk,
            pace=self.pace,
        )
