"""Single-writer async hub coordinating live admission, disk append, and state fold."""

import asyncio
import secrets
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Final, Literal, override

from mcp.server.auth.provider import AccessToken, TokenVerifier
from pydantic import TypeAdapter

from verifold.protocol.events import Event, MapUpdated, NotesUpdated, OneLine, Posted, TaskClaimed
from verifold.protocol.ids import AuthorId, CommitId, PostId, RelativePath, SeatId, SectionKey, ThreadId
from verifold.protocol.posts import Body, Check, CheckMethod, CheckOutcome, Headline, Post, Record
from verifold.society import Board, admit, apply, fold
from verifold.society.errors import AdmissionRefused
from verifold.store import RecordFile

__all__ = (
    'AgentPostKind',
    'CheckDraft',
    'Clock',
    'LabHub',
    'PostDraft',
)

type Clock = Callable[[], datetime]
type AgentPostKind = Literal['plan', 'result', 'ruled_out', 'ask', 'task', 'objection', 'proposal', 'message']

_POST_ADAPTER: Final[TypeAdapter[Post]] = TypeAdapter(Post)


def _utc_clock() -> datetime:
    return datetime.now(UTC)


class PostDraft(Record):
    """Validated MCP boundary input for publishing a non-check post."""

    kind: AgentPostKind
    text: Headline
    body: Body = ''
    thread: ThreadId | None = None
    title: OneLine | None = None
    reply_to: PostId | None = None
    builds_on: tuple[PostId, ...] = ()
    commit: CommitId | None = None
    files: tuple[RelativePath, ...] = ()
    concede: bool = False


class CheckDraft(Record):
    """Validated MCP boundary input for recording a peer check."""

    target: PostId
    method: CheckMethod
    outcome: CheckOutcome
    text: Headline
    body: Body = ''
    commit: CommitId | None = None
    files: tuple[RelativePath, ...] = ()


def _resolve_thread(board: Board, seq: int, draft: PostDraft) -> ThreadId:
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


class LabHub(TokenVerifier):
    """Serializes society writes under one lock and verifies per-seat bearer tokens."""

    def __init__(
        self,
        record: RecordFile,
        tokens: Mapping[SeatId, str] | None = None,
        clock: Clock = _utc_clock,
    ) -> None:
        """Initialize the hub from an open `RecordFile` by folding its committed events."""
        self._record = record
        self._board = fold(record.read())
        self._tokens: dict[SeatId, str] = dict(tokens) if tokens is not None else {}
        self._clock = clock
        self._lock = asyncio.Lock()

    @property
    def board(self) -> Board:
        """Return the latest immutable `Board` snapshot."""
        return self._board

    def now(self) -> datetime:
        """Return the current UTC timestamp clamped to never precede `board.last_at`."""
        raw = self._clock()
        current = raw if raw.tzinfo is not None else raw.replace(tzinfo=UTC)
        if self._board.last_at is not None and current < self._board.last_at:
            return self._board.last_at
        return current

    def set_seat_token(self, seat: SeatId, token: str) -> None:
        """Register or rotate the bearer token for `seat`."""
        self._tokens[seat] = token

    @override
    async def verify_token(self, token: str) -> AccessToken | None:
        """Verify `token` in constant time per registered seat."""
        candidate = token.encode('utf-8')
        matched: SeatId | None = None
        for seat_id, expected in self._tokens.items():
            if secrets.compare_digest(candidate, expected.encode('utf-8')):
                matched = seat_id
        return AccessToken(token=token, client_id=matched, scopes=[]) if matched is not None else None

    async def commit[E: Event](self, build: Callable[[Board, int, datetime], E]) -> E:
        """Build, admit, persist, and fold one event atomically."""
        async with self._lock:
            at = self.now()
            seq = self._board.seq + 1
            event = build(self._board, seq, at)
            admit(self._board, event, at)
            await asyncio.to_thread(self._record.append, event)
            self._board = apply(self._board, event)
            return event

    async def record_post(self, author: AuthorId, draft: PostDraft) -> Posted:
        """Resolve thread/title rules and append a `Posted` event."""

        def build(board: Board, seq: int, at: datetime) -> Posted:
            payload = {
                **draft.model_dump(exclude={'title', 'thread'}),
                'id': f'p-{seq}',
                'thread': _resolve_thread(board, seq, draft),
                'author': author,
            }
            return Posted(seq=seq, at=at, post=_POST_ADAPTER.validate_python(payload), title=draft.title)

        return await self.commit(build)

    async def record_check(self, author: AuthorId, draft: CheckDraft) -> Posted:
        """Append a `Check` post in `draft.target`'s thread."""

        def build(board: Board, seq: int, at: datetime) -> Posted:
            entry = board.post_entry(draft.target)
            if entry is None:
                raise AdmissionRefused(f'Unknown target post {draft.target}.')
            check_post = Check(
                id=f'p-{seq}',
                thread=entry.post.thread,
                author=author,
                reply_to=draft.target,
                **draft.model_dump(exclude={'target'}),
            )
            return Posted(seq=seq, at=at, post=check_post)

        return await self.commit(build)

    async def claim_task(self, agent: SeatId, task: PostId, *, release: bool = False) -> TaskClaimed:
        """Claim, renew, or release `task` for `agent`."""
        return await self.commit(
            lambda _b, seq, at: TaskClaimed(seq=seq, at=at, task=task, agent=agent, released=release)
        )

    async def update_map(self, author: AuthorId, section: SectionKey, content: str, expected_rev: int) -> MapUpdated:
        """Write `section` at `expected_rev + 1`."""
        if expected_rev < 0:
            raise AdmissionRefused('rev must be 0 for a new section or the current positive rev.')
        return await self.commit(
            lambda _b, seq, at: MapUpdated(
                seq=seq, at=at, author=author, section=section, content=content, rev=expected_rev + 1
            )
        )

    async def update_notes(self, agent: SeatId, content: str) -> NotesUpdated:
        """Replace `agent`'s compaction scratchpad."""
        return await self.commit(lambda _b, seq, at: NotesUpdated(seq=seq, at=at, agent=agent, content=content))
