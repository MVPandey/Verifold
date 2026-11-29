"""
The files that back a lab's posts, read at the commits that the posts pin.

Verifold reads the commit, its folders, and each file as Git objects, and checks each one against its ID, from the
commit's ID in the record down. It runs no Git command in the author's folder, and Git reads no configuration that
an agent can write. `runner.objects` says how.
"""

import asyncio
from pathlib import Path

from verifold.protocol.ids import AgentId, PostId
from verifold.protocol.join import FileText
from verifold.protocol.measures import MAX_PAGE_BYTES
from verifold.protocol.posts import FileEvidence
from verifold.runner.git import GitError
from verifold.runner.objects import READ_SECONDS, Missing, PinnedCommit, Running, TooLarge, file_bytes
from verifold.server.errors import EvidenceRejected
from verifold.society.board import Board
from verifold.society.errors import NotFound

MAX_FILE_BYTES = 1_000_000
"""The largest file that the app shows as text."""
FILE_READS_AT_ONCE = 4
"""How many files the app reads at the same time. The others wait, so slow reads cannot use up the server's threads."""


class PinnedFiles:
    """Reads the files that the posts of one lab pin, a few at a time, and ends every read when the server stops."""

    def __init__(self, project: Path, git_dir: Path | None = None) -> None:
        """
        Read the files of the lab in `project`.

        `git_dir` is the Git directory that Git reads its configuration from, as `PinnedCommit.git_dir` says.
        """
        self._project = project.resolve()
        self._git_dir = git_dir
        self._reads = Running()
        """The Git processes that read a pinned file now."""
        self._free = asyncio.Semaphore(FILE_READS_AT_ONCE)

    def stop(self) -> None:
        """End every read that runs, now and from here on. A read that waits fails."""
        self._reads.stop()

    async def file_text(self, board: Board, post_id: PostId, path: str) -> FileText:
        """
        Return the text of a file that backs a post, at the commit that the post pins.

        Raises:
            NotFound: The post does not name the file, the file is gone, it is too large, or it is not text. Or
                Verifold does not read it: the path names no plain file, or an object on the way to it is not the
                one that its ID names.

        """
        entry = board.post(post_id)
        file = next((item for item in entry.post.evidence if item.path == path), None) if entry else None
        if entry is None or file is None:
            raise NotFound(f'Post {post_id} names no file {path}.')
        try:
            data = await self._bytes(entry.post.author, file, MAX_FILE_BYTES)
        except TooLarge as error:
            raise NotFound(f'{path} is larger than {MAX_FILE_BYTES:,} bytes, so the app does not show it.') from error
        except Missing as error:
            raise NotFound(f'{path} is not in the folder of {entry.post.author} at {file.commit[:8]}.') from error
        except (GitError, OSError, ValueError) as error:
            raise NotFound(f'The app does not show {path} at {file.commit[:8]}: {error}') from error
        try:
            return FileText(path=file.path, commit=file.commit, text=data.decode())
        except UnicodeDecodeError as error:
            raise NotFound(f'{path} is not a text file.') from error

    async def page_bytes(self, author: AgentId, page: FileEvidence) -> bytes:
        """
        Return the bytes of a page of the dashboard at the commit that pins it, as `file_text` reads a file.

        Raises:
            EvidenceRejected: The page has more than `MAX_PAGE_BYTES` bytes, or Verifold does not read it.

        """
        try:
            return await self._bytes(author, page, MAX_PAGE_BYTES)
        except TooLarge as error:
            raise EvidenceRejected(f'The board takes a page of {MAX_PAGE_BYTES:,} bytes at most. {error}') from error
        except (Missing, GitError, OSError, ValueError) as error:
            raise EvidenceRejected(f'Verifold could not read {page.path} at {page.commit[:8]}: {error}') from error

    async def _bytes(self, author: AgentId, file: FileEvidence, limit: int) -> bytes:
        # The commit, its folders, and the file as Git objects, each checked against its ID.
        pinned = PinnedCommit(
            project=self._project,
            author=author,
            commit=file.commit,
            seconds=READ_SECONDS,
            running=self._reads,
            git_dir=self._git_dir,
        )
        async with self._free:
            return await asyncio.to_thread(file_bytes, pinned, file.path, limit)
