import json
import os
import stat
from pathlib import Path

import psutil
import pytest
from pydantic import JsonValue, ValidationError

from verifold.protocol.moves import SettingMove
from verifold.protocol.settings import (
    AtExit,
    AtTimeLimit,
    HarnessSettings,
    Settings,
    SettingsFile,
    SettingsLevel,
    WhileYouDecide,
)
from verifold.protocol.spare import SeatChoice, SeatGrant
from verifold.protocol.usage import MetaLimits
from verifold.store.errors import SettingsChanged, SettingsInvalid, SettingsUnwritable
from verifold.store.settings_file import (
    SettingsValues,
    change_setting,
    load_settings,
    read_settings_file,
    settings_of,
    settings_path,
)


def write(folder: Path, data: object) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'settings.json').write_text(json.dumps(data))


def test_without_files_a_lab_gets_the_defaults(tmp_path: Path) -> None:
    settings = load_settings(tmp_path / 'project', home=tmp_path / 'home')

    assert settings == SettingsFile()
    assert settings.lab_settings() == Settings()
    assert settings.harnesses == {}
    assert settings.jobs.at_time_limit is AtTimeLimit.PAUSE
    assert settings.jobs.at_exit is AtExit.STOP
    # Without a setting, a lab follows the person's choice of auto mode.
    assert settings.lab_settings().permissions.while_you_decide is WhileYouDecide.AUTO


def test_a_projects_settings_win_over_the_global_ones_setting_by_setting(tmp_path: Path) -> None:
    home, project = tmp_path / 'home', tmp_path / 'project'
    write(
        home / '.verifold',
        {'jobs': {'at_time_limit': 'stop', 'at_exit': 'keep'}, 'permissions': {'while_you_decide': 'refuse'}},
    )
    write(project / '.verifold', {'jobs': {'at_time_limit': 'finish'}, 'permissions': {'while_you_decide': 'wait'}})

    settings = load_settings(project, home=home)
    everywhere = load_settings(tmp_path / 'other', home=home)

    assert settings.jobs.at_time_limit is AtTimeLimit.FINISH
    assert settings.jobs.at_exit is AtExit.KEEP
    assert settings.lab_settings().permissions.while_you_decide is WhileYouDecide.WAIT
    assert everywhere.lab_settings().permissions.while_you_decide is WhileYouDecide.REFUSE


def test_the_reveal_time_of_votes_and_the_lease_of_a_rerun_are_settings_of_ten_minutes_by_default(
    tmp_path: Path,
) -> None:
    home, project = tmp_path / 'home', tmp_path / 'project'
    write(home / '.verifold', {'votes': {'reveal_minutes': 0}, 'reruns': {'lease_minutes': 30}})
    write(project / '.verifold', {'reruns': {'lease_minutes': 5}})

    settings = load_settings(project, home=home).lab_settings()

    assert (Settings().votes.reveal_minutes, Settings().reruns.lease_minutes) == (10, 10)
    assert (settings.votes.reveal_minutes, settings.reruns.lease_minutes) == (0, 5)
    # Each is a whole number of minutes from zero to one day.
    for wrong in ({'votes': {'reveal_minutes': -1}}, {'reruns': {'lease_minutes': 24 * 60 + 1}}):
        write(project / '.verifold', wrong)
        with pytest.raises(SettingsInvalid, match=r'settings\.json'):
            load_settings(project, home=home)
    write(project / '.verifold', {'votes': {'reveal_minutes': 1.5}})
    with pytest.raises(SettingsInvalid):
        load_settings(project, home=home)
    # The settings that a lab recorded before these two existed get the defaults.
    older = Settings.model_validate({'version': 1, 'jobs': {'at_exit': 'keep'}, 'reviewers': {'seats': 2}})
    assert (older.votes.reveal_minutes, older.reruns.lease_minutes) == (10, 10)
    # The coordinator's power for settings covers the job settings only, so no move of it changes either one.
    for key in ('votes.reveal_minutes', 'reruns.lease_minutes'):
        with pytest.raises(ValidationError):
            SettingMove.model_validate({'key': key, 'value': '0'})


@pytest.mark.parametrize('content', ['{not json', '[]', '{"jobs": {"at_exit": "later"}}', '{"colour": "blue"}'])
def test_an_invalid_file_is_refused_with_its_path(tmp_path: Path, content: str) -> None:
    project = tmp_path / 'project'
    (project / '.verifold').mkdir(parents=True)
    (project / '.verifold' / 'settings.json').write_text(content)

    with pytest.raises(SettingsInvalid, match=r'settings\.json'):
        load_settings(project, home=tmp_path / 'home')


def test_a_file_that_is_not_utf8_is_refused_with_its_path(tmp_path: Path) -> None:
    project = tmp_path / 'project'
    (project / '.verifold').mkdir(parents=True)
    (project / '.verifold' / 'settings.json').write_bytes(b'{"jobs": "\xff"}')

    with pytest.raises(SettingsInvalid, match=r'settings\.json'):
        load_settings(project, home=tmp_path / 'home')


def test_harnesses_come_from_the_file_for_all_projects_and_stay_out_of_the_labs_settings(tmp_path: Path) -> None:
    home, project = tmp_path / 'home', tmp_path / 'project'
    write(
        home / '.verifold', {'harnesses': {'gemini': {'command': ['gemini'], 'family': 'google', 'auto_mode': 'yolo'}}}
    )
    write(project / '.verifold', {'jobs': {'at_exit': 'keep'}})

    settings = load_settings(project, home=home)

    assert settings.harnesses == {'gemini': HarnessSettings(command=('gemini',), family='google', auto_mode='yolo')}
    assert settings.lab_settings() == Settings(jobs={'at_exit': 'keep'})


def test_a_projects_file_with_harnesses_is_refused(tmp_path: Path) -> None:
    project = tmp_path / 'project'
    write(
        project / '.verifold', {'harnesses': {'claude-code': {'command': ['claude-code-acp'], 'family': 'anthropic'}}}
    )

    with pytest.raises(SettingsInvalid, match=r'settings\.json holds harnesses\. A project.s file can come from'):
        load_settings(project, home=tmp_path / 'home')


def test_a_grant_of_spare_seats_comes_only_from_the_file_for_all_projects(tmp_path: Path) -> None:
    home, project = tmp_path / 'home', tmp_path / 'project'
    grant: JsonValue = {'seats': 2, 'choices': [{'harness': 'codex', 'model': 'mini'}]}
    write(home / '.verifold', {'setup': {'spare_seats': grant}})
    files = Files(tmp_path)

    mine = load_settings(project, home=home).setup.spare_seats
    # A project's file can say that it holds no grant.
    write(project / '.verifold', {'setup': {'spare_seats': None}})
    load_settings(project, home=home)
    write(project / '.verifold', {'setup': {'spare_seats': grant}})

    assert mine == SeatGrant(seats=2, choices=(SeatChoice(harness='codex', model='mini'),))
    with pytest.raises(SettingsInvalid, match=r'settings\.json holds a grant of spare seats\. A project.s file'):
        load_settings(project, home=home)
    (project / '.verifold' / 'settings.json').unlink()
    setup: JsonValue = {'spare_seats': grant}
    with pytest.raises(SettingsInvalid, match='holds a grant of spare seats'):
        change_setting(files.paths, PROJECT, 'setup', setup, files.revisions())
    assert not files.paths[PROJECT].exists()


def test_in_the_home_folder_the_projects_file_is_the_file_for_all_projects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(home))
    write(home / '.verifold', {'harnesses': {'gemini': {'command': ['gemini'], 'family': 'google'}}})

    assert list(load_settings(home, home=home).harnesses) == ['gemini']


def test_a_harness_entry_without_a_command_is_refused(tmp_path: Path) -> None:
    home = tmp_path / 'home'
    write(home / '.verifold', {'harnesses': {'gemini': {'family': 'google'}}})

    with pytest.raises(SettingsInvalid, match=r'settings\.json'):
        load_settings(tmp_path / 'project', home=home)


def test_a_harness_entry_that_names_a_command_for_its_limits_is_refused_with_what_to_change(tmp_path: Path) -> None:
    home = tmp_path / 'home'
    # The form of an earlier version: a command that Verifold sent to the harness to read its limits.
    command: JsonValue = {'source': 'command', 'command': '/status', 'line': r'(?P<name>\w+): (?P<left>\d+)% left'}
    write(
        home / '.verifold', {'harnesses': {'codex': {'command': ['codex-acp'], 'family': 'openai', 'limits': command}}}
    )

    with pytest.raises(
        SettingsInvalid,
        match=r'(?s)settings\.json is not valid.*harnesses\.codex\.limits.*Verifold sends no command to a harness.*'
        r'Remove `limits` from this harness',
    ):
        load_settings(tmp_path / 'project', home=home)


@pytest.mark.parametrize(
    'limits',
    [{'source': 'meta', 'key': 'k', 'used': 'used'}, {'key': 'k', 'used': 'used'}],
    ids=['with its source', 'without its source'],
)
def test_a_harness_entry_with_limits_in_meta_loads(tmp_path: Path, limits: dict[str, JsonValue]) -> None:
    home = tmp_path / 'home'
    write(
        home / '.verifold', {'harnesses': {'codex': {'command': ['codex-acp'], 'family': 'openai', 'limits': limits}}}
    )

    loaded = load_settings(tmp_path / 'project', home=home).harnesses['codex'].limits

    assert loaded == MetaLimits(key='k', used='used')


PROJECT, ALL = SettingsLevel.PROJECT, SettingsLevel.ALL


class Files:
    """The two settings files of a project in `tmp_path`, with a home folder of their own."""

    def __init__(self, tmp_path: Path) -> None:
        self.home, self.project = tmp_path / 'home', tmp_path / 'project'
        self.paths = {level: settings_path(level, self.project, self.home) for level in SettingsLevel}

    def revisions(self) -> dict[SettingsLevel, str]:
        return {level: read_settings_file(path, level)[1] for level, path in self.paths.items()}

    def change(self, level: SettingsLevel, key: str, value: str | None) -> dict[SettingsLevel, SettingsValues]:
        return change_setting(self.paths, level, key, value, self.revisions())


def test_a_change_sets_one_setting_and_keeps_the_rest_as_written(tmp_path: Path) -> None:
    files = Files(tmp_path)
    gemini = {'command': ['gemini'], 'family': 'google'}
    write(files.home / '.verifold', {'harnesses': {'gemini': gemini}, 'jobs': {'at_exit': 'keep'}})
    before = files.revisions()

    values = files.change(ALL, 'jobs.at_time_limit', 'stop')

    written = {'harnesses': {'gemini': gemini}, 'jobs': {'at_exit': 'keep', 'at_time_limit': 'stop'}}
    assert values == {ALL: written, PROJECT: {}}
    assert read_settings_file(files.paths[ALL], ALL)[0] == written
    assert files.revisions()[ALL] not in ('', before[ALL])
    assert settings_of(values).jobs == load_settings(files.project, files.home).jobs
    assert sorted(item.name for item in files.paths[ALL].parent.iterdir()) == ['settings.json']


def test_a_change_to_a_missing_file_creates_it_and_a_removal_drops_the_emptied_table(tmp_path: Path) -> None:
    files = Files(tmp_path)
    assert read_settings_file(files.paths[PROJECT], PROJECT) == ({}, '')

    files.change(PROJECT, 'jobs.at_exit', 'keep')
    files.change(PROJECT, 'jobs.at_exit', None)

    assert read_settings_file(files.paths[PROJECT], PROJECT)[0] == {}


@pytest.mark.parametrize('level', list(SettingsLevel))
def test_a_change_is_refused_when_either_file_changed_since_it_was_read(tmp_path: Path, level: SettingsLevel) -> None:
    files = Files(tmp_path)
    revisions = files.revisions()
    # The file that changed may be the other one: the two add up, so either could change what the change means.
    write(files.paths[level].parent, {'jobs': {'at_exit': 'keep'}})

    with pytest.raises(SettingsChanged, match=r'settings\.json changed since you opened the settings'):
        change_setting(files.paths, PROJECT, 'jobs.at_time_limit', 'stop', revisions)

    assert read_settings_file(files.paths[PROJECT], PROJECT)[0] == (
        {'jobs': {'at_exit': 'keep'}} if level is PROJECT else {}
    )


@pytest.mark.parametrize(('key', 'value'), [('jobs.at_exit', 'later'), ('colour', 'blue'), ('jobs', 'all')])
def test_a_change_that_makes_the_file_invalid_is_refused_and_writes_nothing(
    tmp_path: Path, key: str, value: str
) -> None:
    files = Files(tmp_path)

    with pytest.raises(SettingsInvalid, match=r'settings\.json is not valid settings'):
        files.change(PROJECT, key, value)

    assert not files.paths[PROJECT].exists()


def test_a_change_keeps_the_files_mode(tmp_path: Path) -> None:
    files = Files(tmp_path)
    write(files.paths[PROJECT].parent, {})
    files.paths[PROJECT].chmod(0o600)

    files.change(PROJECT, 'jobs.at_exit', 'keep')

    assert stat.S_IMODE(files.paths[PROJECT].stat().st_mode) == 0o600


def test_a_change_to_a_settings_file_that_is_a_link_is_refused(tmp_path: Path) -> None:
    files = Files(tmp_path)
    # A link can point at any file that holds valid settings, such as another config file or the global settings.
    other = tmp_path / 'other.json'
    other.write_text('{}')
    files.paths[PROJECT].parent.mkdir(parents=True)
    files.paths[PROJECT].symlink_to(other)

    with pytest.raises(SettingsUnwritable, match=r'settings\.json is a link'):
        files.change(PROJECT, 'jobs.at_exit', 'keep')

    assert other.read_text() == '{}'


def test_a_change_never_writes_through_a_file_that_waits_at_a_fixed_name(tmp_path: Path) -> None:
    files = Files(tmp_path)
    victim = tmp_path / 'victim.txt'
    victim.write_text('keep me')
    folder = files.paths[PROJECT].parent
    folder.mkdir(parents=True)
    (folder / '.settings.json.new').symlink_to(victim)

    files.change(PROJECT, 'jobs.at_exit', 'keep')

    assert victim.read_text() == 'keep me'
    assert not files.paths[PROJECT].is_symlink()


def test_a_file_that_cant_be_written_says_why_and_leaves_nothing_behind(tmp_path: Path) -> None:
    files = Files(tmp_path)
    files.home.mkdir()
    # The folder of the file for all projects is a file, so nothing can be written in it.
    (files.home / '.verifold').write_text('')

    with pytest.raises(SettingsUnwritable, match=r"Can't write .*settings\.json"):
        change_setting(files.paths, ALL, 'jobs.at_exit', 'keep', {ALL: '', PROJECT: ''})


def test_the_settings_for_all_projects_leave_out_the_projects_file(tmp_path: Path) -> None:
    files = Files(tmp_path)
    write(files.project / '.verifold', {'jobs': {'at_exit': 'keep'}})
    values = {level: read_settings_file(path, level)[0] for level, path in files.paths.items()}

    assert settings_of({ALL: values[ALL]}).jobs.at_exit is AtExit.STOP
    assert settings_of(values).jobs.at_exit is AtExit.KEEP


def test_only_a_regular_file_of_a_sane_size_is_read(tmp_path: Path) -> None:
    files = Files(tmp_path)
    folder = files.paths[PROJECT].parent
    folder.mkdir(parents=True)
    # A pipe would block the server's reads. A huge file would only cost memory.
    os.mkfifo(files.paths[PROJECT])
    with pytest.raises(SettingsInvalid, match=r'settings\.json is not a regular file'):
        load_settings(files.project, home=files.home)

    files.paths[PROJECT].unlink()
    files.paths[PROJECT].write_text('{"jobs": {}' + ' ' * (64 * 1024) + '}')
    with pytest.raises(SettingsInvalid, match=r'settings\.json is larger than 64 KiB'):
        load_settings(files.project, home=files.home)


def test_a_folder_in_place_of_the_settings_file_is_refused_without_leaking_a_descriptor(tmp_path: Path) -> None:
    files = Files(tmp_path)
    files.paths[PROJECT].mkdir(parents=True)
    before = psutil.Process().num_fds()

    for _ in range(20):
        with pytest.raises(SettingsInvalid, match=r'settings\.json is not a regular file'):
            load_settings(files.project, home=files.home)

    assert psutil.Process().num_fds() == before


def test_a_harness_with_the_name_of_the_invited_agents_is_refused(tmp_path: Path) -> None:
    home = tmp_path / 'home'
    write(home / '.verifold', {'harnesses': {'guest': {'command': ['guest-acp'], 'family': 'other'}}})

    with pytest.raises(SettingsInvalid, match=r'A harness cannot have the name `guest`.*Give the harness another name'):
        load_settings(tmp_path / 'project', home=home)
