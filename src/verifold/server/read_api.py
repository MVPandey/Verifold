"""
What the person's app reads from a lab: the lab at a glance, its threads, its files, and the stream of its changes.

`app_api` serves these reads beside the person's actions on a lab that runs, and `reader` serves them alone for a
lab that is open to read. Every route here takes a GET request and changes nothing. The routes reach the lab only
through `Reads`, which has no way to change the lab, its record, or a file. This module imports nothing that writes
the record or starts an agent, and a test checks that.

Every request carries the person's token, in an `Authorization: Bearer` header or, for the event stream, a `token`
query parameter, because a browser's EventSource cannot set headers. The token keeps other web pages from reading
the lab on this local server.
"""

import asyncio
import secrets
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Protocol

from fastapi import FastAPI, HTTPException, Query, Request, params
from fastapi.responses import JSONResponse
from pydantic import SecretStr, ValidationError
from sse_starlette import EventSourceResponse

from verifold.protocol.app import (
    AgentActivity,
    AgentView,
    ConversationView,
    DashboardPage,
    DeliverableView,
    DeskView,
    Heard,
    LabView,
    Need,
    NormsView,
    ObstacleView,
    OfferView,
    OpenToRead,
    Outcomes,
    RoundView,
    SettingsView,
    SetupView,
    TaskCard,
    ThreadCard,
)
from verifold.protocol.deliverables import DeliverableLine, OfferLine
from verifold.protocol.ids import PERSON, AgentId, PostId, ThreadId
from verifold.protocol.join import CandidatesView, FileText, MapView, PostView, ThreadView, line_text
from verifold.protocol.usage import DiskUse, Usage
from verifold.server.actions import allowance_views
from verifold.server.conversation import conversation_view
from verifold.server.desk_chat import desk_view
from verifold.server.errors import LabExists, NoLab, ServerError
from verifold.server.measures import dashboard_meta, headline_view, measure_labels
from verifold.server.since import changes
from verifold.server.status import agent_need, all_outcomes, in_turn, missed, profile_edits, thread_needs, waits
from verifold.society.alarms import alarm_line
from verifold.society.board import Board
from verifold.society.budget import budget_line
from verifold.society.deliverables import deliverable_lines, removed_lines, told_at
from verifold.society.errors import NotFound, SocietyError
from verifold.society.ideas import map_view
from verifold.society.identity import post_line, post_view, seat_label
from verifold.society.lifecycle import close_count, lab_state
from verifold.society.lines import lines_of
from verifold.society.obstacles import Obstacle, obstacles
from verifold.society.pace import cap_line, limits_of, pause_line
from verifold.society.reruns import reruns_wanted
from verifold.society.reviewers import seats
from verifold.society.rounds import close_of, closes_at, entries, is_open, waits_for
from verifold.society.standing import agreed, closing, standing
from verifold.society.tasks import task_facts, tasks
from verifold.society.turns import before
from verifold.society.views import (
    candidates_view,
    latest_reading,
    latest_report,
    line_times,
    needs_person,
    thread_summaries,
    thread_view,
    versions,
)
from verifold.society.votes import breakthrough_threads, proposals
from verifold.store.errors import (
    NormsChanged,
    NormsUnreadable,
    RecordChanged,
    SettingsChanged,
    SettingsInvalid,
    SettingsUnwritable,
)

HEARTBEAT = 15.0
"""Seconds between messages on a quiet event stream, so that proxies and browsers keep it open."""


class LabReads(Protocol):
    """What the read routes see of a lab: its board, the time, and the last measure of its files."""

    @property
    def board(self) -> Board:
        """The board after every event that the server has."""
        ...

    @property
    def disk(self) -> DiskUse | None:
        """What the lab's files took on disk when Verifold measured them last, or `None`."""
        ...

    def now(self) -> datetime:
        """Return the current time in UTC."""
        ...

    async def wait_for_change(self, after: int, timeout: float | None = None) -> None:
        """Return once the board has an event after `after`, or after `timeout` seconds."""
        ...


class Seen(Protocol):
    """What the server sees of each agent now. No event of the record holds it."""

    @property
    def version(self) -> int:
        """A number that rises with each change of what the server sees."""
        ...

    def of(self, agent_id: AgentId) -> AgentActivity:
        """Return what an agent is doing now."""
        ...

    def shown(self, agent_id: AgentId) -> AgentActivity:
        """Return what the app shows that an agent is doing now."""
        ...

    def heard(self, agent_id: AgentId) -> Heard | None:
        """Return the person's newest post in the conversation that the agent's board tools carried to it."""
        ...

    async def wait_for_change(self, after: int, timeout: float | None) -> None:
        """Return once `version` passes `after`, or after `timeout` seconds."""
        ...


class Reads(Protocol):
    """What the read routes need from the process that serves the folder's lab. None of it changes anything."""

    @property
    def lab(self) -> LabReads | None:
        """The folder's lab, or `None` before the person starts one."""
        ...

    def setup(self) -> SetupView:
        """Return what the setup screen offers, and the question of the folder's lab."""
        ...

    def settings(self) -> SettingsView:
        """Return the person's settings files, and the copy that the folder's lab follows."""
        ...

    def norms(self) -> NormsView:
        """Return the lab's norms files, or the defaults that a new lab gets."""
        ...

    async def file_text(self, post_id: PostId, path: str) -> FileText:
        """Return the text of a file that backs a post, at the commit that the post pins."""
        ...


def refusals(api: FastAPI) -> None:
    """Answer each error that a route raises on purpose with its message and a status that fits it."""

    @api.exception_handler(SocietyError)
    @api.exception_handler(ServerError)
    @api.exception_handler(SettingsInvalid)
    @api.exception_handler(SettingsChanged)
    @api.exception_handler(SettingsUnwritable)
    @api.exception_handler(NormsUnreadable)
    @api.exception_handler(NormsChanged)
    @api.exception_handler(RecordChanged)
    @api.exception_handler(ValidationError)
    async def _refused(_: Request, error: Exception) -> JSONResponse:
        conflict = isinstance(error, NoLab | LabExists | SettingsChanged | NormsChanged)
        status = 404 if isinstance(error, NotFound) else 409 if conflict else 400
        # A file that Verifold can't write is its own failure, not the request's. The reason still reaches the app.
        status = 500 if isinstance(error, SettingsUnwritable | RecordChanged) else status
        return JSONResponse({'detail': str(error)}, status_code=status)


def read_routes(
    api: FastAPI, reads: Reads, seen: Seen, authorized: params.Depends, open_to_read: OpenToRead | None = None
) -> None:
    """
    Add every route that reads the folder's lab. Each one takes a GET request.

    `seen` says what each agent does now, and `open_to_read` goes into the lab view of a lab that is open to read.
    """

    def current() -> LabReads:
        lab = reads.lab
        if lab is None:
            raise NoLab('This folder has no lab yet. Start one from the setup screen.')
        return lab

    @api.get('/setup', dependencies=[authorized])
    async def setup() -> SetupView:
        return reads.setup()

    @api.get('/settings', dependencies=[authorized])
    async def settings() -> SettingsView:
        return reads.settings()

    @api.get('/norms', dependencies=[authorized])
    async def norms() -> NormsView:
        return reads.norms()

    @api.get('/lab', dependencies=[authorized])
    async def lab() -> LabView:
        found = current()
        return lab_view(found.board, seen, found.now(), found.disk, open_to_read)

    @api.get('/threads', dependencies=[authorized])
    async def threads() -> tuple[ThreadCard, ...]:
        return cards(current())

    @api.get('/threads/{thread_id}', dependencies=[authorized])
    async def thread(thread_id: ThreadId) -> ThreadView:
        return thread_view(current().board, PERSON, thread_id)

    @api.get('/posts/{post_id}/file', dependencies=[authorized])
    async def file(post_id: PostId, path: str) -> FileText:
        return await reads.file_text(post_id, path)

    @api.get('/needs', dependencies=[authorized])
    async def needs() -> tuple[PostView, ...]:
        found = current()
        return needs_person(found.board, found.now())

    @api.get('/events', dependencies=[authorized])
    async def events() -> EventSourceResponse:
        return EventSourceResponse(change_stream(reads, seen))

    @api.get('/reading', dependencies=[authorized])
    async def reading() -> PostView | None:
        return latest_reading(current().board)

    @api.get('/report', dependencies=[authorized])
    async def report() -> PostView | None:
        return latest_report(current().board)

    @api.get('/candidates', dependencies=[authorized])
    async def candidates() -> CandidatesView:
        return candidates_view(current().board)

    @api.get('/map', dependencies=[authorized])
    async def idea_map() -> MapView:
        # The person sees every idea whole, also one that is sealed for the agents in an open round.
        found = current()
        return map_view(found.board, found.now(), whole=True)

    @api.get('/dashboard', dependencies=[authorized])
    async def dashboard() -> DashboardPage | None:
        # The app puts the page's text into a frame that is sealed from the app. No address of the frame holds it.
        meta = dashboard_meta(current().board)
        if meta is None:
            return None
        page = await reads.file_text(meta.post, meta.path)
        return DashboardPage(meta=meta, html=page.text)

    @api.get('/conversation', dependencies=[authorized])
    async def conversation() -> ConversationView:
        return conversation_view(current().board)

    @api.get('/desk', dependencies=[authorized])
    async def desk() -> DeskView:
        # The person writes to the desk with a post in the desk chat, as in any thread.
        return desk_view(current().board)


def new_person_token() -> SecretStr:
    """Return a new token for the person."""
    return SecretStr(secrets.token_urlsafe(32))


def authorize(person_token: SecretStr) -> Callable[[Request, str | None], None]:
    """Return the check that a request carries the person's token, in its header or, for the event stream, its query."""

    def check(request: Request, token: Annotated[str | None, Query()] = None) -> None:
        scheme, _, sent = request.headers.get('authorization', '').partition(' ')
        given = sent if scheme.lower() == 'bearer' else token or ''
        if not secrets.compare_digest(given, person_token.get_secret_value()):
            raise HTTPException(status_code=401, detail='Open the lab with the link that verifold printed.')

    return check


def lab_view(
    board: Board, seen: Seen, now: datetime, disk: DiskUse | None = None, open_to_read: OpenToRead | None = None
) -> LabView:
    """
    Return the lab at a glance, as `board` holds it at `now`, with what `seen` says that each agent does now.

    `disk` is the last measure of the lab's files, and `open_to_read` says how a lab that is open to read is open.
    `now` dates the leases on the wanted reruns.
    """
    working = lines_of(board)
    done = closing(board)
    waiting = waits(board, now)
    allowances = allowance_views(board, now)
    became = all_outcomes(board)
    needs = {
        entry.agent.id: agent_need(board, seen.shown(entry.agent.id), entry.agent.id, waiting) for entry in board.agents
    }
    around = _Around(working=working, needs=needs, became=became, now=now)
    return LabView(
        state=lab_state(board),
        close=post_line(board, done, PERSON) if done else None,
        close_agreed=len(agreed(board, done)) if done else 0,
        close_among=close_count(board, done)[1] if done else 0,
        question=board.question,
        coordinator_open=board.coordinator_open,
        versions=versions(board),
        opened_at=board.opened.at,
        seq=board.seq,
        agents=tuple(_agent_view(board, seen, entry.agent.id, around) for entry in board.agents),
        threads=len(board.threads),
        posts=len(board.posts),
        needs_you=len(waiting) + sum(view.stopped for view in allowances),
        waits=waiting,
        thread_needs=thread_needs(board, needs, waiting),
        reruns_wanted=reruns_wanted(board, now),
        proposals=proposals(board),
        breakthrough_threads=breakthrough_threads(board),
        obstacles=tuple(_obstacle_view(board, found) for found in reversed(obstacles(board))),
        round=_round_view(board, now),
        reviewer_seats=seats(board),
        reviewer_seats_set=board.settings.reviewers.seats,
        ends_at=board.ends_at,
        out_of_time=board.out_of_time,
        budget=budget_line(board),
        limit=board.at_limit,
        disk=disk,
        lab_cap=cap_line(board, None, now),
        settings=board.settings,
        deliverables=tuple(_deliverable_view(board, line) for line in deliverable_lines(board)),
        removed_deliverables=removed_lines(board),
        deliverables_told_at=told_at(board),
        allowances=allowances,
        actions_paused=paused.at if (paused := board.actions_paused) else None,
        missed=missed(board, now),
        person_wrote_at=wrote[-1].at if (wrote := board.posts_of(PERSON)) else None,
        changes=changes(board),
        headline_number=headline_view(board),
        dashboard=dashboard_meta(board),
        measure_labels=measure_labels(board),
        open_to_read=open_to_read,
    )


def cards(lab: LabReads) -> tuple[ThreadCard, ...]:
    """Return a card for each of the lab's threads, as the person sees it."""
    board, now = lab.board, lab.now()
    return tuple(
        ThreadCard(
            **dict(summary),
            last_result_at=result_at,
            last_plan_at=plan_at,
            newest_post_at=_newest_posts(board, summary.thread.id),
            tasks=_task_cards(board, summary.thread.id, now),
        )
        for summary in thread_summaries(board, PERSON, now)
        for result_at, plan_at in (line_times(board, summary.thread),)
    )


def _newest_posts(board: Board, thread_id: ThreadId) -> dict[AgentId, datetime]:
    # A later post of an author replaces the time of its earlier one, so each author keeps its newest.
    newest = {entry.post.author: entry.at for entry in board.thread_posts(thread_id)}
    return dict(sorted(newest.items(), key=lambda pair: pair[1], reverse=True))


def _task_cards(board: Board, thread_id: ThreadId, now: datetime) -> tuple[TaskCard, ...]:
    # The tasks of a thread that someone is on, or that wait for someone, with who holds each one. A task that is
    # done or withdrawn asks nothing of the lab any more.
    found = ((entry, task_facts(board, entry, now)) for entry in tasks(board) if entry.post.thread == thread_id)
    return tuple(
        TaskCard(
            task=entry.post.id,
            author=entry.post.author,
            text=line_text(entry.post.text),
            state=facts.state,
            agent=facts.holder.agent if facts.holder else facts.hand_back.post.author if facts.hand_back else None,
            until=facts.holder.lease.until if facts.holder else None,
        )
        for entry, facts in found
        if facts.state not in {'done', 'withdrawn'}
    )


def _round_view(board: Board, now: datetime) -> RoundView | None:
    # The newest round: the one that is open, or else the one that closed last. Its agents that did not enter are
    # the ones that it waits for now, or the ones that it waited for at its close.
    opened = board.rounds[-1] if board.rounds else None
    if opened is None:
        return None
    closed = close_of(board, opened.post.id)
    return RoundView(
        round=post_view(board, opened, PERSON),
        open=is_open(board, opened, now),
        closes_at=closes_at(opened),
        closed=closed,
        entries=tuple(post_view(board, entry, PERSON) for entry in entries(board, opened.post.id)),
        not_entered=waits_for(board, opened, closed.seq if closed else None),
    )


def _obstacle_view(board: Board, found: Obstacle) -> ObstacleView:
    entry = found.entry
    return ObstacleView(
        post=post_line(board, entry, PERSON),
        at=entry.at,
        standing=standing(board, entry.post.id),
        state=found.state,
        builders=tuple(post_line(board, builder, PERSON) for builder in found.builders),
    )


def _deliverable_view(board: Board, line: DeliverableLine) -> DeliverableView:
    # The person decides about an offer in the panel that lists it, so each offer comes with its detail.
    offers = tuple(_offer_view(board, offer) for offer in line.offers)
    return DeliverableView(**dict(line.model_copy(update={'offers': offers})))


def _offer_view(board: Board, offer: OfferLine) -> OfferView:
    entry = board.post(offer.post)
    return OfferView(**dict(offer), body=entry.post.body if entry else '')


@dataclass(frozen=True, slots=True)
class _Around:
    """What the lab view works out once for all its agents."""

    working: dict[AgentId, ThreadId | None]
    needs: dict[AgentId, Need]
    became: dict[AgentId, Outcomes]
    now: datetime


def _agent_view(
    board: Board,
    seen: Seen,
    agent_id: str,
    lab: '_Around',
) -> AgentView:
    joined = board.agent(agent_id)
    if joined is None:
        raise NotFound(f'No agent has the ID {agent_id}.')
    turns = tuple(turn for turn in board.turns if turn.agent == agent_id)
    costs = tuple(turn.cost_usd for turn in turns if turn.cost_usd is not None)
    role, status = board.profile(agent_id)
    given, giver = board.given_role(agent_id)
    flag = board.flag(agent_id)
    notes = board.notes_of(agent_id)
    return AgentView(
        agent=joined.agent,
        seat=seat_label(board, agent_id),
        chosen_name=board.chosen_name(agent_id),
        about=board.about(agent_id),
        picture=board.picture(agent_id),
        given_role=given,
        given_by=giver if given else None,
        reviewer=board.reviewer(agent_id),
        flag=flag.flag or '' if flag else '',
        edits=profile_edits(board, agent_id),
        need=lab.needs[agent_id],
        in_turn=in_turn(seen.shown(agent_id)),
        about_by=board.about_by(agent_id),
        notes=notes.text if notes else '',
        notes_at=notes.at if notes else None,
        outcomes=lab.became.get(agent_id, Outcomes()),
        turns_started=sum(start.agent == agent_id for start in board.starts),
        role=role,
        on_call=board.on_call(agent_id),
        coordinator=board.coordinator == agent_id,
        desk=board.is_desk(agent_id),
        acting=board.acting(agent_id),
        mode=board.mode_of(agent_id),
        status=status,
        thread=lab.working.get(agent_id),
        activity=seen.shown(agent_id),
        heard=seen.heard(agent_id),
        left=board.gone(agent_id),
        # The record says so until the agent's next turn starts. The person's new start shows at once.
        stopped=before(board, agent_id).stopped and seen.of(agent_id).state == 'stopped',
        turns=len(turns),
        turn_ended_at=next((turn.at for turn in reversed(turns) if not turn.no_turn), None),
        alarm=alarm_line(board, agent_id),
        posts=sum(entry.post.author == agent_id for entry in board.posts),
        usage=Usage(
            input_tokens=sum(turn.usage.input_tokens for turn in turns),
            cached_input_tokens=sum(turn.usage.cached_input_tokens for turn in turns),
            output_tokens=sum(turn.usage.output_tokens for turn in turns),
        ),
        cost_usd=sum(costs) if costs else None,
        error=failed.error if (failed := board.failure(agent_id)) else None,
        limits=limits_of(board, agent_id, lab.now),
        pause=pause_line(board, agent_id, lab.now),
        cap=None if board.is_desk(agent_id) else cap_line(board, agent_id, lab.now),
    )


async def change_stream(reads: Reads, seen: Seen) -> AsyncGenerator[dict[str, str]]:
    """
    Give a message for each change of the board or of what the server sees, and one after a quiet `HEARTBEAT`.

    Each message says only what changed. The UI reads the views again, so the stream never repeats the record.
    Before a lab starts, only the activity changes: starting a lab marks its agents as starting.
    """
    seq, version = _seq(reads), seen.version
    while True:
        waits = {asyncio.ensure_future(seen.wait_for_change(version, HEARTBEAT))}
        if lab := reads.lab:
            waits.add(asyncio.ensure_future(lab.wait_for_change(seq, HEARTBEAT)))
        _, pending = await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        for waiting in pending:
            waiting.cancel()
        seq, version = _seq(reads), seen.version
        yield {'event': 'change', 'data': f'{{"seq": {seq}, "activity": {version}}}'}


def _seq(reads: Reads) -> int:
    lab = reads.lab
    return lab.board.seq if lab else 0
