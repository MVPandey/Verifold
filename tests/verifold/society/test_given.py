from itertools import pairwise, product
from typing import get_args

import pytest
from builders import START, RecordBuilder

from verifold.protocol.agents import Agent, Color, ModelSpec, Picture, Shape, Symbol
from verifold.protocol.events import AgentJoined
from verifold.protocol.posts import Ask, Message
from verifold.society.attention import news, wakes
from verifold.society.board import Board
from verifold.society.errors import RejectedEvent
from verifold.society.fold import apply
from verifold.society.given import GIVEN_NAMES, PICTURES, name_for, picture_for
from verifold.society.identity import byline
from verifold.society.names import check_name, refusal
from verifold.society.views import brief, profile_result

PICTURE = Picture(shape='hex', color='#f08c3a', symbol='orbit')


def name_of(board: Board, agent_id: str) -> str:
    entry = board.agent(agent_id)
    assert entry is not None
    return entry.agent.name


def gives(record: RecordBuilder, agent_id: str, name: str | None = None) -> RecordBuilder:
    """Add an agent with the name and the picture that Verifold gives it, from the board with the agent on it."""
    board = record.copy().join(agent_id, name=name).board()
    return record.join(
        agent_id, name=name, given_name=name_for(board, agent_id), given_picture=picture_for(board, agent_id)
    )


def catalog_seats() -> RecordBuilder:
    """A seat of each harness of the catalog, with models of today."""
    record = RecordBuilder().join('agent-1', name='Claude Code · Fable 5.2', harness='claude-code')
    record.join('agent-2', name='Codex · gpt-6.2-sol', harness='codex', family='openai')
    return record.join('agent-3', name='Codex · gpt-6.2-astra 2', harness='codex', family='openai')


def test_every_name_of_the_list_is_one_that_an_agent_could_choose_and_reads_as_no_other_name_of_the_list() -> None:
    record = catalog_seats().desk('desk-1').coordinator('agent-1')
    for number, name in enumerate(GIVEN_NAMES, start=4):
        record.join(f'agent-{number}', given_name=name)
    board = record.board()

    # Each name passes every check of a chosen name beside the other names of the list, the catalog's harnesses and
    # models, the desk, and the coordinator.
    assert [refusal(board, f'agent-{number}', name) for number, name in enumerate(GIVEN_NAMES, start=4)] == [
        None
    ] * len(GIVEN_NAMES)
    assert len(set(GIVEN_NAMES)) == len(GIVEN_NAMES) == 48
    # A name is a short word of letters, and the first twenty begin with twenty different letters.
    assert all(name.isalpha() and name[0].isupper() and 3 <= len(name) <= 9 for name in GIVEN_NAMES)
    assert all(len(name) <= 7 for name in GIVEN_NAMES[:20])
    assert len({name[0] for name in GIVEN_NAMES[:20]}) == 20


def test_verifold_gives_the_names_in_the_order_of_the_list_and_a_replay_gives_the_same_names() -> None:
    record = RecordBuilder()
    for number in range(1, 6):
        gives(record, f'agent-{number}')
    board = record.board()

    assert [entry.agent.name for entry in board.agents] == list(GIVEN_NAMES[:5])
    # The names depend only on the record before each agent, so each one comes out again from that part.
    for entry in board.agents:
        before = RecordBuilder(events=[event for event in record.events if event.seq < entry.seq])
        trial = apply(
            before.board(), entry.model_copy(update={'agent': entry.agent.model_copy(update={'given_name': None})})
        )
        assert name_for(trial, entry.agent.id) == entry.agent.given_name


@pytest.mark.parametrize(
    ('held', 'skipped'),
    [
        # The person's name for an invited agent, and a look-alike of it.
        (RecordBuilder().join('agent-1', name='Alder', harness='guest'), 'Alder'),
        (RecordBuilder().join('agent-1', name='A1der', harness='guest'), 'Alder'),
        (RecordBuilder().join('agent-1', name='Alder 2', harness='guest'), 'Alder'),
        # A name that another agent chose, and one that it held and gave up.
        (RecordBuilder().join('agent-1').profile('agent-1', name='Alder'), 'Alder'),
        (RecordBuilder().join('agent-1').profile('agent-1', name='Alder').profile('agent-1', name='Tessel'), 'Alder'),
        # A word of another seat's model.
        (RecordBuilder().join('agent-1', name='Fake · Alder 2'), 'Alder'),
    ],
)
def test_verifold_skips_a_name_that_reads_as_a_name_that_an_agent_has_or_had_or_as_a_model(
    held: RecordBuilder, skipped: str
) -> None:
    board = gives(held, 'agent-2').board()

    assert (skipped, name_of(board, 'agent-2')) == (GIVEN_NAMES[0], GIVEN_NAMES[1])


def test_verifold_skips_a_name_that_is_a_word_of_the_model_of_the_agent_that_joins() -> None:
    board = gives(RecordBuilder(), 'agent-1', name='Fake · Alder').board()

    assert (name_of(board, 'agent-1'), board.label('agent-1')) == ('Birch', 'Fake · Alder')


def test_an_agent_that_chooses_the_name_that_the_list_gives_next_keeps_it_and_the_next_agent_gets_the_one_after() -> (
    None
):
    record = gives(RecordBuilder(), 'agent-1')
    gives(record, 'agent-2').profile('agent-2', name='Cedar')
    board = gives(record, 'agent-3').board()

    assert [name_of(board, agent) for agent in ('agent-1', 'agent-2', 'agent-3')] == ['Alder', 'Cedar', 'Elm']
    # The given name stays the agent's own, so no other agent chooses it.
    with pytest.raises(RejectedEvent, match='Birch reads as Birch'):
        check_name(board, 'agent-3', 'Birch')
    with pytest.raises(RejectedEvent, match='reads as Birch'):
        check_name(board, 'agent-3', 'B1rch')


def test_no_name_is_given_when_every_name_of_the_list_is_held_and_the_seats_label_is_the_name() -> None:
    record = RecordBuilder()
    for number, name in enumerate(GIVEN_NAMES, start=1):
        record.join(f'agent-{number}', given_name=name)
    board = gives(record, 'agent-49', name='Fake · small').board()

    assert (name_of(board, 'agent-49'), board.agent('agent-49') is not None) == ('Fake · small', True)
    assert name_for(board, 'agent-49') is None
    # An agent that left keeps its name, so the list is no freer after it.
    assert name_for(record.leave('agent-1').copy().join('agent-50').board(), 'agent-50') is None


def test_a_name_that_an_agent_that_left_held_is_never_given_again() -> None:
    record = gives(gives(RecordBuilder(), 'agent-1'), 'agent-2').leave('agent-1')
    board = gives(record, 'agent-3').board()

    assert [name_of(board, agent) for agent in ('agent-1', 'agent-2', 'agent-3')] == ['Alder', 'Birch', 'Cedar']


def test_the_desk_and_the_coordinator_get_names_from_the_list_like_every_seat() -> None:
    record = gives(RecordBuilder(), 'agent-1').coordinator('agent-1')
    board = record.desk('agent-2', given_name=name_for(record.copy().join('agent-2').board(), 'agent-2')).board()

    assert [name_of(board, agent) for agent in ('agent-1', 'agent-2')] == ['Alder', 'Birch']
    assert (board.coordinator, board.desk) == ('agent-1', 'agent-2')


def test_a_given_name_is_the_agents_name_on_the_board_and_the_seats_label_stays_a_fact() -> None:
    record = RecordBuilder().join('agent-1', name='Codex · gpt-6.2-sol', given_name='Alder', given_picture=PICTURE)
    record.thread('t-1', opened_by='agent-1').post(Message(id='p-1', thread='t-1', author='agent-1', text='Holds.'))
    board = record.board()
    entry = board.posts[-1]

    assert (name_of(board, 'agent-1'), board.label('agent-1')) == ('Alder', 'Codex · gpt-6.2-sol')
    assert (board.chosen_name('agent-1'), board.given_name('agent-1')) == ('', 'Alder')
    assert (board.picture('agent-1'), board.shown_picture('agent-1')) == (None, PICTURE)
    assert ('agent-1', 'Alder') in board.names()
    assert board.own_names() == (('agent-1', 'Alder'),)
    line = byline(board, entry)
    assert line is not None
    assert (line.name, line.seat) == ('Alder', 'Codex · gpt-6.2-sol')
    assert profile_result(board, 'agent-1').picture == PICTURE
    # The harness's report of its model changes the seat's label and leaves the name.
    named = record.copy().named('agent-1', 'Codex · gpt-6.2-sol-max').board()
    assert (name_of(named, 'agent-1'), named.label('agent-1')) == ('Alder', 'Codex · gpt-6.2-sol-max')


def test_a_chosen_name_and_picture_show_in_place_of_the_given_ones_and_a_take_back_brings_the_given_ones_back() -> None:
    record = RecordBuilder().join('agent-1', given_name='Alder', given_picture=PICTURE).join('agent-2')
    chosen = Picture(shape='circle', color='#3d9be9', symbol='dots')
    record.profile('agent-1', name='Tessel', picture=chosen)
    board = record.board()

    assert (name_of(board, 'agent-1'), board.shown_picture('agent-1')) == ('Tessel', chosen)
    agent = brief(board, 'agent-2', news(board, 'agent-2', 0)).agents[0]
    assert (agent.name, agent.former_names) == ('Tessel', ('Alder',))
    # The given name counts for none of the five choices.
    for name in ('Mar', 'Wen', 'Ode', 'Ivo'):
        record.profile('agent-1', name=name)
    with pytest.raises(RejectedEvent, match=r'you chose 5\. Your name stays Ivo\.'):
        check_name(record.board(), 'agent-1', 'Ula')
    back = record.profile('agent-1', name='').profile('agent-1', by='person', no_picture=True).board()
    assert (name_of(back, 'agent-1'), back.shown_picture('agent-1')) == ('Alder', PICTURE)


def test_a_given_name_reaches_its_agent_after_an_at_sign_also_after_the_agent_chose_another() -> None:
    record = RecordBuilder().join('agent-1', given_name='Oak').join('agent-2').thread('t-1', opened_by='agent-2')
    record.on_call('agent-1')
    record.post(Ask(id='p-2', thread='t-1', author='agent-2', text='@Oak, does it hold?'))
    record.post(Ask(id='p-3', thread='t-1', author='agent-2', text='An oak grows slowly. Oaks too.'))
    board = record.board()

    assert [wakes(board, 'agent-1', entry) for entry in board.posts] == [True, False]
    renamed = record.profile('agent-1', name='Tessel').post(
        Ask(id='p-4', thread='t-1', author='agent-2', text='@Oak, the old name still reaches you.')
    )
    later = renamed.board()
    assert wakes(later, 'agent-1', later.posts[-1])
    # The rename is news for the other agent once, from the given name.
    lines = news(later, 'agent-2', board.seq).renamed
    assert [(line.name, line.was) for line in lines] == [('Tessel', 'Oak')]


def test_a_record_from_before_given_names_loads_and_shows_the_seats_label_and_no_picture() -> None:
    old = AgentJoined.model_validate_json(
        '{"seq": 2, "at": "2026-11-06T12:01:00Z", "type": "agent_joined", "agent": {"id": "agent-1", '
        '"name": "Codex · gpt-6.1-sol", "harness": "codex", "model": {"family": "openai"}}}'
    )
    board = apply(RecordBuilder().board(), old)

    assert (name_of(board, 'agent-1'), board.given_name('agent-1'), board.shown_picture('agent-1')) == (
        'Codex · gpt-6.1-sol',
        '',
        None,
    )
    # An agent without them writes neither field, so its event is as long as before.
    agent = Agent(id='agent-1', name='Codex · gpt-6.1-sol', harness='codex', model=ModelSpec(family='openai'))
    assert ('given_name' not in agent.model_dump_json(), 'given_picture' not in agent.model_dump_json()) == (True, True)


def test_the_record_refuses_a_given_name_that_another_agent_has_or_had() -> None:
    record = RecordBuilder().join('agent-1', given_name='Alder')
    clash = AgentJoined(
        seq=3,
        at=START,
        agent=Agent(id='agent-2', name='Fake', harness='fake', model=ModelSpec(family='x'), given_name='alder'),
    )

    with pytest.raises(RejectedEvent, match=r'Another agent has or had the name alder\.'):
        apply(record.board(), clash)


def test_the_pictures_turn_through_the_shapes_colors_and_symbols_and_hold_every_picture_once() -> None:
    every = {
        Picture(shape=shape, color=color, symbol=symbol)
        for shape, color, symbol in product(
            get_args(Shape.__value__), get_args(Color.__value__), get_args(Symbol.__value__)
        )
    }

    assert (len(PICTURES), set(PICTURES)) == (len(every), every)
    turn = PICTURES[:120]
    assert all(
        one.shape != two.shape and one.color != two.color and one.symbol != two.symbol for one, two in pairwise(turn)
    )
    # The first six pictures differ in every part, so a small lab never shows two alike.
    assert len({picture.shape for picture in PICTURES[:6]}) == len({picture.color for picture in PICTURES[:6]}) == 6


def test_verifold_gives_a_picture_that_no_other_agent_shows() -> None:
    record = (
        RecordBuilder()
        .join('agent-1', given_picture=PICTURES[1])
        .join('agent-2')
        .profile('agent-2', picture=PICTURES[0])
    )
    record.join('agent-3', given_picture=PICTURES[2]).leave('agent-3')

    assert picture_for(record.copy().join('agent-4').board(), 'agent-4') == PICTURES[3]
    # A picture that an agent replaced with its own is free again.
    freed = record.copy().profile('agent-1', picture=PICTURE).join('agent-4').board()
    assert picture_for(freed, 'agent-4') == PICTURES[1]


def test_when_every_picture_shows_verifold_gives_the_picture_of_the_agents_place() -> None:
    record = RecordBuilder()
    for number, picture in enumerate(PICTURES, start=1):
        record.join(f'agent-{number}', given_picture=picture)
    board = record.join('agent-481').board()

    assert picture_for(board, 'agent-481') == PICTURES[480 % len(PICTURES)]
