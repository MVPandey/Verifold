"""What the app shows of the files beside a lab's record: the person's settings files and the lab's norms files."""

from collections.abc import Mapping
from pathlib import Path

from verifold.protocol.app import NormsFile, NormsName, SettingsFileView, SettingsView
from verifold.protocol.settings import Settings, SettingsLevel
from verifold.runner.folders import LAB_FOLDER
from verifold.store.errors import NormsUnreadable
from verifold.store.norms_file import missing_lines, read_norms, revision
from verifold.store.settings_file import SettingsValues, read_settings_file, settings_of, settings_path


def shown(path: Path) -> str:
    """Return a path as people write it, with `~` for the home folder."""
    home = Path.home()
    return f'~/{path.relative_to(home)}' if path.is_relative_to(home) else str(path)


def settings_view(project: Path, lab: Settings | None) -> SettingsView:
    """
    Return the person's settings files for `project`, and `lab`, the settings that the folder's lab follows.

    Raises:
        SettingsInvalid: A file is not valid settings.

    """
    paths = {level: settings_path(level, project) for level in SettingsLevel}
    # Each file is read once, so that its values, its revision, and what it adds up to agree.
    read = {level: read_settings_file(path, level) for level, path in paths.items()}
    values = {level: data for level, (data, _) in read.items()}

    def view(level: SettingsLevel, adds_up: Mapping[SettingsLevel, SettingsValues]) -> SettingsFileView:
        data, version = read[level]
        total = settings_of(adds_up)
        return SettingsFileView(
            path=shown(paths[level]),
            values=data,
            revision=version,
            settings=total.lab_settings(),
            defaults=total.setup,
        )

    return SettingsView(
        all_projects=view(SettingsLevel.ALL, {SettingsLevel.ALL: values[SettingsLevel.ALL]}),
        project=view(SettingsLevel.PROJECT, values),
        lab=lab,
    )


def norms_file(project: Path, name: NormsName, saved: str | None = None) -> NormsFile:
    """
    Return one norms file of the lab in `project` as it is in the lab folder, or the default that a new lab gets.

    `saved` is the revision of the last text that the person saved from the app in this process, or `None`. A file
    that Verifold can't read shows its own error.
    """
    folder = project / LAB_FOLDER
    path = shown(folder / name)
    try:
        read = read_norms(folder, name)
    except NormsUnreadable as error:
        return NormsFile(name=name, path=path, error=str(error))
    now = revision(read.text)
    return NormsFile(
        name=name,
        path=path,
        text=read.text,
        saved=read.saved,
        revision=now,
        changed_at=read.changed_at,
        # Without a save from the page in this process, nothing says who wrote the file.
        changed_by=None if saved is None or not read.saved else 'page' if saved == now else 'outside',
        missing=missing_lines(name, read.text),
    )
