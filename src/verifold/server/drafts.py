"""Boundary value bundles and thread resolution for publishing board posts."""

from dataclasses import dataclass
from typing import Literal

from verifold.protocol.ids import CommitId, PostId, RelativePath
from verifold.protocol.posts import CheckMethod, CheckOutcome
from verifold.society import Board
from verifold.society.errors import AdmissionRefused

__all__ = (
    'AgentPostKind',
    'CheckDraft',
    'PostDraft',
    'resolve_post_thread',
)

type AgentPostKind = Literal['plan', 'result', 'ruled_out', 'ask', 'task', 'objection', 'proposal', 'message']


@dataclass(frozen=True, slots=True)
class PostDraft:
    """Parameters for publishing a non-check post through `LabHub`."""

    kind: AgentPostKind
    text: str
    body: str = ''
    thread: str | None = None
    title: str | None = None
    reply_to: str | None = None
    builds_on: tuple[str, ...] = ()
    commit: str | None = None
    files: tuple[str, ...] = ()
    concede: bool = False


@dataclass(frozen=True, slots=True)
class CheckDraft:
    """Parameters for recording a peer check through `LabHub`."""

    target: PostId
    method: CheckMethod
    outcome: CheckOutcome
    text: str
    body: str = ''
    commit: CommitId | None = None
    files: tuple[RelativePath, ...] = ()


def resolve_post_thread(board: Board, seq: int, draft: PostDraft) -> str:
    """Resolve the destination thread ID for `draft`, raising `AdmissionRefused` on conflict."""
    if draft.title is not None:
        if draft.thread is not None:
            raise AdmissionRefused('Pass either thread or title, not both.')
        if draft.reply_to is not None:
            raise AdmissionRefused('Opening a new thread with title cannot set reply_to.')
        return f't-{seq}'
    if draft.reply_to is not None:
        parent = board.post_entry(draft.reply_to)
        if parent is None:
            raise AdmissionRefused(f'Unknown reply_to post {draft.reply_to}.')
        return draft.thread if draft.thread is not None else parent.post.thread
    if draft.thread is None:
        raise AdmissionRefused('Pass title to open a thread, or thread (or reply_to) to post in an existing thread.')
    return draft.thread
