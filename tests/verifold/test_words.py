"""
The rule for every text that Verifold itself sends to an agent.

Such a text is protocol documentation or a fact about the board. A sentence that tells an agent what to do with its
work, in what order, or how to behave is a norm, and norms live in the lab's `LAB.md` and `WRITING.md`, which the
person reads and edits. These tests collect the texts that reach an agent and fail on a sentence that opens like an
order.
"""

import re
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import pytest
from builders import START, RecordBuilder
from conftest import agent
from mcp import Client

from verifold.app import NORMS_CHANGED, NORMS_TEMPLATE
from verifold.protocol.agents import Picture
from verifold.protocol.events import CONDITION_BOUNDS, AlarmCondition, AlarmSet, BudgetSet, LimitReached, TurnEnded
from verifold.protocol.posts import Answer, Branch, Close, FileEvidence, Message, Reading, Result, RuledOut
from verifold.protocol.settings import AtTimeLimit
from verifold.protocol.threads import QUESTION_TITLE
from verifold.protocol.usage import Usage
from verifold.runner.messages import (
    AT_LIMIT,
    CLOSED,
    DEPARTURE,
    DOORBELL,
    HARNESS_FAILED,
    IN_TURN,
    OUT_OF_TIME,
    RERUN_WANTED,
    RESTARTED,
    ROUND_CLOSED,
    STARTED_AGAIN,
    alarm_message,
    back_message,
    cut_short_message,
    go_on_message,
    invitation,
    limit_message,
    more_time_message,
    start_message,
)
from verifold.server.join import DESK_READS, DESK_TOOLS, INSTRUCTIONS, join_server
from verifold.server.lab import (
    ACCEPTED,
    ACTION_NO,
    ACTION_WORDS,
    ACTION_YES,
    CHANGED,
    CHANGED_FOR_PERSON,
    MILESTONES_STATED,
    MILESTONES_STATED_FOR_PERSON,
    MILESTONES_TAKEN_BACK,
    MILESTONES_TAKEN_BACK_FOR_PERSON,
    NO,
    REMOVED,
    REMOVED_FOR_PERSON,
    REVISED_BY_DESK,
    STATED,
    STATED_FOR_PERSON,
    TAKEN_BACK,
    WORDS,
    YES,
    Lab,
)
from verifold.server.member import Member
from verifold.society.board import Board
from verifold.society.coordinator import no_reply_line
from verifold.society.deliverables import OFFERS_TITLE
from verifold.society.fit import CUTS, cut_line
from verifold.society.lifecycle import no_alarm_line
from verifold.society.reruns import COPY_MINUTES
from verifold.store.errors import RecordChanged
from verifold.store.record_file import RecordFile

VERBS = (
    r"Add|Agree|Always|Answer|Ask|Avoid|Back|Be|Build|Call|Change|Check|Choose|Consider|Do|Don't|End|Ensure|First"
    r'|Follow|Get|Give|Go|Have|Join|Keep|Last|Leave|Let|List|Look|Make|Name|Never|Next|Note|Object|Open|Please'
    r'|Post|Prefer|Propose|Put|Read|Remember|Reply|Report|Reproduce|Rerun|Return|Run|Say|Search|Send|Set|Sleep'
    r'|Start|Stop|Take|Tell|Then|Trust|Try|Use|Wait|Wake|Watch|Withdraw|Write'
)
OPENER = re.compile(
    # A verb in its base form, or a word that ranks work, as the first word of a sentence.
    rf'(?:{VERBS})\b'
    # The same verb in backticks before its object, such as "`post` your result". "`post` writes to it" is a fact.
    rf'|`(?:{VERBS})` (?:a|again|an|each|every|first|it|one|that|the|them|this|your)\b',
    re.IGNORECASE,
)
"""
How an order opens, or a ranking of work: a verb in its base form, or "First", "Then", "Next", "Last".

A fact about a tool opens with the tool's name in backticks or with a verb in the third person, such as "Returns".
"""

NOT_AN_ORDER = re.compile(
    # A post that the sentence names by its kind and ID, such as "Post p-4 is your own."
    r'(?:Answer|Ask|Call|Check|Close|Message|Objection|Plan|Post|Proposal|Report|Result|Thread) [pt]-\d+\b'
    # A label of one or two words before a colon, such as "Last post: 12:04."
    r"|[\w'`]+(?: [\w'`]+)?:(?: |$)"
)
"""How a fact can open with one of the words above."""

INSIDE = re.compile(
    r'\b(?:should|must|it is best to|(?:is|are) to be|you need to|you have to|make sure|be sure|remember to)\b'
    r"|\b(?:please|do not|don't)\b"
    r'|\b(?:so|then) (?:ask|call|check|give|go|keep|open|post|put|read|run|try|use|wait)\b'
    r'|[,:] (?:and |or |then )?(?:ask|call|give|go|keep|post|put|read|run|try|use|wait)\b'
    r'|\b(?:reply to it with|name them in)\b',
    re.IGNORECASE,
)
"""
An order inside a sentence: a word of duty such as "should" or "must", an order after "so" or "then", such as "so
post your results before then", or after a comma or a colon, such as "when your harness refuses a command, run it
plain". A word in backticks is a tool's name and never matches. The two phrases at the end are orders that the
board once gave after a clause, which no general pattern finds without also finding facts such as "the posts that
name you, reply to you, or are in a thread that you watch".
"""

# This check is a narrow guard. It stops the sentences that this change removed, and the common ways to open an
# order, from coming back. It does not prove that a text holds only facts. It still misses:
# - an order that opens with a verb that is not in `VERBS`, such as "Verify the claim."
# - an order after a clause, with a verb that the comma pattern leaves out because facts use it there, such as
#   "When you are stuck, open a thread." or "After the run, check the numbers."
# - an order in the passive or as a statement of what agents do, such as "Results are posted before the time
#   ends." or "An agent reads the board before each piece of work."
# - advice without an order's grammar, such as "It helps to post early." or "A good plan names its risks."
# - a ranking that uses no ranking word, such as a list whose order the text calls a priority
# - an order behind a label of one or two words, such as "Note: post early." when the verb is not in the pattern
# - a text that is true in one state of the lab and false in another, which only a reader finds

CLAIM = Result(
    id='p-4',
    thread='t-2',
    author='ada',
    text='The sort is 11.8x faster.',
    evidence=(FileEvidence(path='bench.py', commit='c' * 40),),
)
FOLDER = Path('/lab/.verifold/agents/agent-1')
NORMS = Path('/lab/.verifold/LAB.md')


def orders(text: str) -> list[str]:
    """Return the sentences of a text that open like an order, or that hold one."""
    # A blank line or a list item starts a sentence. Any other line break only wraps one.
    flat = re.sub(r'\n\s*(?:\n|- )', '. ', text).replace('\n', ' ')
    sentences = (part.strip(' -"\'(') for part in re.split(r'(?<=[.!?])\s+', flat))
    return [
        sentence
        for sentence in sentences
        if sentence and ((OPENER.match(sentence) and not NOT_AN_ORDER.match(sentence)) or INSIDE.search(sentence))
    ]


def messages() -> dict[str, str]:
    """Return every message that Verifold sends to an agent, with every clause that a message can have."""
    record = RecordBuilder().thread('t-1', opened_by='person', title=QUESTION_TITLE).join('ada').join('bo')
    record.post(Close(id='p-1', thread='t-1', author='ada', text='It holds.'))
    board = record.time_set(START + timedelta(hours=2)).revise('Is it stable?', 'p-2').board()
    ada = board.agents[0].agent
    start = start_message(board, ada, NORMS, Path('/lab/.verifold/WRITING.md'), under_way=True)
    alarm = AlarmSet(seq=9, at=START, agent='ada', minutes=20, quiet=True, stays=True)
    seats = RecordBuilder().join('ada').join('bo').on_call('ada').coordinator('ada')
    closing = RecordBuilder().join('ada').join('bo').thread('t-1', opened_by='ada')
    desk = RecordBuilder().join('ada').desk('dee').board()
    picture = Picture(shape='hex', color='#f08c3a', symbol='orbit')
    given = RecordBuilder().join('agent-1', given_name='Alder', given_picture=picture).join('bo')
    closing.post(Close(id='p-1', thread='t-1', author='ada', text='It holds.'))
    return {
        'doorbell': DOORBELL,
        'departure': DEPARTURE,
        'rerun wanted': RERUN_WANTED,
        'round closed': ROUND_CLOSED,
        'alarm': alarm_message(alarm),
        'timed alarm': alarm_message(alarm.model_copy(update={'quiet': False})),
        **{f'late alarm {late}': alarm_message(alarm, late) for late in (IN_TURN, OUT_OF_TIME, AT_LIMIT, CLOSED)},
        'cut short': cut_short_message('The harness stopped: max_tokens.'),
        'start': start,
        'start alone': start_message(RecordBuilder().join('ada').board(), ada, NORMS),
        'start with a given name': start_message(given.board(), given.board().agents[0].agent, NORMS),
        'start of the desk': start_message(desk, desk.agents[-1].agent, NORMS),
        'start beside a desk': start_message(desk, ada, NORMS),
        'no alarm of the desk': no_alarm_line(desk, 'dee'),
        'no alarm of the desk, no time': no_alarm_line(
            RecordBuilder().join('ada').desk('dee').time_set(START + timedelta(minutes=5)).ran_out().board(), 'dee'
        ),
        'cut short by the desk': cut_short_message(
            'The desk ended the turn for the person, on post p-2 of the person in the desk chat, and Verifold '
            'cancelled it.'
        ),
        'start with deliverables': start_message(
            RecordBuilder().deliverable('d-1', 'One page.').join('ada').board(), ada, NORMS
        ),
        **{
            f'deliverable {name}': text.format(id='d-1')
            for name, text in (
                ('stated', STATED),
                ('changed', CHANGED),
                ('removed', REMOVED),
                ('stated for the person', STATED_FOR_PERSON),
                ('changed for the person', CHANGED_FOR_PERSON),
                ('removed for the person', REMOVED_FOR_PERSON),
                ('revised for the person', REVISED_BY_DESK),
                ('accepted', ACCEPTED),
                ('taken back', TAKEN_BACK),
                ('thread', OFFERS_TITLE),
            )
        },
        # Verifold writes the text of a naming of the headline number that states the person's milestones.
        **{
            f'milestones {name}': text.format(label='Account value', values='1000 USD and 10000 USD')
            for name, text in (
                ('stated', MILESTONES_STATED),
                ('taken back', MILESTONES_TAKEN_BACK),
                ('stated for the person', MILESTONES_STATED_FOR_PERSON),
                ('taken back for the person', MILESTONES_TAKEN_BACK_FOR_PERSON),
            )
        },
        # The headline of the person's answer to a request or an action is Verifold's. The person's words are its body.
        **{
            f'answer {name}': text
            for name, text in (
                ('yes to a request', YES),
                ('no to a request', NO),
                ('words to a request', WORDS),
                ('yes to an action', ACTION_YES),
                ('no to an action', ACTION_NO),
                ('words to an action', ACTION_WORDS),
            )
        },
        'start with a seat': start_message(
            seats.board(), ada.model_copy(update={'given_role': 'direction creator'}), NORMS
        ).replace('direction creator', ''),
        **{
            f'back {why}': back_message(why, start, FOLDER, kept=kept, cut_off=True, jobs_stopped=True)
            for why, kept in ((RESTARTED, True), (STARTED_AGAIN, False), (HARNESS_FAILED, False))
        },
        'invitation': invitation(start, 'http://127.0.0.1:8123/mcp', 'the-token', FOLDER),
        **{f'more time {jobs}': more_time_message(START, jobs) for jobs in AtTimeLimit},
        **{
            f'limit {limit} {jobs} {budgeted}': limit_message(limit, _budgeted() if budgeted else board, jobs)
            for limit in ('tokens', 'dollars', 'disk')
            for jobs in AtTimeLimit
            for budgeted in (True, False)
        },
        'no alarm, at a limit': no_alarm_line(_budgeted(), 'ada'),
        **{
            f'go on {" ".join(halts)}': go_on_message(halts, _budgeted(by='dee'), jobs)
            for halts in (('time', 'tokens'), ('dollars', 'time', 'disk'))
            for jobs in AtTimeLimit
        },
        **{f'norms changed {name}': text.format(path=NORMS) for name, text in NORMS_CHANGED.items()},
        'no alarm': no_alarm_line(board, 'ada', START),
        **{f'no reply {posts}': no_reply_line(_waiting(posts), 'ada') for posts in (1, 2, 3)},
        **{f'cut {part} {count}': cut_line(part, count, ('p-1', 'p-2')[:count]) for part in CUTS for count in (1, 2)},
        **{
            f'alarm on {kind}': alarm_message(
                alarm, IN_TURN, AlarmCondition(kind=kind, threshold=CONDITION_BOUNDS[kind][1])
            )
            for kind in CONDITION_BOUNDS
        },
        'start of a fresh seat': start_message(_fresh(), ada.model_copy(update={'fresh': True}), NORMS),
        'no alarm, a close stands': no_alarm_line(closing.board(), 'bo'),
        'no alarm, a closed lab': no_alarm_line(
            closing.post(
                Answer(id='p-2', thread='t-1', author='bo', text='Yes.', reply_to='p-1', accepts=True)
            ).board(),
            'bo',
        ),
        'no alarm, no time': no_alarm_line(
            closing.time_set(closing.at(len(closing.events) + 1)).ran_out().board(), 'bo'
        ),
    }


def _fresh() -> Board:
    # A lab with a reading of two branches and a lead that was ruled out, which a seat with a fresh view reads at its
    # start.
    record = RecordBuilder().join('ada').thread('t-1', opened_by='ada')
    split = (Branch(id='b-1', title='Radix sorts'), Branch(id='b-2', title='Merges'))
    record.post(Reading(id='p-1', thread='t-1', author='ada', text='An answer is a sort that holds.', branches=split))
    return record.post(RuledOut(id='p-2', thread='t-1', author='ada', text='A heap sort loses.')).board()


def _budgeted(by: str = 'person') -> Board:
    # A lab that reached its budget in tokens, with a budget in dollars that it has not. With `by`, the desk set the
    # budget on the person's word.
    record = RecordBuilder().join('ada')
    if by != 'person':
        record.desk(by).post(Message(id='p-1', thread='t-9', author='person', text='Set a budget.'))
    seq, at = record._stamp()
    record.events.append(BudgetSet(seq=seq, at=at, tokens=10, dollars=5, by=by, on=None if by == 'person' else 'p-1'))
    seq, at = record._stamp()
    record.events.append(TurnEnded(seq=seq, at=at, agent='ada', seconds=1, usage=Usage(input_tokens=20)))
    seq, at = record._stamp()
    record.events.append(LimitReached(seq=seq, at=at, limit='tokens'))
    return record.board()


def _waiting(posts: int) -> Board:
    # A lab whose coordinator has not replied to the person's last `posts` messages in the conversation.
    record = RecordBuilder().join('ada').coordinator('ada').thread('t-1', opened_by='person', conversation=True)
    for number in range(posts):
        record.post(Message(id=f'p-{number + 1}', thread='t-1', author='person', text='Status update?'))
    return record.board()


def _descriptions(schema: object) -> list[str]:
    # Every `description` in a JSON schema: a tool's result carries the docstring of each of its models.
    if isinstance(schema, dict):
        own = [schema['description']] if isinstance(schema.get('description'), str) else []
        return own + [text for value in schema.values() for text in _descriptions(value)]
    if isinstance(schema, list):
        return [text for value in schema for text in _descriptions(value)]
    return []


def test_the_check_finds_the_orders_that_the_board_once_gave() -> None:
    # Sentences that Verifold sent to agents before this rule, which the check must find.
    for order in (
        'You are one agent in a Verifold lab. Call `brief` first.',
        'Back a result with `files` from your folder.',
        'First come the calls that nobody has taken. Then the results that no other agent has built on.',
        'At that time Verifold stops the turn of every agent that it started, so post your results before then.',
        'Its posts carry your name, so ask it to give its own name in `helper`.',
        'Reproduce the result yourself, and do not trust the claim.',
        'Then post one `check` in thread t-2 that replies to p-4.',
        'Keep the token and your MCP settings outside this folder.',
        'When your harness refuses a command that needs a permission, run it plain, on its own.',
        'If it is still refused, the person has an ask for the grant, so go on with other work.',
        'To take a call, reply to it with a `plan`.',
        'When your post builds on other posts, in any thread, name them in `builds_on`.',
        'After `timeout_seconds` with nothing for you, it returns without `posts`: call wait again to keep waiting.',
        'An agent should post its results early.',
        'Results must be posted before the time ends.',
        'It is best to read the board first.',
        'Plans are to be posted in the thread of the question.',
        '`post` your result before the time ends.',
        'Read one thread: every post, oldest first.',
        '- `call`: work that needs an agent. To take a call, reply to it with a `plan`, and then post your result.',
    ):
        assert orders(order), order
    # A fact about a tool, a limit, or the board's state passes.
    for fact in (
        '`brief` gives the board as it is now.',
        'Returns the lab in one read: your own line, the other agents, and the threads.',
        'A `plan` that replies to a call takes it.',
        'Verifold never acts on them.',
        'You can read a side thread that you are not a member of.',
        'A finding that other agents can object to or check.',
        'The other agents can still reply to them, build on them, and check them.',
        'Post p-4 exists already.',
        'Check p-8 holds, and its method is a rerun.',
        'Last post: 2026-11-06 14:00 UTC.',
        '`post` writes to the board, and `post` opens one with `new_thread`.',
        'No alarm is set for you. After your turn ends, your next turn starts only when a post for you arrives.',
    ):
        assert not orders(fact), fact


def test_the_instructions_of_the_board_hold_no_order() -> None:
    assert orders(INSTRUCTIONS) == []
    # The instructions name the fewest minutes that a clean copy stays.
    assert f'for {COPY_MINUTES} minutes after its latest take or renewal' in INSTRUCTIONS


async def test_no_tool_of_the_board_describes_itself_or_its_result_with_an_order(lab: Lab) -> None:
    async with Client(join_server(lambda _: Member(lab, 'bo'))) as client:
        tools = (await client.list_tools()).tools

    assert len(tools) == 23
    for tool in tools:
        assert tool.description, tool.name
        assert orders(tool.description) == [], tool.name
        for text in (*_descriptions(tool.input_schema), *_descriptions(tool.output_schema)):
            assert orders(text) == [], (tool.name, text)


async def test_no_tool_of_the_desk_describes_itself_or_its_result_with_an_order(lab: Lab) -> None:
    await lab.join(agent('dee'), desk=True)
    async with Client(join_server(lambda _: Member(lab, 'dee'))) as client:
        tools = (await client.list_tools()).tools

    assert {tool.name for tool in tools} == DESK_TOOLS | DESK_READS
    for tool in tools:
        assert tool.description, tool.name
        assert orders(tool.description) == [], tool.name
        for text in (*_descriptions(tool.input_schema), *_descriptions(tool.output_schema)):
            assert orders(text) == [], (tool.name, text)


@pytest.mark.parametrize(('name', 'text'), messages().items())
def test_no_message_from_verifold_to_an_agent_holds_an_order(name: str, text: str) -> None:
    assert text, name
    # The question is the person's own text, and the claim is an agent's. Verifold wrote every other line.
    own = text.replace('Is it stable?', '').replace(CLAIM.text, '')
    assert orders(own) == [], name


def removed(record: RecordFile) -> None:
    record.path.unlink()


def rewritten_and_moved_away(record: RecordFile) -> None:
    record.path.write_bytes(b'{}\n')
    record.path.rename(record.path.with_name('moved away'))


def rewritten(record: RecordFile) -> None:
    record.path.write_bytes(b'{}\n')


def added_and_no_place_for_it(record: RecordFile) -> None:
    record.foreign.symlink_to('elsewhere')
    with record.path.open('ab') as other:
        other.write(b'{}\n')


@pytest.mark.parametrize('change', [removed, rewritten_and_moved_away, rewritten, added_and_no_place_for_it])
def test_what_an_agent_reads_when_another_program_changed_the_record_holds_no_order(
    tmp_path: Path, change: Callable[[RecordFile], None]
) -> None:
    first, second = RecordBuilder().join('ada').events

    with RecordFile(tmp_path / 'record.jsonl') as record:
        record.append(first)
        change(record)
        # A tool of the board gives the agent this error's text.
        with pytest.raises(RecordChanged, match='Verifold stops') as refused:
            record.append(second)

    assert orders(str(refused.value)) == []


def test_the_norms_file_is_where_the_orders_are() -> None:
    # The check is not blind: the person's norms are orders, and it finds them there.
    assert len(orders(NORMS_TEMPLATE)) > 20
