"""
What a new lab starts with: the person's saved choices and settings, by one rule of trust, and Verifold's defaults.

The app's start and `verifold run` both take a new lab's choices and settings from here. A project's settings file
can come from someone else, such as a cloned repository, or from an agent, and neither way in shows the file before
the lab starts. So a project's file makes a new lab stricter, never looser:

- It can turn auto mode off, shorten the time limit, lower the budget in tokens and in dollars, the disk limit, and
  the coordinator's tokens per hour, and leave the record of findings out.
- It can make the job settings stricter. They say what happens to the processes that agents left running, and
  `ONLY_STRICTER_SETTINGS` gives the order of their values.
- Each of its seats gives only a harness, a count, a model, and an effort.
- Its number of reviewer seats, the minutes that a new post hides its votes, and the leases of reruns and tasks are
  not used, because no direction of those numbers is the stricter one.
- The desk and the grant of spare seats come only from the file for all projects.

In the home folder, the project's file is the person's own file for all projects, so all of it counts.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from verifold.protocol.agents import MAX_AGENTS, AgentChoice
from verifold.protocol.app import StartChoices
from verifold.protocol.settings import (
    DEFAULT_SPARE_SEATS,
    AtExit,
    AtTimeLimit,
    Settings,
    SettingsFile,
    SettingsLevel,
    SetupDefaults,
)
from verifold.protocol.spare import MAX_SEAT_CHOICES, SeatChoice, SeatGrant
from verifold.store.settings_file import SettingsValues, findings_record, has_setting, settings_of

PROJECT_DROPS: Mapping[str, str | bool | tuple[()] | None] = MappingProxyType(
    {
        'mode': None,
        'role': '',
        'family': None,
        'coordinator': False,
        'on_call': False,
        'powers': (),
        'desk': False,
        'acting': False,
    }
)
"""
What a start sets back in a seat from a project's settings file. The rest could loosen the lab or speak as the
person: a family makes a rerun count as independent, a role reaches the agents as the person's word, a coordinator
reads as the person's choice, its powers would hand the person's moves to an agent, a lab of on-call seats starts
nothing, and a desk or an acting seat acts on the person's word.
"""

SEAT_FACTS = (
    "Did not use {facts} from this project's saved choices for new labs: a new lab takes only the harness, count, "
    "model, and effort of a seat from a project's file."
)
SKIPPED = 'Skipped {harness} from your saved choices for new labs: it is not on this computer.'
ONLY_YOURS = (
    "Did not use {what} from this project's settings file: a new lab takes it only from your settings for all projects."
)
ONLY_LOWER = (
    "Did not use {what} from this project's settings file, because it is higher than yours for all projects: a new "
    'lab takes only a lower one from a project.'
)
ONLY_STRICTER = (
    "Did not use {what} from this project's settings file, because it lets them run longer than yours for all "
    'projects: a new lab takes only a stricter one from a project.'
)
"""The lines that say what a new lab leaves out of the saved choices and of a project's settings file."""

ONLY_YOURS_SETTINGS = (
    ('reviewers', 'seats', 'the number of reviewer seats'),
    ('votes', 'reveal_minutes', 'the minutes that a new post hides its votes'),
    ('reruns', 'lease_minutes', 'the minutes that a take holds a rerun'),
    ('tasks', 'lease_minutes', 'the minutes that a claim holds a task'),
)
ONLY_LOWER_SETTINGS = (
    ('disk', 'limit_gb', 'the disk limit'),
    ('pace', 'coordinator_tokens_per_hour', "the coordinator's tokens per hour"),
)
"""The lab settings that a new lab takes only from the person's own file, and the ones that a project's file only lowers."""

ONLY_STRICTER_SETTINGS = (
    (
        'jobs',
        'at_time_limit',
        "the choice for the agents' processes at the time limit",
        (AtTimeLimit.STOP, AtTimeLimit.PAUSE, AtTimeLimit.FINISH),
    ),
    ('jobs', 'at_exit', "the choice for the agents' processes when Verifold exits", (AtExit.STOP, AtExit.KEEP)),
)
"""
The job settings that a project's file only makes stricter, each with its values from the strictest to the loosest.

They say what happens to the processes that agents started and left running, and the stricter value lets those
processes run for less time. At the time limit, `stop` ends them, `pause` holds them until the lab gets more time
and keeps them for that, and `finish` lets them run until they end. When Verifold exits, `stop` ends them, and
`keep` leaves them running.
"""

type DeskSource = Literal['marked', 'saved', 'first', 'none']
"""
Where the desk of a new lab comes from: a seat that the person marked, the desk of the person's saved choices, a
seat of the first seat's harness, or nowhere, because the seats fill the lab.
"""


@dataclass(frozen=True, slots=True)
class NewLab:
    """What a new lab starts with, before its question and the choices of the command line."""

    choices: StartChoices
    desk: DeskSource
    findings_record: bool
    """Whether the lab starts with the record of findings among its deliverables, for `verifold run`."""
    settings: Settings
    """The settings that the lab records and follows."""


def new_lab(
    values: Mapping[SettingsLevel, SettingsValues],
    ready: Sequence[str],
    *,
    home: bool,
    seats: Sequence[AgentChoice] = (),
    ask_me: bool = False,
) -> NewLab:
    """
    Return what a new lab starts with, by the files with `values`, on a computer that has the harnesses `ready`.

    `ready` holds the keys of the harnesses that this computer has, in the catalog's order. With `home`, the project's
    file is the person's own file for all projects. `seats` are the seats of the command line, which take the place
    of the saved ones. With `ask_me`, no saved seat, desk, or kind of seat has a mode, and auto mode is off.

    Without seats, the lab starts the saved seats that this computer has. Without those, it starts Verifold's default:
    one agent of the first harness in `ready`, with that harness's own model, effort, and mode, in the coordinator's
    seat with no power on, and a grant of `DEFAULT_SPARE_SEATS` spare seats, of one kind for each harness in `ready`.
    Without any harness, it starts no seat.
    """
    mine = settings_of({SettingsLevel.ALL: values.get(SettingsLevel.ALL, {})}).setup
    here = settings_of(values).setup
    project = values.get(SettingsLevel.PROJECT, {}).get('setup')
    from_project = not home and isinstance(project, dict) and 'agents' in project
    chosen, notes = (tuple(seats), ()) if seats else _saved_seats(here, ready, from_project=from_project, ask_me=ask_me)
    default = not chosen
    if default and ready:
        chosen = (AgentChoice(harness=ready[0], coordinator=True),)
    agents, desk = _with_desk(chosen, mine, ready, ask_me=ask_me)
    settings, lab_notes = lab_settings(values, home=home)
    choices = StartChoices(
        agents=agents,
        spare_seats=_grant(mine.spare_seats, ready, default=default, ask_me=ask_me),
        auto_mode=mine.auto_mode and here.auto_mode and not ask_me,
        minutes=_lower(mine.minutes, here.minutes),
        budget_tokens=_lower(mine.budget_tokens, here.budget_tokens),
        budget_dollars=_lower(mine.budget_dollars, here.budget_dollars),
        notes=(*notes, *lab_notes),
    )
    return NewLab(choices=choices, desk=desk, findings_record=findings_record(values), settings=settings)


def lab_settings(values: Mapping[SettingsLevel, SettingsValues], *, home: bool) -> tuple[Settings, tuple[str, ...]]:
    """
    Return the settings that a new lab records by the files with `values`, and a line for each that it left out.

    A project's file can lower the disk limit and the coordinator's tokens per hour, where zero means no limit and
    counts as the highest. It can make the job settings stricter, in the order of `ONLY_STRICTER_SETTINGS`. The lab
    does not take its number of reviewer seats, its minutes that a new post hides its
    votes, or its leases of reruns and tasks: zero turns each of those off, so no number is the stricter one. The lab
    has the person's own number for each, or Verifold's default.
    """
    settings = settings_of(values).lab_settings()
    if home:
        return settings, ()
    mine = settings_of({SettingsLevel.ALL: values.get(SettingsLevel.ALL, {})})
    project = values.get(SettingsLevel.PROJECT, {})
    notes: list[str] = []
    for section, name, what in ONLY_YOURS_SETTINGS:
        if has_setting(project, f'{section}.{name}'):
            settings = _with_value(settings, mine, section, name)
            notes.append(ONLY_YOURS.format(what=what))
    for section, name, what in ONLY_LOWER_SETTINGS:
        theirs, own = getattr(getattr(settings, section), name), getattr(getattr(mine, section), name)
        # Zero means no limit, so it is the highest number.
        if has_setting(project, f'{section}.{name}') and own and not (theirs and theirs <= own):
            settings = _with_value(settings, mine, section, name)
            notes.append(ONLY_LOWER.format(what=what))
    for section, name, what, order in ONLY_STRICTER_SETTINGS:
        theirs, own = getattr(getattr(settings, section), name), getattr(getattr(mine, section), name)
        if has_setting(project, f'{section}.{name}') and order.index(theirs) > order.index(own):
            settings = _with_value(settings, mine, section, name)
            notes.append(ONLY_STRICTER.format(what=what))
    return settings, tuple(notes)


def _with_value(settings: Settings, mine: SettingsFile, section: str, name: str) -> Settings:
    # The settings with the person's own value of `section.name`.
    changed = getattr(settings, section).model_copy(update={name: getattr(getattr(mine, section), name)})
    return settings.model_copy(update={section: changed})


def _saved_seats(
    defaults: SetupDefaults, ready: Sequence[str], *, from_project: bool, ask_me: bool
) -> tuple[tuple[AgentChoice, ...], tuple[str, ...]]:
    # The saved seats that this computer has, and the lines that say what the lab leaves out of them. A seat from a
    # project's file gives only its harness, count, model, and effort, and under `ask_me` no seat has a mode.
    drops = PROJECT_DROPS if from_project else {'mode': None} if ask_me else {}
    saved = defaults.agents or ()
    skipped = tuple(SKIPPED.format(harness=choice.harness) for choice in saved if choice.harness not in ready)
    pairs = tuple((choice, choice.model_copy(update=drops)) for choice in saved if choice.harness in ready)
    unused = {name for choice, kept in pairs for name in drops if getattr(kept, name) != getattr(choice, name)}
    facts = ', '.join(name.replace('_', ' ') for name in drops if name in unused)
    dropped = (SEAT_FACTS.format(facts=facts),) if unused and from_project else ()
    return tuple(kept for _, kept in pairs), (*skipped, *dropped)


def _with_desk(
    seats: tuple[AgentChoice, ...], mine: SetupDefaults, ready: Sequence[str], *, ask_me: bool
) -> tuple[tuple[AgentChoice, ...], DeskSource]:
    """
    Return the seats with a desk when none of them is the desk, and where the desk came from.

    A seat that the person marked is the desk. Otherwise the desk is the desk of the person's saved choices `mine`,
    when this computer has its harness, and else a seat of the first seat's harness with that harness's own default
    model, effort, and mode, so that Verifold picks no model. A lab whose seats start `MAX_AGENTS` agents has no room
    for a desk, and neither has a lab without seats.
    """
    if any(choice.desk for choice in seats):
        return seats, 'marked'
    if not seats or sum(choice.count for choice in seats) >= MAX_AGENTS:
        return seats, 'none'
    kept = next((choice for choice in mine.agents or () if choice.desk and choice.harness in ready), None)
    if kept:
        return (*seats, kept.model_copy(update={'mode': None}) if ask_me else kept), 'saved'
    return (*seats, AgentChoice(harness=seats[0].harness, desk=True)), 'first'


def _grant(saved: SeatGrant | None, ready: Sequence[str], *, default: bool, ask_me: bool) -> SeatGrant:
    """
    Return the grant of spare seats of a new lab, which names its kinds also with zero seats.

    The person's saved grant counts with its kinds that this computer has. Without one, a lab that starts Verifold's
    default seat gets `DEFAULT_SPARE_SEATS` seats, and every other lab gets none. A grant without a kind that this
    computer has names one kind for each harness in `ready`, with the harness's own model, effort, and mode.
    """
    own = tuple(SeatChoice(harness=name) for name in ready)[:MAX_SEAT_CHOICES]
    if saved is None:
        return SeatGrant(seats=DEFAULT_SPARE_SEATS if default and own else 0, choices=own)
    kinds = tuple(choice for choice in saved.choices if choice.harness in ready)
    if ask_me:
        kinds = tuple(dict.fromkeys(choice.model_copy(update={'mode': None}) for choice in kinds))
    return SeatGrant(seats=saved.seats if kinds else 0, choices=kinds or own)


def _lower[T: (int, float)](*values: T | None) -> T | None:
    # The lowest of the values that are set: the stricter time limit or budget. `None` means none is set.
    return min((value for value in values if value is not None), default=None)
