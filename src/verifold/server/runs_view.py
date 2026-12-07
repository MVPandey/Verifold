"""Per-folder and global Verifold session summary projections."""

from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, ConfigDict, ValidationError

from verifold.protocol.posts import Record, Result
from verifold.society import active_proposals, fold, standings
from verifold.store import CorruptRecord, LegacyRecord, StoreError, read_events, registered_projects

__all__ = (
    'RunSummary',
    'list_global_runs',
    'list_project_runs',
)


class _LegacyOpenLine(Record):
    model_config = ConfigDict(frozen=True, extra='ignore')
    type: Literal['lab_opened']
    at: AwareDatetime
    question: str


class RunSummary(Record):
    """Structured summary of one active, archived, or legacy Verifold lab run."""

    run_id: str
    project_dir: str
    record_path: str
    state: Literal['open', 'closed', 'legacy']
    seq: int
    opened_at: datetime | None = None
    last_at: datetime | None = None
    question: str
    deliverable: str = ''
    seats: tuple[str, ...] = ()
    proposals: int = 0
    upheld: int = 0
    total_tokens: int = 0
    total_cost_dollars: float = 0.0
    closed_summary: str = ''


def _summarize_legacy(project_dir: Path, record_path: Path, run_id: str) -> RunSummary | None:
    try:
        raw_lines = [line for line in record_path.read_bytes().splitlines() if line]
        if not raw_lines:
            return None
        header = _LegacyOpenLine.model_validate_json(raw_lines[0])
    except (OSError, ValidationError):
        return None
    return RunSummary(
        run_id=run_id,
        project_dir=str(project_dir),
        record_path=str(record_path),
        state='legacy',
        seq=len(raw_lines),
        opened_at=header.at,
        last_at=header.at,
        question=header.question,
    )


def _summarize_file(project_dir: Path, record_path: Path, run_id: str) -> RunSummary | None:
    if record_path.is_symlink() or not record_path.is_file():
        return None
    try:
        events = read_events(record_path)
    except LegacyRecord:
        return _summarize_legacy(project_dir, record_path, run_id)
    except (CorruptRecord, StoreError):
        return None
    if not events:
        return None
    board = fold(events)
    if board.state == 'unopened':
        return None
    resolved = standings(board)
    upheld_count = sum(
        1
        for entry in board.posts
        if (isinstance(entry.post, Result) or entry.post.kind == 'proposal') and resolved[entry.post.id] == 'upheld'
    )
    return RunSummary(
        run_id=run_id,
        project_dir=str(project_dir),
        record_path=str(record_path),
        state='open' if board.state == 'open' else 'closed',
        seq=board.seq,
        opened_at=board.opened_at,
        last_at=board.last_at,
        question=board.question,
        deliverable=board.deliverable,
        seats=tuple(seat.id for seat in board.seats),
        proposals=len(active_proposals(board, resolved)),
        upheld=upheld_count,
        total_tokens=board.total_tokens,
        total_cost_dollars=round(board.total_cost_dollars, 4),
        closed_summary=board.closed_summary,
    )


def list_project_runs(project_dir: Path) -> tuple[RunSummary, ...]:
    """Return newest-first summaries for active and archived runs in `project_dir`."""
    resolved_proj = project_dir.resolve()
    lab_dir = resolved_proj / '.verifold'
    if lab_dir.is_symlink() or not lab_dir.is_dir():
        return ()

    items: list[RunSummary] = []
    if (active := _summarize_file(resolved_proj, lab_dir / 'record.jsonl', 'active')) is not None:
        items.append(active)

    archive_dir = lab_dir / 'archive'
    if not archive_dir.is_symlink() and archive_dir.is_dir():
        items.extend(
            archived
            for path in sorted(archive_dir.glob('*.jsonl'), reverse=True)
            if (archived := _summarize_file(resolved_proj, path, path.stem)) is not None
        )
    return tuple(items)


def list_global_runs(*, home_dir: Path | None = None, extra_projects: tuple[Path, ...] = ()) -> tuple[RunSummary, ...]:
    """Return newest-first summaries across registered global projects and `extra_projects`."""
    projects = registered_projects(home_dir=home_dir, extra_projects=extra_projects)
    all_runs = [run for proj in projects for run in list_project_runs(proj)]
    epoch = datetime.min.replace(tzinfo=all_runs[0].last_at.tzinfo) if (all_runs and all_runs[0].last_at) else None
    if epoch is None:
        return tuple(all_runs)
    return tuple(sorted(all_runs, key=lambda r: r.last_at or r.opened_at or epoch, reverse=True))
