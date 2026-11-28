import time
from datetime import timedelta

import pytest
from builders import START, RecordBuilder, lab

from verifold.protocol.app import MAX_TESTED, Changes, PostMark, ResultCheck, ThreadChanges
from verifold.protocol.events import Event, Posted
from verifold.protocol.ids import PERSON
from verifold.protocol.posts import Answer, Check, Message, Objection, Result, RuledOut
from verifold.server import since as since_module
from verifold.server.since import PERIOD, changes
from verifold.society import board as board_module
from verifold.society.board import Board
from verifold.society.errors import RejectedEvent
from verifold.society.fold import fold
from verifold.society.standing import standing
from verifold.society.views import thread_summaries


def result(post_id: str, author: str, thread: str = 't-1') -> Result:
    return Result(id=post_id, thread=thread, author=author, text=f'Result {post_id}.')


def check(post_id: str, author: str, target: str, outcome: str = 'holds', thread: str = 't-1') -> Check:
    return Check.model_validate(
        {
            'id': post_id,
            'thread': thread,
            'author': author,
            'text': f'Checked {target}.',
            'reply_to': target,
            'outcome': outcome,
            'method': 'code_read',
        }
    )


def objection(post_id: str, author: str, target: str, thread: str = 't-1') -> Objection:
    return Objection(id=post_id, thread=thread, author=author, text='That does not follow.', reply_to=target)


def concedes(post_id: str, author: str, target: str, thread: str = 't-1') -> Answer:
    return Answer(id=post_id, thread=thread, author=author, text='Right.', reply_to=target, accepts=True)


def wrote(post_id: str) -> Message:
    return Message(id=post_id, thread='t-1', author=PERSON, text='Keep going.')


def mark(board: Board, post_id: str) -> PostMark:
    entry = board.post(post_id)
    assert entry is not None
    return PostMark(id=post_id, thread=entry.post.thread, author=entry.post.author, at=entry.at)


def decided(board: Board, result_id: str, check_id: str) -> ResultCheck:
    return ResultCheck(result=mark(board, result_id), check=mark(board, check_id))


def spaced(record: RecordBuilder, *gaps: tuple[int, timedelta]) -> Board:
    """
    Return the board of a record with gaps in its time. The builder dates one event a minute.

    A gap `(index, length)` comes before the event at `index`, so that event and every later one come `length` later.
    """

    def moved(index: int, event: Event) -> Event:
        later = sum((length for start, length in gaps if index >= start), timedelta())
        return event.model_copy(update={'at': event.at + later})

    return fold([moved(index, event) for index, event in enumerate(record.events)])


def test_a_lab_older_than_a_day_counts_each_result_once_in_its_state_now_against_its_state_a_day_ago() -> None:
    record = lab().thread('t-2', opened_by='bo')
    record.post(result('p-1', 'ada')).post(check('p-2', 'bo', 'p-1'))
    record.post(result('p-3', 'ada')).post(check('p-4', 'bo', 'p-3'))
    record.post(result('p-5', 'bo', 't-2'))
    day = len(record.events)
    # A post of the person in the period does not start it again.
    record.post(wrote('p-6'))
    # A check before the period and a failure inside it.
    record.post(check('p-7', 'cy', 'p-3', 'fails'))
    # A result that stood open at the start and holds now.
    record.post(check('p-8', 'ada', 'p-5', thread='t-2'))
    # A result that held and then failed, both inside the period.
    record.post(result('p-9', 'cy')).post(check('p-10', 'ada', 'p-9')).post(check('p-11', 'bo', 'p-9', 'fails'))
    # A result that failed and then held: the author of the failed check conceded an objection to it.
    record.post(result('p-12', 'cy', 't-2')).post(check('p-13', 'bo', 'p-12', 'fails', 't-2'))
    record.post(objection('p-14', 'cy', 'p-13', 't-2')).post(concedes('p-15', 'bo', 'p-14', 't-2'))
    record.post(check('p-16', 'ada', 'p-12', thread='t-2'))
    record.post(Message(id='p-17', thread='t-1', author=PERSON, text='Thanks.'))
    board = spaced(record, (day, PERIOD))

    found = changes(board)

    assert (standing(board, 'p-12'), standing(board, 'p-13')) == ('checked', 'conceded')
    # The period is the day up to the newest post, the person's own, and p-5 came before it.
    assert mark(board, 'p-5').at < found.start < mark(board, 'p-6').at
    # p-1 held at the start and holds now, so it changed nothing.
    assert found == Changes(
        start=mark(board, 'p-17').at - PERIOD,
        threads=(
            ThreadChanges(
                thread='t-1',
                results=1,
                failed=2,
                failed_posts=(decided(board, 'p-3', 'p-7'), decided(board, 'p-9', 'p-11')),
            ),
            ThreadChanges(
                thread='t-2',
                results=1,
                confirmed=2,
                confirmed_posts=(decided(board, 'p-5', 'p-8'), decided(board, 'p-12', 'p-16')),
            ),
        ),
    )


def test_a_lab_a_day_old_or_younger_counts_from_its_opening_and_its_counts_are_the_threads_checked_counts() -> None:
    record = lab().thread('t-2', opened_by='bo')
    record.post(result('p-1', 'ada')).post(check('p-2', 'bo', 'p-1')).post(check('p-3', 'cy', 'p-1'))
    record.post(result('p-4', 'bo', 't-2')).post(check('p-5', 'cy', 'p-4', 'fails', 't-2'))
    record.post(wrote('p-6')).post(result('p-7', 'cy', 't-2'))
    # A day after the opening, the opening is still in the period.
    board = spaced(record, (len(record.events) - 1, PERIOD - timedelta(minutes=len(record.events) - 1)))

    found = changes(board)

    assert board.posts[-1].at - board.opened.at == PERIOD
    assert found.start == board.opened.at
    # A result that two agents confirmed is one result, and the newer check is the one named.
    assert found.threads == (
        ThreadChanges(thread='t-1', results=1, confirmed=1, confirmed_posts=(decided(board, 'p-1', 'p-3'),)),
        ThreadChanges(thread='t-2', results=2, failed=1, failed_posts=(decided(board, 'p-4', 'p-5'),)),
    )
    checked = {summary.thread.id: summary.checked for summary in thread_summaries(board, PERSON)}
    assert {line.thread: line.confirmed for line in found.threads} == {'t-1': checked['t-1'], 't-2': checked['t-2']}


def test_a_lab_that_ran_out_of_time_counts_its_own_last_day_up_to_its_newest_post() -> None:
    record = lab().time_set(START + 3 * PERIOD)
    record.post(result('p-1', 'ada')).post(check('p-2', 'bo', 'p-1'))
    day = len(record.events)
    record.post(result('p-3', 'bo')).post(check('p-4', 'cy', 'p-3', 'fails'))
    end = len(record.events)
    # Nobody posted for days before the lab ran out of time.
    record.ran_out()
    board = spaced(record, (day, PERIOD), (end, 3 * PERIOD))
    assert board.out_of_time

    found = changes(board)

    assert found.start == mark(board, 'p-4').at - PERIOD
    assert found.threads == (
        ThreadChanges(thread='t-1', results=1, failed=1, failed_posts=(decided(board, 'p-3', 'p-4'),)),
    )
    # The person's next post is the lab's present, as in a lab that runs.
    record.post(wrote('p-5'))
    board = spaced(record, (day, PERIOD), (end, 3 * PERIOD))
    assert changes(board) == Changes(start=mark(board, 'p-5').at - PERIOD)


def test_a_lab_without_a_post_counts_from_its_opening_and_a_result_before_the_period_is_not_counted() -> None:
    record = lab()
    assert changes(record.board()) == Changes(start=START)

    record.post(result('p-1', 'ada')).post(check('p-2', 'bo', 'p-1'))
    day = len(record.events)
    record.post(Message(id='p-3', thread='t-1', author='bo', text='Starting the next run.'))
    board = spaced(record, (day, PERIOD))
    assert changes(board) == Changes(start=mark(board, 'p-3').at - PERIOD)


def test_the_record_takes_no_check_from_a_results_own_author_and_an_objection_alone_is_no_test() -> None:
    record = lab().post(wrote('p-1')).post(result('p-2', 'ada'))
    with pytest.raises(RejectedEvent, match='Post p-2 is your own'):
        record.copy().post(check('p-3', 'ada', 'p-2')).board()

    record.post(objection('p-3', 'bo', 'p-2'))
    board = record.board()

    # The objection disputes the result, but nobody tested it, so it is neither confirmed nor one that did not hold.
    assert standing(board, 'p-2') == 'disputed'
    assert changes(board).threads == (ThreadChanges(thread='t-1', results=1),)


def test_a_withdrawn_result_is_not_confirmed_and_did_not_hold_only_when_a_check_of_it_failed() -> None:
    # Ada's result held at the start of the period, and ada conceded an objection to it after.
    record = lab().post(result('p-1', 'ada')).post(check('p-2', 'bo', 'p-1')).post(wrote('p-3'))
    day = len(record.events)
    record.post(objection('p-4', 'cy', 'p-1')).post(concedes('p-5', 'ada', 'p-4'))
    # A result that its author withdrew before anybody tested it.
    record.post(result('p-6', 'ada')).post(objection('p-7', 'bo', 'p-6')).post(concedes('p-8', 'ada', 'p-7'))
    # A result that failed a check, and that its author then withdrew.
    record.post(result('p-9', 'bo')).post(check('p-10', 'cy', 'p-9', 'fails'))
    record.post(objection('p-11', 'ada', 'p-9')).post(concedes('p-12', 'bo', 'p-11'))
    # A ruled-out lead of its author under a result that another agent confirmed withdraws no result.
    record.post(result('p-13', 'cy')).post(check('p-14', 'ada', 'p-13'))
    record.post(RuledOut(id='p-15', thread='t-1', author='cy', text='I drop this line.', reply_to='p-13'))
    board = spaced(record, (day, PERIOD))

    assert [standing(board, post_id) for post_id in ('p-1', 'p-6', 'p-9', 'p-13')] == ['conceded'] * 3 + ['checked']
    assert changes(board).threads == (
        ThreadChanges(
            thread='t-1',
            results=3,
            confirmed=1,
            failed=1,
            confirmed_posts=(decided(board, 'p-13', 'p-14'),),
            failed_posts=(decided(board, 'p-9', 'p-10'),),
        ),
    )


def test_a_thread_names_the_results_of_its_newest_checks_and_counts_every_one() -> None:
    record = lab().post(wrote('p-1'))
    for number in range(2, 8):
        record.post(result(f'p-{number}', 'ada'))
    # The checks come in the reverse order of the results, so the newest checks are of the oldest results.
    for number, target in enumerate(range(7, 1, -1), start=8):
        record.post(check(f'p-{number}', 'bo', f'p-{target}'))
    board = record.board()

    (line,) = changes(board).threads

    assert (line.results, line.confirmed, len(line.confirmed_posts)) == (6, 6, MAX_TESTED)
    assert line.confirmed_posts == (
        decided(board, 'p-4', 'p-11'),
        decided(board, 'p-3', 'p-12'),
        decided(board, 'p-2', 'p-13'),
    )


def busy_lab() -> tuple[RecordBuilder, int]:
    """
    A lab of four agents with 400 results in 8 threads and one or two checks of each, and the index of its middle.

    After the middle, another check fails on every tenth result from before it.
    """
    record = RecordBuilder()
    names = ('ada', 'bo', 'cy', 'dee')
    for name in names:
        record.join(name, family='openai' if name in {'cy', 'dee'} else 'anthropic')
    for number in range(1, 9):
        record.thread(f't-{number}', opened_by='ada')
    posts = 0

    def next_id() -> str:
        nonlocal posts
        posts += 1
        return f'p-{posts}'

    start = 0
    made: list[str] = []
    for number in range(400):
        thread = f't-{number % 8 + 1}'
        author, first, second = names[number % 4], names[(number + 1) % 4], names[(number + 2) % 4]
        made.append(next_id())
        record.post(result(made[-1], author, thread))
        record.post(check(next_id(), first, made[-1], 'fails' if number % 5 == 0 else 'holds', thread))
        if number % 3:
            record.post(check(next_id(), second, made[-1], 'fails' if number % 7 == 0 else 'holds', thread))
        if number == 200:
            start = len(record.events)
    for number in range(1, 200, 10):
        record.post(check(next_id(), names[(number + 3) % 4], made[number], 'fails', f't-{number % 8 + 1}'))
    return record, start


def test_a_lab_with_hundreds_of_checks_counts_as_the_board_at_the_start_says_and_does_work_that_grows_with_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record, start = busy_lab()
    # A day passes at the middle, so the board at the start of the period is the record up to the middle.
    board, then = spaced(record, (start, PERIOD)), fold(record.events[:start])
    results = tuple(entry for entry in board.posts if isinstance(entry.post, Result))
    checks = sum(isinstance(entry.post, Check) for entry in board.posts)
    assert (len(results), checks) == (400, 686)

    def state(on: Board, entry: Posted) -> str | None:
        found = standing(on, entry.post.id)
        if found in {'checked', 'held_up'}:
            return 'confirmed'
        fails = any(
            isinstance(reply.post, Check) and reply.post.outcome == 'fails' for reply in on.replies(entry.post.id)
        )
        return 'failed' if fails else None

    # The board folded from the record up to the middle is the board at the start, built apart.
    expected: dict[str, list[int]] = {}
    for entry in results:
        now = state(board, entry)
        was = state(then, entry) if entry.seq <= start else None
        counts = expected.setdefault(entry.post.thread, [0, 0, 0])
        counts[0] += entry.seq > start
        counts[1] += now == 'confirmed' and was != 'confirmed'
        counts[2] += now == 'failed' and was != 'failed'

    built: list[int] = []
    asked: list[str] = []
    index, stands = board_module._index, since_module.standing

    def counted_index(posts: tuple[Posted, ...]) -> object:
        before = len(board_module._indexes), board_module._indexes[-1:] if board_module._indexes else None
        found = index(posts)
        if (len(board_module._indexes), board_module._indexes[-1:]) != before:
            built.append(len(posts))
        return found

    def counted_standing(on: Board, post_id: str) -> str:
        asked.append(post_id)
        return stands(on, post_id)

    board_module._indexes.clear()
    monkeypatch.setattr(board_module, '_index', counted_index)
    monkeypatch.setattr(since_module, 'standing', counted_standing)
    started = time.perf_counter()
    found = changes(board)
    taken = time.perf_counter() - started

    assert {line.thread: [line.results, line.confirmed, line.failed] for line in found.threads} == expected
    assert all(len(line.confirmed_posts) == MAX_TESTED == len(line.failed_posts) for line in found.threads)
    # One index for the board and one for the board at the start, and a few questions for each result.
    cut = sum(entry.seq <= start for entry in board.posts)
    assert built == [len(board.posts), cut]
    assert len(asked) <= 4 * len(results)
    assert taken < 3.0, f'The changes of {len(board.posts)} posts took {taken:.2f} seconds.'
