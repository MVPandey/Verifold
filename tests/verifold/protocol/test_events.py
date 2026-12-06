import sys
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from verifold.protocol import (
    EVENT_ADAPTER,
    PERSON,
    RECORD_VERSION,
    AgentJoined,
    AgentLeft,
    Event,
    LabClosed,
    LabOpened,
    MapUpdated,
    Message,
    NotesUpdated,
    Plan,
    Posted,
    TaskClaimed,
)

START = datetime(2026, 12, 6, 20, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    'event',
    [
        LabOpened(
            seq=1,
            at=START,
            question='Find a sub-quadratic attention approximation that preserves recall.',
            lease_minutes=25,
            ends_at=START + timedelta(hours=2),
            budget_tokens=5_000_000,
            budget_dollars=25.0,
        ),
        AgentJoined(
            seq=2,
            at=START,
            agent='claude-1',
            harness='claude-code',
            model='opus',
            family='anthropic',
            starting_angle='Low-rank kernel approximation',
            is_steward=True,
        ),
        Posted(
            seq=3,
            at=START,
            title='Low-rank kernel front',
            post=Plan(id='p-3', thread='t-3', author='claude-1', text='Prototype random feature kernel'),
        ),
        TaskClaimed(seq=4, at=START, task='p-3', agent='claude-1'),
        MapUpdated(
            seq=5,
            at=START,
            author='claude-1',
            section='synthesis',
            content='Random features hold recall > 0.94 up to 8k tokens.',
            rev=1,
        ),
        NotesUpdated(seq=6, at=START, agent='claude-1', content='Next: test causal masking edge case.'),
        AgentLeft(seq=7, at=START, agent='claude-1', reason='Completed assigned front'),
        LabClosed(seq=8, at=START, by=PERSON, proposal='p-3', summary='Merged hybrid kernel + sparse top-k.'),
    ],
)
def test_all_event_variants_round_trip_json(event: Event) -> None:
    raw = event.model_dump_json(exclude_none=True)
    assert EVENT_ADAPTER.validate_json(raw) == event


def test_lab_opened_rejects_unsupported_version() -> None:
    with pytest.raises(ValidationError, match=f'Expected {RECORD_VERSION}'):
        EVENT_ADAPTER.validate_python(
            {
                'type': 'lab_opened',
                'seq': 1,
                'at': START.isoformat(),
                'version': 99,
                'question': 'Test question',
            }
        )


@pytest.mark.parametrize(
    'bad_event',
    [
        {
            'type': 'lab_opened',
            'seq': 0,
            'at': START.isoformat(),
            'question': 'Seq zero invalid',
        },
        {
            'type': 'lab_opened',
            'seq': 1,
            'at': '2026-12-06T20:00:00',
            'question': 'Naive timestamp rejected',
        },
        {
            'type': 'posted',
            'seq': 2,
            'at': START.isoformat(),
            'title': 'New thread cannot reply',
            'post': Message(id='p-2', thread='t-2', author='claude-1', reply_to='p-1', text='Bad').model_dump(),
        },
        {
            'type': 'agent_left',
            'seq': 3,
            'at': START.isoformat(),
            'agent': 'claude-1',
            'reason': 'Multi\nline',
        },
        {
            'type': 'lab_closed',
            'seq': 4,
            'at': START.isoformat(),
            'by': PERSON,
            'extra_field': True,
        },
    ],
)
def test_event_validation_rejects_invalid_inputs(bad_event: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        EVENT_ADAPTER.validate_python(bad_event)


def test_protocol_package_performs_no_io_imports() -> None:
    forbidden = {'fcntl', 'httpx', 'logging', 'socket', 'sqlite3', 'subprocess', 'uvicorn'}
    protocol_modules = [
        name for name in sys.modules if name == 'verifold.protocol' or name.startswith('verifold.protocol.')
    ]
    assert protocol_modules
    for mod_name in protocol_modules:
        module = sys.modules[mod_name]
        imported = {getattr(val, '__name__', '') for val in vars(module).values() if hasattr(val, '__spec__')}
        assert not (imported & forbidden), f'{mod_name} imported forbidden module: {imported & forbidden}'
