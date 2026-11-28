"""
What changed in the lab's threads in the lab's last day, for the person's app.

The facts are counts of the record and posts by reference. A result's state comes from the board's own standing:
`checked` and `held_up` confirm it, as `ThreadSummary.checked` counts them, and a check that fails and counts makes
it a result that did not hold. The state now is set against the state at the start of the period, on the board as
it was then, so each result counts once at most. Nothing here ranks a thread or a post.
"""

from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass, replace
from datetime import timedelta
from itertools import groupby
from typing import Literal

from verifold.protocol.app import MAX_TESTED, Changes, PostMark, ResultCheck, ThreadChanges
from verifold.protocol.events import Posted
from verifold.protocol.ids import ThreadId
from verifold.protocol.posts import Check, Result
from verifold.society.board import Board
from verifold.society.lifecycle import latest_time
from verifold.society.standing import standing

PERIOD = timedelta(hours=24)
"""How far back from the lab's present the changes count. A younger lab counts from its opening."""

type State = Literal['confirmed', 'failed']


@dataclass(frozen=True, slots=True)
class _Change:
    """A result whose state now is not its state at the start, with the check that decides its state now."""

    state: State
    result: Posted
    check: Posted


def changes(board: Board) -> Changes:
    """
    Return what changed in the lab's threads in its last `PERIOD`, or since it opened when it is younger.

    The lab's present is the time of its newest post, which `latest_time` gives for a board without a clock. So a lab
    that is out of time, at a limit, or closed gets its own last day. A post at the start of the period is in it. The
    cut at the start expects the record's posts in the order of their times.

    The work grows with the record and not with its square. It asks where each result stands now, and where each
    result that is confirmed or did not hold now stood at the start, on the board cut at the start. That cut board
    builds one more index of posts, only when posts came before the start. The replies come from the
    board's index. Each thread names `MAX_TESTED` results of each state at most, so the view grows with the threads
    that changed and not with the results.
    """
    start_at = max(board.opened.at, latest_time(board) - PERIOD)
    cut = bisect_left(board.posts, start_at, key=lambda entry: entry.at)
    start_seq = board.posts[cut - 1].seq if cut else board.opened.seq
    # The board as it was at the start. Only posts change where a result stands, so the cut of its posts is enough.
    then = replace(board, posts=board.posts[:cut], seq=start_seq) if cut else None
    results = tuple(entry for entry in board.posts if isinstance(entry.post, Result))
    posted = Counter(entry.post.thread for entry in results if entry.seq > start_seq)
    found = sorted(
        (change for entry in results if (change := _changed(board, then, entry, start_seq))), key=_by_thread_and_check
    )
    changed = {thread_id: tuple(group) for thread_id, group in groupby(found, key=_thread_of)}
    threads = tuple(
        _thread(opened.thread.id, posted[opened.thread.id], changed.get(opened.thread.id, ()))
        for opened in board.threads
        if posted[opened.thread.id] or opened.thread.id in changed
    )
    return Changes(start=start_at, threads=threads)


def _changed(board: Board, then: Board | None, entry: Posted, start_seq: int) -> _Change | None:
    # A result counts when its state now is not its state at the start. A result that came after the start had none.
    now = _decided(board, entry)
    if now is None:
        return None
    before = _decided(then, entry) if then is not None and entry.seq <= start_seq else None
    if before is not None and before.state == now.state:
        return None
    return now


def _decided(board: Board, entry: Posted) -> _Change | None:
    """
    Return a result's state on a board, with the check that decides it, or `None` when the result is neither.

    The check is the newest one of the result that counts and has the outcome of the state. A check counts while its
    own author has not conceded an objection to it, as `standing` counts it.
    """
    match standing(board, entry.post.id):
        case 'checked' | 'held_up':
            state, outcome = 'confirmed', 'holds'
        case 'disputed' | 'conceded':
            state, outcome = 'failed', 'fails'
        case _:
            return None
    checks = (
        reply
        for reply in reversed(board.replies(entry.post.id))
        if isinstance(reply.post, Check)
        and reply.post.outcome == outcome
        and standing(board, reply.post.id) != 'conceded'
    )
    # A confirmed result always has such a check. A disputed or conceded one has none when no check of it fails.
    check = next(checks, None)
    return _Change(state=state, result=entry, check=check) if check else None


def _thread(thread_id: ThreadId, posted: int, mine: tuple[_Change, ...]) -> ThreadChanges:
    # The changes of one thread come in the order of the checks that decide them, oldest first.
    confirmed = tuple(change for change in mine if change.state == 'confirmed')
    failed = tuple(change for change in mine if change.state == 'failed')
    return ThreadChanges(
        thread=thread_id,
        results=posted,
        confirmed=len(confirmed),
        failed=len(failed),
        confirmed_posts=tuple(_tested(change) for change in confirmed[-MAX_TESTED:]),
        failed_posts=tuple(_tested(change) for change in failed[-MAX_TESTED:]),
    )


def _thread_of(change: _Change) -> ThreadId:
    return change.result.post.thread


def _by_thread_and_check(change: _Change) -> tuple[ThreadId, int]:
    return change.result.post.thread, change.check.seq


def _tested(change: _Change) -> ResultCheck:
    return ResultCheck(result=_mark(change.result), check=_mark(change.check))


def _mark(entry: Posted) -> PostMark:
    return PostMark(id=entry.post.id, thread=entry.post.thread, author=entry.post.author, at=entry.at)
