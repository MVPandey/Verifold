"""Typed UI snapshot models and serializers for `verifold view` and `verifold ui`."""

from datetime import UTC, datetime
from pathlib import Path

from pydantic import Field

from verifold.protocol.posts import Check, Record
from verifold.server.runs_view import RunSummary, list_global_runs, list_project_runs
from verifold.society import Board, LabState, MapSection, Seat, Thread, active_fronts, fold, standings
from verifold.store import (
    CorruptRecord,
    LegacyRecord,
    StoreError,
    load_settings,
    read_events,
    resolve_record_path,
    running_server,
)

__all__ = (
    'UiBoardSnapshot',
    'UiEffectiveSettings',
    'UiPost',
    'build_ui_snapshot',
    'safe_json_for_html',
)


class UiPost(Record):
    """Serializable board post paired with standing and check details."""

    seq: int
    at: datetime
    id: str
    thread: str
    kind: str
    author: str
    standing: str
    text: str
    body: str
    reply_to: str | None = None
    builds_on: tuple[str, ...] = ()
    commit: str | None = None
    files: tuple[str, ...] = ()
    check_info: str = ''


class UiEffectiveSettings(Record):
    """Effective settings displayed and edited in the UI."""

    seats: str
    minutes: int | None
    budget_dollars: float | None
    budget_tokens: int | None
    lease_minutes: int
    deliverable: str
    deep_research: bool
    sandbox: bool
    preflight: str


class UiBoardSnapshot(Record):
    """Complete self-contained UI state for one selected project and run."""

    project_dir: str
    project_name: str
    run_id: str
    daemon_pid: int | None = None
    state: LabState
    seq: int
    question: str
    deliverable: str = ''
    deep_research: bool = False
    closed_summary: str = ''
    total_tokens: int = 0
    total_cost_dollars: float = 0.0
    seats: tuple[Seat, ...] = ()
    fronts: dict[str, str] = Field(default_factory=dict)
    threads: tuple[Thread, ...] = ()
    posts: tuple[UiPost, ...] = ()
    sections: tuple[MapSection, ...] = ()
    project_runs: tuple[RunSummary, ...] = ()
    global_runs: tuple[RunSummary, ...] = ()
    settings: UiEffectiveSettings


def safe_json_for_html(model: Record) -> str:
    """Serialize `model` to JSON with `<`, `>`, and `&` escaped for safe `<script>` embedding."""
    return model.model_dump_json().replace('&', '\\u0026').replace('<', '\\u003c').replace('>', '\\u003e')


def _load_board_for_ui(record_path: Path, run_id: str, runs: tuple[RunSummary, ...]) -> Board:
    if not record_path.is_file() or record_path.is_symlink():
        return Board()
    try:
        return fold(read_events(record_path))
    except LegacyRecord:
        match = next((r for r in runs if r.run_id == run_id), None)
        q = match.question if match is not None else 'Legacy pre-0.12 Verifold record'
        return Board(state='closed', seq=match.seq if match else 0, question=q, closed_summary='Legacy pre-0.12 format')
    except (CorruptRecord, StoreError):
        return Board()


def build_ui_snapshot(project_dir: Path, run_id: str | None = None, *, home_dir: Path | None = None) -> UiBoardSnapshot:
    """Build a `UiBoardSnapshot` for `project_dir` and `run_id` (`'active'` by default)."""
    proj = project_dir.resolve()
    eff_run = run_id or 'active'
    rec_path = resolve_record_path(proj, None if eff_run == 'active' else eff_run)
    proj_runs = list_project_runs(proj)
    all_runs = list_global_runs(home_dir=home_dir, extra_projects=(proj,))
    board = _load_board_for_ui(rec_path, eff_run, proj_runs)
    live = running_server(proj / '.verifold' / 'server.json') if eff_run == 'active' else None
    res_map = standings(board)
    cfg = load_settings(proj, home_dir=home_dir)
    posts = tuple(
        UiPost(
            seq=e.seq,
            at=e.at.astimezone(UTC),
            id=e.post.id,
            thread=e.post.thread,
            kind=e.post.kind,
            author=e.post.author,
            standing=res_map.get(e.post.id, 'open'),
            text=e.post.text,
            body=e.post.body,
            reply_to=e.post.reply_to,
            builds_on=e.post.builds_on,
            commit=e.post.commit,
            files=e.post.files,
            check_info=f'{e.post.method}={e.post.outcome}' if isinstance(e.post, Check) else '',
        )
        for e in board.posts
    )
    return UiBoardSnapshot(
        project_dir=str(proj),
        project_name=proj.name,
        run_id=eff_run,
        daemon_pid=live.pid if live is not None else None,
        state=board.state,
        seq=board.seq,
        question=board.question,
        deliverable=board.deliverable,
        deep_research=board.deep_research,
        closed_summary=board.closed_summary,
        total_tokens=board.total_tokens,
        total_cost_dollars=round(board.total_cost_dollars, 4),
        seats=board.seats,
        fronts={f.seat: f.headline for f in active_fronts(board, res_map)},
        threads=board.threads,
        posts=posts,
        sections=board.sections,
        project_runs=proj_runs,
        global_runs=all_runs[:40],
        settings=UiEffectiveSettings(
            seats=cfg.seats or '',
            minutes=cfg.minutes,
            budget_dollars=cfg.budget_dollars,
            budget_tokens=cfg.budget_tokens,
            lease_minutes=cfg.lease_minutes or 30,
            deliverable=cfg.deliverable or '',
            deep_research=bool(cfg.deep_research),
            sandbox=bool(cfg.sandbox),
            preflight=cfg.preflight or 'confirm',
        ),
    )
