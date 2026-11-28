"""
The name and the picture that Verifold gives an agent when it joins.

An agent that chose no name used to have its seat's label for a name: the harness and the model, such as
"Codex · gpt-6.2-sol 2". Now Verifold gives each agent that it starts a name from a fixed list and a picture when the
agent joins, and the record keeps both with the agent. So the agents, the desk, and the person use the same name. The
agent can still choose a name and a picture with `profile`, and they show in place of the given ones.

A name and a picture are a label. A name of the list is a tree, which says nothing about a task, a rank, or a model.
"""

from itertools import product
from math import lcm
from typing import Final, get_args

from verifold.protocol.agents import Color, Picture, Shape, Symbol
from verifold.protocol.ids import AgentId
from verifold.society.board import Board
from verifold.society.names import refusal

GIVEN_NAMES: Final = (
    'Alder',
    'Birch',
    'Cedar',
    'Elm',
    'Fig',
    'Hazel',
    'Larch',
    'Oak',
    'Rowan',
    'Teak',
    'Pine',
    'Myrtle',
    'Walnut',
    'Neem',
    'Sumac',
    'Kapok',
    'Quince',
    'Ginkgo',
    'Dogwood',
    'Jarrah',
    'Aspen',
    'Beech',
    'Olive',
    'Holly',
    'Linden',
    'Poplar',
    'Cherry',
    'Plum',
    'Mango',
    'Hickory',
    'Acacia',
    'Banyan',
    'Chestnut',
    'Mulberry',
    'Almond',
    'Pecan',
    'Lime',
    'Tupelo',
    'Hornbeam',
    'Boxwood',
    'Catalpa',
    'Tamarack',
    'Kauri',
    'Deodar',
    'Zelkova',
    'Ash',
    'Medlar',
    'Sassafras',
)
"""
The names that Verifold gives, in the order that it gives them. The first twenty begin with twenty different letters,
so the agents of a lab are easy to tell apart. Each one is a name that an agent could choose.
"""

_COLORS: Final[tuple[Color, ...]] = (
    '#f08c3a',
    '#3d9be9',
    '#e05a9c',
    '#3fb56b',
    '#e3b341',
    '#7d8bd9',
    '#2bb3a3',
    '#e8674f',
)
# The colors in the order that Verifold gives them. Two agents that join six apart get the same shape, and the later
# one gets the color two places before the earlier one's. So no color here is close to the color two places before
# it, as orange is to red or blue to violet.

_SHAPES: Final[tuple[Shape, ...]] = get_args(Shape.__value__)
_SYMBOLS: Final[tuple[Symbol, ...]] = get_args(Symbol.__value__)


def _pictures() -> tuple[Picture, ...]:
    # A turn through the shapes, the colors, and the symbols at the same time, and then every other picture.
    turn = (
        Picture(
            shape=_SHAPES[step % len(_SHAPES)],
            color=_COLORS[step % len(_COLORS)],
            symbol=_SYMBOLS[step % len(_SYMBOLS)],
        )
        for step in range(lcm(len(_SHAPES), len(_COLORS), len(_SYMBOLS)))
    )
    every = (
        Picture(shape=shape, color=color, symbol=symbol) for shape, color, symbol in product(_SHAPES, _COLORS, _SYMBOLS)
    )
    return tuple(dict.fromkeys((*turn, *every)))


PICTURES: Final = _pictures()
"""
Every picture, in the order that Verifold gives them. In the first 120, each picture has another shape, another
color, and another symbol than the one before it. Every other picture follows.
"""


def name_for(board: Board, agent_id: AgentId) -> str | None:
    """
    Return the name that Verifold gives an agent when it joins, or `None` when no name of the list is free.

    It is the first name of `GIVEN_NAMES` that the agent could choose, as `names.refusal` says: no other agent has or
    had a name that it reads as, such as the name that the person gave an invited agent, it is no reserved word, and
    it is no harness or model that the lab knows. `board` holds the agent already, so that its own seat counts too.
    A name that an agent held stays its own, so Verifold never gives it again. The name depends only on the record
    before the agent, so a replay of the record gives every agent the same name.
    """
    return next((name for name in GIVEN_NAMES if refusal(board, agent_id, name) is None), None)


def picture_for(board: Board, agent_id: AgentId) -> Picture:
    """
    Return the picture that Verifold gives an agent when it joins.

    It is the first picture of `PICTURES` that no other agent of the lab shows now, as its own or as a given one,
    also an agent that left. When every picture shows, it is the picture of the agent's place in the order of the
    agents. It depends only on the record before the agent.
    """
    shown = {board.shown_picture(joined.agent.id) for joined in board.agents if joined.agent.id != agent_id}
    place = sum(joined.agent.id != agent_id for joined in board.agents)
    return next((picture for picture in PICTURES if picture not in shown), PICTURES[place % len(PICTURES)])
