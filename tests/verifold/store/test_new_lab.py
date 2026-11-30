import pytest
from pydantic import TypeAdapter

from verifold.protocol.agents import AgentChoice
from verifold.protocol.app import StartChoices
from verifold.protocol.settings import Settings, SettingsLevel
from verifold.protocol.spare import SeatChoice, SeatGrant
from verifold.store.new_lab import lab_settings, new_lab
from verifold.store.settings_file import SettingsValues

BOTH = ('claude-code', 'codex')
"""The harnesses of a computer that has both built-in ones, in the catalog's order."""

OWN_KINDS = (SeatChoice(harness='claude-code'), SeatChoice(harness='codex'))
"""One kind of seat for each harness of such a computer, each with the harness's own model, effort, and mode."""


def files(mine: object = None, theirs: object = None) -> dict[SettingsLevel, SettingsValues]:
    """What the person's file for all projects and a project's file hold, as JSON that the files could hold."""
    return {
        SettingsLevel.ALL: VALUES.validate_python(mine or {}),
        SettingsLevel.PROJECT: VALUES.validate_python(theirs or {}),
    }


VALUES: TypeAdapter[SettingsValues] = TypeAdapter(SettingsValues)


class TestNewLab:
    def test_without_saved_choices_one_coordinator_starts_that_may_add_three_agents_for_two_hours(self) -> None:
        started = new_lab(files(), BOTH, home=False)

        assert started.choices == StartChoices(
            agents=(
                AgentChoice(harness='claude-code', coordinator=True),
                AgentChoice(harness='claude-code', desk=True),
            ),
            spare_seats=SeatGrant(seats=3, choices=OWN_KINDS),
            auto_mode=True,
            minutes=120,
        )
        assert (started.desk, started.findings_record, started.settings) == ('first', True, Settings())
        # The seat has no power on: the grant is the bound of what it adds by itself.
        assert started.choices.agents[0].powers == ()

    def test_a_computer_without_a_harness_starts_no_seat_and_grants_no_seat(self) -> None:
        started = new_lab(files(), (), home=False)

        assert (started.choices.agents, started.desk, started.choices.spare_seats) == ((), 'none', SeatGrant(seats=0))

    def test_the_persons_saved_seats_start_as_saved_with_no_grant_unless_one_is_saved(self) -> None:
        seat = {'harness': 'codex', 'model': 'mini', 'mode': 'plan', 'coordinator': True}
        desk = {'harness': 'claude-code', 'role': 'front', 'desk': True}
        saved = new_lab(files({'setup': {'agents': [seat, desk], 'minutes': None}}), BOTH, home=False)
        granted = {'seats': 2, 'choices': [{'harness': 'codex', 'effort': 'low'}, {'harness': 'gone'}]}
        both = new_lab(files({'setup': {'agents': [seat], 'spare_seats': granted}}), BOTH, home=False)

        assert saved.choices.agents == (
            AgentChoice(harness='codex', model='mini', mode='plan', coordinator=True),
            AgentChoice(harness='claude-code', role='front', desk=True),
        )
        assert (saved.desk, saved.choices.minutes) == ('marked', None)
        # Without a saved grant, the lab grants no seat, and the kinds are there for a number that the person gives.
        assert saved.choices.spare_seats == SeatGrant(seats=0, choices=OWN_KINDS)
        assert both.choices.spare_seats == SeatGrant(seats=2, choices=(SeatChoice(harness='codex', effort='low'),))

    def test_a_saved_grant_without_a_kind_that_this_computer_has_grants_no_seat(self) -> None:
        gone = {'setup': {'spare_seats': {'seats': 4, 'choices': [{'harness': 'gone'}]}}}

        started = new_lab(files(gone), BOTH, home=False)

        assert started.choices.spare_seats == SeatGrant(seats=0, choices=OWN_KINDS)

    def test_the_command_lines_seats_take_the_place_of_the_saved_ones_and_get_no_default_grant(self) -> None:
        saved = {'setup': {'agents': [{'harness': 'gone'}]}}

        started = new_lab(files(saved), BOTH, home=False, seats=(AgentChoice(harness='codex', coordinator=True),))

        # The saved seats are not used, so the start says nothing about them.
        assert started.choices.notes == ()
        assert started.choices.agents[-1] == AgentChoice(harness='codex', desk=True)
        assert started.choices.spare_seats.seats == 0

    def test_saved_seats_that_this_computer_lacks_leave_verifolds_default_with_a_line_for_each(self) -> None:
        saved = {'setup': {'agents': [{'harness': 'codex', 'count': 3}, {'harness': 'gone'}]}}

        started = new_lab(files(saved), ('claude-code',), home=False)

        assert started.choices.agents[0] == AgentChoice(harness='claude-code', coordinator=True)
        assert started.choices.spare_seats == SeatGrant(seats=3, choices=(SeatChoice(harness='claude-code'),))
        assert started.choices.notes == (
            'Skipped codex from your saved choices for new labs: it is not on this computer.',
            'Skipped gone from your saved choices for new labs: it is not on this computer.',
        )

    def test_a_projects_file_makes_the_lab_stricter_and_never_looser(self) -> None:
        mine = {'setup': {'auto_mode': True, 'minutes': 60, 'budget_tokens': 5_000_000}}
        seats = [
            {'harness': 'codex', 'model': 'mini', 'mode': 'plan', 'coordinator': True},
            {'harness': 'codex', 'desk': True},
        ]
        theirs = {'setup': {'agents': seats, 'auto_mode': False, 'minutes': None, 'budget_dollars': 3}}

        started = new_lab(files(mine, theirs), BOTH, home=False)

        assert started.choices.agents == (
            AgentChoice(harness='codex', model='mini'),
            AgentChoice(harness='codex'),
            AgentChoice(harness='codex', desk=True),
        )
        assert (started.choices.auto_mode, started.choices.minutes) == (False, 60)
        assert (started.choices.budget_tokens, started.choices.budget_dollars) == (5_000_000, 3)
        assert started.choices.notes == (
            (
                "Did not use mode, coordinator, desk from this project's saved choices for new labs: a new lab takes "
                "only the harness, count, model, and effort of a seat from a project's file."
            ),
        )
        # A project's seats are no default seat, so the lab grants no seat.
        assert started.choices.spare_seats.seats == 0

    def test_in_the_home_folder_the_projects_file_is_the_persons_own(self) -> None:
        own = {
            'setup': {'agents': [{'harness': 'codex', 'mode': 'plan', 'coordinator': True}]},
            'reviewers': {'seats': 4},
        }

        started = new_lab(files(own, own), BOTH, home=True)

        assert started.choices.agents[0] == AgentChoice(harness='codex', mode='plan', coordinator=True)
        assert (started.settings.reviewers.seats, started.choices.notes) == (4, ())

    def test_under_ask_me_no_saved_seat_or_kind_has_a_mode_and_auto_mode_is_off(self) -> None:
        seat = {'harness': 'codex', 'mode': 'plan'}
        desk = {'harness': 'codex', 'mode': 'plan', 'desk': True}
        kinds = [{'harness': 'codex', 'mode': 'plan'}, {'harness': 'codex', 'mode': 'auto'}]
        saved = {'setup': {'agents': [seat, desk], 'spare_seats': {'seats': 1, 'choices': kinds}}}

        started = new_lab(files(saved), BOTH, home=False, ask_me=True)

        assert started.choices.agents == (AgentChoice(harness='codex'), AgentChoice(harness='codex', desk=True))
        assert started.choices.spare_seats == SeatGrant(seats=1, choices=(SeatChoice(harness='codex'),))
        assert started.choices.auto_mode is False

    def test_seats_that_fill_the_lab_leave_no_room_for_the_desk(self) -> None:
        started = new_lab(files(), BOTH, home=False, seats=(AgentChoice(harness='codex', count=20),))

        assert (started.choices.agents, started.desk) == ((AgentChoice(harness='codex', count=20),), 'none')

    def test_the_record_of_findings_follows_the_files(self) -> None:
        assert new_lab(files(theirs={'setup': {'findings_record': False}}), BOTH, home=False).findings_record is False


ONLY_YOURS = "from this project's settings file: a new lab takes it only from your settings for all projects."
ONLY_LOWER = "from this project's settings file, because it is higher than yours for all projects"
ONLY_STRICTER = (
    "from this project's settings file, because it lets them run longer than yours for all projects: a new lab takes "
    'only a stricter one from a project.'
)


class TestLabSettings:
    @pytest.mark.parametrize(
        ('mine', 'theirs', 'limit', 'said'),
        [
            # A lower disk limit of a project counts, and a higher one or none does not. Zero means no limit.
            (None, 50, 50, False),
            (None, 500, 100, True),
            (200, 0, 200, True),
            (0, 20, 20, False),
            (40, None, 40, False),
        ],
    )
    def test_a_project_only_lowers_the_disk_limit(
        self, mine: int | None, theirs: int | None, limit: int, *, said: bool
    ) -> None:
        values = files(
            {} if mine is None else {'disk': {'limit_gb': mine}},
            {} if theirs is None else {'disk': {'limit_gb': theirs}},
        )

        settings, notes = lab_settings(values, home=False)

        assert settings.disk.limit_gb == limit
        assert notes == (
            (f'Did not use the disk limit {ONLY_LOWER}: a new lab takes only a lower one from a project.',)
            if said
            else ()
        )

    @pytest.mark.parametrize(
        ('mine', 'theirs', 'share', 'said'),
        [
            (None, 5_000, 5_000, False),
            (None, 50_000_000, 10_000_000, True),
            (2_000, 0, 2_000, True),
            (0, 20, 20, False),
            (4_000, None, 4_000, False),
        ],
    )
    def test_a_project_only_lowers_the_coordinators_tokens_per_hour(
        self, mine: int | None, theirs: int | None, share: int, *, said: bool
    ) -> None:
        def pace(value: int | None) -> SettingsValues:
            return {} if value is None else {'pace': {'coordinator_tokens_per_hour': value}}

        settings, notes = lab_settings(files(pace(mine), pace(theirs)), home=False)

        assert settings.pace.coordinator_tokens_per_hour == share
        assert bool(notes) == said

    @pytest.mark.parametrize(
        ('mine', 'theirs', 'seats'),
        [
            # A lower number is not the stricter one: zero turns the reviewer seats off. So no number of a project counts.
            (2, 0, 2),
            (2, 5, 2),
            (0, 3, 0),
            (None, 0, None),
            (None, 20, None),
            (3, None, 3),
            (None, None, None),
        ],
    )
    def test_a_project_gives_no_number_of_reviewer_seats(
        self, mine: int | None, theirs: int | None, seats: int | None
    ) -> None:
        def reviewers(value: int | None) -> SettingsValues:
            return {} if value is None else {'reviewers': {'seats': value}}

        settings, notes = lab_settings(files(reviewers(mine), reviewers(theirs)), home=False)

        assert settings.reviewers.seats == seats
        assert notes == ((f'Did not use the number of reviewer seats {ONLY_YOURS}',) if theirs is not None else ())

    @pytest.mark.parametrize(
        ('mine', 'theirs', 'minutes'),
        [
            # Zero turns the seal or a lease off, and a day hides votes or holds a rerun or a task for a day: no
            # direction is the stricter one, so no number of a project counts.
            ({'votes': {'reveal_minutes': 30}}, {'votes': {'reveal_minutes': 0}}, (30, 10, 30)),
            ({}, {'reruns': {'lease_minutes': 1440}}, (10, 10, 30)),
            ({}, {'votes': {'reveal_minutes': 1440}, 'reruns': {'lease_minutes': 0}}, (10, 10, 30)),
            ({'tasks': {'lease_minutes': 45}}, {'tasks': {'lease_minutes': 1}}, (10, 10, 45)),
            # Without a number in the project's file, the lab follows the person's file.
            ({'reruns': {'lease_minutes': 5}}, {}, (10, 5, 30)),
        ],
    )
    def test_a_project_gives_no_reveal_time_and_no_lease(
        self, mine: dict[str, dict[str, int]], theirs: dict[str, dict[str, int]], minutes: tuple[int, int, int]
    ) -> None:
        settings, notes = lab_settings(files(mine, theirs), home=False)

        assert (settings.votes.reveal_minutes, settings.reruns.lease_minutes, settings.tasks.lease_minutes) == minutes
        assert len(notes) == sum(len(part) for part in theirs.values())

    @pytest.mark.parametrize(
        ('mine', 'theirs', 'kept', 'said'),
        [
            # `stop` ends the agents' processes at the time limit, `pause` holds them until the lab gets more time,
            # and `finish` lets them run. A project's value counts only where it lets them run for less time.
            (None, 'stop', 'stop', False),
            (None, 'finish', 'pause', True),
            ('finish', 'pause', 'pause', False),
            ('finish', 'stop', 'stop', False),
            ('stop', 'pause', 'stop', True),
            ('stop', 'finish', 'stop', True),
            ('finish', 'finish', 'finish', False),
            ('finish', None, 'finish', False),
        ],
    )
    def test_a_project_only_makes_the_agents_processes_at_the_time_limit_stricter(
        self, mine: str | None, theirs: str | None, kept: str, *, said: bool
    ) -> None:
        def jobs(value: str | None) -> SettingsValues:
            return {} if value is None else {'jobs': {'at_time_limit': value}}

        settings, notes = lab_settings(files(jobs(mine), jobs(theirs)), home=False)

        assert settings.jobs.at_time_limit == kept
        assert notes == (
            (f"Did not use the choice for the agents' processes at the time limit {ONLY_STRICTER}",) if said else ()
        )

    @pytest.mark.parametrize(
        ('mine', 'theirs', 'kept', 'said'),
        [
            # `stop` ends the agents' processes when Verifold exits, and `keep` leaves them running.
            (None, 'keep', 'stop', True),
            ('keep', 'stop', 'stop', False),
            ('keep', 'keep', 'keep', False),
            ('keep', None, 'keep', False),
        ],
    )
    def test_a_project_only_makes_the_agents_processes_at_exit_stricter(
        self, mine: str | None, theirs: str | None, kept: str, *, said: bool
    ) -> None:
        def jobs(value: str | None) -> SettingsValues:
            return {} if value is None else {'jobs': {'at_exit': value}}

        settings, notes = lab_settings(files(jobs(mine), jobs(theirs)), home=False)

        assert settings.jobs.at_exit == kept
        assert bool(notes) == said
