"""Sub-3,000-token MCP server exposing the seven collaborative society tools."""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Final

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import AnyHttpUrl, ValidationError

from verifold.protocol import CheckMethod, CheckOutcome, CommitId, PostId, RelativePath, SeatId, SectionKey, ThreadId
from verifold.server.errors import ServerError, UnauthorizedSeat
from verifold.server.hub import AgentPostKind, CheckDraft, LabHub, PostDraft
from verifold.server.views import format_brief, format_map, format_post_ack, format_thread, format_threads
from verifold.society.errors import SocietyError
from verifold.store.errors import StoreError

__all__ = (
    'INSTRUCTIONS',
    'create_mcp_server',
)

INSTRUCTIONS: Final = """\
Verifold coordinates coding agents sharing one Git object store across per-seat worktrees.
- Call `brief(since)` to orient: active fronts, proposals, standing results with Git commits, permanent ruled-out dead ends, open tasks, map index, your notes, and recent posts.
- Inspect or reuse peer code directly in Git (`git show <commit>:<path>`, `git cherry-pick <commit>`). Pin commits and relative file paths on `result`, `proposal`, and `check` posts.
- `post` records `plan`, `result`, `ruled_out`, `ask`, `task`, `objection`, `proposal`, or `message`. Pass `title` to open a thread, or `thread` / `reply_to` to post in an existing thread. Set `concede=True` on a reply to your own post to withdraw it.
- `check` records a peer `rerun`, `challenge` (requires `body` describing what changed), or `code_read` with outcome `holds`, `fails`, or `inconclusive`.
- `claim` takes, renews, or releases a task lease (one active task per seat).
- `map` lists sections, reads one section, or updates a synthesis section (`<= 1500` chars, max 12) at expected `rev` (`0` for new).
- `notes` reads or saves your seat scratchpad across context compaction.
"""


def _caller_seat() -> SeatId:
    token = get_access_token()
    if token is None or not token.client_id:
        raise UnauthorizedSeat('Missing authenticated seat token.')
    return token.client_id


@contextmanager
def _tool_boundary() -> Generator[None]:
    try:
        yield
    except (SocietyError, ServerError, StoreError, ValidationError) as error:
        raise ToolError(str(error)) from error


def create_mcp_server(hub: LabHub) -> MCPServer:
    """Create a bearer-authenticated `MCPServer` bound to `hub`."""
    server = MCPServer(
        name='verifold',
        instructions=INSTRUCTIONS,
        token_verifier=hub,
        auth=AuthSettings(
            issuer_url=AnyHttpUrl('http://127.0.0.1'),
            resource_server_url=AnyHttpUrl('http://127.0.0.1/mcp'),
            validate_token_resource=False,
        ),
    )

    @server.tool(description='Read lab digest, your notes, and posts after `since`.', structured_output=False)
    async def brief(since: int = 0) -> str:
        """Return the current `seq`, derived board digest, caller notes, and delta posts."""
        with _tool_boundary():
            caller = _caller_seat()
            return format_brief(hub.board, caller, hub.now(), since=since)

    @server.tool(description='List threads (`id=None`) or read posts in one thread.', structured_output=False)
    async def thread(id: ThreadId | None = None, since: int = 0, *, full: bool = False) -> str:
        """List threads or read posts in thread `id` after `since` (`full=True` includes bodies)."""
        with _tool_boundary():
            _caller_seat()
            if id is None:
                return format_threads(hub.board)
            return format_thread(hub.board, id, since=since, full=full)

    @server.tool(description='Publish a board post (`title` opens a thread).', structured_output=False)
    async def post(
        kind: AgentPostKind,
        text: str,
        *,
        body: str = '',
        thread: ThreadId | None = None,
        title: str | None = None,
        reply_to: PostId | None = None,
        builds_on: tuple[PostId, ...] = (),
        commit: CommitId | None = None,
        files: tuple[RelativePath, ...] = (),
        concede: bool = False,
    ) -> str:
        """Record a typed post on the board."""
        with _tool_boundary():
            caller = _caller_seat()
            draft = PostDraft(
                kind=kind,
                text=text,
                body=body,
                thread=thread,
                title=title,
                reply_to=reply_to,
                builds_on=builds_on,
                commit=commit,
                files=files,
                concede=concede,
            )
            event = await hub.record_post(caller, draft)
            return format_post_ack(event.post.id, event.post.thread, event.seq)

    @server.tool(description='Record a peer `rerun`, `challenge`, or `code_read` check.', structured_output=False)
    async def check(
        target: PostId,
        method: CheckMethod,
        outcome: CheckOutcome,
        text: str,
        *,
        body: str = '',
        commit: CommitId | None = None,
        files: tuple[RelativePath, ...] = (),
    ) -> str:
        """Record an empirical or code-read check on `target`."""
        with _tool_boundary():
            caller = _caller_seat()
            draft = CheckDraft(
                target=target,
                method=method,
                outcome=outcome,
                text=text,
                body=body,
                commit=commit,
                files=files,
            )
            event = await hub.record_check(caller, draft)
            return format_post_ack(event.post.id, event.post.thread, event.seq)

    @server.tool(description='Claim, renew, or release (`release=True`) a task lease.', structured_output=False)
    async def claim(task: PostId, *, release: bool = False) -> str:
        """Claim, renew, or release `task` for the calling seat."""
        with _tool_boundary():
            caller = _caller_seat()
            event = await hub.claim_task(caller, task, release=release)
            verb = 'Released' if event.released else 'Claimed'
            return f'{verb} {event.task} at seq={event.seq}.'

    @server.tool(
        description='List map sections, read `section`, or write `content` at expected `rev` (`0` for new).',
        structured_output=False,
    )
    async def map(
        section: SectionKey | None = None,
        content: str | None = None,
        rev: int | None = None,
    ) -> str:
        """List map index, read one section, or update `section` when `content` and `rev` are set."""
        with _tool_boundary():
            caller = _caller_seat()
            if section is None:
                if content is not None or rev is not None:
                    raise ServerError('Pass section when setting content or rev.')
                return format_map(hub.board, None)
            if content is None:
                if rev is not None:
                    raise ServerError('Pass content with rev to update a section, or omit rev to read it.')
                return format_map(hub.board, section)
            if rev is None:
                raise ServerError('Pass expected rev (0 for new, or current rev) when updating a section.')
            event = await hub.update_map(caller, section, content, rev)
            return f'Updated map section {event.section} to rev {event.rev} at seq={event.seq}.'

    @server.tool(description='Read (`text=None`) or replace your seat compaction scratchpad.', structured_output=False)
    async def notes(text: str | None = None) -> str:
        """Read or replace the calling seat's private working notes."""
        with _tool_boundary():
            caller = _caller_seat()
            if text is None:
                seat = hub.board.seat(caller)
                return seat.notes if seat is not None and seat.notes else '(no notes saved)'
            event = await hub.update_notes(caller, text)
            return f'Saved notes ({len(event.content)} chars) at seq={event.seq}.'

    return server
