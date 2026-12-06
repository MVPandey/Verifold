"""Typed posts and artifact pins on the shared board."""

from typing import Annotated, Final, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from verifold.protocol.ids import AuthorId, CommitId, PostId, RelativePath, ThreadId

__all__ = (
    'MAX_BODY',
    'MAX_BUILDS_ON',
    'MAX_FILES',
    'MAX_HEADLINE',
    'Ask',
    'Body',
    'Check',
    'CheckMethod',
    'CheckOutcome',
    'Headline',
    'Message',
    'Objection',
    'Plan',
    'Post',
    'PostBase',
    'PostKind',
    'Proposal',
    'Record',
    'Result',
    'RuledOut',
    'Task',
    'single_line',
)

MAX_HEADLINE: Final = 280
MAX_BODY: Final = 20_000
MAX_BUILDS_ON: Final = 10
MAX_FILES: Final = 32


def single_line(value: str) -> str:
    """Reject text containing line breaks."""
    if '\n' in value or '\r' in value:
        raise ValueError('Text must be a single line.')
    return value


type Headline = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_HEADLINE),
    AfterValidator(single_line),
]
type Body = Annotated[str, StringConstraints(max_length=MAX_BODY)]
type CheckMethod = Literal['rerun', 'challenge', 'code_read']
type CheckOutcome = Literal['holds', 'fails', 'inconclusive']
type PostKind = Literal[
    'plan',
    'result',
    'ruled_out',
    'ask',
    'task',
    'objection',
    'proposal',
    'check',
    'message',
]


class Record(BaseModel):
    """Immutable base model rejecting unknown fields at trust boundaries."""

    model_config = ConfigDict(frozen=True, extra='forbid')


class PostBase(Record):
    """Shared fields across all board post variants."""

    id: PostId
    thread: ThreadId
    author: AuthorId
    text: Headline
    body: Body = ''
    reply_to: PostId | None = None
    builds_on: tuple[PostId, ...] = Field(default=(), max_length=MAX_BUILDS_ON)
    commit: CommitId | None = None
    files: tuple[RelativePath, ...] = Field(default=(), max_length=MAX_FILES)
    concede: bool = False

    @model_validator(mode='after')
    def _validate_links_and_artifacts(self) -> Self:
        if self.files and self.commit is None:
            raise ValueError('files requires a commit SHA.')
        if self.concede and self.reply_to is None:
            raise ValueError('concede requires reply_to.')
        if len(set(self.files)) != len(self.files):
            raise ValueError('files must not contain duplicates.')
        if len(set(self.builds_on)) != len(self.builds_on):
            raise ValueError('builds_on must not contain duplicates.')
        if self.reply_to == self.id or self.id in self.builds_on:
            raise ValueError('A post cannot reference itself.')
        return self


class Plan(PostBase):
    """Declares the exploration front or next step the author is taking."""

    kind: Literal['plan'] = 'plan'


class Result(PostBase):
    """Reports an empirical finding or built artifact, optionally pinned to a commit."""

    kind: Literal['result'] = 'result'


class RuledOut(PostBase):
    """Records a dead end or concrete blocker so peers do not repeat it."""

    kind: Literal['ruled_out'] = 'ruled_out'


class Ask(PostBase):
    """Requests help from peers or a boundary decision from the person."""

    kind: Literal['ask'] = 'ask'


class Task(PostBase):
    """Defines a claimable unit of work for a peer seat."""

    kind: Literal['task'] = 'task'


class Objection(PostBase):
    """Challenges a substantive flaw in a target post."""

    kind: Literal['objection'] = 'objection'

    @model_validator(mode='after')
    def _require_target(self) -> Self:
        if self.reply_to is None:
            raise ValueError('objection requires reply_to.')
        return self


class Proposal(PostBase):
    """Offers a candidate synthesis for the lab question."""

    kind: Literal['proposal'] = 'proposal'


class Check(PostBase):
    """Records a reproduction, out-of-sample challenge, or code-read check."""

    kind: Literal['check'] = 'check'
    method: CheckMethod
    outcome: CheckOutcome

    @model_validator(mode='after')
    def _validate_check(self) -> Self:
        if self.reply_to is None:
            raise ValueError('check requires reply_to.')
        if self.method == 'challenge' and not self.body.strip():
            raise ValueError('challenge check requires body explaining what changed.')
        return self


class Message(PostBase):
    """Carries coordination replies or discussion inside a thread."""

    kind: Literal['message'] = 'message'


type Post = Annotated[
    Plan | Result | RuledOut | Ask | Task | Objection | Proposal | Check | Message,
    Field(discriminator='kind'),
]
