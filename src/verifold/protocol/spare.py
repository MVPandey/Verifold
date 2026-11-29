"""
The person's grant of spare seats: how many agents the lab's coordinator may add by itself, and of which kinds.

A lab records the grant as an event, and the person's settings file for all projects can hold one for new labs.
"""

from typing import Annotated, Self

from pydantic import Field, StringConstraints, model_validator

from verifold.protocol.agents import MAX_AGENTS, TypedId
from verifold.protocol.record import Record

type HarnessKey = Annotated[TypedId, StringConstraints(max_length=40)]
"""The key of a harness of this computer, as one printable line."""


class SeatChoice(Record):
    """
    One kind of seat that the person's grant of spare seats lets the coordinator add.

    It names a harness, and the model, the effort, and the mode that the seat has. `None` is the harness's default,
    or the lab's auto mode choice for the mode. A seat matches a choice when it names the same four values.
    """

    harness: HarnessKey
    model: TypedId | None = None
    effort: TypedId | None = None
    mode: TypedId | None = None


MAX_SEAT_CHOICES = 10
"""The most kinds of seat that one grant of spare seats names."""


class SeatGrant(Record):
    """
    The person's grant of spare seats: how many agents the coordinator may add by itself, and of which kinds.

    Inside the grant, the coordinator's request to add an agent takes effect at once, without the person's yes. A
    new grant replaces the earlier one and counts its seats again. Zero seats take the grant back.
    """

    seats: int = Field(ge=0, le=MAX_AGENTS)
    choices: tuple[SeatChoice, ...] = Field(default=(), max_length=MAX_SEAT_CHOICES)

    @model_validator(mode='after')
    def _a_grant_names_its_kinds(self) -> Self:
        if self.seats and not self.choices:
            raise ValueError('A grant of spare seats names at least one kind of seat: a harness with its model.')
        return self
