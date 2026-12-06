"""Permanent dead-end and obstacle registry projected from `RuledOut` posts."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from verifold.protocol.ids import PostId
from verifold.protocol.posts import Plan, Result, RuledOut
from verifold.society.board import Board, PostEntry
from verifold.society.standing import Standing, is_standing, standings

__all__ = (
    'ObstacleStatus',
    'ObstacleView',
    'obstacle_views',
)

type ObstacleStatus = Literal['open', 'taken_up', 'resolved']


@dataclass(frozen=True, slots=True)
class ObstacleView:
    """One non-withdrawn `RuledOut` entry in the permanent dead-end registry."""

    entry: PostEntry
    status: ObstacleStatus
    by: PostId | None = None


def obstacle_views(
    board: Board,
    post_standings: Mapping[PostId, Standing] | None = None,
) -> tuple[ObstacleView, ...]:
    """
    Return all non-withdrawn `RuledOut` posts with their current status.

    Resolved obstacles stay in the returned tuple so later seats never repeat dead ends.
    """
    resolved = post_standings if post_standings is not None else standings(board)
    resolved_by: dict[PostId, PostId] = {}
    taken_up_by: dict[PostId, PostId] = {}

    for entry in board.posts:
        post = entry.post
        if not is_standing(resolved[post.id]):
            continue
        if isinstance(post, Result):
            for target_id in post.builds_on:
                resolved_by[target_id] = post.id
        elif isinstance(post, Plan):
            for target_id in post.builds_on:
                taken_up_by[target_id] = post.id

    views: list[ObstacleView] = []
    for entry in board.posts:
        if not isinstance(entry.post, RuledOut):
            continue
        post_id = entry.post.id
        if resolved[post_id] == 'conceded':
            continue
        if post_id in resolved_by:
            views.append(ObstacleView(entry=entry, status='resolved', by=resolved_by[post_id]))
        elif post_id in taken_up_by:
            views.append(ObstacleView(entry=entry, status='taken_up', by=taken_up_by[post_id]))
        else:
            views.append(ObstacleView(entry=entry, status='open'))
    return tuple(views)
