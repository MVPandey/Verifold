import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pytest_mock import MockerFixture

from verifold.cli import main
from verifold.protocol import PERSON, AgentJoined, LabClosed, LabOpened, MapUpdated, NotesUpdated, Posted, Result
from verifold.store import RecordFile


def test_export_only_selected_lab(tmp_path: Path, capsys: pytest.CaptureFixture[str], mocker: MockerFixture) -> None:
    assert main(['-C', str(tmp_path), 'view']) == 1
    assert not (tmp_path / '.verifold').exists()
    now = datetime.now(UTC)
    record = tmp_path / '.verifold' / 'archive' / 'old-session.jsonl'
    with RecordFile(record) as log:
        log.append(
            LabOpened(seq=1, at=now, question='Can <script> run?'),
            AgentJoined(seq=2, at=now, agent='a', harness='a', model='x', family='a'),
            NotesUpdated(seq=3, at=now, agent='a', content='private note'),
            MapUpdated(seq=4, at=now, author='a', section='scope', content='A & B', rev=1),
            Posted(
                seq=5,
                at=now,
                title='Test',
                post=Result(id='p-5', thread='t-5', author='a', text='Long ' * 24 + 'conclusion', body='</pre>'),
            ),
            LabClosed(seq=6, at=now, by=PERSON, summary='Finished.'),
        )
    with RecordFile(tmp_path / '.verifold' / 'record.jsonl') as log:
        log.append(LabOpened(seq=1, at=now, question='Unrelated session'))
    launch = mocker.patch('verifold.cli_view.webbrowser.open')
    args = ['-C', str(tmp_path), 'view', '--run', 'old', '--json']
    assert main([*args, '--open']) == 0
    info = json.loads(capsys.readouterr().out)
    assert info['seq'] == 6
    path = Path(info['html_path'])
    launch.assert_called_once_with(path.as_uri())
    report = path.read_text()
    assert '&lt;script&gt;' in report
    assert '&lt;/pre&gt;' in report
    assert 'A &amp; B' in report
    assert 'conclusion' in report
    assert 'Finished.' in report
    assert 'Exported ' in report
    assert 'at seq 6' in report
    assert all(secret not in report for secret in ('private note', 'Unrelated session', '<script'))
    before = record.read_bytes()
    assert main([*args, '--out', str(record)]) == 1
    assert record.read_bytes() == before
    active = tmp_path / '.verifold' / 'record.jsonl'
    before = active.read_bytes()
    assert main([*args, '--out', str(active)]) == 1
    assert active.read_bytes() == before
    symlink = tmp_path / 'link.html'
    symlink.symlink_to(path)
    assert main([*args, '--out', str(symlink)]) == 1
    assert path.read_text() == report
