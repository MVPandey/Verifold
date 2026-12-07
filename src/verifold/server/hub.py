"""Single-writer async hub coordinating live admission, disk append, and state fold."""

import asyncio
import secrets
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Final, override

from mcp.server.auth.provider import AccessToken, TokenVerifier
from pydantic import TypeAdapter, ValidationError

from verifold.protocol.events import Event, MapUpdated, NotesUpdated, Posted, TaskClaimed
from verifold.protocol.ids import AuthorId, CommitId, PostId, RelativePath, SeatId, SectionKey
from verifold.protocol.posts import Post
from verifold.server.drafts import CheckDraft, PostDraft, prepare_commit_input, resolve_post_thread
from verifold.server.errors import ServerError
from verifold.society import Board, admit, apply, fold
from verifold.society.errors import AdmissionRefused
from verifold.store import RecordFile

__all__ = (
    'Clock',
    'LabHub',
    'PinCommit',
)

type Clock = Callable[[], datetime]
type PinCommit = Callable[[PostId, str, Sequence[RelativePath]], Awaitable[CommitId]]

_POST_ADAPTER: Final[TypeAdapter[Post]] = TypeAdapter(Post)


def _utc_clock() -> datetime:
    return datetime.now(UTC)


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
        self._waiters: set[asyncio.Event] = set()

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

    def notify(self) -> None:
        """Wake all listeners waiting on `wait_until`."""
        for waiter in self._waiters:
            waiter.set()

    async def wait_until(self, predicate: Callable[[Board], bool], timeout: float | None = None) -> Board:
        """Block until `predicate(self.board)` returns True or `timeout` elapses."""
        if predicate(self._board):
            return self._board
        waiter = asyncio.Event()
        self._waiters.add(waiter)
        try:
            async with asyncio.timeout(timeout):
                while not predicate(self._board):
                    await waiter.wait()
                    waiter.clear()
            return self._board
        finally:
            self._waiters.discard(waiter)

    def set_seat_token(self, seat: SeatId, token: str) -> None:
        """Register or rotate a non-empty bearer token for `seat`."""
        if not token or not token.strip():
            raise ServerError('Seat bearer token must not be empty.')
        self._tokens[seat] = token

    def revoke_seat_token(self, seat: SeatId) -> None:
        """Revoke any active bearer token registered for `seat`."""
        self._tokens.pop(seat, None)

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

    async def commit[E: Event](self, build: Callable[[Board, int, datetime], E], *, raw_commit: str | None = None) -> E:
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
                full = await self._pin_commit(event.post.id, raw_commit or event.post.commit, event.post.files)
                if full != event.post.commit:
                    event = event.model_copy(update={'post': event.post.model_copy(update={'commit': full})})
            write_task = asyncio.create_task(asyncio.to_thread(self._record.append, event))
            try:
                await asyncio.shield(write_task)
            except asyncio.CancelledError:
                await write_task
                self._board = apply(self._board, event)
                self.notify()
                raise
            self._board = apply(self._board, event)
            self.notify()
            return event

    async def record_post(self, author: AuthorId, draft: PostDraft) -> Posted:
        """Resolve thread/title rules and append a `Posted` event."""
        schema_sha, raw_sha = prepare_commit_input(draft.commit, allow_prefix=self._pin_commit is not None)

        def build(board: Board, seq: int, at: datetime) -> Posted:
            fields = {k: v for k, v in asdict(draft).items() if k not in {'title', 'thread'}}
            fields['commit'] = schema_sha
            payload = {**fields, 'id': f'p-{seq}', 'thread': resolve_post_thread(board, seq, draft), 'author': author}
            return Posted(seq=seq, at=at, post=_POST_ADAPTER.validate_python(payload), title=draft.title)

        return await self.commit(build, raw_commit=raw_sha)

    async def record_check(self, author: AuthorId, draft: CheckDraft) -> Posted:
        """Append a `Check` post in `draft.target`'s thread."""
        schema_sha, raw_sha = prepare_commit_input(draft.commit, allow_prefix=self._pin_commit is not None)

        def build(board: Board, seq: int, at: datetime) -> Posted:
            entry = board.post_entry(draft.target)
            if entry is None:
                raise AdmissionRefused(f'Unknown target post {draft.target}.')
            fields = {k: v for k, v in asdict(draft).items() if k != 'target'}
            fields['commit'] = schema_sha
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

        return await self.commit(build, raw_commit=raw_sha)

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
