"""A lab's folder as a lab that ran leaves it, for the tests of a lab that is open to read."""

import os
import stat
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from conftest import agent

from verifold.protocol.allowances import AllowanceTerms
from verifold.protocol.join import ActRequest, PostRequest
from verifold.protocol.moves import TimeMove
from verifold.protocol.posts import FileEvidence
from verifold.runner.folders import agent_folder
from verifold.runner.snapshots import pin
from verifold.server.lab import Lab
from verifold.store.norms_file import write_missing_norms
from verifold.store.record_file import RecordFile

PINNED = 'notes.md'
"""The file that ada's result pins."""
NOTES = 'It holds on the first data set.\n'


@dataclass(frozen=True, slots=True)
class LabOnDisk:
    """The IDs in the record of a lab that `lab_on_disk` leaves."""

    thread: str
    result: str
    """Ada's result, which pins `PINNED`."""
    ask: str
    """Ada's question to the person, which waits."""
    action: str
    """Bo's action above the allowance, which waits for the person."""
    allowance: str
    """The allowance in force of bo's acting seat."""
    request: str
    """The coordinator's request for more time, which waits for the person."""


async def lab_on_disk(project: Path) -> LabOnDisk:
    """
    Leave in `project` the folder of a lab that ran and stopped, with no process of it left.

    Ada posted a result with a pinned file and asks the person. Bo holds an acting seat with an allowance in force,
    and its action above the allowance waits for the person. Cy is the coordinator and asks for more time, and dee is
    the desk. The lab has its norms files, a settings file, a log, and a deliverable.
    """
    lab_folder = project / '.verifold'
    folder = await agent_folder(project, 'ada')
    (folder / PINNED).write_text(NOTES)
    evidence = await pin(project, 'ada', (PINNED,))
    with RecordFile(lab_folder / 'record.jsonl') as record:
        lab = Lab.create(record, 'Does it hold?', time_left=timedelta(hours=8))
        await lab.join(agent('ada'))
        await lab.join(agent('bo'), acting=True)
        await lab.join(agent('cy'), coordinator=True)
        await lab.join(agent('dee'), desk=True)
        files = PostRequest(kind='result', text='It holds.', new_thread='Does it hold?', files=(PINNED,))
        result = await lab.post(files, 'ada', evidence=evidence)
        thread = result.post.thread
        ask = await lab.post(
            PostRequest(kind='ask', text='Which data counts?', thread=thread, mentions=('person',)), 'ada'
        )
        terms = AllowanceTerms(
            holder='bo',
            purpose='Place orders on the exchange',
            unit='USD',
            per_action=Decimal(10),
            total=Decimal(25),
            ends_at=lab.now() + timedelta(hours=8),
        )
        allowance = (await lab.draft_allowance(terms)).allowance
        await lab.start_allowance(allowance)
        act = ActRequest(
            what='Buy at 30',
            cost=Decimal(30),
            undoable=False,
            rests_on=(result.post.id,),
            offer_ends=lab.now() + timedelta(hours=1),
        )
        action = await lab.act('bo', act, (FileEvidence(path='receipt.json', commit='c' * 40),))
        request = await lab.request(TimeMove(minutes=30), 'The lab needs more time.', '', 'cy')
        await lab.add_deliverable('A one-page answer.')
    write_missing_norms(lab_folder)
    (lab_folder / 'settings.json').write_text('{}\n')
    (lab_folder / 'logs').mkdir(exist_ok=True)
    (lab_folder / 'logs' / 'ada.log').write_text('A turn.\n')
    return LabOnDisk(
        thread=thread,
        result=result.post.id,
        ask=ask.post.id,
        action=action.post.id,
        allowance=allowance,
        request=request.post.id,
    )


type Entry = tuple[int, int, int, int, int, bytes | str | None]


def folder_state(folder: Path) -> dict[str, Entry]:
    """
    Return every path under `folder`, and `folder` itself, with what a write of any kind would change.

    That is each path's kind and mode, its inode, its size, its times of modification and of change, and the bytes of
    a file or the target of a link. A folder's times change when a name in it is added or removed, even for a moment.
    """
    found: dict[str, Entry] = {}
    for top, folders, names in os.walk(folder):
        for name in ('', *folders, *names):
            path = Path(top) / name
            info = path.lstat()
            content: bytes | str | None = None
            if stat.S_ISLNK(info.st_mode):
                content = str(path.readlink())
            elif stat.S_ISREG(info.st_mode):
                content = path.read_bytes()
            size = 0 if stat.S_ISDIR(info.st_mode) else info.st_size
            found[str(path.relative_to(folder))] = (
                info.st_mode,
                info.st_ino,
                size,
                info.st_mtime_ns,
                info.st_ctime_ns,
                content,
            )
    return found
