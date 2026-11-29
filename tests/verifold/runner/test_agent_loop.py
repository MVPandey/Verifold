import asyncio
import json
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta
from pathlib import Path

import acp
import pytest
from builders import START, until
from conftest import ServedBoard, agent, serve_board
from fakes import FAKE_HARNESS, FAKE_METER, FakeCopies

from verifold.harnesses.catalog import HarnessEntry
from verifold.protocol.allowances import AllowanceTerms
from verifold.protocol.app import AgentState, Retry, WaitsFor
from verifold.protocol.events import AlarmCondition, AlarmSet, TurnStarted, TurnSummary
from verifold.protocol.ids import PERSON
from verifold.protocol.join import MAX_NEWS, ActRequest, PostRequest
from verifold.protocol.moves import CapMove, PauseMove
from verifold.protocol.posts import Ask, FileEvidence, PermissionShown, QuestionShown
from verifold.protocol.settings import (
    AtTimeLimit,
    JobSettings,
    PermissionSettings,
    ReviewerSettings,
    Settings,
    WhileYouDecide,
)
from verifold.protocol.usage import LimitWindow, SeatLimits, Usage
from verifold.runner import agent_loop
from verifold.runner.agent_loop import AgentLoop, AgentSetup, LoopSettings, Shared
from verifold.runner.git import own_git
from verifold.runner.messages import (
    CLOSED,
    DEPARTURE,
    DOORBELL,
    HARNESS_FAILED,
    IN_TURN,
    MODE_CHANGED,
    OUT_OF_TIME,
    RERUN_WANTED,
    RESTARTED,
    ROUND_CLOSED,
    STARTED_AGAIN,
    alarm_message,
    back_message,
    cut_short_message,
    limit_message,
    more_time_message,
    time_facts,
)
from verifold.runner.permissions import Refusals
from verifold.runner.session import AgentSession, PermissionChoice, PermissionRequest, TurnResult
from verifold.server.activity import Activity
from verifold.server.lab import Lab, Said
from verifold.server.member import Member
from verifold.server.status import missed
from verifold.society.alarms import rings_at
from verifold.society.attention import news
from verifold.society.lifecycle import lab_state, pending_alarm
from verifold.society.pace import limits_of, limits_unreported
from verifold.society.turns import before
from verifold.society.views import needs_person
from verifold.store.record_file import RecordFile


@pytest.fixture
def log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / 'calls.jsonl'
    monkeypatch.setenv('FAKE_ACP_LOG', str(path))
    return path


def calls(log: Path, event: str) -> list[dict[str, object]]:
    # The fake harness appends to the log, so a read can end inside a line. Only the lines that end are whole.
    lines = log.read_text().split('\n')[:-1] if log.exists() else []
    return [call for call in map(json.loads, lines) if call['event'] == event]


def folder_of(tmp_path: Path) -> Path:
    """Return the folder of `bo` in the lab that `tmp_path` holds, where Verifold commits it after each turn."""
    return tmp_path / '.verifold' / 'agents' / 'bo'


def loop_for(
    served: ServedBoard,
    tmp_path: Path,
    activity: Activity | None = None,
    refusals: Refusals | None = None,
    *,
    harness: HarnessEntry = FAKE_HARNESS,
    **settings: float,
) -> AgentLoop:
    member, token = served.seat('bo')
    joined = served.lab.board.agent('bo')
    assert joined is not None
    folder = folder_of(tmp_path)
    folder.mkdir(parents=True, exist_ok=True)
    setup = AgentSetup(
        agent=joined.agent,
        harness=harness,
        lab=tmp_path,
        folder=folder,
        log=tmp_path / 'bo.log',
        token=token,
        start='Start.',
    )
    # No quiet window by default, so a doorbell rings as soon as a post for the agent arrives. A cancelled turn
    # waits a moment for the harness's answer, which the fake harness gives at once when it gives one.
    options = {'retry_after': 0.0, 'quiet': 0.0, 'cancel_wait': 0.05} | settings
    return AgentLoop(
        member,
        setup,
        LoopSettings(mcp_url=served.url, **options),
        shared=Shared(activity=activity, refusals=refusals),
    )


def pass_time(served: ServedBoard, seconds: int) -> None:
    """Move the lab's clock on by `seconds`. Each look at that clock is one second, so no test waits for an alarm."""
    for _ in range(seconds):
        served.lab.now()


SIDE_NOTE = PostRequest(kind='message', text='A side note.', thread='t-1')
"""A post that rings no doorbell for `bo`. The board changes, so the loop of `bo` looks at the clock again."""


def posts_by(served: ServedBoard, author: str) -> list[str]:
    return [entry.post.text for entry in served.lab.board.posts if entry.post.author == author]


async def test_the_agent_starts_and_the_doorbell_rings_only_for_posts_for_it(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        await lab.post(PostRequest(kind='message', text='A side note.', thread='t-1'), 'ada')
        await asyncio.sleep(0.3)
        assert [call['text'] for call in calls(log, 'prompt')] == ['Start.']

        await lab.post(PostRequest(kind='ask', text='Which layer?', thread='t-1', mentions=('bo',)), 'person')
        await until(lambda: len(lab.board.turns) == 2)
    finally:
        running.cancel()

    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', DOORBELL]
    assert posts_by(served, 'bo')[0] == 'Hello from bo.'
    assert posts_by(served, 'bo')[-1].startswith('Seen p-')
    turn = lab.board.turns[-1]
    assert (turn.agent, turn.usage, turn.error) == (
        'bo',
        Usage(input_tokens=13, cached_input_tokens=3, output_tokens=5),
        None,
    )
    assert turn.cost_usd == pytest.approx(0.01)


async def test_a_vote_and_a_badge_on_an_agents_post_ring_no_doorbell(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        mine = next(entry.post.id for entry in lab.board.posts if entry.post.author == 'bo')
        await lab.vote('ada', mine, 'down', 'One seed only.')
        await lab.vote('person', mine, 'up', 'This is what I asked.')
        await lab.badge('person', mine, 'promising', reason='Go on here.')
        await lab.badge('ada', mine, 'breakthrough', reason='It gives the size.')
        await lab.badge('person', mine, 'breakthrough', 'second')
        # The board changed five times, and nothing of it starts a turn.
        await asyncio.sleep(0.3)
        assert [call['text'] for call in calls(log, 'prompt')] == ['Start.']
        assert len(lab.board.starts) == 1

        # A post for the agent still rings, and the result of its next call has the votes and the badges.
        await lab.post(PostRequest(kind='ask', text='Which layer?', thread='t-1', mentions=('bo',)), 'person')
        await until(lambda: len(lab.board.turns) == 2)
    finally:
        running.cancel()

    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', DOORBELL]


async def test_a_post_that_the_agent_got_in_a_tool_result_during_its_turn_rings_no_doorbell(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        # The ask arrives before the agent's first post, so the result of that post carries it as news.
        await lab.post(PostRequest(kind='ask', text='Which layer?', thread='t-1', mentions=('bo',)), 'ada')
        await until(lambda: len(lab.board.turns) == 1)
        await asyncio.sleep(0.3)
    finally:
        running.cancel()

    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.']
    assert posts_by(served, 'bo') == ['Hello from bo.']


async def test_one_doorbell_covers_a_burst_of_posts(served: ServedBoard, tmp_path: Path, log: Path) -> None:
    lab = served.lab
    # The posts come with a gap, so the loop sees the first one alone and must wait for a quiet board. The quiet
    # window is far longer than the gaps, so a slow machine cannot split the burst.
    running = asyncio.create_task(loop_for(served, tmp_path, quiet=0.5, max_quiet=10).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        for number in range(3):
            await lab.post(PostRequest(kind='ask', text=f'Question {number}?', thread='t-1', mentions=('bo',)), 'ada')
            await asyncio.sleep(0.05)
        await until(lambda: len(lab.board.turns) == 2)
        # A second doorbell would ring after one more quiet window.
        await asyncio.sleep(0.8)
    finally:
        running.cancel()

    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', DOORBELL]
    assert len([text for text in posts_by(served, 'bo') if text.startswith('Seen p-')]) == 3


async def test_a_post_of_the_person_rings_at_once_and_an_agents_post_waits_for_a_quiet_board(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    # The board never counts as quiet here, so a doorbell that waits for a quiet board waits for an hour.
    running = asyncio.create_task(loop_for(served, tmp_path, quiet=3_600, max_quiet=3_600).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        asked = await lab.post(PostRequest(kind='ask', text='Which layer?', thread='t-1', mentions=('bo',)), 'ada')
        # The short sleep shows that nothing rings for an agent's post.
        await asyncio.sleep(0.05)
        waited = [call['text'] for call in calls(log, 'prompt')]
        # A post of the person for the agent ends that wait, and one doorbell covers both posts.
        await lab.post(PostRequest(kind='message', text='Bo, take the tail.', thread='t-1', mentions=('bo',)), 'person')
        await until(lambda: len(lab.board.turns) == 2)
        # A post of the person that names nobody is for every agent, and it starts a turn with no wait at all.
        await lab.post(PostRequest(kind='message', text='Change of plan.', thread='t-1'), 'person')
        await until(lambda: len(lab.board.turns) == 3)
        # Another agent's post still waits after it.
        await lab.post(PostRequest(kind='ask', text='And now?', thread='t-1', mentions=('bo',)), 'ada')
        await asyncio.sleep(0.05)
    finally:
        running.cancel()

    assert waited == ['Start.']
    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', DOORBELL, DOORBELL]
    # The agent answered the first ask in the turn that the person's post started, and the second ask still waits.
    assert [text for text in posts_by(served, 'bo') if text.startswith('Seen p-')] == [f'Seen {asked.post.id}.']


async def test_a_post_that_verifold_writes_in_the_persons_name_rings_at_once(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    # The board never counts as quiet here, so a doorbell that waits for a quiet board waits for an hour.
    running = asyncio.create_task(loop_for(served, tmp_path, quiet=3_600, max_quiet=3_600).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        # The revision comes with a post of the person that names nobody, so it is for every agent.
        await lab.revise_question('Does it hold on large inputs?')
        await until(lambda: len(lab.board.turns) == 2)
    finally:
        running.cancel()

    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', DOORBELL]
    told = lab.board.post(lab.board.revisions[-1].post)
    assert told is not None
    assert told.post.author == 'person'


async def test_an_agent_that_read_one_page_of_its_posts_gets_a_doorbell_for_the_rest(
    served: ServedBoard, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab = served.lab
    member, token = served.seat('bo')
    prompts: list[str] = []
    pages: list[int] = []

    async def read_one_page(_: AgentSession, message: str) -> TurnResult:
        # The agent reads one page of its posts after a doorbell, and then ends its turn.
        prompts.append(message)
        if message == DOORBELL:
            pages.append(len((await member.wait(timeout=0)).posts))
        return TurnResult(stop_reason='end_turn', usage=Usage())

    monkeypatch.setattr(AgentSession, 'send', read_one_page)
    monkeypatch.setattr(served, 'seat', lambda _: (member, token))
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        asks = (
            PostRequest(kind='ask', text=f'Question {number}?', thread='t-1', mentions=('bo',))
            for number in range(MAX_NEWS + 3)
        )
        await asyncio.gather(*(lab.post(ask, 'ada') for ask in asks))
        await until(lambda: len(pages) == 2)
        await asyncio.sleep(0.3)
    finally:
        running.cancel()

    assert prompts == ['Start.', DOORBELL, DOORBELL]
    assert pages == [MAX_NEWS, 3]


async def test_a_message_whose_turn_read_nothing_rings_no_second_time_and_the_next_message_rings(
    served: ServedBoard, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The person's app says so under the message: "Its last turn ended without reading this. Your next message
    # wakes it."
    lab = served.lab
    await lab.set_coordinator('bo', 'person')
    prompts: list[str] = []

    async def read_nothing(_: AgentSession, message: str) -> TurnResult:
        # The agent ends each turn without a call of a board tool, so no result carries a post to it.
        prompts.append(message)
        return TurnResult(stop_reason='end_turn', usage=Usage())

    monkeypatch.setattr(AgentSession, 'send', read_nothing)
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        await lab.post(PostRequest(kind='message', text='Stop the tail line.', conversation=True), 'person')
        await until(lambda: len(lab.board.turns) == 2)
        # The short sleep shows that the message rings no second time.
        await asyncio.sleep(0.05)
        spent = list(prompts)
        await lab.post(PostRequest(kind='message', text='Are you there?', conversation=True), 'person')
        await until(lambda: len(lab.board.turns) == 3)
    finally:
        running.cancel()

    assert spent == ['Start.', DOORBELL]
    assert prompts == ['Start.', DOORBELL, DOORBELL]


async def test_a_doorbell_does_not_wait_longer_than_the_limit_for_a_board_that_stays_busy(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab

    async def chatter() -> None:
        while True:
            await lab.post(PostRequest(kind='message', text='Still busy.', thread='t-1'), 'ada')
            await asyncio.sleep(0.1)

    running = asyncio.create_task(loop_for(served, tmp_path, quiet=5, max_quiet=0.5).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        await lab.post(PostRequest(kind='ask', text='Which layer?', thread='t-1', mentions=('bo',)), 'ada')
        busy = asyncio.create_task(chatter())
        try:
            await until(lambda: len(calls(log, 'prompt')) == 2, timeout=5)
        finally:
            busy.cancel()
    finally:
        running.cancel()

    assert calls(log, 'prompt')[1]['text'] == DOORBELL


async def test_the_alarm_that_an_agent_set_in_its_turn_rings_once_after_the_turn(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab = served.lab
    # The alarm that the agent sets later replaces this one, so this one never rings.
    stale = await lab.set_alarm('bo', 0.03, quiet=False)
    # Every turn of this agent runs until Verifold cuts it short, so the test can set an alarm inside a turn.
    monkeypatch.setenv('FAKE_ACP_SLOW', '1')
    activity = Activity()
    running = asyncio.create_task(loop_for(served, tmp_path, activity, turn_timeout=0.5).run())
    try:
        # The alarm is set in the first turn. That turn is cut, the agent goes on once, and that turn is cut too.
        await until(lambda: len(lab.board.starts) == 1)
        set_ = await lab.set_alarm('bo', 0.02, quiet=False)
        await until(lambda: len(calls(log, 'prompt')) >= 3)
    finally:
        running.cancel()

    cut = cut_short_message('The turn ran past 0.5 seconds and was cancelled.')
    prompts = [call['text'] for call in calls(log, 'prompt')]
    assert prompts[:3] == ['Start.', cut, alarm_message(set_)]
    assert alarm_message(stale) not in prompts
    # The start of the turn that the ring started says which alarm rang.
    assert [start.rang for start in lab.board.starts[:3]] == [None, None, set_.seq]


async def test_an_alarm_stays_through_a_turn_that_a_post_started_and_rings_once_at_its_time(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        # Each look at the lab's clock is one second, so the alarm is some looks ahead.
        set_ = await lab.set_alarm('bo', 0.5, quiet=False)
        await lab.post(PostRequest(kind='ask', text='Which layer?', thread='t-1', mentions=('bo',)), 'ada')
        await until(lambda: len(lab.board.turns) == 2)
        assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', DOORBELL]
        assert pending_alarm(lab.board, 'bo') == set_
        pass_time(served, 30)
        # The loop looks at the clock again when the board changes.
        await lab.post(SIDE_NOTE, 'ada')
        await until(lambda: len(lab.board.turns) == 3)
        await asyncio.sleep(0.3)
    finally:
        running.cancel()

    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', DOORBELL, alarm_message(set_)]
    assert ([start.rang for start in lab.board.starts], pending_alarm(lab.board, 'bo')) == (
        [None, None, set_.seq],
        None,
    )


async def test_an_alarm_on_a_condition_rings_once_when_the_record_meets_it_and_not_before(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    await lab.set_budget(1_000, None)
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        spent = AlarmCondition(kind='budget_percent', threshold=50)
        set_ = await lab.set_alarm('bo', 0, quiet=False, conditions=(spent,))
        # A turn that spends less than the share changes the board, and the alarm does not ring.
        await lab.end_turn(TurnSummary(agent='ada', seconds=1, usage=Usage(input_tokens=200)))
        await asyncio.sleep(0.2)
        assert (len(lab.board.turns), pending_alarm(lab.board, 'bo')) == (2, set_)
        await lab.end_turn(TurnSummary(agent='ada', seconds=1, usage=Usage(input_tokens=400)))
        await until(lambda: len(lab.board.turns) == 4)
        await lab.end_turn(TurnSummary(agent='ada', seconds=1, usage=Usage(input_tokens=10)))
        await asyncio.sleep(0.3)
    finally:
        running.cancel()

    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', alarm_message(set_, cause=spent)]
    assert ([start.rang for start in lab.board.starts], pending_alarm(lab.board, 'bo')) == ([None, set_.seq], None)


async def test_an_alarm_whose_time_comes_while_its_agent_is_in_a_turn_rings_when_that_turn_ends(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab = served.lab
    monkeypatch.setenv('FAKE_ACP_TURN_SECONDS', '0.5')
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        set_ = await lab.set_alarm('bo', 0.2, quiet=False)
        await lab.post(PostRequest(kind='ask', text='Which layer?', thread='t-1', mentions=('bo',)), 'ada')
        await until(lambda: len(lab.board.starts) == 2)
        # The time of the alarm passes while the turn for the post runs.
        pass_time(served, 15)
        rings = rings_at(lab.board, set_)
        assert rings is not None
        assert (len(lab.board.turns), lab.now() > rings) == (1, True)
        await until(lambda: len(lab.board.turns) == 3)
        await asyncio.sleep(0.3)
    finally:
        running.cancel()

    # The message says why the alarm rings after its time.
    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', DOORBELL, alarm_message(set_, IN_TURN)]


async def test_an_alarm_for_a_quiet_board_stays_through_a_turn_that_a_post_started(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        set_ = await lab.set_alarm('bo', 0.5, quiet=True)
        await lab.post(PostRequest(kind='ask', text='Which layer?', thread='t-1', mentions=('bo',)), 'ada')
        await until(lambda: len(lab.board.turns) == 2)
        assert pending_alarm(lab.board, 'bo') == set_
        pass_time(served, 30)
        # The board changes without a post, so the loop looks at the clock and the board stays quiet.
        await lab.set_profile('ada', None, 'Step 1.')
        await until(lambda: len(lab.board.turns) == 3)
        await asyncio.sleep(0.3)
    finally:
        running.cancel()

    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', DOORBELL, alarm_message(set_)]
    # It rang half a minute after the newest post before it, which came after the agent set it.
    rang = lab.board.starts[-1]
    quiet_from = max(entry.at for entry in lab.board.posts if entry.seq < rang.seq)
    assert (rang.rang, quiet_from > set_.at, rang.at >= quiet_from + timedelta(seconds=30)) == (set_.seq, True, True)


async def test_an_alarm_from_an_older_record_is_spent_when_a_post_starts_the_next_turn(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab = served.lab
    monkeypatch.setenv('FAKE_ACP_TURN_SECONDS', '0.5')
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.starts) == 1)
        # The record of an older Verifold says of no alarm that it stays.
        await lab._commit(lambda _, seq, at: AlarmSet(seq=seq, at=at, agent='bo', minutes=0.5))
        await until(lambda: len(lab.board.turns) == 1)
        old = pending_alarm(lab.board, 'bo')
        await lab.post(PostRequest(kind='ask', text='Which layer?', thread='t-1', mentions=('bo',)), 'ada')
        await until(lambda: len(lab.board.turns) == 2)
        pass_time(served, 60)
        await lab.post(SIDE_NOTE, 'ada')
        await asyncio.sleep(0.3)
    finally:
        running.cancel()

    assert old is not None
    assert not old.stays
    assert pending_alarm(lab.board, 'bo') is None
    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', DOORBELL]


async def test_a_harness_that_fails_in_the_turn_that_an_alarm_started_gets_the_alarm_again(
    served: ServedBoard, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab = served.lab
    prompts: list[str] = []

    async def fail_once(_: AgentSession, message: str) -> TurnResult:
        prompts.append(message)
        if len(prompts) == 2:
            raise BrokenPipeError('The harness closed its stdin.')
        return TurnResult(stop_reason='end_turn', usage=Usage())

    monkeypatch.setattr(AgentSession, 'send', fail_once)
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        set_ = await lab.set_alarm('bo', 0.02, quiet=False)
        await until(lambda: len(prompts) == 3)
        await asyncio.sleep(0.5)
    finally:
        running.cancel()

    # The record says that the alarm rang when the failed turn started, so the next message carries it again.
    assert prompts == ['Start.', alarm_message(set_), alarm_message(set_)]
    assert [
        (start.rang, turn.error is None) for start, turn in zip(lab.board.starts, lab.board.turns, strict=True)
    ] == [
        (None, True),
        (set_.seq, False),
        (None, True),
    ]


async def test_an_alarm_that_is_due_rings_with_the_message_about_more_time_when_the_time_limit_stopped_the_processes(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    await lab.set_settings(Settings(jobs=JobSettings(at_time_limit=AtTimeLimit.STOP)))
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        set_ = await lab.set_alarm('bo', 0.02, quiet=False)
        await lab.set_time_left(timedelta(0))
        await lab.run_out_of_time()
        # The loop sees the lab out of time, and then the time of the alarm passes.
        await asyncio.sleep(0.1)
        pass_time(served, 5)
        await lab.set_time_left(timedelta(hours=1))
        await until(lambda: len(lab.board.turns) == 2)
        await asyncio.sleep(0.3)
    finally:
        running.cancel()

    more = more_time_message(lab.board.ends_at, AtTimeLimit.STOP)
    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', f'{more} {alarm_message(set_, OUT_OF_TIME)}']
    assert lab.board.starts[-1].rang == set_.seq


async def test_an_alarm_that_its_agent_cancelled_does_not_ring(served: ServedBoard, tmp_path: Path, log: Path) -> None:
    lab = served.lab
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        await lab.set_alarm('bo', 0.02, quiet=False)
        await lab.set_alarm('bo', 0, quiet=False)
        # The time of the cancelled alarm passes, and the loop looks at the clock.
        pass_time(served, 5)
        await lab.post(SIDE_NOTE, 'ada')
        await asyncio.sleep(0.3)
    finally:
        running.cancel()

    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.']


async def test_an_alarm_does_not_ring_in_a_lab_that_is_out_of_time_and_rings_once_after_more_time(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        set_ = await lab.set_alarm('bo', 0.02, quiet=False)
        await lab.set_time_left(timedelta(0))
        await lab.run_out_of_time()
        # The time of the alarm passes, and the loop looks at the clock.
        pass_time(served, 5)
        await lab.set_profile('ada', None, 'Waits.')
        await asyncio.sleep(0.3)
        assert [call['text'] for call in calls(log, 'prompt')] == ['Start.']

        await lab.set_time_left(timedelta(hours=1))
        await until(lambda: len(lab.board.turns) == 2)
        await asyncio.sleep(0.5)
    finally:
        running.cancel()

    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', alarm_message(set_, OUT_OF_TIME)]


async def test_an_alarm_does_not_ring_in_a_closed_lab_and_rings_with_the_doorbell_when_the_lab_is_open_again(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    await lab.post(PostRequest(kind='reading', text='The lab reads the question as asked.', thread='t-1'), 'ada')
    await lab.post(PostRequest(kind='close', text='The answer stands.', thread='t-1'), 'ada')
    await lab.post(PostRequest(kind='answer', text='Agreed.', thread='t-1', reply_to='p-3', accepts=True), 'bo')
    activity = Activity()
    running = asyncio.create_task(loop_for(served, tmp_path, activity).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        set_ = await lab.set_alarm('bo', 0.02, quiet=False)
        # The time of the alarm passes, and the loop looks at the clock.
        pass_time(served, 5)
        await lab.set_profile('ada', None, 'Done.')
        await asyncio.sleep(0.3)
        assert [call['text'] for call in calls(log, 'prompt')] == ['Start.']
        # The alarm still waits. The person's post opens the lab again.
        assert pending_alarm(lab.board, 'bo') == set_
        await lab.post(PostRequest(kind='message', text='Go on with line B.', thread='t-1'), 'person')
        await until(lambda: len(lab.board.turns) == 2)
        await asyncio.sleep(0.5)
    finally:
        running.cancel()

    # One message carries the doorbell and the alarm that is due, so the alarm wakes the agent once.
    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', f'{DOORBELL} {alarm_message(set_, CLOSED)}']
    assert (lab.board.starts[-1].rang, pending_alarm(lab.board, 'bo')) == (set_.seq, None)


async def test_a_failed_turn_gives_the_agent_its_news_again(
    served: ServedBoard, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab = served.lab
    member, token = served.seat('bo')
    before = member.seen

    async def read_then_crash(*_: object) -> None:
        # The harness got the post in a tool result, and then its process died.
        assert member.news() is not None
        raise BrokenPipeError('The harness closed its stdin.')

    monkeypatch.setattr(AgentSession, 'send', read_then_crash)
    # The loop gets this member, so the test can read as the agent and look at its cursor.
    monkeypatch.setattr(served, 'seat', lambda _: (member, token))
    loop = loop_for(served, tmp_path, max_failures=1)
    await lab.post(PostRequest(kind='ask', text='Which layer?', thread='t-1', mentions=('bo',)), 'ada')

    async with asyncio.timeout(30):
        await loop.run()

    assert member.seen == before
    assert [entry.post.text for entry in (await member.wait(timeout=0)).posts] == ['Which layer?']


async def test_a_failing_harness_is_restarted_with_its_session_and_stops_after_three_failures(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_CRASH', '1')

    async with asyncio.timeout(30):
        await loop_for(served, tmp_path).run()

    # The second failure is a turn in the conversation that the harness loaded, so the last start opens a new one.
    assert len(calls(log, 'new_session')) == 2
    assert [call['session'] for call in calls(log, 'load_session')] == ['session-bo']
    turns = served.lab.board.turns
    assert len(turns) == 3
    assert all(turn.error for turn in turns)
    # The record says that Verifold stopped the agent, so a restart of Verifold does not start it again.
    assert [turn.stopped for turn in turns] == [False, False, True]
    assert before(served.lab.board, 'bo').stopped


async def test_a_turn_past_its_timeout_is_cancelled(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_SLOW', '1')
    activity = Activity()
    running = asyncio.create_task(loop_for(served, tmp_path, activity, turn_timeout=0.5).run())
    try:
        await until(lambda: len(served.lab.board.turns) == 1)
        await until(lambda: bool(calls(log, 'cancel')))
        # The agent did not choose to stop, so it goes on once and hears why. A second cut waits for a post.
        await until(lambda: len(served.lab.board.turns) == 2)
        await until(lambda: activity.of('bo').state == 'idle')
        await asyncio.sleep(0.3)
    finally:
        running.cancel()

    cut = 'The turn ran past 0.5 seconds and was cancelled.'
    assert [turn.error for turn in served.lab.board.turns] == [cut, cut]
    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', cut_short_message(cut)]
    # The harness never answered the cancelled prompt, so the turns have no tokens, and the loop went on.
    assert [turn.usage for turn in served.lab.board.turns] == [Usage(), Usage()]


async def test_a_cancelled_turn_counts_the_tokens_and_the_cost_of_the_harnesss_answer_to_the_cancel(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_SLOW', '1')
    monkeypatch.setenv('FAKE_ACP_ANSWER_CANCEL', '1')
    lab = served.lab
    await lab.set_budget(5_000, None)
    # The answer comes at once, so the long wait for it is never spent.
    running = asyncio.create_task(loop_for(served, tmp_path, turn_timeout=0.3, cancel_wait=60).run())
    try:
        await until(lambda: len(lab.board.turns) == 2)
    finally:
        running.cancel()
        with suppress(asyncio.CancelledError):
            await running

    turns = lab.board.turns
    assert bool(calls(log, 'cancel'))
    assert [turn.error for turn in turns] == ['The turn ran past 0.3 seconds and was cancelled.'] * 2
    assert [turn.usage for turn in turns] == [Usage(input_tokens=700, output_tokens=500)] * 2
    assert [turn.cost_usd for turn in turns] == [pytest.approx(0.05)] * 2
    # The budget counts the tokens of the cut turns.
    assert lab.board.spent_tokens == 2_400


@pytest.mark.usefixtures('log')
async def test_a_permission_request_waits_for_the_persons_answer_on_the_board(
    served: ServedBoard, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_PERMISSION', '1')
    lab = served.lab
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: any(entry.post.kind == 'ask' for entry in lab.board.posts))
        asked = lab.board.posts[-1].post
        await lab.post(PostRequest(kind='answer', text='Allow once', thread=asked.thread, reply_to=asked.id), 'person')
        await until(lambda: 'Permission: yes.' in posts_by(served, 'bo'))
    finally:
        running.cancel()

    assert asked.text == 'Permission needed: a tool call'


NO_WAIT = Settings(permissions=PermissionSettings(while_you_decide=WhileYouDecide.REFUSE))
WAIT = Settings(permissions=PermissionSettings(while_you_decide=WhileYouDecide.WAIT))


@pytest.mark.usefixtures('log')
async def test_when_the_person_chose_that_agents_wait_a_command_that_no_grant_can_cover_waits_for_the_answer(
    served: ServedBoard, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_COMMAND', 'git commit -m "x"')
    lab = served.lab
    await lab.set_settings(WAIT)
    running = asyncio.create_task(loop_for(served, tmp_path, refusals=Refusals(lab)).run())
    try:
        await until(lambda: any(entry.post.kind == 'ask' for entry in lab.board.posts))
        asked = lab.board.posts[-1].post
        waited = posts_by(served, 'bo')
        await lab.post(PostRequest(kind='answer', text='Allow once', thread=asked.thread, reply_to=asked.id), 'person')
        await until(lambda: 'Permission: yes.' in posts_by(served, 'bo'))
    finally:
        running.cancel()

    assert (lab.board.opened.auto_mode, asked.text) == (True, 'Permission needed: a shell command')
    assert isinstance(asked, Ask)
    assert (asked.choices, asked.request) == (('Allow once', 'Reject'), 'permission')
    assert 'The command:\n\n```\ngit commit -m "x"\n```' in asked.body
    assert all(not text.startswith('Permission:') for text in waited)


@pytest.mark.usefixtures('log')
async def test_a_question_of_the_harness_waits_for_the_persons_answer_on_the_board(
    served: ServedBoard, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_QUESTION', '1')
    lab = served.lab
    activity = Activity()
    running = asyncio.create_task(loop_for(served, tmp_path, activity).run())
    try:
        await until(lambda: any(entry.post.kind == 'ask' for entry in lab.board.posts))
        asked = lab.board.posts[-1].post
        state = activity.of('bo')
        await lab.post(PostRequest(kind='answer', text='dev', thread=asked.thread, reply_to=asked.id), 'person')
        await until(lambda: 'Answer: {"branch": "dev"}.' in posts_by(served, 'bo'))
    finally:
        running.cancel()

    assert isinstance(asked, Ask)
    assert (asked.text, asked.choices, asked.mentions) == ('A question from the harness', ('main', 'dev'), ('person',))
    assert asked.shown == QuestionShown(message='Which branch?', field='Branch', kind='choice')
    assert (state.state, state.detail, state.waits_for) == ('waiting', 'Asks you: a question of its harness', 'person')


@pytest.mark.usefixtures('log')
@pytest.mark.parametrize('settings', [NO_WAIT, None])
async def test_in_a_lab_with_auto_mode_or_by_the_persons_choice_a_command_is_refused_at_once_and_the_ask_stays(
    served: ServedBoard, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settings: Settings | None
) -> None:
    monkeypatch.setenv('FAKE_ACP_COMMAND', './gpu python3 train.py')
    lab = served.lab
    if settings:
        await lab.set_settings(settings)
    running = asyncio.create_task(loop_for(served, tmp_path, refusals=Refusals(lab)).run())
    try:
        await until(lambda: 'Permission: no.' in posts_by(served, 'bo'))
    finally:
        running.cancel()

    asks = [entry.post for entry in lab.board.posts if isinstance(entry.post, Ask)]
    assert lab.board.opened.auto_mode
    assert [ask.text for ask in asks] == ['Permission needed: a shell command']
    assert asks[0].choices == ('Allow once', 'Reject', 'Allow `./gpu` for every agent')
    assert [view.post.id for view in needs_person(lab.board)] == [asks[0].id]


@pytest.mark.usefixtures('log')
async def test_a_request_whose_only_no_stops_the_turn_waits_for_the_person_also_when_agents_do_not_wait(
    served: ServedBoard, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_COMMAND', './gpu python3 train.py')
    monkeypatch.setenv('FAKE_ACP_ABORT', '1')
    lab = served.lab
    await lab.set_settings(NO_WAIT)
    running = asyncio.create_task(loop_for(served, tmp_path, refusals=Refusals(lab)).run())
    try:
        await until(lambda: any(entry.post.kind == 'ask' for entry in lab.board.posts))
        asked = lab.board.posts[-1].post
        await asyncio.sleep(0.3)
        waited = [text for text in posts_by(served, 'bo') if text.startswith('Permission:')]
        await lab.post(PostRequest(kind='answer', text='Allow once', thread=asked.thread, reply_to=asked.id), 'person')
        await until(lambda: 'Permission: yes.' in posts_by(served, 'bo'))
        await until(lambda: len(lab.board.turns) == 1)
    finally:
        running.cancel()

    assert isinstance(asked, Ask)
    assert isinstance(asked.shown, PermissionShown)
    assert (waited, asked.shown.notes, asked.choices[1]) == ([], ('no_decline',), 'No, and stop')
    assert "offers no way to decline this request without stopping the agent's turn" in asked.body
    assert [turn.error for turn in lab.board.turns] == [None]


@pytest.mark.usefixtures('log')
async def test_a_request_that_waits_ends_with_its_turn_and_the_agents_next_request_is_the_live_one(
    served: ServedBoard, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_PERMISSION', '1')
    lab = served.lab

    def asks() -> list[Ask]:
        return [entry.post for entry in lab.board.posts if isinstance(entry.post, Ask)]

    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        # The lab runs out of time while the request waits, which ends the turn. With more time the agent goes on,
        # and its harness asks again. No turn has a time limit here, so no answer comes too late for its turn.
        await until(lambda: len(asks()) == 1)
        await lab.set_time_left(timedelta(0))
        await lab.run_out_of_time()
        await until(lambda: len(lab.board.turns) == 1)
        await lab.set_time_left(timedelta(hours=1))
        await until(lambda: len(asks()) == 2)
        old, live = asks()
        await until(lambda: [view.post.id for view in needs_person(lab.board)] == [live.id])
        await lab.post(PostRequest(kind='answer', text='Allow once', thread=old.thread, reply_to=old.id), 'person')
        await asyncio.sleep(0.2)
        late = [text for text in posts_by(served, 'bo') if text == 'Permission: yes.']
        await lab.post(PostRequest(kind='answer', text='Allow once', thread=live.thread, reply_to=live.id), 'person')
        await until(lambda: 'Permission: yes.' in posts_by(served, 'bo'))
    finally:
        running.cancel()

    ended = [entry.post for entry in lab.board.replies(old.id) if entry.post.author == 'bo']
    assert [post.text for post in ended] == [
        "This request ended with the agent's turn. An answer to it decides nothing."
    ]
    assert (late, 'Permission: cancelled.' in posts_by(served, 'bo')) == ([], True)
    # The request that ended with its turn is among what the person missed at once.
    assert [(item.post, item.what) for item in missed(lab.board)] == [(old.id, 'Asks for a permission of its harness')]


MAKE = PermissionRequest(
    title='run make',
    choices=(
        PermissionChoice(id='yes', name='Allow once', kind='allow_once'),
        PermissionChoice(id='no', name='Reject', kind='reject_once'),
    ),
)


async def test_an_agent_with_two_requests_shows_as_waiting_until_the_last_one_has_its_answer(
    served: ServedBoard, tmp_path: Path
) -> None:
    lab = served.lab
    activity = Activity()
    loop = loop_for(served, tmp_path, activity)
    loop._turn_over.clear()
    other = MAKE.model_copy(update={'title': 'run tests'})

    async def answer(number: int) -> None:
        asked = [entry.post for entry in lab.board.posts if isinstance(entry.post, Ask)][number]
        await lab.post(PostRequest(kind='answer', text='Allow once', thread=asked.thread, reply_to=asked.id), 'person')

    first, second = asyncio.create_task(loop._permission(MAKE)), asyncio.create_task(loop._permission(other))
    await until(lambda: len(needs_person(lab.board)) == 2)
    await answer(0)
    one = await first
    between = activity.of('bo').state
    await answer(1)
    two = await second

    assert (one, two, between, activity.of('bo').state) == ('yes', 'yes', 'waiting', 'working')


async def test_an_agent_whose_turn_ended_while_it_waited_does_not_show_as_working(
    served: ServedBoard, tmp_path: Path
) -> None:
    activity = Activity()
    loop = loop_for(served, tmp_path, activity)
    loop._turn_over.clear()
    asking = asyncio.create_task(loop._permission(MAKE))
    await until(lambda: bool(needs_person(served.lab.board)))
    loop._turn_over.set()

    assert (await asking, activity.of('bo').state, needs_person(served.lab.board)) == (None, 'waiting', ())


@pytest.mark.usefixtures('log')
async def test_a_granted_command_runs_without_a_question(
    served: ServedBoard, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_COMMAND', './gpu python3 train.py')
    lab = served.lab
    await lab.grant('./gpu')
    running = asyncio.create_task(loop_for(served, tmp_path, refusals=Refusals(lab)).run())
    try:
        await until(lambda: 'Permission: yes.' in posts_by(served, 'bo'))
    finally:
        running.cancel()

    assert all(entry.post.kind != 'ask' for entry in lab.board.posts)


@pytest.mark.usefixtures('log')
async def test_each_turn_records_a_snapshot_of_the_agents_folder(served: ServedBoard, tmp_path: Path) -> None:
    loop = loop_for(served, tmp_path)
    (folder_of(tmp_path) / 'notes.md').write_text('benchmark plan')
    running = asyncio.create_task(loop.run())
    try:
        await until(lambda: len(served.lab.board.turns) == 1)
    finally:
        running.cancel()

    # The commit is in Verifold's own Git directory, and the agent's folder got no repository for it.
    commit = served.lab.board.turns[0].snapshot
    assert commit is not None
    assert await own_git(tmp_path / '.verifold', 'show', f'{commit}:notes.md') == 'benchmark plan'
    assert not (folder_of(tmp_path) / '.git').exists()


@pytest.mark.usefixtures('log')
async def test_a_turn_of_an_agent_whose_folder_became_a_link_ends_without_a_snapshot(
    served: ServedBoard, tmp_path: Path
) -> None:
    loop = loop_for(served, tmp_path)
    # The agent's folder is moved away, and a link to it takes its place.
    folder_of(tmp_path).rename(tmp_path / 'elsewhere')
    folder_of(tmp_path).symlink_to(tmp_path / 'elsewhere', target_is_directory=True)
    running = asyncio.create_task(loop.run())
    try:
        await until(lambda: len(served.lab.board.turns) == 1)
    finally:
        running.cancel()

    # Verifold commits no folder through a link, and the turn still has its end in the record.
    assert (served.lab.board.turns[0].snapshot, served.lab.board.turns[0].error) == (None, None)
    assert not (tmp_path / '.verifold' / 'snapshots.git').exists()


class Recorded(Activity):
    """An activity store that keeps every change, in order."""

    def __init__(self) -> None:
        super().__init__()
        self.changes: list[tuple[str, str, str]] = []
        self.waits: list[WaitsFor | None] = []

    async def set(
        self,
        agent_id: str,
        state: AgentState,
        detail: str = '',
        waits_for: WaitsFor | None = None,
        retry: Retry | None = None,
    ) -> None:
        self.changes.append((agent_id, state, detail))
        self.waits.append(waits_for)
        await super().set(agent_id, state, detail, waits_for, retry)


@pytest.mark.usefixtures('log')
async def test_the_loop_reports_what_the_agent_is_doing(served: ServedBoard, tmp_path: Path) -> None:
    activity = Recorded()
    running = asyncio.create_task(loop_for(served, tmp_path, activity).run())
    try:
        await until(lambda: len(served.lab.board.turns) == 1)
        await until(lambda: activity.of('bo').state == 'idle')
    finally:
        running.cancel()
        with suppress(asyncio.CancelledError):
            await running

    states = [(state, detail) for _, state, detail in activity.changes]
    assert states[0] == ('working', '')
    # The harness's board call has its own title and no kind, so the agent works with no words of the harness.
    assert ('working', '') in states[1:]
    assert all('verifold.' not in detail for _, detail in states)
    assert states[-2:] == [('idle', ''), ('stopped', '')]


async def test_running_out_of_time_stops_the_turn_until_the_person_gives_more_time(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_SLOW', '1')
    lab = served.lab
    activity = Recorded()
    running = asyncio.create_task(loop_for(served, tmp_path, activity).run())
    try:
        await until(lambda: bool(calls(log, 'prompt')))
        await lab.set_time_left(timedelta(0))
        await lab.run_out_of_time()
        await until(lambda: activity.of('bo').state == 'waiting')
        assert [turn.error for turn in lab.board.turns] == ['The lab ran out of time, so Verifold cancelled the turn.']
        assert calls(log, 'cancel')

        await lab.set_time_left(timedelta(hours=1))
        await until(lambda: len(calls(log, 'prompt')) == 2)
    finally:
        running.cancel()
        with suppress(asyncio.CancelledError):
            await running

    assert calls(log, 'prompt')[1]['text'] == more_time_message(
        lab.board.ends_at, lab.board.settings.jobs.at_time_limit
    )
    assert activity.of('bo').detail == ''
    # The activity says what the agent waits for, so that the app does not take the wait for a turn.
    assert ('waiting', 'The lab is out of time. The person can give it more.', 'time') in [
        (state, detail, waits_for)
        for (_, state, detail), waits_for in zip(activity.changes, activity.waits, strict=True)
    ]


async def test_an_agent_out_of_time_wakes_for_its_posts_only_after_more_time(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        await lab.set_time_left(timedelta(0))
        await lab.run_out_of_time()
        await lab.post(PostRequest(kind='ask', text='Which layer?', thread='t-1', mentions=('bo',)), 'person')
        await asyncio.sleep(0.3)
        assert [call['text'] for call in calls(log, 'prompt')] == ['Start.']

        await lab.set_time_left(timedelta(hours=1))
        await until(lambda: len(lab.board.turns) == 2)
    finally:
        running.cancel()
        with suppress(asyncio.CancelledError):
            await running

    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', DOORBELL]


class BlockingSession:
    """A session whose turns never end, so the loop waits in a turn until the lab stops it."""

    id = 'session-1'
    loaded = False
    model = None

    async def send(self, _: str) -> None:
        await asyncio.Event().wait()


async def test_a_cleanup_that_fails_while_the_lab_stops_ends_the_agent_and_restarts_nothing(
    served: ServedBoard, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[bool] = []

    @asynccontextmanager
    async def open_session(*_: object) -> AsyncGenerator[BlockingSession]:
        opened.append(True)
        if len(opened) > 1:
            # The loop restarted the harness. Ending the loop here makes the test fail instead of hang.
            raise asyncio.CancelledError
        try:
            yield BlockingSession()
        finally:
            # A harness that closed its pipe early makes closing the connection fail.
            raise BrokenPipeError('The harness closed its stdin.')

    monkeypatch.setattr(AgentSession, 'open', open_session)
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    await until(lambda: bool(opened))

    running.cancel()
    async with asyncio.timeout(5):
        with pytest.raises(asyncio.CancelledError):
            await running

    assert opened == [True]


async def run_through_a_stop(served: ServedBoard, tmp_path: Path, *, post: bool) -> None:
    """Let the agent end its first turn, stop the lab under `stop`, maybe post for the agent, and add time."""
    lab = served.lab
    await lab.set_settings(Settings(jobs=JobSettings(at_time_limit=AtTimeLimit.STOP)))
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        await lab.set_time_left(timedelta(0))
        await lab.run_out_of_time()
        if post:
            await lab.post(PostRequest(kind='ask', text='Which layer?', thread='t-1', mentions=('bo',)), 'person')
            # The loop sees the post while the lab is still out of time.
            await asyncio.sleep(0.2)
        await lab.set_time_left(timedelta(hours=1))
        await until(lambda: len(lab.board.turns) == 2)
    finally:
        running.cancel()
        with suppress(asyncio.CancelledError):
            await running


async def test_under_stop_an_idle_agent_hears_that_its_processes_stopped_once_time_comes_back(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    await run_through_a_stop(served, tmp_path, post=False)

    stopped = more_time_message(served.lab.board.ends_at, AtTimeLimit.STOP)
    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', stopped]


async def test_under_stop_posts_that_came_meanwhile_ring_after_the_stop_message(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    await run_through_a_stop(served, tmp_path, post=True)

    stopped = more_time_message(served.lab.board.ends_at, AtTimeLimit.STOP)
    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', f'{stopped} {DOORBELL}']


async def test_under_stop_a_stop_while_the_turn_is_recorded_still_reaches_the_agent(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab = served.lab
    await lab.set_settings(Settings(jobs=JobSettings(at_time_limit=AtTimeLimit.STOP)))
    record_snapshot = agent_loop.snapshot

    async def slow_snapshot(project: Path, agent_id: str) -> str | None:
        # The lab stops and gets more time while the first turn's snapshot runs, as in a large folder.
        if not lab.board.turns:
            await lab.set_time_left(timedelta(0))
            await lab.run_out_of_time()
            await lab.set_time_left(timedelta(hours=1))
        return await record_snapshot(project, agent_id)

    monkeypatch.setattr(agent_loop, 'snapshot', slow_snapshot)
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 2)
    finally:
        running.cancel()
        with suppress(asyncio.CancelledError):
            await running

    stopped = more_time_message(lab.board.ends_at, AtTimeLimit.STOP)
    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', stopped]


async def test_an_agent_that_leaves_ends_its_turn_itself_and_then_its_harness_stops(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_LEAVE', 'bo')
    lab = served.lab
    activity = Activity()

    async with asyncio.timeout(30):
        await loop_for(served, tmp_path, activity).run()
    # A post for the agent starts nothing, because nothing runs for it any more.
    await lab.post(PostRequest(kind='ask', text='Which layer?', thread='t-1', mentions=('bo',)), 'ada')

    left = lab.board.gone('bo')
    assert left is not None
    assert (left.by, left.reason) == ('bo', 'Nothing is left for me.')
    # The turn in which it left ended by its own choice, after the event, and no other turn came.
    assert [(turn.error, turn.seq > left.seq) for turn in lab.board.turns] == [(None, True)]
    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.']
    assert (calls(log, 'cancel'), activity.of('bo').state) == ([], 'stopped')


async def test_the_persons_removal_stops_the_agents_turn_at_once_and_ends_its_harness(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_SLOW', '1')
    lab = served.lab
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    await until(lambda: bool(calls(log, 'prompt')))

    await lab.leave('bo', 'person')
    async with asyncio.timeout(30):
        await running

    assert [turn.error for turn in lab.board.turns] == ['The person removed the agent, so Verifold cancelled the turn.']
    assert (len(calls(log, 'cancel')), len(calls(log, 'prompt'))) == (1, 1)


async def test_an_idle_agent_that_the_person_removes_stops_without_another_turn(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    activity = Activity()
    running = asyncio.create_task(loop_for(served, tmp_path, activity).run())
    await until(lambda: activity.of('bo').state == 'idle')

    await lab.leave('bo', 'person')
    async with asyncio.timeout(30):
        await running

    assert (len(lab.board.turns), len(calls(log, 'prompt'))) == (1, 1)


async def test_an_agent_that_the_person_removes_while_its_doorbell_waits_for_a_quiet_board_stops_at_once(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    activity = Activity()
    # The board never counts as quiet here, so the doorbell for the ask would wait for an hour.
    running = asyncio.create_task(loop_for(served, tmp_path, activity, quiet=3_600, max_quiet=3_600).run())
    await until(lambda: activity.of('bo').state == 'idle')
    await lab.post(PostRequest(kind='ask', text='Which layer?', thread='t-1', mentions=('bo',)), 'ada')
    # The loop takes the post and starts to wait for a quiet board before the person removes the agent.
    for _ in range(50):
        await asyncio.sleep(0)

    await lab.leave('bo', 'person')
    async with asyncio.timeout(30):
        await running

    assert (len(lab.board.turns), len(calls(log, 'prompt'))) == (1, 1)


async def test_an_agent_that_the_person_removes_while_the_lab_is_out_of_time_stops_too(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_SLOW', '1')
    lab = served.lab
    activity = Activity()
    running = asyncio.create_task(loop_for(served, tmp_path, activity).run())
    await until(lambda: bool(calls(log, 'prompt')))
    await lab.set_time_left(timedelta(0))
    await lab.run_out_of_time()
    await until(lambda: activity.of('bo').state == 'waiting')

    await lab.leave('bo', 'person')
    async with asyncio.timeout(30):
        await running
    await lab.set_time_left(timedelta(hours=1))

    assert len(calls(log, 'prompt')) == 1


async def test_a_harness_that_fails_after_its_agent_left_is_not_started_again(
    served: ServedBoard, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[bool] = []

    @asynccontextmanager
    async def open_session(*_: object) -> AsyncGenerator[BlockingSession]:
        opened.append(True)
        await served.lab.leave('bo', 'person')
        raise BrokenPipeError('The harness closed its stdin.')
        yield BlockingSession()

    monkeypatch.setattr(AgentSession, 'open', open_session)

    # A restart would wait a minute first, and the test would run out of time.
    async with asyncio.timeout(30):
        await loop_for(served, tmp_path, retry_after=60).run()

    assert opened == [True]
    # The agent had left when its harness failed, and no turn of it was open. So the record holds no failure.
    assert [turn.error for turn in served.lab.board.turns] == []


async def test_an_agent_whose_turn_runs_on_after_it_left_is_stopped_after_a_moment(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_LEAVE', 'bo')
    monkeypatch.setenv('FAKE_ACP_SLOW_AFTER_LEAVE', '1')

    async with asyncio.timeout(30):
        await loop_for(served, tmp_path, leave_grace=0.2).run()

    assert [turn.error for turn in served.lab.board.turns] == [
        'The agent left the lab and its turn ran on for 0.2 seconds, so Verifold cancelled the turn.'
    ]
    assert (len(calls(log, 'cancel')), len(calls(log, 'prompt'))) == (1, 1)


async def test_a_permission_request_from_an_agent_that_left_is_refused_and_asks_nobody(
    served: ServedBoard, tmp_path: Path
) -> None:
    lab = served.lab
    loop = loop_for(served, tmp_path)
    choices = (
        PermissionChoice(id='yes', name='Allow once', kind='allow_once'),
        PermissionChoice(id='no', name='Reject', kind='reject_once'),
    )
    await lab.leave('bo', 'bo')
    posts = len(lab.board.posts)

    chosen = await loop._permission(PermissionRequest(title='run make', choices=choices))
    cancelled = await loop._permission(PermissionRequest(title='run make', choices=choices[:1]))

    assert (chosen, cancelled, len(lab.board.posts)) == ('no', None, posts)


@pytest.mark.parametrize('snapshot', ['takes its time', 'returns at once'])
async def test_the_ask_of_an_agent_that_the_person_removes_while_it_waits_for_a_permission_needs_nobody(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch, snapshot: str
) -> None:
    monkeypatch.setenv('FAKE_ACP_PERMISSION', '1')
    if snapshot == 'returns at once':
        # The loop then leaves the harness while it still ends its turn, and the harness fails on the way out.
        async def at_once(*_: object) -> None:
            return None

        monkeypatch.setattr(agent_loop, 'snapshot', at_once)
    lab = served.lab
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    await until(lambda: bool(needs_person(lab.board)))
    asked = needs_person(lab.board)[0].post.text

    await lab.leave('bo', 'person')
    async with asyncio.timeout(30):
        await running

    assert (asked, needs_person(lab.board)) == ('Permission needed: a tool call', ())
    assert [turn.error for turn in lab.board.turns] == ['The person removed the agent, so Verifold cancelled the turn.']
    assert len(calls(log, 'cancel')) == 1


async def test_a_removal_while_a_failed_harness_waits_for_its_restart_ends_the_wait_and_starts_nothing(
    served: ServedBoard, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[bool] = []

    @asynccontextmanager
    async def open_session(*_: object) -> AsyncGenerator[BlockingSession]:
        opened.append(True)
        raise BrokenPipeError('The harness closed its stdin.')
        yield BlockingSession()

    monkeypatch.setattr(AgentSession, 'open', open_session)
    lab = served.lab
    # The restart would come after a minute.
    running = asyncio.create_task(loop_for(served, tmp_path, retry_after=60).run())
    await until(lambda: len(lab.board.turns) == 1)
    await asyncio.sleep(0.1)

    await lab.leave('bo', 'person')
    async with asyncio.timeout(30):
        await running

    assert opened == [True]


async def test_no_alarm_rings_after_an_agent_behind_the_close_left_a_closed_lab(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    await lab.join(agent('cy'))
    await lab.post(PostRequest(kind='reading', text='The lab reads the question as asked.', thread='t-1'), 'ada')
    await lab.post(PostRequest(kind='close', text='The answer stands.', thread='t-1'), 'ada')
    await lab.post(PostRequest(kind='answer', text='Agreed.', thread='t-1', reply_to='p-3', accepts=True), 'cy')
    activity = Activity()
    running = asyncio.create_task(loop_for(served, tmp_path, activity).run())
    try:
        await until(lambda: activity.of('bo').state == 'working')
        await lab.set_alarm('bo', 0.02, quiet=False)
        await until(lambda: len(lab.board.turns) == 1)
        # The time of the alarm passes before cy leaves, so the loop looks at the clock when the alarm is due.
        pass_time(served, 5)
        await lab.leave('cy', 'cy')
        await asyncio.sleep(0.3)
    finally:
        running.cancel()

    assert lab_state(lab.board) == 'closed'
    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.']


async def test_an_agent_that_ended_its_turn_wakes_when_an_agent_that_it_wrote_to_leaves_an_open_lab(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    await lab.join(agent('cy'))
    await lab.post(PostRequest(kind='ask', text='Which seed?', thread='t-1', mentions=('ada',)), 'bo')
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        # Bo wrote nothing to cy, so cy's departure wakes nobody.
        await lab.leave('cy', 'cy')
        await asyncio.sleep(0.3)
        assert len(calls(log, 'prompt')) == 1

        await lab.leave('ada', 'person')
        await until(lambda: len(lab.board.turns) == 2)
        await asyncio.sleep(0.3)
    finally:
        running.cancel()

    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', DEPARTURE]


async def test_a_rerun_that_a_lease_keeps_from_the_agent_wakes_it_only_when_the_lease_ends(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab = served.lab
    evidence = (FileEvidence(path='bench.json', commit='c' * 40),)
    await lab.post(PostRequest(kind='result', text='11.8x.', thread='t-1'), 'ada', evidence)
    # A lab of three agents has one reviewer seat. cy holds it, and cy has the post's model family, as bo has.
    await lab.join(agent('cy'))
    await lab.set_reviewer('cy', 'cy', reviewer=True)
    waits: list[float | None] = []
    wait = lab.wait_for_change

    async def waited(after: int, timeout: float | None = None) -> None:
        waits.append(timeout)
        await wait(after, timeout)

    monkeypatch.setattr(lab, 'wait_for_change', waited)
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        # The rerun is for cy's seat. cy's take opens it to every agent, and cy's lease keeps bo out.
        await lab.request_rerun('ada', 'p-2')
        await Member(lab, 'cy', copies=FakeCopies()).take_rerun('p-2')
        await lab.post(SIDE_NOTE, 'ada')
        await until(lambda: bool(waits) and waits[-1] is not None)
        assert len(calls(log, 'prompt')) == 1
        # The loop wakes by itself when the lease ends: its wait lasts until then at most.
        assert 0 < (waits[-1] or 0) <= 600
        # At the end of the lease the rerun is news for bo, and the doorbell rings for it.
        pass_time(served, 600)
        await lab.post(SIDE_NOTE, 'ada')
        await until(lambda: len(lab.board.turns) == 2)
    finally:
        running.cancel()

    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', RERUN_WANTED]


async def test_a_round_rings_the_agent_an_entry_rings_nobody_and_the_close_rings_once(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        await lab.post(PostRequest(kind='round', text='Best bet?', thread='t-1', minutes=10), 'ada')
        question = lab.board.posts[-1].post.id
        await until(lambda: len(lab.board.turns) == 2)
        # An entry wakes nobody, also when it names the agent.
        await lab.post(PostRequest(kind='entry', text='Ask bo.', reply_to=question, thread='t-1'), 'ada')
        await asyncio.sleep(0.3)
        assert len(calls(log, 'prompt')) == 2

        # The opener's withdrawal is no post for bo. The close of the round rings for it.
        await lab.post(PostRequest(kind='ruled_out', text='Enough.', reply_to=question, thread='t-1'), 'ada')
        await until(lambda: len(lab.board.turns) == 3)
        await asyncio.sleep(0.3)
    finally:
        running.cancel()

    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', DOORBELL, ROUND_CLOSED]


async def test_the_close_of_a_round_rings_nobody_in_a_closed_lab_and_the_next_news_holds_it(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    await lab.post(PostRequest(kind='reading', text='The lab reads the question as asked.', thread='t-1'), 'ada')
    await lab.post(PostRequest(kind='close', text='The answer stands.', thread='t-1'), 'ada')
    await lab.post(PostRequest(kind='answer', text='Agreed.', thread='t-1', reply_to='p-3', accepts=True), 'bo')
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        await lab.post(PostRequest(kind='round', text='Best bet?', thread='t-1', minutes=10), 'ada')
        question = lab.board.posts[-1].post.id
        await until(lambda: len(lab.board.turns) == 2)
        await lab.post(PostRequest(kind='ruled_out', text='Enough.', reply_to=question, thread='t-1'), 'ada')
        assert lab.board.round_closes
        await asyncio.sleep(0.3)
        assert len(calls(log, 'prompt')) == 2
        # bo's next news holds the close. The person's post opens the lab again and wakes bo.
        member, _ = served.seat('bo')
        assert [note.round.id for note in news(lab.board, 'bo', member.seen).rounds] == [question]
        await lab.post(PostRequest(kind='message', text='Go on with line B.', thread='t-1'), 'person')
        await until(lambda: len(lab.board.turns) == 3)
    finally:
        running.cancel()

    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', DOORBELL, DOORBELL]


class RealClock:
    """The lab's clock, which goes with the real one, and which a test can move on at once."""

    def __init__(self) -> None:
        self.began, self.jump = time.monotonic(), timedelta(0)

    def __call__(self) -> datetime:
        return START + self.jump + timedelta(seconds=time.monotonic() - self.began)


async def a_wanted_rerun(record_file: RecordFile, clock: RealClock, *, ask_first: bool) -> Lab:
    """A lab with ada's result p-1, which has a file, and the agents bo and cy of its model family."""
    lab = Lab.create(record_file, 'Does it hold?', clock=clock)
    for name in ('ada', 'bo', 'cy'):
        await lab.join(agent(name))
    await lab.set_settings(Settings(reviewers=ReviewerSettings(seats=0)))
    evidence = (FileEvidence(path='bench.json', commit='c' * 40),)
    await lab.post(PostRequest(kind='result', text='11.8x.', new_thread='Speed'), 'ada', evidence)
    if ask_first:
        await lab.request_rerun('ada', 'p-1')
    return lab


async def test_the_end_of_a_lease_alone_wakes_an_agent_that_it_kept_from_a_rerun(
    record_file: RecordFile, tmp_path: Path, log: Path
) -> None:
    clock = RealClock()
    lab = await a_wanted_rerun(record_file, clock, ask_first=False)
    async with serve_board(lab) as served:
        # The clean copy that the fake agent reads, and the pin of the files that it posts from its own folder.
        served.copies = FakeCopies(folder=tmp_path / 'copies')
        (tmp_path / 'copies' / 'p-1').mkdir(parents=True)
        (tmp_path / 'copies' / 'p-1' / 'bench.json').write_text('11.8')

        async def pin(paths: tuple[str, ...]) -> tuple[FileEvidence, ...]:
            return tuple(FileEvidence(path=path, commit='d' * 40) for path in paths)

        served.pin = pin
        running = asyncio.create_task(loop_for(served, tmp_path).run())
        try:
            await until(lambda: len(lab.board.turns) == 1)
            # cy takes the rerun at once, so its lease keeps bo out from the request on.
            await lab.request_rerun('ada', 'p-1')
            await Member(lab, 'cy', copies=FakeCopies()).take_rerun('p-1')
            taken = lab.board.seq
            # Nothing happens on the board from here on. The lease ends in a moment, and that alone wakes bo.
            clock.jump = timedelta(minutes=10) - timedelta(seconds=0.3)
            await until(lambda: len(lab.board.turns) == 2)
        finally:
            running.cancel()

    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', RERUN_WANTED]
    assert isinstance(next(event for event in record_file.read() if event.seq > taken), TurnStarted)


async def test_a_rerun_that_a_lease_kept_out_rings_no_doorbell_in_a_closed_lab_and_rings_when_it_opens(
    record_file: RecordFile, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = RealClock()
    lab = await a_wanted_rerun(record_file, clock, ask_first=False)
    waits: list[float | None] = []
    wait = lab.wait_for_change

    async def waited(after: int, timeout: float | None = None) -> None:
        waits.append(timeout)
        await wait(after, timeout)

    monkeypatch.setattr(lab, 'wait_for_change', waited)
    async with serve_board(lab) as served:
        served.copies = FakeCopies(folder=tmp_path / 'copies')
        (tmp_path / 'copies' / 'p-1').mkdir(parents=True)
        (tmp_path / 'copies' / 'p-1' / 'bench.json').write_text('11.8')

        async def pin(paths: tuple[str, ...]) -> tuple[FileEvidence, ...]:
            return tuple(FileEvidence(path=path, commit='d' * 40) for path in paths)

        served.pin = pin
        # A close comes after the lab's reading, which bo reads in its first turn.
        await lab.post(PostRequest(kind='reading', text='The lab reads the question as asked.', thread='t-1'), 'ada')
        running = asyncio.create_task(loop_for(served, tmp_path).run())
        try:
            await until(lambda: len(lab.board.turns) == 1)
            await lab.request_rerun('ada', 'p-1')
            await Member(lab, 'cy', copies=FakeCopies()).take_rerun('p-1')
            # The close reaches every agent, bo too. With cy's word the lab is closed.
            close = await lab.post(PostRequest(kind='close', text='Done.', thread='t-1'), 'ada')
            agreed = {'kind': 'answer', 'text': 'Agreed.', 'thread': 't-1', 'reply_to': close.post.id, 'accepts': True}
            await lab.post(PostRequest.model_validate(agreed), 'cy')
            await until(lambda: len(lab.board.turns) == 2)
            assert lab_state(lab.board) == 'closed'
            # The lease ends in the closed lab. It sets bo no time to wake, and it rings nothing.
            clock.jump = timedelta(minutes=10)
            await asyncio.sleep(0.3)
            assert len(calls(log, 'prompt')) == 2
            assert waits[-1] is None
            # ada withdraws the close, so the lab is open again, and the rerun rings for bo now.
            withdrawn = {'kind': 'ruled_out', 'text': 'Not done.', 'thread': 't-1', 'reply_to': close.post.id}
            await lab.post(PostRequest.model_validate(withdrawn), 'ada')
            await until(lambda: len(lab.board.turns) == 3)
        finally:
            running.cancel()

    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', DOORBELL, RERUN_WANTED]


async def test_an_agent_that_was_told_of_a_rerun_wakes_for_no_lease_that_ends(
    record_file: RecordFile, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = RealClock()
    # The rerun is wanted before bo's first turn, so the news of that turn tells bo of it.
    lab = await a_wanted_rerun(record_file, clock, ask_first=True)
    waits: list[float | None] = []
    wait = lab.wait_for_change

    async def waited(after: int, timeout: float | None = None) -> None:
        waits.append(timeout)
        await wait(after, timeout)

    monkeypatch.setattr(lab, 'wait_for_change', waited)
    async with serve_board(lab) as served:
        running = asyncio.create_task(loop_for(served, tmp_path).run())
        try:
            await until(lambda: len(lab.board.turns) == 1)
            cy = Member(lab, 'cy', copies=FakeCopies())
            # Two leases of cy end, one after the other. Neither wakes bo, and the loop sets no time for them.
            for _ in range(2):
                looked = len(waits)
                await cy.take_rerun('p-1')
                # The loop looks at the take, and waits again.
                await until(lambda: len(waits) > looked)  # noqa: B023
                clock.jump += timedelta(minutes=10)
                await asyncio.sleep(0.3)
            await lab.post(SIDE_NOTE, 'ada')
            await asyncio.sleep(0.3)
        finally:
            running.cancel()

    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.']
    assert set(waits) == {None}


async def test_a_rerun_that_the_agent_can_take_wakes_it_and_it_takes_the_rerun_in_its_own_turn(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    evidence = (FileEvidence(path='bench.json', commit='c' * 40),)
    await lab.post(PostRequest(kind='result', text='11.8x.', thread='t-1'), 'ada', evidence)
    # The clean copy that the fake agent reads, and the pin of the files that it posts from its own folder.
    served.copies = FakeCopies(folder=tmp_path / 'copies')
    (tmp_path / 'copies' / 'p-2').mkdir(parents=True)
    (tmp_path / 'copies' / 'p-2' / 'bench.json').write_text('11.8')
    pinned: list[tuple[str, ...]] = []

    async def pin(paths: tuple[str, ...]) -> tuple[FileEvidence, ...]:
        pinned.append(paths)
        return tuple(FileEvidence(path=path, commit='d' * 40) for path in paths)

    served.pin = pin
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        # The author's own request is no news for the author, and it wakes the agent that can take it.
        await lab.request_rerun('ada', 'p-2')
        await until(lambda: len(lab.board.turns) == 2)
        await asyncio.sleep(0.3)
    finally:
        running.cancel()

    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', RERUN_WANTED]
    # The agent's own harness took the rerun and posted the check, in the turn that the request started.
    assert [entry.agent for entry in lab.board.takes] == ['bo']
    check = lab.board.posts[-1].post
    assert (check.kind, check.author, check.reply_to, [file.path for file in check.evidence]) == (
        'check',
        'bo',
        'p-2',
        ['rerun.txt'],
    )
    assert (pinned, (folder_of(tmp_path) / 'rerun.txt').read_text()) == ([('rerun.txt',)], '11.8')
    assert lab.board.posts[-1].post.model_dump()['take'] == lab.board.takes[0].seq


async def stop(running: asyncio.Task[None]) -> None:
    """Stop an agent's loop, the way that a stop of Verifold does."""
    running.cancel()
    with suppress(asyncio.CancelledError):
        await running


async def one_turn(served: ServedBoard, tmp_path: Path) -> None:
    """Run the agent for one turn that it ends itself, and then stop Verifold."""
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    await until(lambda: len(served.lab.board.turns) == 1)
    await stop(running)


def back(tmp_path: Path, why: str = RESTARTED, *, kept: bool = True, cut_off: bool = False) -> str:
    # The lab's settings stop the agents' processes when Verifold stops, so a restart says so.
    stopped = why == RESTARTED
    return back_message(why, 'Start.', folder_of(tmp_path), kept=kept, cut_off=cut_off, jobs_stopped=stopped)


def prompts(log: Path) -> list[object]:
    return [call['text'] for call in calls(log, 'prompt')]


ASK = PostRequest(kind='ask', text='Which layer?', thread='t-1', mentions=('bo',))


async def test_the_record_keeps_each_turns_start_and_end_with_the_session_and_what_the_agent_had_seen(
    served: ServedBoard, tmp_path: Path
) -> None:
    lab = served.lab

    await one_turn(served, tmp_path)

    start, end = lab.board.starts[0], lab.board.turns[0]
    # The agent sat down at event 5, the lab's newest. Its post in the turn brought it the news up to that post.
    assert (start.agent, start.session, start.seen) == ('bo', 'session-bo', 5)
    assert end.seen == lab.board.posts[-1].seq
    assert start.seq < end.seen < end.seq
    assert not end.stopped
    was = before(lab.board, 'bo')
    assert (was.seen, was.session, was.rested, was.cut_off) == (end.seen, 'session-bo', start, False)


async def test_after_a_restart_an_agent_that_ended_its_turn_waits_and_its_next_wake_says_what_happened(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    await one_turn(served, tmp_path)
    activity = Activity()

    running = asyncio.create_task(loop_for(served, tmp_path, activity).run())
    try:
        # The restart starts no turn: the agent chose to wait, and it waits again.
        await until(lambda: activity.of('bo').state == 'idle')
        await asyncio.sleep(0.3)
        assert prompts(log) == ['Start.']
        await lab.post(ASK, 'ada')
        await until(lambda: len(lab.board.turns) == 2)
        await asyncio.sleep(0.3)
    finally:
        await stop(running)

    assert prompts(log) == ['Start.', f'{back(tmp_path)}\n\n{DOORBELL}']
    assert [call['session'] for call in calls(log, 'load_session')] == ['session-bo']
    assert len(calls(log, 'new_session')) == 1
    assert posts_by(served, 'bo')[-1].startswith('Seen p-')


async def test_a_post_that_came_while_verifold_was_down_rings_one_doorbell_after_the_restart(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    await one_turn(served, tmp_path)
    await lab.post(ASK, 'ada')

    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 2)
        await asyncio.sleep(0.5)
    finally:
        await stop(running)

    assert prompts(log) == ['Start.', f'{back(tmp_path)}\n\n{DOORBELL}']
    assert posts_by(served, 'bo')[-1].startswith('Seen p-')


async def test_an_agent_whose_turn_verifold_cut_off_goes_on_at_once_and_its_alarm_from_that_turn_stays(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab = served.lab
    monkeypatch.setenv('FAKE_ACP_SLOW', '1')
    first = asyncio.create_task(loop_for(served, tmp_path).run())
    await until(lambda: len(calls(log, 'prompt')) == 1)
    set_ = await lab.set_alarm('bo', 0.01, quiet=False)
    await stop(first)
    assert (len(lab.board.starts), len(lab.board.turns), before(lab.board, 'bo').cut_off) == (1, 0, True)
    monkeypatch.delenv('FAKE_ACP_SLOW')

    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 2)
        await asyncio.sleep(0.5)
    finally:
        await stop(running)

    # The alarm rings once, after the turn that went on at once.
    assert prompts(log) == ['Start.', back(tmp_path, cut_off=True), alarm_message(set_)]


async def test_an_agent_whose_harness_loads_no_session_hears_that_its_conversation_is_new(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab = served.lab
    await one_turn(served, tmp_path)
    monkeypatch.setenv('FAKE_ACP_NO_LOAD', '1')
    await lab.post(ASK, 'ada')

    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 2)
    finally:
        await stop(running)

    assert prompts(log) == ['Start.', f'{back(tmp_path, kept=False)}\n\n{DOORBELL}']
    assert (len(calls(log, 'new_session')), calls(log, 'load_session')) == (2, [])
    assert all(turn.error is None for turn in lab.board.turns)


async def test_an_agent_from_a_record_without_turn_starts_gets_its_message_at_once(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    # A record from before Verifold kept turn starts cannot tell whether the agent's last turn ended.
    await lab.end_turn(TurnSummary(agent='bo', seconds=1, usage=Usage()))

    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 2)
    finally:
        await stop(running)

    assert prompts(log) == [back(tmp_path, kept=False)]


@pytest.mark.parametrize('passed', [True, False])
async def test_an_alarm_that_waited_when_verifold_stopped_rings_once_at_its_time_after_the_restart(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch, *, passed: bool
) -> None:
    lab = served.lab
    monkeypatch.setenv('FAKE_ACP_TURN_SECONDS', '0.5')
    first = asyncio.create_task(loop_for(served, tmp_path).run())
    await until(lambda: len(lab.board.starts) == 1)
    set_ = await lab.set_alarm('bo', 1, quiet=False)
    await until(lambda: len(lab.board.turns) == 1)
    await stop(first)

    if passed:
        pass_time(served, 90)
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        if not passed:
            await asyncio.sleep(0.5)
            assert prompts(log) == ['Start.']
            pass_time(served, 90)
            # The loop looks at the clock again when the board changes.
            await lab.post(SIDE_NOTE, 'ada')
        await until(lambda: len(lab.board.turns) == 2)
        await asyncio.sleep(0.5)
    finally:
        await stop(running)

    assert prompts(log) == ['Start.', f'{back(tmp_path)}\n\n{alarm_message(set_)}']


async def test_an_alarm_that_rang_before_verifold_stopped_does_not_ring_again_after_the_restart(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    first = asyncio.create_task(loop_for(served, tmp_path).run())
    await until(lambda: len(lab.board.turns) == 1)
    set_ = await lab.set_alarm('bo', 0.02, quiet=False)
    await until(lambda: len(lab.board.turns) == 2)
    await stop(first)
    assert (prompts(log), lab.board.starts[-1].rang) == (['Start.', alarm_message(set_)], set_.seq)

    activity = Activity()
    running = asyncio.create_task(loop_for(served, tmp_path, activity).run())
    try:
        await until(lambda: activity.of('bo').state == 'idle')
        pass_time(served, 5)
        # The agent waits again, and a change of the board makes the loop look at the clock.
        await lab.post(SIDE_NOTE, 'ada')
        await asyncio.sleep(0.3)
    finally:
        await stop(running)

    assert (prompts(log), pending_alarm(lab.board, 'bo')) == (['Start.', alarm_message(set_)], None)


async def test_an_agent_that_verifold_stopped_hears_that_the_person_started_it_again(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab = served.lab
    monkeypatch.setenv('FAKE_ACP_CRASH', '1')
    async with asyncio.timeout(30):
        await loop_for(served, tmp_path).run()
    monkeypatch.delenv('FAKE_ACP_CRASH')

    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 4)
    finally:
        await stop(running)

    assert prompts(log)[-1] == back(tmp_path, STARTED_AGAIN)
    assert not before(lab.board, 'bo').stopped


async def test_a_harness_that_fails_when_it_loads_the_conversation_opens_a_new_one_on_its_last_start(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab = served.lab
    await one_turn(served, tmp_path)
    monkeypatch.setenv('FAKE_ACP_CRASH_LOAD', '1')
    await lab.post(ASK, 'ada')

    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(calls(log, 'prompt')) == 2)
    finally:
        await stop(running)

    assert (len(calls(log, 'load_session')), len(calls(log, 'new_session'))) == (2, 2)
    assert prompts(log)[1] == f'{back(tmp_path, kept=False)}\n\n{DOORBELL}'
    assert not any(turn.stopped for turn in lab.board.turns)


async def test_a_harness_that_fails_and_cannot_load_its_session_tells_the_agent_that_its_conversation_is_new(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_NO_LOAD', '1')
    monkeypatch.setenv('FAKE_ACP_CRASH_ONCE', str(tmp_path / 'crashed'))

    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(calls(log, 'prompt')) == 2)
    finally:
        await stop(running)

    assert prompts(log) == ['Start.', back(tmp_path, HARNESS_FAILED, kept=False)]


async def test_a_harness_that_fails_when_it_starts_spends_no_alarm_and_moves_the_agent_nowhere(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab = served.lab
    monkeypatch.setenv('FAKE_ACP_TURN_SECONDS', '0.5')
    first = asyncio.create_task(loop_for(served, tmp_path).run())
    await until(lambda: len(lab.board.starts) == 1)
    set_ = await lab.set_alarm('bo', 1, quiet=False)
    await until(lambda: len(lab.board.turns) == 1)
    await stop(first)
    was = before(lab.board, 'bo')
    pass_time(served, 90)
    monkeypatch.setenv('FAKE_ACP_CRASH_LOAD', '1')

    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        # The harness fails twice when it loads the conversation, and then it opens a new one.
        await until(lambda: len(lab.board.turns) == 3)
        failed = lab.board.turns[1:]
        assert [(turn.no_turn, turn.seen, bool(turn.error)) for turn in failed] == [(True, was.seen, True)] * 2
        assert (pending_alarm(lab.board, 'bo'), before(lab.board, 'bo')) == (set_, was)
        await until(lambda: len(lab.board.turns) == 4)
        await asyncio.sleep(0.5)
    finally:
        await stop(running)

    assert prompts(log) == ['Start.', f'{back(tmp_path, kept=False)}\n\n{alarm_message(set_)}']


async def test_a_second_restart_after_a_harness_failed_when_it_started_starts_no_turn(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab = served.lab
    await one_turn(served, tmp_path)
    monkeypatch.setenv('FAKE_ACP_CRASH_LOAD', '1')
    failing = asyncio.create_task(loop_for(served, tmp_path).run())
    await until(lambda: len(lab.board.turns) == 2)
    await stop(failing)
    monkeypatch.delenv('FAKE_ACP_CRASH_LOAD')
    activity = Activity()

    running = asyncio.create_task(loop_for(served, tmp_path, activity).run())
    try:
        await until(lambda: activity.of('bo').state == 'idle')
        await asyncio.sleep(0.5)
    finally:
        await stop(running)

    assert prompts(log) == ['Start.']


async def test_a_turn_with_a_start_and_no_prompt_reads_as_a_turn_without_an_end(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    # Verifold stopped between the mark and the message, so the harness never got the turn.
    await lab.start_turn('bo', 'session-bo', 5)

    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
    finally:
        await stop(running)

    assert prompts(log) == [back(tmp_path, cut_off=True)]
    assert 'The record has no end for your last turn, so Verifold may have stopped while it ran.' in back(
        tmp_path, cut_off=True
    )


async def test_a_turn_that_fails_in_a_loaded_conversation_goes_on_in_a_new_one(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab = served.lab
    await one_turn(served, tmp_path)
    monkeypatch.setenv('FAKE_ACP_CRASH_ONCE', str(tmp_path / 'crashed'))
    await lab.post(ASK, 'ada')

    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 3)
    finally:
        await stop(running)

    woken = f'{back(tmp_path)}\n\n{DOORBELL}'
    assert prompts(log) == ['Start.', woken, back(tmp_path, kept=False)]
    assert (len(calls(log, 'load_session')), len(calls(log, 'new_session'))) == (1, 2)
    assert [turn.no_turn for turn in lab.board.turns] == [False, False, False]


async def test_no_agent_of_a_closed_lab_gets_a_message_when_verifold_restarts(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    await lab.post(PostRequest(kind='reading', text='The lab reads the question as asked.', thread='t-1'), 'ada')
    await lab.post(PostRequest(kind='close', text='The answer stands.', thread='t-1'), 'ada')
    await lab.post(PostRequest(kind='answer', text='Agreed.', thread='t-1', reply_to='p-3', accepts=True), 'bo')
    # The stop cut the agent's turn off. In an open lab the agent would go on at once.
    await lab.start_turn('bo', 'session-bo', lab.board.seq)
    assert lab_state(lab.board) == 'closed'

    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(calls(log, 'load_session')) == 1)
        await asyncio.sleep(0.5)
        assert prompts(log) == []
        # The person's words open the lab again, and they reach every agent.
        await lab.post(PostRequest(kind='message', text='One more thing.', thread='t-1'), 'person')
        await until(lambda: len(lab.board.turns) == 1)
    finally:
        await stop(running)

    assert prompts(log) == [f'{back(tmp_path, cut_off=True)}\n\n{DOORBELL}']


async def test_an_agent_that_comes_back_to_a_lab_out_of_time_waits_and_then_gets_the_new_end(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    await lab.start_turn('bo', 'session-bo', lab.board.seq)
    await lab.set_time_left(timedelta(0))
    await lab.run_out_of_time()
    activity = Activity()

    running = asyncio.create_task(loop_for(served, tmp_path, activity).run())
    try:
        await until(lambda: activity.of('bo').state == 'waiting')
        await asyncio.sleep(0.3)
        assert prompts(log) == []
        await lab.set_time_left(timedelta(hours=1))
        await until(lambda: len(lab.board.turns) == 1)
    finally:
        await stop(running)

    # The message says already that the stop of Verifold stopped the agent's processes.
    facts = time_facts(lab.board.ends_at, AtTimeLimit.FINISH)
    assert facts.startswith('The person gave the lab more time. The lab now ends at ')
    assert prompts(log) == [f'{back(tmp_path, cut_off=True)}\n\n{facts}']


async def test_a_post_from_before_the_agents_last_turn_that_it_never_read_rings_after_a_restart(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    # The post came before the turn, the turn started for another reason, and the agent read nothing in it.
    await lab.post(ASK, 'ada')
    await lab.start_turn('bo', 'session-bo', 5)
    await lab.end_turn(TurnSummary(agent='bo', seconds=1, usage=Usage(), seen=5))

    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 2)
        await asyncio.sleep(0.3)
    finally:
        await stop(running)

    assert prompts(log) == [f'{back(tmp_path)}\n\n{DOORBELL}']
    assert posts_by(served, 'bo')[-1].startswith('Seen p-')


async def test_reaching_the_budget_stops_the_turn_until_the_person_sets_a_new_budget(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_SLOW', '1')
    lab = served.lab
    activity = Recorded()
    running = asyncio.create_task(loop_for(served, tmp_path, activity).run())
    try:
        await until(lambda: bool(calls(log, 'prompt')))
        await lab.set_budget(1_000, None)
        # Another agent's turn ends with the tokens that reach the budget, and the record says so in its step.
        await lab.end_turn(TurnSummary(agent='ada', seconds=1, usage=Usage(input_tokens=900, output_tokens=200)))
        await until(lambda: activity.of('bo').state == 'waiting')
        cancelled = 'The lab reached its budget in tokens, so Verifold cancelled the turn.'
        assert [turn.error for turn in lab.board.turns if turn.agent == 'bo'] == [cancelled]
        assert calls(log, 'cancel')
        assert (activity.of('bo').waits_for, lab.board.halted) == ('limit', 'tokens')

        await lab.set_budget(5_000, None)
        await until(lambda: len(calls(log, 'prompt')) == 2)
    finally:
        running.cancel()
        with suppress(asyncio.CancelledError):
            await running

    said = str(calls(log, 'prompt')[1]['text'])
    assert said == limit_message('tokens', lab.board, lab.board.settings.jobs.at_time_limit)
    assert said.startswith('Your last turn stopped when the lab reached its budget in tokens. The person changed')
    assert 'The budget has 3,900 tokens left.' in said


async def test_an_agent_that_waited_through_the_budget_and_the_time_hears_of_both_when_the_lab_goes_on(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('FAKE_ACP_SLOW', '1')
    lab = served.lab
    activity = Recorded()
    running = asyncio.create_task(loop_for(served, tmp_path, activity).run())
    try:
        await until(lambda: bool(calls(log, 'prompt')))
        await lab.set_budget(1_000, None)
        await lab.end_turn(TurnSummary(agent='ada', seconds=1, usage=Usage(input_tokens=900, output_tokens=200)))
        await until(lambda: activity.of('bo').state == 'waiting')
        # The time runs out while the agent waits at the budget, and the person then raises the budget first.
        await lab.set_time_left(timedelta(0))
        await lab.run_out_of_time()
        await lab.set_budget(5_000, None)
        await lab.set_time_left(timedelta(hours=1))
        await until(lambda: len(calls(log, 'prompt')) == 2)
    finally:
        running.cancel()
        with suppress(asyncio.CancelledError):
            await running

    said = str(calls(log, 'prompt')[1]['text'])
    jobs = lab.board.settings.jobs.at_time_limit
    assert said == agent_loop.go_on_message(('tokens', 'time'), lab.board, jobs)
    assert said.startswith(
        'Your last turn stopped when the lab reached its budget in tokens. The lab also ran out of time. The person '
        'changed the budget.'
    )
    assert 'The person gave the lab more time. The lab now ends at ' in said


def failing(error: Exception) -> object:
    async def send(*_: object) -> None:
        raise error

    return send


async def test_a_harness_that_a_providers_limit_stops_waits_for_the_reset_and_is_not_stopped(
    served: ServedBoard, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reset = START + timedelta(hours=3)
    error = acp.RequestError(-32603, 'Internal error', {'details': f'usage limit reached|{int(reset.timestamp())}'})
    monkeypatch.setattr(AgentSession, 'send', failing(error))
    activity = Activity()
    running = asyncio.create_task(loop_for(served, tmp_path, activity, max_failures=1).run())
    try:
        await until(lambda: activity.of('bo').waits_for == 'retry')
        shown = activity.of('bo')
    finally:
        running.cancel()
        with suppress(asyncio.CancelledError):
            await running

    assert shown.state == 'waiting'
    assert shown.retry == Retry(failures=1, at=reset, provider_limit=True)
    # The record keeps what the harness said, and a provider's limit does not stop the seat.
    (failed,) = served.lab.board.turns
    assert failed.error == f'RequestError: Internal error {{"details": "usage limit reached|{int(reset.timestamp())}"}}'
    assert not failed.stopped


async def test_a_harness_that_a_providers_limit_stops_without_a_reset_time_retries_and_the_wait_shows(
    served: ServedBoard, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(AgentSession, 'send', failing(RuntimeError('429 Too Many Requests')))
    activity = Activity()
    running = asyncio.create_task(loop_for(served, tmp_path, activity, retry_after=0.05, max_retry_after=600).run())
    try:
        await until(lambda: (retry := activity.of('bo').retry) is not None and retry.failures >= 3)
        retry = activity.of('bo').retry
    finally:
        running.cancel()
        with suppress(asyncio.CancelledError):
            await running

    assert retry is not None
    assert retry.provider_limit
    # Three failures in a row stop a seat whose harness fails in another way. A provider's limit stops none.
    assert not any(turn.stopped for turn in served.lab.board.turns)
    assert served.lab.board.turns[0].error == 'RuntimeError: 429 Too Many Requests'
    # The wait counts from the lab's clock after the failure that it follows.
    assert retry.at > served.lab.board.turns[retry.failures - 1].at


async def test_a_turn_that_the_desk_ends_for_the_person_is_cancelled_and_the_agent_goes_on_at_once(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab = served.lab
    await lab.join(agent('dee'), desk=True)
    said = await lab.post(PostRequest(kind='message', text='Wake bo.', thread=lab.board.desk_chat), PERSON)
    # Every turn of this agent runs until Verifold cuts it short, so the desk has a turn to end.
    monkeypatch.setenv('FAKE_ACP_SLOW', '1')
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.starts) == 1)
        await lab.interrupt('bo', Said(by='dee', post=said.post.id))
        await until(lambda: len(calls(log, 'prompt')) >= 2)
    finally:
        running.cancel()

    why = (
        f'The desk ended the turn for the person, on post {said.post.id} of the person in the desk chat, and '
        'Verifold cancelled it.'
    )
    assert [call['text'] for call in calls(log, 'prompt')][:2] == ['Start.', cut_short_message(why)]
    assert calls(log, 'cancel')
    assert lab.board.turns[0].error == why
    assert len(lab.board.starts) == 2


async def test_a_post_of_the_desk_for_the_person_rings_at_once_and_the_persons_words_to_the_desk_ring_nobody_else(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    await lab.join(agent('dee'), desk=True)
    # The board never counts as quiet here, so a doorbell that waits for a quiet board waits for an hour.
    running = asyncio.create_task(loop_for(served, tmp_path, quiet=3_600, max_quiet=3_600).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        said = await lab.post(PostRequest(kind='message', text='Tell bo.', thread=lab.board.desk_chat), PERSON)
        # The short sleep shows that the person's words to the desk ring no other agent.
        await asyncio.sleep(0.05)
        quiet = [call['text'] for call in calls(log, 'prompt')]
        await Member(lab, 'dee').say(said.post.id, 'The person asks bo for the tail.', thread='t-1', mentions=('bo',))
        await until(lambda: len(lab.board.turns) == 2)
    finally:
        running.cancel()

    assert quiet == ['Start.']
    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', DOORBELL]


def desk_loop(served: ServedBoard, tmp_path: Path) -> AgentLoop:
    """Return the loop of the desk `dee`, which the test seated, with the fake harness and no quiet window."""
    member, token = served.seat('dee')
    joined = served.lab.board.agent('dee')
    assert joined is not None
    folder = tmp_path / '.verifold' / 'agents' / 'dee'
    folder.mkdir(parents=True, exist_ok=True)
    setup = AgentSetup(
        agent=joined.agent,
        harness=FAKE_HARNESS,
        lab=tmp_path,
        folder=folder,
        log=tmp_path / 'dee.log',
        token=token,
        start='Start.',
    )
    return AgentLoop(member, setup, LoopSettings(mcp_url=served.url, retry_after=0.0, quiet=0.0))


async def test_a_halt_rests_no_desk_and_the_desks_turns_count_toward_what_the_lab_spent(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab = served.lab
    await lab.join(agent('dee'), desk=True)
    monkeypatch.setenv('FAKE_ACP_DESK', 'dee')
    await lab.set_budget(1_000, None)
    # Another agent's turn ends with the tokens that reach the budget, so every agent but the desk rests.
    await lab.end_turn(TurnSummary(agent='ada', seconds=1, usage=Usage(input_tokens=900, output_tokens=200)))
    running = asyncio.create_task(desk_loop(served, tmp_path).run())
    try:
        await until(lambda: sum(turn.agent == 'dee' for turn in lab.board.turns) == 1)
        await lab.post(PostRequest(kind='message', text='Where does it stand?', thread=lab.board.desk_chat), PERSON)
        await until(lambda: sum(turn.agent == 'dee' for turn in lab.board.turns) == 2)
    finally:
        running.cancel()
        with suppress(asyncio.CancelledError):
            await running

    assert lab.board.halted == 'tokens'
    assert [call['text'] for call in calls(log, 'prompt')] == ['Start.', DOORBELL]
    assert [turn.error for turn in lab.board.turns if turn.agent == 'dee'] == [None, None]
    # The desk's turns count toward what the lab spent, as every turn does.
    desk = sum(turn.usage.input_tokens + turn.usage.output_tokens for turn in lab.board.turns if turn.agent == 'dee')
    assert desk > 0
    assert lab.board.spent_tokens == 1_100 + desk
    replies = [entry.post.text for entry in lab.board.posts if entry.post.author == 'dee']
    assert replies == ['The desk dee read you.', 'The desk dee read you.']


async def test_a_turn_of_the_desk_runs_on_when_the_lab_runs_out_of_time(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab = served.lab
    await lab.join(agent('dee'), desk=True)
    monkeypatch.setenv('FAKE_ACP_DESK', 'dee')
    monkeypatch.setenv('FAKE_ACP_TURN_SECONDS', '0.5')
    running = asyncio.create_task(desk_loop(served, tmp_path).run())
    try:
        await until(lambda: any(start.agent == 'dee' for start in lab.board.starts))
        await lab.set_time_left(timedelta(0))
        await lab.run_out_of_time()
        await until(lambda: any(turn.agent == 'dee' for turn in lab.board.turns))
    finally:
        running.cancel()
        with suppress(asyncio.CancelledError):
            await running

    assert lab.board.halted == 'time'
    assert [turn.error for turn in lab.board.turns if turn.agent == 'dee'] == [None]
    assert not calls(log, 'cancel')


async def test_a_paused_seat_finishes_its_turn_and_only_a_post_of_the_person_starts_its_next(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab, activity = served.lab, Activity()
    running = asyncio.create_task(loop_for(served, tmp_path, activity).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        await lab.set_pace(PauseMove(agent='bo'))
        await lab.post(PostRequest(kind='ask', text='Which layer?', thread='t-1', mentions=('bo',)), 'ada')
        await until(lambda: activity.of('bo').waits_for == 'pace')
        await asyncio.sleep(0.3)
        assert len(calls(log, 'prompt')) == 1
        assert activity.of('bo').detail.startswith('Paused by you.')

        await lab.post(PostRequest(kind='message', text='Answer ada, please.', thread='t-1', mentions=('bo',)), PERSON)
        await until(lambda: len(lab.board.turns) == 2)
    finally:
        running.cancel()


async def test_a_seat_at_its_limit_of_tokens_per_hour_waits_for_the_next_hour_also_for_the_person(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab, activity = served.lab, Activity()
    running = asyncio.create_task(loop_for(served, tmp_path, activity).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        await lab.set_pace(CapMove(agent='bo', tokens_per_hour=10))
        await lab.post(PostRequest(kind='message', text='Go on.', thread='t-1', mentions=('bo',)), PERSON)
        await until(lambda: activity.of('bo').waits_for == 'pace')
        await asyncio.sleep(0.3)
        assert len(calls(log, 'prompt')) == 1
        assert 'limit of 10 tokens this hour' in activity.of('bo').detail

        pass_time(served, 3_600)
        await lab.post(SIDE_NOTE, 'ada')
        await until(lambda: len(lab.board.turns) == 2)
    finally:
        running.cancel()


# A window at 62 percent passed the threshold of 50 during the turn, and one at 30 changed only at the turn's end.
@pytest.mark.parametrize('used', [62, 30], ids=['during the turn', 'at the end of the turn'])
async def test_the_record_keeps_the_limits_that_the_harness_reports_by_itself(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch, used: int
) -> None:
    monkeypatch.setenv('FAKE_ACP_LIMITS', str(used))
    lab = served.lab
    running = asyncio.create_task(loop_for(served, tmp_path, harness=FAKE_METER).run())
    try:
        await until(lambda: len(lab.board.seat_limits) == 1)
        await lab.post(PostRequest(kind='ask', text='Which layer?', thread='t-1', mentions=('bo',)), 'ada')
        await until(lambda: len(lab.board.turns) == 2)
        await asyncio.sleep(0.2)
    finally:
        running.cancel()

    # The same limits again are no change, so the record keeps them once.
    (kept,) = lab.board.seat_limits
    assert kept.agent == 'bo'
    assert kept.limits == SeatLimits(windows=(LimitWindow(label='5-hour', used_percent=used),))
    # The harness lists a command `/status`, and Verifold sends it none: only the start and the doorbell.
    sent = [str(call['text']) for call in calls(log, 'prompt')]
    assert len(sent) == 2
    assert sent[0] == 'Start.'
    assert sent[1].endswith(DOORBELL)


async def test_a_seat_whose_harness_reports_no_limits_has_the_record_say_so_once_over_an_earlier_report(
    served: ServedBoard, tmp_path: Path, log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The fake harness lists a command `/status` and puts limits in its updates, and its entry names no place for
    # them, as the Codex entry names none.
    monkeypatch.setenv('FAKE_ACP_LIMITS', '62')
    lab = served.lab
    earlier = SeatLimits(windows=(LimitWindow(label='weekly', used_percent=74),))
    await lab.report_limits('bo', earlier)
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: limits_unreported(lab.board, 'bo') and len(lab.board.turns) == 1)
        # A change of mode starts the seat's session again, and the record says it no second time.
        assert await lab.set_mode('bo', 'auto')
        await lab.post(PostRequest(kind='message', text='Go on.', thread='t-1', mentions=('bo',)), PERSON)
        await until(lambda: len(lab.board.turns) == 2)
    finally:
        running.cancel()

    assert [entry.limits for entry in lab.board.seat_limits] == [earlier, None]
    assert limits_of(lab.board, 'bo', lab.now()) is None
    assert len(calls(log, 'load_session')) == 1
    sent = [str(call['text']) for call in calls(log, 'prompt')]
    assert len(sent) == 2
    assert '/status' not in sent


async def test_the_board_stops_an_acting_seat_whose_actions_passed_its_total_until_the_person_ends_the_allowance(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab, activity = served.lab, Activity()
    await lab.set_acting('bo', acting=True)
    terms = AllowanceTerms(
        holder='bo', purpose='Buy', unit='USD', per_action=10, total=10, ends_at=START + timedelta(days=1)
    )
    await lab.start_allowance((await lab.draft_allowance(terms)).allowance)
    running = asyncio.create_task(loop_for(served, tmp_path, activity).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        offer = START + timedelta(days=1)
        done = await lab.act('bo', ActRequest(what='Buy', cost=8, undoable=False, rests_on=('p-1',), offer_ends=offer))
        receipt = PostRequest(kind='receipt', text='Slipped.', reply_to=done.post.id, thread='t-1', cost=12)
        await lab.post(receipt, 'bo', (FileEvidence(path='r.json', commit='c' * 40),))
        await lab.post(PostRequest(kind='message', text='What happened?', thread='t-1', mentions=('bo',)), PERSON)
        await until(lambda: activity.of('bo').waits_for == 'pace')
        await asyncio.sleep(0.3)
        assert len(calls(log, 'prompt')) == 1
        assert activity.of('bo').detail.startswith('Its actions passed the total of its allowance')

        await lab.end_allowance('a-1')
        await until(lambda: len(lab.board.turns) == 2)
    finally:
        running.cancel()

    second = str(calls(log, 'prompt')[1]['text'])
    assert second.startswith('Verifold held your turns while the actions of your allowance cost more than its total.')
    assert 'The person ended your allowance, so you hold none in force.' in second


async def test_a_seat_whose_mode_the_person_changed_starts_its_session_again_in_that_mode(
    served: ServedBoard, tmp_path: Path, log: Path
) -> None:
    lab = served.lab
    running = asyncio.create_task(loop_for(served, tmp_path).run())
    try:
        await until(lambda: len(lab.board.turns) == 1)
        assert await lab.set_mode('bo', 'auto')
        assert not await lab.set_mode('bo', 'auto')
        await lab.post(PostRequest(kind='message', text='Go on.', thread='t-1', mentions=('bo',)), PERSON)
        await until(lambda: len(lab.board.turns) == 2)
    finally:
        running.cancel()

    assert [call['mode'] for call in calls(log, 'mode')] == ['auto']
    assert len(calls(log, 'load_session')) == 1
    second = str(calls(log, 'prompt')[1]['text'])
    assert second.startswith(MODE_CHANGED.format(mode='auto'))
    assert second.endswith(DOORBELL)
