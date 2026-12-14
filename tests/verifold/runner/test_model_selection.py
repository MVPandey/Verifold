import sys
from pathlib import Path

import pytest

from verifold.harnesses import HarnessSpec
from verifold.protocol import AgentLeft, TurnStarted
from verifold.runner import GitWorkspace, LabRunConfig, LabSupervisor, SeatAssignment
from verifold.store import RecordFile, read_events

FAKE = Path(__file__).resolve().parents[2] / 'fakes' / 'fake_acp_agent.py'


@pytest.mark.parametrize(
    ('flag', 'model', 'failure'),
    [
        ('--no-selector', 'opus', 'no ACP model selector'),
        ('--ignore-model', 'opus', 'did not confirm'),
        ('--record-model', 'missing', 'rejected model'),
        ('--no-selector', 'default', None),
        ('--ignore-model', 'base', None),
    ],
)
async def test_worker_only_prompts_confirmed_or_default_model(
    tmp_path: Path, flag: str, model: str, failure: str | None
) -> None:
    workspace = await GitWorkspace.open_or_init(tmp_path)
    harness = HarnessSpec(
        name='fake',
        title='Fake',
        executable=sys.executable,
        command=(sys.executable, str(FAKE), '--record-model', flag),
        family='test',
    )
    seat = SeatAssignment(seat='fake-1', harness=harness, model=model)
    path = workspace.lab_dir / 'record.jsonl'
    with RecordFile(path) as record:
        lab = LabSupervisor(workspace=workspace, record=record, seats=(seat,))
        await lab.run(LabRunConfig(question='Inspect the project', stop_when_idle=True))
    events = read_events(path)
    selected = workspace.lab_dir / 'seats' / seat.seat / 'selected-model'
    if failure is None:
        assert selected.read_text() == 'base'
    else:
        assert not selected.exists()
        assert not any(isinstance(e, TurnStarted) for e in events)
        assert any(isinstance(e, AgentLeft) and failure in e.reason and model in e.reason for e in events)
