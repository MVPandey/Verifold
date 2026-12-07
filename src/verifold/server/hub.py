"""Single-writer async hub coordinating live admission, disk append, and state fold."""

import asyncio
import secrets
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Final, Literal, override

from mcp.server.auth.provider import AccessToken, TokenVerifier
from pydantic import TypeAdapter, ValidationError

from verifold.protocol.events import Event, MapUpdated, NotesUpdated, Posted, TaskClaimed
from verifold.protocol.ids import AuthorId, CommitId, PostId, RelativePath, SeatId, SectionKey
from verifold.protocol.posts import CheckMethod, CheckOutcome, Post
from verifold.server.errors import ServerError
from verifold.society import Board, admit, apply, fold
from verifold.society.errors import AdmissionRefused
from verifold.store import RecordFile

__all__ = (
    'AgentPostKind',
    'CheckDraft',
    'Clock',
    'LabHub',
    'PinCommit',
    'PostDraft',
)

type Clock = Callable[[], datetime]
type PinCommit = Callable[[PostId, CommitId, Sequence[RelativePath]], Awaitable[None]]
type AgentPostKind = Literal['plan', 'result', 'ruled_out', 'ask', 'task', 'objection', 'proposal', 'message']

_POST_ADAPTER: Final[TypeAdapter[Post]] = TypeAdapter(Post)


def _utc_clock() -> datetime:
    return datetime.now(UTC)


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


def _resolve_thread(board: Board, seq: int, draft: PostDraft) -> str:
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
        pin_commit: PinCommit | None = None,
    ) -> None:
        """Initialize the hub from an open `RecordFile` by folding its committed events."""
        self._record = record
        self._board = fold(record.read())
        self._tokens: dict[SeatId, str] = {}
        if tokens is not None:
            for seat, token in tokens.items():
                self.set_seat_token(seat, token)
        self._clock = clock
        self._pin_commit = pin_commit
        self._lock = asyncio.Lock()

    @property
    def board(self) -> Board:
        """Return the latest immutable `Board` snapshot."""
        return self._board

    def now(self) -> datetime:
        """Return the current UTC timestamp clamped to never precede `board.last_at`."""
        current = self._clock()
        if self._board.last_at is not None and current < self._board.last_at:
            return self._board.last_at
        return current

    def set_seat_token(self, seat: SeatId, token: str) -> None:
        """Register or rotate a non-empty bearer token for `seat`."""
        if not token or not token.strip():
            raise ServerError('Seat bearer token must not be empty.')
        self._tokens[seat] = token

    @override
    async def verify_token(self, token: str) -> AccessToken | None:
        """Verify `token` in constant time per registered seat."""
        if not token:
            return None
        candidate = token.encode('utf-8')
        matched: SeatId | None = None
        for seat_id, expected in self._tokens.items():
            if secrets.compare_digest(candidate, expected.encode('utf-8')):
                matched = seat_id
        return AccessToken(token=token, client_id=matched, scopes=[]) if matched is not None else None

    async def commit[E: Event](self, build: Callable[[Board, int, datetime], E]) -> E:
        """Build, admit, persist, and fold one event atomically under cancellation shielding."""
        async with self._lock:
            at = self.now()
            seq = self._board.seq + 1
            try:
                event = build(self._board, seq, at)
            except ValidationError as error:
                messages = '. '.join(item['msg'] for item in error.errors())
                raise ServerError(f'Invalid input: {messages}') from error
            admit(self._board, event)
            if isinstance(event, Posted) and event.post.commit is not None and self._pin_commit is not None:
                await self._pin_commit(event.post.id, event.post.commit, event.post.files)
            write_task = asyncio.create_task(asyncio.to_thread(self._record.append, event))
            try:
                await asyncio.shield(write_task)
            except asyncio.CancelledError:
                await write_task
                self._board = apply(self._board, event)
                raise
            self._board = apply(self._board, event)
            return event

    async def record_post(self, author: AuthorId, draft: PostDraft) -> Posted:
        """Resolve thread/title rules and append a `Posted` event."""

        def build(board: Board, seq: int, at: datetime) -> Posted:
            fields = {k: v for k, v in asdict(draft).items() if k not in {'title', 'thread'}}
            payload = {**fields, 'id': f'p-{seq}', 'thread': _resolve_thread(board, seq, draft), 'author': author}
            return Posted(seq=seq, at=at, post=_POST_ADAPTER.validate_python(payload), title=draft.title)

        return await self.commit(build)

    async def record_check(self, author: AuthorId, draft: CheckDraft) -> Posted:
        """Append a `Check` post in `draft.target`'s thread."""

        def build(board: Board, seq: int, at: datetime) -> Posted:
            entry = board.post_entry(draft.target)
            if entry is None:
                raise AdmissionRefused(f'Unknown target post {draft.target}.')
            fields = {k: v for k, v in asdict(draft).items() if k != 'target'}
            post = _POST_ADAPTER.validate_python(
                {
                    'kind': 'check',
                    'id': f'p-{seq}',
                    'thread': entry.post.thread,
                    'author': author,
                    'reply_to': draft.target,
                    **fields,
                }
            )
            return Posted(seq=seq, at=at, post=post)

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
