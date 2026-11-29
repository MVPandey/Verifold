"""
The app API: what the person's UI reads from the lab, and the person's actions.

The reads are the routes of `read_api`. Every action is a request of another method than GET. Every request carries
the person's token, as `read_api` says. The token keeps other web pages from acting as the person on this local
server.
"""

from datetime import timedelta
from typing import Protocol

from fastapi import Depends, FastAPI, params
from pydantic import SecretStr

from verifold.protocol.agents import AgentChoice
from verifold.protocol.allowances import AllowanceId
from verifold.protocol.app import (
    ActionAnswer,
    ActionsPause,
    BadgeRequest,
    BudgetRequest,
    ConversationView,
    CoordinatorSeat,
    DeliverableDecision,
    DeliverableRequest,
    DiskRequest,
    FolderRequest,
    FolderView,
    HeadlineRequest,
    Invitation,
    InviteRequest,
    LabView,
    MilestonesRequest,
    NormsChange,
    NormsView,
    PowerChange,
    ProfileChange,
    QuestionRequest,
    RequestAnswer,
    RerunRequest,
    ReviewerSeats,
    SeatChange,
    SettingsChange,
    SettingsView,
    SetupView,
    ShareRequest,
    StartRequest,
    TimeRequest,
    VoteRequest,
)
from verifold.protocol.deliverables import Decision
from verifold.protocol.events import Reason, RerunRequested
from verifold.protocol.ids import PERSON, AgentId, DeliverableId, PostId
from verifold.protocol.join import FileText, PostRequest, PostView
from verifold.protocol.moves import AddSeat, PaceMove, SeatGrant
from verifold.protocol.settings import DiskSettings, PaceSettings
from verifold.server.activity import Activity
from verifold.server.conversation import conversation_view
from verifold.server.errors import NoLab, SetupRejected
from verifold.server.lab import Build, Lab
from verifold.server.member import Member
from verifold.server.read_api import authorize, lab_view, read_routes, refusals
from verifold.society.attention import addressed
from verifold.society.errors import NotFound


class Host(Protocol):
    """What the app API needs from the process that runs the folder's lab."""

    @property
    def lab(self) -> Lab | None:
        """The folder's lab, or `None` before the person starts one."""
        ...

    def setup(self) -> SetupView:
        """Return what the setup screen offers."""
        ...

    async def start(self, request: StartRequest) -> None:
        """Start a lab and its agents."""
        ...

    def settings(self) -> SettingsView:
        """Return the person's settings files, and the copy that the folder's lab follows."""
        ...

    async def change_settings(self, change: SettingsChange) -> SettingsView:
        """Change one setting, and apply the change to the folder's lab."""
        ...

    async def measure_disk(self) -> None:
        """Measure the lab's files now, so that a new disk limit counts what they take at this moment."""
        ...

    def norms(self) -> NormsView:
        """Return the lab's norms files, or the defaults that a new lab gets."""
        ...

    async def change_norms(self, change: NormsChange) -> NormsView:
        """Save a new text for one norms file, and tell the lab's agents that it changed."""
        ...

    async def file_text(self, post_id: PostId, path: str) -> FileText:
        """Return the text of a file that backs a post, at the commit that the post pins."""
        ...

    async def open_folder(self, agent_id: AgentId | None = None) -> FolderView:
        """Open the folder where the lab's agents work, or one agent's folder, and return where it is."""
        ...

    async def add_agents(self, choice: AgentChoice) -> None:
        """Add the agents of one seat to the lab that runs, and start them."""
        ...

    async def add_seat(self, seat: AddSeat, first: tuple[Build, ...], asked_by: AgentId) -> None:
        """Add the one agent of a seat that a coordinator's move describes. The record takes `first` with it."""
        ...

    async def change_seat(self, agent_id: AgentId, change: SeatChange) -> None:
        """Put an agent's seat on call or take it off, and give or take the lab's coordinator seat."""
        ...

    def ask_harnesses(self) -> SetupView:
        """Ask the harnesses that Verifold did not ask yet what they offer, in the background, and return the setup."""
        ...

    async def invite(self, request: InviteRequest | None = None) -> Invitation:
        """Add an agent that runs by itself to the lab that runs, and return its invitation."""
        ...

    async def invite_again(self, agent_id: AgentId) -> Invitation:
        """Give an invited agent a new token, which makes its earlier one void, and return its new invitation."""
        ...

    async def start_again(self, agent_id: AgentId) -> None:
        """Start an agent that Verifold stopped because its harness failed too often."""
        ...


def app_api(host: Host, activity: Activity, person_token: SecretStr) -> FastAPI:
    """Return the app API for the folder's lab: its reads and the person's actions. It acts as the person who holds `person_token`."""
    api = FastAPI(title='Verifold', docs_url=None, redoc_url=None, openapi_url=None)
    authorized = Depends(authorize(person_token))
    refusals(api)
    read_routes(api, host, activity, authorized)

    def current() -> Lab:
        lab = host.lab
        if lab is None:
            raise NoLab('This folder has no lab yet. Start one from the setup screen.')
        return lab

    @api.post('/labs', dependencies=[authorized])
    async def start(request: StartRequest) -> SetupView:
        await host.start(request)
        return host.setup()

    @api.post('/settings', dependencies=[authorized])
    async def change_settings(change: SettingsChange) -> SettingsView:
        return await host.change_settings(change)

    @api.post('/norms', dependencies=[authorized])
    async def change_norms(change: NormsChange) -> NormsView:
        # The request names one of two files, never a path.
        return await host.change_norms(change)

    @api.post('/agents', dependencies=[authorized])
    async def add_agents(choice: AgentChoice) -> LabView:
        await host.add_agents(choice)
        return _view_of(current(), activity)

    @api.post('/agents/{agent_id}/start', dependencies=[authorized])
    async def start_again(agent_id: AgentId) -> LabView:
        await host.start_again(agent_id)
        return _view_of(current(), activity)

    @api.delete('/agents/{agent_id}', dependencies=[authorized])
    async def remove_agent(agent_id: AgentId, reason: Reason = '') -> LabView:
        # The record is all that the removal writes. The agent's loop, its seat, and its token follow the record.
        running = current()
        joined = running.board.agent(agent_id)
        if joined is None:
            raise NotFound(f'The lab has no agent with the ID {agent_id}.')
        if running.board.gone(agent_id):
            raise SetupRejected(f'{joined.agent.name} has left the lab already.')
        await running.leave(agent_id, PERSON, reason)
        return _view_of(running, activity)

    @api.post('/invitations', dependencies=[authorized])
    async def invite(request: InviteRequest) -> Invitation:
        return await host.invite(request)

    @api.post('/invitations/{agent_id}', dependencies=[authorized])
    async def invite_again(agent_id: AgentId) -> Invitation:
        return await host.invite_again(agent_id)

    @api.post('/question', dependencies=[authorized])
    async def revise_question(request: QuestionRequest) -> LabView:
        # A text that is the same as the question records nothing.
        running = current()
        await running.revise_question(request.question, request.note)
        return _view_of(running, activity)

    @api.post('/time', dependencies=[authorized])
    async def time(request: TimeRequest) -> LabView:
        running = current()
        await running.set_time_left(timedelta(minutes=request.minutes))
        return _view_of(running, activity)

    @api.post('/folder', dependencies=[authorized])
    async def folder(request: FolderRequest) -> FolderView:
        # The request names an agent of the lab at most, never a path.
        return await host.open_folder(request.agent)

    @api.post('/posts', dependencies=[authorized])
    async def post(request: PostRequest) -> PostView:
        # A comment under a thread names the agents on it, so it reaches them and not the whole lab.
        return await Member(current(), PERSON).post(addressed(current().board, request))

    @api.post('/reruns', dependencies=[authorized])
    async def rerun(request: RerunRequest) -> RerunRequested:
        return await Member(current(), PERSON).rerun(request.post)

    _seat_routes(api, host, activity, authorized)
    return api


def _dashboard_routes(api: FastAPI, host: Host, activity: Activity, authorized: params.Depends) -> None:
    """Add the person's actions on the Dashboard tab: the label of the headline number, and its milestones."""

    @api.post('/headline', dependencies=[authorized])
    async def headline(request: HeadlineRequest) -> LabView:
        # The same label again records nothing. The person's naming tells the lab in the question's thread.
        lab = _lab(host)
        await lab.name_headline_number(request.label, PERSON)
        return _view_of(lab, activity)

    @api.post('/headline/milestones', dependencies=[authorized])
    async def milestones(request: MilestonesRequest) -> LabView:
        # The milestones go with the label that stands, and the post that states them tells the lab.
        lab = _lab(host)
        await lab.set_milestones(request.milestones)
        return _view_of(lab, activity)


def _coordinator_routes(api: FastAPI, host: Host, authorized: params.Depends) -> None:
    """Add what the person does in the panel for the coordinator: the powers, the grant, and the requests."""

    @api.post('/powers', dependencies=[authorized])
    async def power(change: PowerChange) -> ConversationView:
        lab = _lab(host)
        await lab.set_power(change.power, on=change.on)
        return conversation_view(lab.board)

    @api.post('/grant', dependencies=[authorized])
    async def grant(seats: SeatGrant) -> ConversationView:
        # Only the person grants spare seats: no agent tool and no project's settings file records a grant.
        lab = _lab(host)
        await lab.grant_seats(seats)
        return conversation_view(lab.board)

    @api.post('/requests/{post_id}', dependencies=[authorized])
    async def answer_request(post_id: PostId, answer: RequestAnswer) -> ConversationView:
        # A yes makes the move as the person's own: the same events that the person's own move records.
        # Only a press is a yes. Words alone make no move, and the record keeps a no.
        lab = _lab(host)
        await lab.answer_request(
            post_id, yes=answer.yes, minutes=answer.minutes, words=answer.words, adds=host.add_seat
        )
        return conversation_view(lab.board)

    @api.post('/requests/{post_id}/minutes', dependencies=[authorized])
    async def take_minutes_back(post_id: PostId) -> ConversationView:
        lab = _lab(host)
        await lab.take_minutes_back(post_id)
        return conversation_view(lab.board)


def _seat_routes(api: FastAPI, host: Host, activity: Activity, authorized: params.Depends) -> None:
    """Add the person's actions on seats: what the harnesses offer, one agent's seat, and the coordinator seat."""

    @api.post('/offers', dependencies=[authorized])
    async def offers() -> SetupView:
        # The form that adds an agent to a lab that was served again has no offers until the harnesses are asked.
        return host.ask_harnesses()

    @api.post('/agents/{agent_id}/seat', dependencies=[authorized])
    async def change_seat(agent_id: AgentId, change: SeatChange) -> LabView:
        await host.change_seat(agent_id, change)
        return _view_of(_lab(host), activity)

    @api.post('/agents/{agent_id}/profile', dependencies=[authorized])
    async def change_profile(agent_id: AgentId, change: ProfileChange) -> LabView:
        # The person takes back what an agent chose, or gives its seat a role. The record keeps the earlier text.
        lab = _lab(host)
        if lab.board.agent(agent_id) is None:
            raise NotFound(f'The lab has no agent with the ID {agent_id}.')
        await lab.change_profile(
            agent_id,
            PERSON,
            reset_name=change.reset_name,
            about='' if change.reset_about else None,
            reset_picture=change.reset_picture,
            given_role=change.role,
        )
        return _view_of(lab, activity)

    @api.post('/reviewers', dependencies=[authorized])
    async def reviewer_seats(request: ReviewerSeats) -> LabView:
        # The number is the lab's own. The settings files keep what new labs start with.
        lab = _lab(host)
        settings = lab.board.settings
        if settings.reviewers.seats != request.seats:
            reviewers = settings.reviewers.model_copy(update={'seats': request.seats})
            await lab.set_settings(settings.model_copy(update={'reviewers': reviewers}))
        return _view_of(lab, activity)

    @api.post('/coordinator', dependencies=[authorized])
    async def coordinator(seat: CoordinatorSeat) -> LabView:
        # The seat has no holder after this. A seat that the person closes stays free until the person gives it.
        lab = _lab(host)
        await lab.set_coordinator(None, PERSON, free=seat.open)
        return _view_of(lab, activity)

    _coordinator_routes(api, host, authorized)
    _dashboard_routes(api, host, activity, authorized)
    _limit_routes(api, host, activity, authorized)
    _allowance_routes(api, host, activity, authorized)
    _vote_routes(api, host, authorized)
    _deliverable_routes(api, host, activity, authorized)


def _limit_routes(api: FastAPI, host: Host, activity: Activity, authorized: params.Depends) -> None:
    """Add the person's limits of the lab beside its time: the budget, the disk limit, and the pace."""

    @api.post('/pace', dependencies=[authorized])
    async def pace(move: PaceMove) -> LabView:
        # The person's move replaces the coordinator's of the same kind, so only the person raises.
        lab = _lab(host)
        await lab.set_pace(move)
        return _view_of(lab, activity)

    @api.post('/pace/coordinator', dependencies=[authorized])
    async def share(request: ShareRequest) -> LabView:
        # The share is the lab's own setting. The settings files keep what new labs start with.
        lab = _lab(host)
        settings = lab.board.settings
        if settings.pace.coordinator_tokens_per_hour != request.tokens_per_hour:
            pace = PaceSettings(coordinator_tokens_per_hour=request.tokens_per_hour)
            await lab.set_settings(settings.model_copy(update={'pace': pace}))
        return _view_of(lab, activity)

    @api.post('/budget', dependencies=[authorized])
    async def budget(request: BudgetRequest) -> LabView:
        lab = _lab(host)
        await lab.set_budget(request.tokens, request.dollars)
        return _view_of(lab, activity)

    @api.post('/disk', dependencies=[authorized])
    async def disk(request: DiskRequest) -> LabView:
        # The limit is the lab's own. The settings files keep what new labs start with.
        lab = _lab(host)
        settings = lab.board.settings
        if settings.disk.limit_gb != request.limit_gb:
            await host.measure_disk()
            await lab.set_settings(settings.model_copy(update={'disk': DiskSettings(limit_gb=request.limit_gb)}))
        return _view_of(lab, activity)


def _allowance_routes(api: FastAPI, host: Host, activity: Activity, authorized: params.Depends) -> None:
    """
    Add the person's own presses on allowances and actions.

    The person confirms a draft, ends an allowance, pauses every action, and answers an action that waits. No tool of
    an agent reaches any of them.
    """

    @api.post('/allowances/{allowance_id}/start', dependencies=[authorized])
    async def start_allowance(allowance_id: AllowanceId) -> LabView:
        lab = _lab(host)
        await lab.start_allowance(allowance_id)
        return _view_of(lab, activity)

    @api.post('/allowances/{allowance_id}/end', dependencies=[authorized])
    async def end_allowance(allowance_id: AllowanceId) -> LabView:
        lab = _lab(host)
        await lab.end_allowance(allowance_id)
        return _view_of(lab, activity)

    @api.post('/actions/pause', dependencies=[authorized])
    async def pause_actions(request: ActionsPause) -> LabView:
        lab = _lab(host)
        await lab.pause_actions(paused=request.paused)
        return _view_of(lab, activity)

    @api.post('/actions/{post_id}/decision', dependencies=[authorized])
    async def decide_action(post_id: PostId, answer: ActionAnswer) -> LabView:
        # The answer is also the person's reply to the action, so its author hears it. Only a press is a yes.
        lab = _lab(host)
        await lab.decide_action(post_id, yes=answer.yes, words=answer.words)
        return _view_of(lab, activity)


def _vote_routes(api: FastAPI, host: Host, authorized: params.Depends) -> None:
    """Add the person's votes and badges on posts. Each answer is the post as it stands after the change."""

    @api.post('/votes', dependencies=[authorized])
    async def vote(request: VoteRequest) -> PostView:
        return await Member(_lab(host), PERSON).vote(request.post, request.direction, request.reason)

    @api.post('/badges', dependencies=[authorized])
    async def badge(request: BadgeRequest) -> PostView:
        return await Member(_lab(host), PERSON).badge(
            request.post, request.badge, request.action, request.reason, proof=request.proof, giver=request.giver
        )


DECISIONS: dict[str, Decision] = {'accept': 'accepted', 'ask_changes': 'changes_asked', 'take_back': 'taken_back'}
"""The decision that the record keeps for each of the person's buttons on an offer."""


def _deliverable_routes(api: FastAPI, host: Host, activity: Activity, authorized: params.Depends) -> None:
    """Add the person's actions on deliverables: state one, change it, remove it, and decide about an offer."""

    @api.post('/deliverables', dependencies=[authorized])
    async def add_deliverable(request: DeliverableRequest) -> LabView:
        lab = _lab(host)
        await lab.add_deliverable(request.text)
        return _view_of(lab, activity)

    @api.post('/deliverables/{deliverable_id}', dependencies=[authorized])
    async def change_deliverable(deliverable_id: DeliverableId, request: DeliverableRequest) -> LabView:
        # The same sentence again records nothing.
        lab = _lab(host)
        await lab.change_deliverable(deliverable_id, request.text)
        return _view_of(lab, activity)

    @api.delete('/deliverables/{deliverable_id}', dependencies=[authorized])
    async def remove_deliverable(deliverable_id: DeliverableId) -> LabView:
        lab = _lab(host)
        await lab.remove_deliverable(deliverable_id)
        return _view_of(lab, activity)

    @api.post('/deliverables/{deliverable_id}/decision', dependencies=[authorized])
    async def decide(deliverable_id: DeliverableId, request: DeliverableDecision) -> LabView:
        # The person's decision is also the person's reply to the offer, so the offer's author hears it.
        lab = _lab(host)
        await lab.decide(deliverable_id, DECISIONS[request.decision], request.offer, request.text)
        return _view_of(lab, activity)


def _lab(host: Host) -> Lab:
    lab = host.lab
    if lab is None:
        raise NoLab('This folder has no lab yet. Start one from the setup screen.')
    return lab


def _view_of(lab: Lab, activity: Activity) -> LabView:
    return lab_view(lab.board, activity, lab.now(), lab.disk)
