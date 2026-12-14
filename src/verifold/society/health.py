"""Pure unanswered-ask, milestone-wait, and swarm-balance projections."""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from verifold.protocol.ids import PERSON, PostId
from verifold.protocol.posts import Ask, Check, Objection, Proposal, Result, RuledOut
from verifold.society.board import Board, PostEntry
from verifold.society.standing import is_standing, standings
from verifold.society.tasks import task_views

__all__ = (
    'SwarmHealth',
    'WaitTarget',
    'milestone_since',
    'swarm_health',
    'unanswered_asks',
)

type WaitTarget = Literal['any', 'ask', 'proposal', 'progress', 'closed']


@dataclass(frozen=True, slots=True)
class SwarmHealth:
    """Macro exploration and collaboration counters derived from `Board`."""

    thread_count: int
    busiest_thread_share: float
    cross_seat_builds: int
    open_tasks: int


def unanswered_asks(board: Board) -> tuple[PostEntry, ...]:
    """Return standing `Ask` posts that have received no reply from `person`."""
    resolved = standings(board)
    person_replied: set[PostId] = {
        entry.post.reply_to
        for entry in board.posts
        if entry.post.author == PERSON and entry.post.reply_to is not None and resolved[entry.post.id] != 'conceded'
    }
    return tuple(
        entry
        for entry in board.posts
        if isinstance(entry.post, Ask)
        and entry.post.author != PERSON
        and is_standing(resolved[entry.post.id])
        and entry.post.id not in person_replied
    )


def swarm_health(board: Board, now: datetime) -> SwarmHealth:
    """Compute macro thread-concentration and cross-pollination indicators."""
    counts = Counter(entry.post.thread for entry in board.posts)
    total_posts = len(board.posts)
    busiest = (max(counts.values()) / total_posts) if counts and total_posts > 0 else 0.0

    by_id = {entry.post.id: entry.post.author for entry in board.posts}
    cross_builds = sum(
        1
        for entry in board.posts
        if any(by_id.get(ref_id) not in {None, entry.post.author} for ref_id in entry.post.builds_on)
    )
    open_count = sum(1 for item in task_views(board, now) if item.status == 'open')
    return SwarmHealth(
        thread_count=len(board.threads),
        busiest_thread_share=busiest,
        cross_seat_builds=cross_builds,
        open_tasks=open_count,
    )


def milestone_since(board: Board, since: int, until: WaitTarget) -> str | None:
    """Wake for the requested milestone. Progress adds new evidence and seat exits."""
    if board.state == 'closed' and until in {'any', 'progress', 'closed'}:
        return 'closed'
    if until in {'any', 'progress', 'ask'} and any(entry.seq > since for entry in unanswered_asks(board)):
        return 'ask'
    progress = False
    if until in {'any', 'progress', 'proposal'}:
        resolved = standings(board)
        for entry in reversed(board.posts):
            if entry.seq <= since:
                break
            post = entry.post
            if post.concede or isinstance(post, Result | RuledOut | Check | Objection):
                progress = True
            if isinstance(post, Proposal) and is_standing(resolved[post.id]):
                return 'proposal'
            if (
                isinstance(post, Check)
                and post.reply_to is not None
                and (target := board.post_entry(post.reply_to)) is not None
                and isinstance(target.post, Proposal)
                and resolved[target.post.id] == 'upheld'
            ):
                return 'proposal'
    if until == 'progress' and (progress or any(s.left_seq > since for s in board.seats)):
        return 'progress'
    return None
