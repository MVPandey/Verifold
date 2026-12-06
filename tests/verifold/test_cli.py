import pytest

from verifold import DISTRIBUTION, __version__
from verifold.cli import main


def test_main_without_arguments_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(()) == 0
    captured = capsys.readouterr()
    assert 'usage: verifold' in captured.out
    assert captured.err == ''


def test_main_version_prints_package_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert DISTRIBUTION == 'verifold-ai'
    with pytest.raises(SystemExit) as exc_info:
        main(('--version',))
    assert exc_info.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_main_rejects_unknown_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(('--unknown-flag',))
    assert exc_info.value.code == 2
    assert 'unrecognized arguments' in capsys.readouterr().err
