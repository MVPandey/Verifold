import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pytest_mock import MockerFixture

from verifold.cli import main
from verifold.protocol import (
    PERSON,
    AgentJoined,
    AgentLeft,
    Ask,
    Check,
    LabClosed,
    LabOpened,
    MapUpdated,
    Message,
    NotesUpdated,
    Posted,
    Result,
    Task,
    TaskClaimed,
    TurnStarted,
)
from verifold.server import ControlClient, ServerError, WaitResponse
from verifold.society import fold, milestone_since
from verifold.store import RecordFile, ServerInfo, read_events


def test_new_host_recovers_evidence_and_cursor(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    now = datetime.now(UTC)
    deadline = now + timedelta(hours=1)
    log = tmp_path / '.verifold' / 'record.jsonl'
    with RecordFile(log) as record:
        record.append(
            LabOpened(seq=1, at=now, question='Why?', deliverable='A result', ends_at=deadline, budget_dollars=4),
            AgentJoined(seq=2, at=now, agent='a', harness='cli', model='actual', family='family'),
            NotesUpdated(seq=3, at=now, agent='a', content='private scratchpad'),
            Posted(
                seq=4,
                at=now,
                title='Method',
                post=Result(
                    id='p-4',
                    thread='t-4',
                    author='a',
                    text='A small effect',
                    body='long body',
                    commit='f' * 40,
                    files=('analysis.py',),
                ),
            ),
            Posted(
                seq=5, at=now, post=Ask(id='p-5', thread='t-4', author='a', text='Buy more time?', body='long body')
            ),
            MapUpdated(seq=6, at=now, author=PERSON, section='context', content='CPU only', rev=1),
            Posted(seq=7, at=now, post=Task(id='p-7', thread='t-4', author='a', text='Test it')),
            TaskClaimed(seq=8, at=now, agent='a', task='p-7'),
            TurnStarted(seq=9, at=now, agent='a'),
        )
        for i in range(10, 24):
            record.append(Posted(seq=i, at=now, post=Message(id=f'p-{i}', thread='t-4', author='a', text='working')))
    args = ['-C', str(tmp_path), 'status', '--handoff']
    assert main(args) == 0
    out = capsys.readouterr().out
    assert 'private scratchpad' not in out
    assert 'long body' not in out
    snap = json.loads(out)
    assert snap['seq'] == 23
    assert snap['stop_reason'] == 'daemon_stopped'
    assert snap['seats'][0]['active'] is False
    assert snap['seats'][0]['in_turn'] is False
    assert snap['seats'][0]['model'] == 'actual'
    assert snap['budget_dollars'] == 4
    assert datetime.fromisoformat(snap['ends_at']) == deadline
    assert snap['tasks'][0]['holder'] == 'a'
    assert snap['sections'][0]['content'] == 'CPU only'
    assert snap['unanswered_asks'][0]['id'] == 'p-5'
    assert snap['omitted_posts'] > 0
    assert snap['posts'][0]['has_body'] is True
    assert snap['posts'][0]['post']['commit'] == 'f' * 40
    assert snap['posts'][0]['post']['files'] == ['analysis.py']
    with RecordFile(log) as record:
        record.append(
            Posted(seq=24, at=now, post=Message(id='p-24', thread='t-4', author=PERSON, text='No', reply_to='p-5')),
            Posted(
                seq=25,
                at=now,
                post=Check(
                    id='p-25', thread='t-4', author='b', text='Fails', reply_to='p-4', method='rerun', outcome='fails'
                ),
            ),
            AgentLeft(seq=26, at=now, agent='a', reason='Disconnected'),
        )
    assert main([*args, '--since', '23']) == 0
    delta = json.loads(capsys.readouterr().out)
    assert [event['seq'] for event in delta['posts']] == [24, 25]
    assert delta['posts'][1]['post']['outcome'] == 'fails'
    assert delta['standing_changes'] == {'p-4': 'disputed'}
    assert main(['-C', str(tmp_path), 'thread', 't-4', '--full']) == 0
    assert 'rerun=fails' in capsys.readouterr().out
    assert delta['unanswered_asks'] == []
    assert delta['sections'] == []
    assert delta['seats'][0]['left_reason'] == 'Disconnected'
    assert delta['stop_reason'] == 'all_seats_left'
    assert main([*args, '--since', '27', '--wait']) == 1
    assert 'cursor' in capsys.readouterr().err
    assert main([*args, '--since', '0']) == 0
    assert json.loads(capsys.readouterr().out)['posts'][0]['standing'] == 'disputed'
    board = fold(read_events(log))
    assert milestone_since(board, 25, 'progress') == 'progress'
    assert milestone_since(board, 26, 'progress') is None


def test_archived_handoff_never_wakes_active_session(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    now = datetime.now(UTC)
    with RecordFile(tmp_path / '.verifold' / 'archive' / 'previous-lab.jsonl') as record:
        record.append(
            LabOpened(seq=1, at=now, question='Previous question'),
            LabClosed(seq=2, at=now, by=PERSON, summary='Negative result'),
        )
    assert main(['-C', str(tmp_path), 'status', '--handoff', '--run', 'previous', '--wait']) == 0
    snapshot = json.loads(capsys.readouterr().out)
    assert snapshot['closed_summary'] == 'Negative result'
    assert snapshot['state'] == 'closed'
    assert 'daemon_pid' not in snapshot


def test_first_contact_keeps_prior_decisions_and_withdrawing_a_check_revises_older_claim(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    now = datetime.now(UTC)
    log = tmp_path / '.verifold' / 'record.jsonl'
    messages = [
        Message(id='p-4', thread='t-4', author=PERSON, text='Use only the saved data'),
        Result(id='p-5', thread='t-4', author='a', text='First estimate'),
        Check(id='p-6', thread='t-4', author='b', text='Confirmed', reply_to='p-5', method='rerun', outcome='holds'),
        Result(id='p-7', thread='t-4', author='a', text='New estimate'),
        Check(id='p-8', thread='t-4', author='b', text='Failed', reply_to='p-7', method='rerun', outcome='fails'),
        *(Message(id=f'p-{i}', thread='t-4', author='b', text='Update') for i in range(9, 29)),
        Message(id='p-29', thread='t-4', author=PERSON, text='Skip the paper'),
    ]
    with RecordFile(log) as record:
        record.append(
            LabOpened(seq=1, at=now, question='Why?'),
            AgentJoined(seq=2, at=now, agent='a', harness='cli', model='x', family='x', starting_angle='Hypothesis'),
            AgentJoined(seq=3, at=now, agent='b', harness='cli', model='y', family='y'),
            *(Posted(seq=i, at=now, post=post, title='Data' if i == 4 else None) for i, post in enumerate(messages, 4)),
        )
    args = ['-C', str(tmp_path), 'status', '--handoff']
    assert main(args) == 0
    snapshot = json.loads(capsys.readouterr().out)
    assert 'plan' not in snapshot['seats'][0]
    selected = {e['post']['id']: e['standing'] for e in snapshot['posts']}
    assert {'p-4', 'p-29', 'p-6', 'p-8'} <= selected.keys()
    assert selected['p-5'] == 'upheld'
    assert selected['p-7'] == 'disputed'
    with RecordFile(log) as record:
        record.append(
            Posted(
                seq=30,
                at=now,
                post=Message(
                    id='p-30', thread='t-4', author='b', text='Retracting rerun', reply_to='p-6', concede=True
                ),
            )
        )
    assert main([*args, '--since', '29']) == 0
    delta = json.loads(capsys.readouterr().out)
    assert delta['standing_changes'] == {'p-5': 'open', 'p-6': 'conceded'}
    assert [item['seq'] for item in delta['posts']] == [30]
    assert milestone_since(fold(read_events(log)), 29, 'progress') == 'progress'


def test_host_discards_idle_when_work_resumes_before_the_reread(
    tmp_path: Path, mocker: MockerFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    now = datetime.now(UTC)
    log = tmp_path / '.verifold' / 'record.jsonl'
    with RecordFile(log) as record:
        record.append(
            LabOpened(seq=1, at=now, question='Why?'),
            AgentJoined(seq=2, at=now, agent='a', harness='cli', model='actual', family='family'),
        )
    live = ServerInfo(pid=1234, started=1.0, port=4321, control_token='a' * 20)
    mocker.patch('verifold.cli.running_server', return_value=live)
    mocker.patch.object(ControlClient, 'wait', return_value=WaitResponse(woke_on='idle', seq=2, state='open'))
    args = ['-C', str(tmp_path), 'status', '--handoff', '--wait', '--until', 'progress', '--since', '2']
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)['woke_on'] == 'idle'
    with RecordFile(log) as record:
        record.append(TurnStarted(seq=3, at=now, agent='a'))
    assert main(args) == 0
    current = json.loads(capsys.readouterr().out)
    assert current['woke_on'] == 'timeout'
    assert current['seats'][0]['in_turn']


def test_disconnect_only_falls_back_to_disk_when_the_daemon_has_gone(
    tmp_path: Path, mocker: MockerFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    now = datetime.now(UTC)
    with RecordFile(tmp_path / '.verifold' / 'record.jsonl') as record:
        record.append(LabOpened(seq=1, at=now, question='Why?', ends_at=now))
    live = ServerInfo(pid=1234, started=1.0, port=4321, control_token='a' * 20)
    lookup = mocker.patch('verifold.cli.running_server', return_value=live)
    mocker.patch.object(ControlClient, 'wait', side_effect=ServerError('Cannot reach daemon'))
    args = ['-C', str(tmp_path), 'status', '--handoff', '--wait']
    assert main(args) == 1
    assert 'Cannot reach daemon' in capsys.readouterr().err
    lookup.side_effect = [live, None]
    assert main(args) == 0
    handoff = json.loads(capsys.readouterr().out)
    assert handoff['stop_reason'] == 'time_limit_reached'
    assert handoff['woke_on'] == 'stopped'
    assert 'daemon_pid' not in handoff
