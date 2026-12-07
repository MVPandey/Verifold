"""Epistemic standing, active seat fronts, and single-proposal supersession."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from verifold.protocol.ids import PERSON, AuthorId, PostId, SeatId
from verifold.protocol.posts import Check, Objection, Plan, Proposal, Result
from verifold.society.board import Board, PostEntry

__all__ = (
    'FrontView',
    'ProposalView',
    'Standing',
    'active_fronts',
    'active_proposals',
    'author_family',
    'default_artifact_post',
    'is_standing',
    'standings',
)

type Standing = Literal['conceded', 'disputed', 'upheld', 'checked', 'open']
_STANDING_RANK: dict[Standing, int] = {'upheld': 3, 'checked': 2, 'open': 1, 'disputed': 0, 'conceded': -1}


@dataclass(frozen=True, slots=True)
class ProposalView:
    """Latest non-withdrawn synthesis proposal for one author."""

    entry: PostEntry
    standing: Standing


@dataclass(frozen=True, slots=True)
class FrontView:
    """Current exploration front for one active seat."""

    seat: SeatId
    family: str
    headline: str
    plan_id: PostId | None


def author_family(board: Board, author: AuthorId) -> str:
    """Return the model family of `author`, or `'person'` for the human owner."""
    if author == PERSON:
        return PERSON
    seat = board.seat(author)
    return seat.family if seat is not None else author


def is_standing(value: Standing) -> bool:
    """Return True when a post is neither withdrawn (`conceded`) nor `disputed`."""
    return value not in {'conceded', 'disputed'}


def _evaluate_peer_replies(board: Board, entry: PostEntry, replies: Sequence[PostEntry]) -> Standing:
    target_author = entry.post.author
    target_family = author_family(board, target_author)
    challenges: list[tuple[int, AuthorId]] = []
    holding_checks: list[tuple[int, AuthorId, str, str]] = []

    for reply in replies:
        if reply.post.author == target_author:
            continue
        reply_post = reply.post
        if isinstance(reply_post, Objection):
            challenges.append((reply.seq, reply_post.author))
        elif isinstance(reply_post, Check):
            if reply_post.outcome == 'fails':
                challenges.append((reply.seq, reply_post.author))
            elif reply_post.outcome == 'holds':
                holding_checks.append(
                    (reply.seq, reply_post.author, author_family(board, reply_post.author), reply_post.method)
                )

    unresolved = any(
        not any(
            check_seq > challenge_seq
            and checker != challenger
            and checker_family != target_family
            and method in {'rerun', 'challenge'}
            for check_seq, checker, checker_family, method in holding_checks
        )
        for challenge_seq, challenger in challenges
    )
    if unresolved:
        return 'disputed'
    if any(
        checker_family != target_family and method in {'rerun', 'challenge'}
        for _seq, _checker, checker_family, method in holding_checks
    ):
        return 'upheld'
    return 'checked' if holding_checks else 'open'


def standings(board: Board) -> dict[PostId, Standing]:
    """
    Compute the standing of every post on `board` in chronological precedence order.

    Precedence runs `conceded` > `disputed` > `upheld` > `checked` > `open`.
    """
    by_id = {entry.post.id: entry for entry in board.posts}
    conceded_ids = {
        post.reply_to
        for entry in board.posts
        if (post := entry.post).concede
        and post.reply_to is not None
        and (target := by_id.get(post.reply_to)) is not None
        and target.post.author == post.author
    }

    replies_by_target: dict[PostId, list[PostEntry]] = defaultdict(list)
    for entry in board.posts:
        reply_to = entry.post.reply_to
        if reply_to is not None and entry.post.id not in conceded_ids:
            replies_by_target[reply_to].append(entry)

    return {
        entry.post.id: (
            'conceded'
            if entry.post.id in conceded_ids
            else _evaluate_peer_replies(board, entry, replies_by_target[entry.post.id])
        )
        for entry in board.posts
    }


def active_proposals(board: Board, post_standings: Mapping[PostId, Standing] | None = None) -> tuple[ProposalView, ...]:
    """Return at most one latest non-conceded proposal per author."""
    resolved = post_standings if post_standings is not None else standings(board)
    latest_by_author: dict[AuthorId, PostEntry] = {}
    for entry in board.posts:
        if isinstance(entry.post, Proposal) and resolved[entry.post.id] != 'conceded':
            latest_by_author[entry.post.author] = entry
    return tuple(ProposalView(entry=entry, standing=resolved[entry.post.id]) for entry in latest_by_author.values())


def active_fronts(board: Board, post_standings: Mapping[PostId, Standing] | None = None) -> tuple[FrontView, ...]:
    """Return each active seat's latest standing plan, falling back to `starting_angle`."""
    resolved = post_standings if post_standings is not None else standings(board)
    latest_plan: dict[AuthorId, PostEntry] = {}
    for entry in board.posts:
        if isinstance(entry.post, Plan) and is_standing(resolved[entry.post.id]):
            latest_plan[entry.post.author] = entry

    fronts: list[FrontView] = []
    for seat in board.seats:
        if not seat.active:
            continue
        plan_entry = latest_plan.get(seat.id)
        fronts.append(
            FrontView(
                seat=seat.id,
                family=seat.family,
                headline=plan_entry.post.text
                if plan_entry is not None
                else (seat.starting_angle or '(no plan posted yet)'),
                plan_id=plan_entry.post.id if plan_entry is not None else None,
            )
        )
    return tuple(fronts)


def default_artifact_post(board: Board) -> PostId | None:
    """Return the strongest standing commit-bearing `Proposal` (or `Result` fallback) on `board`."""
    resolved = standings(board)
    proposals = [
        (view.standing, view.entry)
        for view in active_proposals(board, resolved)
        if view.entry.post.commit is not None and is_standing(view.standing)
    ]
    if proposals:
        _, best = max(proposals, key=lambda pair: (_STANDING_RANK[pair[0]], pair[1].seq))
        return best.post.id

    results = [
        (resolved[entry.post.id], entry)
        for entry in board.posts
        if isinstance(entry.post, Result) and entry.post.commit is not None and is_standing(resolved[entry.post.id])
    ]
    if results:
        _, best = max(results, key=lambda pair: (_STANDING_RANK[pair[0]], pair[1].seq))
        return best.post.id
    return None
