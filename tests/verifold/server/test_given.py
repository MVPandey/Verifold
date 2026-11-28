import asyncio
from datetime import timedelta

import pytest
from builders import START

from verifold.protocol.agents import GUEST, Agent, ModelSpec
from verifold.protocol.events import AgentJoined
from verifold.server.lab import Lab
from verifold.society.board import Board
from verifold.society.errors import RejectedEvent
from verifold.society.fold import apply, fold
from verifold.society.given import GIVEN_NAMES, PICTURES, name_for, picture_for
from verifold.store.record_file import RecordFile


def seat(number: int, label: str = 'Fake · small', harness: str = 'fake') -> Agent:
    """An agent of a seat with the label that Verifold built for it, as the app makes it."""
    return Agent(id=f'agent-{number}', name=label, harness=harness, model=ModelSpec(family='test'))


def names(board: Board) -> list[str]:
    return [entry.agent.name for entry in board.agents]


def new_lab(record_file: RecordFile) -> Lab:
    ticks = iter(range(10_000))
    return Lab.create(record_file, 'Does it hold?', clock=lambda: START + timedelta(seconds=next(ticks)))


async def given(
    lab: Lab, agent: Agent, *, coordinator: bool = False, desk: bool = False, on_call: bool = False
) -> AgentJoined:
    """Add an agent to the lab with a name and a picture from Verifold, as the app adds a seat."""
    return await lab.join(agent, coordinator=coordinator, desk=desk, on_call=on_call, give_name=True, give_picture=True)


async def test_each_agent_gets_a_name_and_a_picture_when_it_joins_and_a_replay_of_the_record_gives_the_same(
    record_file: RecordFile,
) -> None:
    lab = new_lab(record_file)
    await given(lab, seat(1), coordinator=True)
    await given(lab, seat(2, 'Fake · small 2'))
    await given(lab, seat(3, 'Fake · large'), desk=True)
    await given(lab, seat(4, 'Fake · large 2'), on_call=True)
    board = lab.board

    # The coordinator, the desk, and an on-call seat get names in the order of the list, like every seat.
    assert names(board) == list(GIVEN_NAMES[:4])
    assert [entry.agent.given_picture for entry in board.agents] == list(PICTURES[:4])
    assert [board.label(entry.agent.id) for entry in board.agents] == [
        'Fake · small',
        'Fake · small 2',
        'Fake · large',
        'Fake · large 2',
    ]
    assert (board.coordinator, board.desk, board.on_call('agent-4')) == ('agent-1', 'agent-3', True)
    # The record keeps the seat's label, and beside it the name and the picture that Verifold gave. No agent chose
    # either: the record holds no profile.
    events = record_file.read()
    joins = [event for event in events if isinstance(event, AgentJoined)]
    assert [(event.agent.name, event.agent.given_name) for event in joins[:2]] == [
        ('Fake · small', 'Alder'),
        ('Fake · small 2', 'Birch'),
    ]
    assert (board.profiles, board.chosen_name('agent-1'), board.picture('agent-1')) == ((), '', None)
    assert Lab.load(record_file).board == board
    # Each name and picture comes out again from the part of the record before its agent.
    for event in joins:
        bare = event.agent.model_copy(update={'given_name': None, 'given_picture': None})
        trial = apply(fold(e for e in events if e.seq < event.seq), event.model_copy(update={'agent': bare}))
        assert (name_for(trial, bare.id), picture_for(trial, bare.id)) == (
            event.agent.given_name,
            event.agent.given_picture,
        )


async def test_a_lab_with_more_agents_than_names_gives_the_rest_no_name_and_still_a_picture_of_their_own(
    record_file: RecordFile,
) -> None:
    lab = new_lab(record_file)
    for number in range(1, len(GIVEN_NAMES) + 3):
        await given(lab, seat(number, f'Fake · small {number}'))
    board = lab.board

    assert names(board) == [*GIVEN_NAMES, 'Fake · small 49', 'Fake · small 50']
    assert [entry.agent.given_name for entry in board.agents[-2:]] == [None, None]
    assert len({entry.agent.given_picture for entry in board.agents}) == len(board.agents)


async def test_an_invited_agent_keeps_the_persons_name_and_the_next_seat_skips_that_name_and_its_look_alikes(
    record_file: RecordFile,
) -> None:
    lab = new_lab(record_file)
    await lab.join(seat(1, 'Alder', GUEST), give_picture=True)
    await lab.join(seat(2, 'B1rch', GUEST), give_picture=True)
    await given(lab, seat(3))
    # An invited agent that the person named nothing gets a name from the list, and its seat keeps "Agent 4".
    await given(lab, seat(4, 'Agent 4', GUEST))
    board = lab.board

    assert names(board) == ['Alder', 'B1rch', 'Cedar', 'Elm']
    assert [entry.agent.given_name for entry in board.agents] == [None, None, 'Cedar', 'Elm']
    assert [entry.agent.given_picture for entry in board.agents] == list(PICTURES[:4])
    assert board.label('agent-4') == 'Agent 4'


async def test_two_agents_that_join_at_once_get_two_names(record_file: RecordFile) -> None:
    lab = new_lab(record_file)
    await asyncio.gather(given(lab, seat(1)), given(lab, seat(2, 'Fake · small 2')))

    assert sorted(names(lab.board)) == ['Alder', 'Birch']


async def test_a_name_that_an_agent_held_is_never_given_again_after_it_chose_another_or_left(
    record_file: RecordFile,
) -> None:
    lab = new_lab(record_file)
    await given(lab, seat(1))
    await given(lab, seat(2, 'Fake · small 2'))
    # Agent 2 chooses the name that the list gives next, and agent 1 chooses another name and then leaves.
    await lab.set_profile('agent-2', name='Cedar')
    await lab.set_profile('agent-1', name='Tessel')
    await lab.leave('agent-1', 'agent-1')
    await given(lab, seat(3, 'Fake · small 3'))

    assert names(lab.board) == ['Tessel', 'Cedar', 'Elm']
    with pytest.raises(RejectedEvent, match='reads as Alder'):
        await lab.set_profile('agent-3', name='Alder')
    with pytest.raises(RejectedEvent, match='reads as Birch'):
        await lab.set_profile('agent-3', name='birch')


async def test_an_agent_that_names_itself_with_its_given_name_records_nothing_and_the_given_name_counts_for_no_choice(
    record_file: RecordFile,
) -> None:
    lab = new_lab(record_file)
    await given(lab, seat(1))
    seq = lab.board.seq
    await lab.set_profile('agent-1', name='Alder')
    unchanged = lab.board.seq
    for name in ('Tessel', 'Mar', 'Wen', 'Ode', 'Ivo'):
        await lab.set_profile('agent-1', name=name)

    assert unchanged == seq
    with pytest.raises(RejectedEvent, match=r'you chose 5\. Your name stays Ivo\.'):
        await lab.set_profile('agent-1', name='Ula')
    # Its given name is its own: choosing it again counts as a choice too, and the limit refuses it now.
    with pytest.raises(RejectedEvent, match='you chose 5'):
        await lab.set_profile('agent-1', name='Alder')
