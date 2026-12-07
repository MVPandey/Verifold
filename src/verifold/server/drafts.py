"""Boundary value bundles and thread resolution for publishing board posts."""

import re
from dataclasses import dataclass
from typing import Final, Literal

from verifold.protocol.ids import PostId
from verifold.protocol.posts import CheckMethod, CheckOutcome
from verifold.society import Board
from verifold.society.errors import AdmissionRefused

__all__ = (
    'AgentPostKind',
    'CheckDraft',
    'PostDraft',
    'prepare_commit_input',
    'resolve_post_thread',
)

type AgentPostKind = Literal['plan', 'result', 'ruled_out', 'ask', 'task', 'objection', 'proposal', 'message']
_HEX_PREFIX_RE: Final = re.compile(r'^[0-9a-f]{7,64}$')
_PLACEHOLDER_COMMIT: Final = '0' * 40


def prepare_commit_input(raw: str | None, *, allow_prefix: bool) -> tuple[str | None, str | None]:
    """Return `(schema_commit, pinner_commit)`, normalizing short hex prefixes when a pinner is active."""
    if raw is None:
        return None, None
    clean = raw.strip().lower()
    if allow_prefix and _HEX_PREFIX_RE.match(clean):
        schema_val = clean if len(clean) in {40, 64} else _PLACEHOLDER_COMMIT
        return schema_val, clean
    return raw, raw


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
    commit: str | None = None
    files: tuple[str, ...] = ()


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
