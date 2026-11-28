from collections.abc import AsyncIterator
from decimal import Decimal
from pathlib import Path

import pytest
from builders import START, RecordBuilder
from conftest import agent
from mcp import Client

from verifold.protocol.ids import PERSON
from verifold.protocol.join import MeasureRequest, PostRequest
from verifold.protocol.measures import Milestones
from verifold.protocol.posts import Answer, Dashboard, FileEvidence, HeadlineNumber, Measure, Objection
from verifold.server.conversation import conversation_view
from verifold.server.errors import EvidenceRejected
from verifold.server.join import join_server
from verifold.server.lab import Lab
from verifold.server.measures import dashboard_meta, headline_view, measure_labels
from verifold.server.member import Member
from verifold.society.errors import RejectedEvent
from verifold.society.measures import headline_label
from verifold.society.steering import moves
from verifold.store.record_file import RecordFile

PAGE = b'<!doctype html><title>Account</title><b>382.24</b>'


async def pin(paths: tuple[str, ...]) -> tuple[FileEvidence, ...]:
    return tuple(FileEvidence(path=path.removeprefix('./'), commit='a' * 40) for path in paths)


def seat(lab: Lab, agent_id: str, data: bytes = PAGE, read: list[FileEvidence] | None = None) -> Member:
    async def pages(page: FileEvidence) -> bytes:
        if read is not None:
            read.append(page)
        return data

    return Member(lab, agent_id, pin=pin, pages=pages)


@pytest.fixture
async def asked(tmp_path: Path) -> AsyncIterator[Lab]:
    """A lab whose question's thread is t-1, with `ada` and `bo`, and thread t-2 that ada opened with post p-2."""
    with RecordFile(tmp_path / 'asked.jsonl') as record_file:
        yield await _asked(record_file)


async def _asked(record_file: RecordFile) -> Lab:
    lab = Lab.create(record_file, 'Does it hold?')
    await lab.open_question_thread()
    for name in ('ada', 'bo'):
        await lab.join(agent(name))
    await lab.post(PostRequest(kind='result', text='Beats random.', new_thread='Does it beat random?'), 'ada')
    return lab


def request(**fields: object) -> MeasureRequest:
    given = {'label': 'Account value', 'value': '382.24', 'unit': 'USD', 'script': './value.py', 'output': 'value.out'}
    return MeasureRequest.model_validate(given | fields)


async def test_a_measure_goes_in_the_questions_thread_or_its_own_and_holds_for_the_time_of_its_post(
    asked: Lab, lab: Lab
) -> None:
    posted = await seat(asked, 'ada').measure(request())
    other = await seat(asked, 'bo').measure(request(thread='t-2', value='-0.5', unit='', label='Drawdown'))

    measured = posted.post
    assert isinstance(measured, Measure)
    assert (measured.thread, measured.text, measured.script, measured.as_of) == (
        't-1',
        'Account value: 382.24 USD',
        'value.py',
        posted.at,
    )
    assert (other.post.thread, other.post.text) == ('t-2', 'Drawdown: -0.5')
    assert measure_labels(asked.board) == ('Account value', 'Drawdown')
    with pytest.raises(EvidenceRejected, match='name one file'):
        await seat(asked, 'ada').measure(request(script='value.out'))
    # A lab from before the question had a thread takes a measure in the thread that it names.
    with pytest.raises(RejectedEvent, match='names its thread in `thread`'):
        await seat(lab, 'ada').measure(request())


async def test_the_desk_reports_no_measure_and_offers_no_dashboard_before_its_folder_gets_a_commit(lab: Lab) -> None:
    await lab.join(agent('dee'), desk=True)
    pinned: list[tuple[str, ...]] = []

    async def pins(paths: tuple[str, ...]) -> tuple[FileEvidence, ...]:
        pinned.append(paths)
        return await pin(paths)

    desk = Member(lab, 'dee', pin=pins)
    with pytest.raises(RejectedEvent, match='no measure from it'):
        await desk.measure(request(thread='t-1'))
    with pytest.raises(RejectedEvent, match='no dashboard from it'):
        await desk.dashboard('board.html', 'The account.')
    assert pinned == []


async def test_each_version_of_the_dashboard_is_a_post_in_one_thread_and_the_newest_stands(lab: Lab) -> None:
    read: list[FileEvidence] = []
    first = await seat(lab, 'ada', read=read).dashboard('./board.html', 'The account today.')
    # The page is ada's until its lease ends or ada gives it up.
    await lab.post(PostRequest(kind='ruled_out', text='Bo keeps it now.', reply_to=first.post.id, thread='t-2'), 'ada')
    second = await seat(lab, 'bo', data=PAGE * 2).dashboard('mine.html', 'With the orders.', builds_on=('p-1',))

    page = first.post
    assert isinstance(page, Dashboard)
    assert [item.path for item in read] == ['board.html']
    opened = lab.board.thread('t-2')
    assert opened is not None
    assert (page.thread, page.size, opened.thread.title) == ('t-2', len(PAGE), 'Dashboard')
    assert (second.post.thread, second.post.builds_on) == ('t-2', ('p-1',))
    meta = dashboard_meta(lab.board)
    assert meta is not None
    assert (meta.post, meta.by, meta.path, meta.size, meta.versions) == (
        second.post.id,
        'bo',
        'mine.html',
        2 * len(PAGE),
        2,
    )
    with pytest.raises(EvidenceRejected, match='cannot pin files'):
        await Member(lab, 'ada', pin=pin).dashboard('board.html', 'No reader.')


async def test_another_agents_version_of_the_dashboard_is_refused_while_its_holders_lease_stands(lab: Lab) -> None:
    pinned: list[tuple[str, ...]] = []

    async def pins(paths: tuple[str, ...]) -> tuple[FileEvidence, ...]:
        pinned.append(paths)
        return await pin(paths)

    async def pages(_: FileEvidence) -> bytes:
        return PAGE

    first = await seat(lab, 'ada').dashboard('board.html', 'The account today.')
    with pytest.raises(RejectedEvent, match=r'ada holds the dashboard since .*, until .*\. The board takes no version'):
        await Member(lab, 'bo', pin=pins, pages=pages).dashboard('mine.html', 'Mine.')
    # The board refuses before Verifold commits bo's folder, and the step of the post refuses too.
    assert pinned == []
    with pytest.raises(RejectedEvent, match='ada holds the dashboard'):
        await lab.dashboard('bo', FileEvidence(path='mine.html', commit='c' * 40), len(PAGE), 'Mine.')
    again = await seat(lab, 'ada').dashboard('board.html', 'The account, an hour on.')

    assert [post.post.author for post in (first, again)] == ['ada', 'ada']


async def test_a_page_that_loads_from_a_server_or_is_no_text_is_refused_with_what_it_needs(lab: Lab) -> None:
    outside = seat(lab, 'ada', data=b'<link rel="stylesheet" href="https://fonts.example/a.css">')
    with pytest.raises(EvidenceRejected, match=r'loads https://fonts.example/a.css with `href` of `<link>`'):
        await outside.dashboard('board.html', 'The account.')
    with pytest.raises(EvidenceRejected, match='no UTF-8 text'):
        await seat(lab, 'ada', data=b'\xff\xfe').dashboard('board.html', 'The account.')

    assert dashboard_meta(lab.board) is None


async def test_the_coordinator_names_the_headline_number_with_its_tool_as_a_move_and_the_person_overrules_it(
    asked: Lab,
) -> None:
    lab = asked
    await seat(lab, 'ada').measure(request(value='382.24'))
    await lab.set_coordinator('bo', PERSON)

    async with Client(join_server(lambda _: Member(lab, 'ada'))) as client:
        refused = await client.call_tool('headline_number', {'label': 'Account value', 'why': 'It is the goal.'})
    async with Client(join_server(lambda _: Member(lab, 'bo'))) as client:
        named = await client.call_tool(
            'headline_number', {'label': 'Account value', 'why': 'The person asked for the account.'}
        )
        again = await client.call_tool('headline_number', {'label': 'account value', 'why': 'Still the goal.'})

    assert refused.is_error
    assert "Only the person and the lab's coordinator" in str(refused.content)
    assert named.structured_content is not None
    assert again.structured_content is not None
    assert (named.structured_content['label'], again.structured_content.get('post')) == ('Account value', None)
    view = headline_view(lab.board)
    assert view is not None
    assert view.measure is not None
    assert (view.named_by, view.why, view.measure.value) == (
        'bo',
        'The person asked for the account.',
        Decimal('382.24'),
    )
    logged = moves(lab.board)[0]
    assert (logged.kind, logged.by, logged.why) == ('headline_number', 'bo', 'The person asked for the account.')
    assert conversation_view(lab.board).moves[0].kind == 'headline_number'

    # The person's naming of the same label makes it the person's.
    assert await lab.name_headline_number('Account value', PERSON) is not None
    assert await lab.name_headline_number('account value', PERSON) is None
    await lab.name_headline_number('Cash', PERSON)
    with pytest.raises(RejectedEvent, match='only the person changes it'):
        await Member(lab, 'bo').name_headline_number('Account value', 'Back to the account.')

    assert headline_label(lab.board) == 'Cash'
    told = lab.board.posts[-1].post
    assert isinstance(told, HeadlineNumber)
    assert (told.thread, told.text, told.why) == ('t-1', 'The person named "Cash" as the lab\'s headline number.', None)
    # The person's naming is no move of the coordinator.
    assert moves(lab.board)[0].entry.post.id == named.structured_content['post']
    await lab.name_headline_number('', PERSON)
    assert (headline_view(lab.board), lab.board.posts[-1].post.text) == (
        None,
        "The person took back the lab's headline number.",
    )


SOURCE = (FileEvidence(path='value.py', commit='c' * 40), FileEvidence(path='value.out', commit='c' * 40))


def measured(post_id: str, value: str, unit: str = 'USD', label: str = 'Account value') -> Measure:
    text = f'{label}: {value} {unit}'
    return Measure(
        id=post_id,
        thread='t-1',
        author='ada',
        text=text,
        label=label,
        value=Decimal(value),
        unit=unit,
        as_of=START,
        script='value.py',
        output='value.out',
        evidence=SOURCE,
    )


def named(post_id: str, label: str) -> HeadlineNumber:
    return HeadlineNumber(id=post_id, thread='t-1', author=PERSON, text='Named.', label=label)


def test_the_headline_number_shows_where_it_began_and_its_change_only_within_one_unit(record: RecordBuilder) -> None:
    record.post(named('p-1', 'Account value'))
    shown = headline_view(record.board())
    assert shown is not None
    assert (shown.measure, shown.first, shown.change) == (None, None, None)

    record.post(measured('p-2', '500')).post(measured('p-3', '400.00')).post(measured('p-4', '397.60'))
    # The author of the oldest measure conceded it, so the number began at the next one.
    record.post(Objection(id='p-5', thread='t-1', author='bo', text='A test order.', reply_to='p-2'))
    record.post(Answer(id='p-6', thread='t-1', author='ada', text='Yes.', reply_to='p-5', accepts=True))
    shown = headline_view(record.board())
    assert shown is not None
    assert shown.measure is not None
    assert shown.first is not None
    assert (shown.first.post, shown.first.value, shown.measure.post, shown.change) == (
        'p-3',
        Decimal('400.00'),
        'p-4',
        Decimal('-2.40'),
    )
    assert shown.model_dump(mode='json')['change'] == '-2.40'

    # A measure in another unit is the newest, and no difference is made across the two units.
    shown = headline_view(record.copy().post(measured('p-7', '12.5', unit='%')).board())
    assert shown is not None
    assert shown.first is not None
    assert (shown.first.post, shown.first.unit, shown.change) == ('p-3', 'USD', None)

    # After a renaming, the number begins at the oldest measure with the new label.
    record.post(named('p-7', 'Cash')).post(measured('p-8', '120', label='Cash'))
    shown = headline_view(record.board())
    assert shown is not None
    assert shown.first is not None
    assert (shown.first.post, shown.change) == ('p-8', Decimal(0))


def test_the_change_of_the_headline_number_is_exact_for_any_two_values(record: RecordBuilder) -> None:
    record.post(measured('p-1', '-9999999999999999.999999999999')).post(
        measured('p-2', '9999999999999999.999999999999')
    )
    shown = headline_view(record.post(named('p-3', 'Account value')).board())

    assert shown is not None
    assert shown.model_dump(mode='json')['change'] == '19999999999999999.999999999998'


def aimed(post_id: str, label: str, *values: str, unit: str = 'USD') -> HeadlineNumber:
    """The person's naming of `label` with milestones in their order."""
    stated = Milestones.model_validate({'values': values, 'unit': unit})
    return named(post_id, label).model_copy(update={'milestones': stated})


def where(record: RecordBuilder) -> tuple[int | None, int | None]:
    """Return how many milestones the headline number reached, and the index of the next one."""
    shown = headline_view(record.board())
    assert shown is not None
    return shown.reached, shown.next_milestone


def test_the_next_milestone_is_the_first_that_the_newest_measure_has_not_reached_in_their_direction(
    record: RecordBuilder,
) -> None:
    # Milestones that rise: one is reached when the newest value is at it or above it.
    rising = record.copy().post(aimed('p-1', 'Account value', '1000', '10000', '100000'))
    assert where(rising) == (None, None)
    rising.post(measured('p-2', '400')).post(measured('p-3', '397.60'))
    assert where(rising) == (0, 0)
    assert where(rising.copy().post(measured('p-4', '1000'))) == (1, 1)
    assert where(rising.copy().post(measured('p-4', '150000'))) == (3, None)
    # Only the newest measure counts, so a milestone that the number passed and fell back from is not reached.
    assert where(rising.copy().post(measured('p-4', '2000')).post(measured('p-5', '999.99'))) == (0, 0)
    # A newest measure in another unit than the milestones counts nothing, and the view still has them.
    other = rising.copy().post(measured('p-4', '5000', unit='EUR'))
    shown = headline_view(other.board())
    assert shown is not None
    assert (shown.reached, shown.next_milestone, shown.change) == (None, None, None)
    assert shown.milestones is not None
    assert shown.milestones.values == (Decimal(1000), Decimal(10000), Decimal(100000))

    # Milestones that fall: one is reached when the newest value is at it or below it.
    falling = record.copy().post(aimed('p-1', 'Latency', '200', '100', unit='ms'))
    falling.post(measured('p-2', '500', unit='ms', label='Latency'))
    assert where(falling) == (0, 0)
    assert where(falling.copy().post(measured('p-3', '150', unit='ms', label='Latency'))) == (1, 1)
    assert where(falling.copy().post(measured('p-3', '100', unit='ms', label='Latency'))) == (2, None)
    # Values below zero count as any other.
    below = record.copy().post(aimed('p-1', 'Net', '-100', '0', '50'))
    assert where(below.post(measured('p-2', '-150', label='Net')).post(measured('p-3', '-20', label='Net'))) == (1, 1)


def test_one_milestone_rises_or_falls_from_where_the_number_began(record: RecordBuilder) -> None:
    record.post(aimed('p-1', 'Account value', '1000'))
    assert where(record.copy().post(measured('p-2', '400')).post(measured('p-3', '999'))) == (0, 0)
    assert where(record.copy().post(measured('p-2', '400')).post(measured('p-3', '1000.5'))) == (1, None)
    # A number that began above its one milestone falls to it.
    assert where(record.copy().post(measured('p-2', '1200')).post(measured('p-3', '1100'))) == (0, 0)
    assert where(record.copy().post(measured('p-2', '1200')).post(measured('p-3', '1000'))) == (1, None)
    # A number that began at it is at it.
    assert where(record.copy().post(measured('p-2', '1000'))) == (1, None)
    # With no start in the milestone's unit, the direction is not known, so nothing is counted.
    assert where(record.copy().post(measured('p-2', '7', unit='%')).post(measured('p-3', '1100'))) == (None, None)


async def test_the_person_states_the_milestones_with_the_label_that_stands_and_a_new_label_ends_them(
    asked: Lab,
) -> None:
    lab = asked
    stated = Milestones.model_validate({'values': ('1000', '10000', '100000'), 'unit': 'USD'})
    with pytest.raises(RejectedEvent, match='has no headline number'):
        await lab.set_milestones(stated)
    await lab.set_coordinator('bo', PERSON)
    await Member(lab, 'bo').name_headline_number('Account value', 'The person asked for the account.')

    posted = await lab.set_milestones(stated)
    assert posted is not None
    told = posted.post
    assert isinstance(told, HeadlineNumber)
    assert (told.thread, told.author, told.label, told.milestones, told.for_person) == (
        't-1',
        PERSON,
        'Account value',
        stated,
        False,
    )
    assert told.text == (
        'The person stated the milestones of the headline number "Account value": 1000 USD, 10000 USD, and 100000 USD.'
    )
    # The milestones make the coordinator's label the person's, and the same ones again record nothing.
    with pytest.raises(RejectedEvent, match='only the person changes it'):
        await Member(lab, 'bo').name_headline_number('Cash', 'Cash settles.')
    assert await lab.set_milestones(stated) is None
    # The person's naming of the label that stands records nothing, so the milestones stay.
    assert await lab.name_headline_number('account value', PERSON) is None
    shown = headline_view(lab.board)
    assert shown is not None
    assert (shown.milestones, shown.named_by, shown.post) == (stated, PERSON, told.id)
    single = await lab.set_milestones(Milestones(values=(Decimal(5),)))
    assert single is not None
    assert single.post.text == 'The person stated the milestones of the headline number "Account value": 5.'

    taken = await lab.set_milestones(None)
    assert taken is not None
    assert taken.post.text == 'The person took back the milestones of the headline number "Account value".'
    assert await lab.set_milestones(None) is None
    await lab.set_milestones(stated)
    # A naming of another label holds none of the milestones of the earlier one.
    await lab.name_headline_number('Cash', PERSON)
    shown = headline_view(lab.board)
    assert shown is not None
    assert (shown.label, shown.milestones, shown.reached, shown.next_milestone) == ('Cash', None, None, None)
