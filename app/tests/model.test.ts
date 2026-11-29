import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import type {
  AgentView,
  Post,
  PostView,
  RerunLine,
  RoundEnd,
  RoundView,
  SetupDefaults,
  StartChoices,
  ThreadSummary,
  Wait,
} from '../src/api/types.ts';
import { PERSON } from '../src/api/types.ts';

import {
  authorName,
  called,
  author,
  costLine,
  counted,
  labTotal,
  leftLine,
  memberLine,
  members,
  ownName,
  present,
  stateLine,
  earlierReruns,
} from '../src/model/agents.ts';
import {
  article,
  clock,
  dayClock,
  duration,
  minutesBetween,
  money,
  readable,
  tokens,
} from '../src/model/format.ts';
import { MAX_CHARS, MAX_LINES, linkHost, plainOnly } from '../src/model/markdown.ts';
import { orderNeeds, pauses } from '../src/model/needs.ts';
import { isRevision, revisedLine } from '../src/model/question.ts';
import {
  builtOnLabel,
  harnessRequest,
  choiceGroups,
  gaps,
  personAnswer,
  personMessage,
  clip,
  isLong,
  restsOnLine,
  split,
  standingChip,
  testedChips,
  titleOf,
} from '../src/model/posts.ts';
import { crossedLine, crossLines } from '../src/model/crossings.ts';
import { href, parseRoute } from '../src/model/route.ts';
import {
  hasNew,
  holdsNew,
  markSeen,
  markUnfolded,
  readSeen,
  readUnfolded,
} from '../src/model/seen.ts';
import {
  editLine,
  giveRole,
  givenLine,
  outcomeLines,
  pictureBefore,
  pictureLook,
  roles,
  seatBeside,
  seatMarks,
  seatNumber,
  seatSwitches,
  takeBackRole,
  takeBacks,
} from '../src/model/identity.ts';
import { betweenLine, isSide, sideHeading, sideLines, sideReplyHint } from '../src/model/side.ts';
import { commentHint } from '../src/model/reach.ts';
import { later } from '../src/model/deliverables.ts';
import {
  ON_CALL,
  heldUntil,
  needGroups,
  quietBand,
  reviewerLine,
  turnLine,
  waitGroups,
  waitsLine,
  wantedLine,
  whereLine,
} from '../src/model/status.ts';
import { wrapFocus } from '../src/model/focus.ts';
import { enteredLine, roundRequest, roundRows, roundTime } from '../src/model/rounds.ts';
import {
  AT_EXIT,
  MAX_BOARD_MINUTES,
  labelOf,
  minutesWords,
  numberValue,
  seatsValue,
  stopLine,
  valueAt,
} from '../src/model/settings.ts';
import {
  NO_BUDGET,
  agentCount,
  changeSeat,
  chosenGrant,
  kindsLine,
  spelled,
  startLine,
  tooLong,
  defaultsLine,
  effortsOf,
  addSeat,
  allOnCall,
  firstSeats,
  needsModel,
  newSeat,
  oneFamily,
  removeSeat,
  seatChoice,
  withSeat,
  OTHER_MODEL,
  initials,
  menuEntries,
  modeEntries,
  modelSummary,
  setupChoices,
  startRequest,
  step,
  withModel,
  workCount,
} from '../src/model/setup.ts';
import { clockLine, endLine, MAX_MINUTES, moreTime } from '../src/model/time.ts';
import type { ActContext } from '../src/model/turns.ts';
import {
  rerunChecks,
  act,
  beforeSummary,
  doneLine,
  cardStatus,
  earlierLabel,
  foldLabel,
  foldedCount,
  goneLine,
  headClaim,
  isPlainMessage,
  objectionStands,
  questionThread,
  repliesLabel,
  replyRoot,
  rows,
  standingIn,
  tone,
  unfoldLabel,
  waitsForPerson,
} from '../src/model/turns.ts';
import {
  CHOICES,
  DEFAULTS,
  HARNESSES,
  OFFER,
  agentView,
  ask,
  labView,
  postView,
  result,
  summary,
} from './fixtures.ts';

function memoryStore(): {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
} {
  const items = new Map<string, string>();
  return {
    getItem: (key) => items.get(key) ?? null,
    setItem: (key, value) => void items.set(key, value),
  };
}

describe('format', () => {
  it('writes durations, token counts, and money for people', () => {
    assert.deepEqual(
      [
        duration(26),
        duration(60),
        duration(65),
        tokens(900),
        tokens(463_000),
        tokens(74_000_000),
        money(0.371),
      ],
      ['26 min', '1 h', '1 h 5 min', '900', '463k', '74M', '$0.37'],
    );
    assert.equal(minutesBetween('2026-11-06T14:00:00Z', new Date('2026-11-06T14:26:59Z')), 26);
    assert.equal(minutesBetween('2026-11-06T14:00:00Z', new Date('2026-11-06T13:00:00Z')), 0);
  });
});

describe('a number for the person', () => {
  it('puts `an` before a number that English says with a vowel sound first, and `a` before the others', () => {
    assert.deepEqual(
      [8, 11, 18, 80, 86, 800, 8_000, 11_000, 18_500, 1, 5, 15, 108, 118, 1_100, 0].map(article),
      ['an', 'an', 'an', 'an', 'an', 'an', 'an', 'an', 'an', 'a', 'a', 'a', 'a', 'a', 'a', 'a'],
    );
  });

  it('writes exactly two digits after the point from 1 up, none for a whole amount, and four significant digits below 1', () => {
    assert.deepEqual(
      [
        '42.840',
        '119.7695',
        '46.60',
        '46.6',
        '100.00',
        '100.004',
        '60',
        '2.005',
        '0.123456',
        '0.5',
        '0.000012345',
        '0.99996',
        '0.000',
        '-3.14159',
        '-0.0004567',
        '1234567.891',
      ].map(readable),
      [
        '42.84',
        '119.77',
        '46.60',
        '46.60',
        '100',
        '100',
        '60',
        '2.01',
        '0.1235',
        '0.5',
        '0.00001235',
        '1',
        '0',
        '-3.14',
        '-0.0004567',
        '1234567.89',
      ],
    );
    // A text that is no plain decimal stays as it is.
    assert.equal(readable('1E+3'), '1E+3');
  });
});

describe('a time with its day', () => {
  it('gives the time of day for today, and the day too for another day', () => {
    const now = new Date(2026, 10, 6, 15, 0);
    assert.equal(dayClock(new Date(2026, 10, 6, 14, 4).toISOString(), now), '14:04');
    assert.equal(dayClock(new Date(2026, 10, 5, 14, 4).toISOString(), now), 'Nov 5 14:04');
  });
});

describe('route', () => {
  it('reads each page from the fragment, and anything else is the lab', () => {
    assert.deepEqual(
      ['#/', '#/needs', '#/thread/t-12', '#/thread/t-3/p-40', '#/thread/x', '#token=abc', ''].map(
        parseRoute,
      ),
      [
        { page: 'lab' },
        { page: 'needs' },
        { page: 'thread', id: 't-12', post: null },
        { page: 'thread', id: 't-3', post: 'p-40' },
        { page: 'lab' },
        { page: 'lab' },
        { page: 'lab' },
      ],
    );
    // Links that an earlier version of the app made, under `#/home` and `#/threads`, show the lab page.
    for (const old of ['#/home', '#/home/line/b-2/t-3/p-40', '#/home/thread/t-3', '#/threads']) {
      assert.deepEqual(parseRoute(old), { page: 'lab' }, old);
    }
    assert.equal(href({ page: 'thread', id: 't-3', post: null }), '#/thread/t-3');
    assert.equal(href({ page: 'thread', id: 't-3', post: 'p-40' }), '#/thread/t-3/p-40');
    const file = { page: 'file', post: 'p-7', path: 'out/final answer.md' } as const;
    assert.equal(href(file), '#/file/p-7/out%2Ffinal%20answer.md');
    assert.deepEqual(parseRoute(href(file)), file);
  });
});

describe('posts', () => {
  it('splits the first line into the headline and keeps the rest as the body', () => {
    assert.deepEqual(split('  Try sorted input.\n\nAlso reversed.  '), {
      headline: 'Try sorted input.',
      body: 'Also reversed.',
    });
    // A first line of 400 characters is a headline, as it is for an agent. The server takes 1,000.
    assert.deepEqual(split('x'.repeat(400)), { headline: 'x'.repeat(400), body: '' });
    const long = split('x'.repeat(1200));
    assert.equal(long.headline.length, 1000);
    assert.equal(long.body, 'x'.repeat(1200));
  });

  it('clips a long headline where the page lists posts', () => {
    assert.equal(clip('Short.'), 'Short.');
    // A tool of the board takes 200 characters from an agent. A longer headline shows as text.
    assert.deepEqual([isLong('x'.repeat(200)), isLong('x'.repeat(201))], [false, true]);
    // The server counts code points. A math italic letter is one character and two units of a string.
    const math = `${'𝑥'.repeat(60)}${'x'.repeat(104)}`;
    assert.deepEqual([math.length, [...math].length, isLong(math)], [224, 164, false]);
    assert.equal(isLong('𝑥'.repeat(201)), true);
    assert.equal(clip('x'.repeat(300)), `${'x'.repeat(199)}…`);
  });

  it('opens a new thread for a message to all agents, and posts in a thread for a reply', () => {
    assert.deepEqual(personMessage('Check sorted input.'), {
      kind: 'message',
      text: 'Check sorted input.',
      new_thread: 'Check sorted input.',
    });
    assert.deepEqual(personMessage('Why 28.6x?\nSee bench_c.', 't-3'), {
      kind: 'message',
      text: 'Why 28.6x?',
      body: 'See bench_c.',
      thread: 't-3',
    });
    assert.equal(personMessage('   '), null);
    assert.equal(titleOf(`${'word '.repeat(30)}`.trim()).length <= 80, true);
  });

  it('sends a chosen option as the answer and the words as its detail', () => {
    const asked = ask('p-4', 'agent-2', ['Allow once', 'Reject']);
    assert.deepEqual(personAnswer(asked, 'Allow once', ' Only this time. '), {
      kind: 'answer',
      thread: 't-2',
      reply_to: 'p-4',
      text: 'Allow once',
      body: 'Only this time.',
      choice: 'Allow once',
    });
    assert.deepEqual(personAnswer(asked, null, 'No, use pure Python.'), {
      kind: 'answer',
      thread: 't-2',
      reply_to: 'p-4',
      text: 'No, use pure Python.',
    });
    assert.equal(personAnswer(asked, null, ''), null);
  });

  it('parses no Markdown that would break the parser or keep it busy', () => {
    assert.equal(plainOnly('Method: x\n- one\n  - two\n> 1. quoted\n\n| a |\n| - |'), false);
    assert.equal(plainOnly(`${'> '.repeat(30)}x`), false);
    assert.equal(plainOnly(`${'> '.repeat(31)}x`), true);
    assert.equal(plainOnly(`  ${'- '.repeat(40)}x`), true);
    assert.equal(plainOnly(`${'1. '.repeat(40)}x`), true);
    assert.equal(plainOnly(`${'> - '.repeat(20)}x`), true);
    // A rule line or a row of stars is no nesting.
    assert.equal(plainOnly(`${'-'.repeat(120)}\n${'*'.repeat(120)}\n${'='.repeat(300)}`), false);
    assert.equal(plainOnly('['.repeat(200)), true);
    assert.equal(plainOnly('x'.repeat(MAX_CHARS)), false);
    assert.equal(plainOnly('x'.repeat(MAX_CHARS + 1)), true);
    assert.equal(plainOnly('a\n'.repeat(MAX_LINES)), true);
  });

  it('names the host of a link whose text is not its target', () => {
    assert.equal(linkHost('the paper', 'https://arxiv.org/abs/2408.08292'), 'arxiv.org');
    assert.equal(
      linkHost('https://github.com/safe/repo', 'https://evil.example/x'),
      'evil.example',
    );
    assert.equal(linkHost('https://example.com/a', 'https://example.com/a'), null);
    // A bare address in the text gets its scheme from the parser.
    assert.equal(linkHost('www.example.com', 'http://www.example.com'), null);
    assert.equal(linkHost('example.com:8080', 'https://example.com:8080/'), null);
    assert.equal(linkHost('x', 'http://'), 'http://');
  });

  it('names standings, and gives every result a chip', () => {
    assert.deepEqual(standingChip(result('p-1'), 'open'), { label: 'Not checked', tone: 'none' });
    assert.deepEqual(standingChip(result('p-1'), 'held_up'), { label: 'Held up', tone: 'hold' });
    assert.equal(standingChip({ ...result('p-1'), kind: 'message' }, 'open'), null);
    assert.equal(builtOnLabel([]), null);
    assert.equal(builtOnLabel(['p-4']), 'Built on by 1 post');
    assert.equal(builtOnLabel(['p-4', 'p-9']), 'Built on by 2 posts');
    assert.equal(harnessRequest(ask('p-1', 'agent-1')), 'permission');
    assert.equal(harnessRequest(result('p-1')), null);
    // Only the field that Verifold records makes a permission request. An agent's own ask with the same words is none.
    const lookalike = ask('p-1', 'agent-1', [], null);
    assert.equal(lookalike.text.startsWith('Permission needed:'), true);
    assert.equal(harnessRequest(lookalike), null);
    assert.equal(harnessRequest(ask('p-1', 'agent-1', [], 'question')), 'question');
  });

  it('names how checks tested a result beside its standing, in short words', () => {
    assert.deepEqual(testedChips(undefined), []);
    assert.deepEqual(
      testedChips(['reproduced', 'challenged', 'challenge_failed']).map((chip) => chip.label),
      ['Reproduced', 'Challenged', 'Challenge failed'],
    );
    assert.deepEqual(testedChips(['challenge_failed']), [
      { label: 'Challenge failed', tone: 'dis' },
    ]);
  });

  it('says what a candidate rests on, and nothing when it builds on no result', () => {
    assert.equal(
      restsOnLine({ challenged: 2, reproduced_only: 2, not_checked: 1 }),
      'Rests on 5 results: 2 challenged, 2 reproduced only, 1 not checked.',
    );
    // Each kind of result has its words, and a count of zero says nothing.
    assert.equal(
      restsOnLine({ checked_otherwise: 1, disputed: 2, conceded: 1 }),
      'Rests on 4 results: 1 checked another way, 2 disputed, 1 conceded.',
    );
    assert.equal(restsOnLine({ not_checked: 1 }), 'Rests on 1 result: 1 not checked.');
    assert.equal(restsOnLine({ reproduced_only: 2 }), 'Rests on 2 results: 2 reproduced only.');
    assert.equal(restsOnLine(null), null);
    assert.equal(restsOnLine(undefined), null);
    assert.equal(restsOnLine({}), null);
  });
});

describe('agents', () => {
  it('lists a member that left under the others, out of the count, with who caused it and why', () => {
    const at = '2026-11-06T14:10:00Z';
    const gone = agentView('agent-1', {
      need: 'left',
      left: { at, by: 'agent-1', reason: 'My line is ruled out.' },
    });
    const removed = agentView('agent-3', {
      need: 'left',
      left: { at, by: 'person', reason: '' },
    });
    const agents = [
      gone,
      agentView('agent-2', { need: 'working', in_turn: true }),
      removed,
      agentView('agent-4'),
    ];

    assert.deepEqual(
      present(agents).map((view) => view.agent.id),
      ['agent-2', 'agent-4'],
    );
    // The members that left are the last group of the member list.
    assert.deepEqual(
      needGroups(agents).map((group) => [group.heading, group.rows.map((view) => view.agent.id)]),
      [
        ['Working (1)', ['agent-2']],
        ['Idle (1)', ['agent-4']],
        ['Left (2)', ['agent-1', 'agent-3']],
      ],
    );
    assert.equal(turnLine(agents).text, '1 of 2 agents in a turn');
    assert.deepEqual(leftLine({ at, by: 'agent-1', reason: 'My line is ruled out.' }), {
      text: 'Left by its own choice: My line is ruled out.',
      dot: 'stop',
    });
    assert.equal(leftLine({ at, by: 'person', reason: '' }).text, 'Left, removed by you');
    // A member is still a member after it left, so its posts keep its name and its picture.
    assert.equal(author(agents, 'agent-3').kind, 'member');
  });

  it('knows a member, the person, and a blind rerun, which has no name of its own in a thread', () => {
    const checker = agentView('checker-7');
    const agents = [
      agentView('agent-1'),
      { ...checker, agent: { ...checker.agent, name: 'Checker 7', checks: 'p-1' } },
      agentView('agent-2'),
    ];
    assert.deepEqual(
      members(agents).map((view) => view.agent.id),
      ['agent-1', 'agent-2'],
    );
    const second = author(agents, 'agent-2');
    assert.deepEqual(
      [second.kind, second.name, second.kind === 'member' && second.view === agents[2]],
      ['member', 'Agent 2', true],
    );
    assert.deepEqual(author(agents, 'checker-7'), { kind: 'rerun', name: 'Blind rerun' });
    assert.deepEqual(author(agents, 'person'), { kind: 'person', name: 'You' });
    // An author that the lab does not list shows as a blind rerun does, with its ID for a name.
    assert.deepEqual(author(agents, 'gone'), { kind: 'rerun', name: 'gone' });
    assert.deepEqual(
      ['agent-1', 'checker-7', 'person', 'gone'].map((id) => authorName(agents, id)),
      ['Agent 1', 'Blind rerun', 'You', 'gone'],
    );
    assert.deepEqual(
      ['agent-1', 'checker-7', 'person', 'gone'].map((id) => ownName(agents, id)),
      ['Agent 1', 'Checker 7', 'You', 'gone'],
    );
    assert.deepEqual(
      ['agent-1', 'checker-7', 'person'].map((id) => called(agents, id)),
      ['Agent 1', 'the blind rerun', 'you'],
    );
  });

  it('counts the members that are in a turn, and says so when none is', () => {
    const checker = agentView('checker-7');
    const rerun = { ...checker, agent: { ...checker.agent, checks: 'p-1' } };
    assert.deepEqual(
      turnLine([agentView('agent-1', { need: 'working', in_turn: true }), agentView('agent-2')]),
      {
        text: '1 of 2 agents in a turn',
        live: true,
      },
    );
    assert.equal(
      turnLine([agentView('agent-1', { need: 'working', in_turn: true })]).text,
      '1 of 1 agent in a turn',
    );
    // With no agent in a turn, the dot is hollow and the line counts who is in the lab.
    assert.deepEqual(turnLine([agentView('agent-1'), agentView('agent-2')]), {
      text: 'No agent in a turn, 2 in the lab',
      live: false,
    });
    // An ask that waits for the person puts no agent in a turn by itself.
    assert.equal(
      turnLine([
        agentView('agent-1', { need: 'approval' }),
        agentView('agent-2', { need: 'answer' }),
      ]).live,
      false,
    );
    // A turn in which the harness waits for the person's approval still runs, so its agent counts.
    const asking = {
      state: 'waiting',
      detail: 'Asks you: run pytest',
      at: null,
      waits_for: 'person',
    } as const;
    assert.deepEqual(
      turnLine([
        agentView('agent-1', { need: 'approval', in_turn: true, activity: asking }),
        agentView('agent-2'),
      ]),
      { text: '1 of 2 agents in a turn', live: true },
    );
    // A status alone counts nobody: the count follows the live turn.
    assert.equal(turnLine([agentView('agent-1', { need: 'working' })]).live, false);
    // The checker of a lab from before agents took reruns is no member, and the line counts no process for it.
    assert.deepEqual(turnLine([agentView('agent-1'), rerun]), {
      text: 'No agent in a turn, 1 in the lab',
      live: false,
    });
  });

  it('says how long a wanted rerun has waited, who took it, and who can take it', () => {
    const now = new Date('2026-11-06T14:26:00Z');
    const agents = [
      agentView('agent-2', { agent: { ...agentView('agent-2').agent, name: 'Tessel' } }),
    ];
    const lab = { agents, reviewer_seats: 1 };
    const wanted = (asked_at: string, changes: Partial<RerunLine> = {}): RerunLine => ({
      post: 'p-1',
      thread: 't-1',
      asked_by: ['agent-1'],
      asked_at,
      taken_by: [],
      held_by: [],
      open_to: 'reviewer',
      ...changes,
    });
    const one = '2026-11-06T14:14:00Z';
    assert.equal(wantedLine([], lab, now), null);
    assert.equal(
      wantedLine([wanted(one)], lab, now),
      'A rerun is wanted, asked 12 min ago. No agent has taken it. An agent in a reviewer seat can take it.',
    );
    // No agent in a reviewer seat can take it, so any other agent can. A lab without seats gives no reason.
    assert.equal(
      wantedLine([wanted(one, { open_to: 'any' })], lab, now),
      'A rerun is wanted, asked 12 min ago. No agent has taken it. Any agent but the author can take it, because no agent in a reviewer seat can.',
    );
    assert.equal(
      wantedLine([wanted(one, { open_to: 'any' })], { agents, reviewer_seats: 0 }, now),
      'A rerun is wanted, asked 12 min ago. No agent has taken it. Any agent but the author can take it.',
    );
    assert.equal(
      wantedLine([wanted(one, { open_to: 'none' })], lab, now),
      'A rerun is wanted, asked 12 min ago. No agent has taken it. No agent of this lab can take it.',
    );
    assert.equal(
      wantedLine(
        [wanted('2026-11-06T14:25:40Z', { taken_by: ['agent-2', 'agent-3'], open_to: 'none' })],
        lab,
        now,
      ),
      'A rerun is wanted, asked just now. Taken by Tessel, agent-3.',
    );
    // The agent that took it holds it until its lease ends. A lease whose time passed shows no longer.
    const until = '2026-11-06T14:36:00Z';
    const held = wanted(one, {
      taken_by: ['agent-2'],
      held_by: [{ agent: 'agent-2', since: '2026-11-06T14:20:00Z', until }],
    });
    assert.equal(
      wantedLine([held], lab, now),
      `A rerun is wanted, asked 12 min ago. Taken by Tessel. Held by Tessel until ${dayClock(until, now)}.`,
    );
    assert.equal(heldUntil(held, agents, new Date(until)), null);
    assert.equal(
      wantedLine([held], lab, new Date(until)),
      'A rerun is wanted, asked 22 min ago. Taken by Tessel.',
    );
    assert.equal(
      heldUntil(
        {
          ...held,
          held_by: [
            ...held.held_by,
            { agent: 'agent-3', since: one, until: '2026-11-06T14:30:00Z' },
          ],
        },
        agents,
        now,
      ),
      `Tessel until ${dayClock(until, now)} and agent-3 until ${dayClock('2026-11-06T14:30:00Z', now)}`,
    );
    // A thread with several wanted reruns has one line, from the one that has waited longest.
    const two = [wanted('2026-11-06T12:26:00Z'), wanted('2026-11-06T14:20:00Z', { post: 'p-4' })];
    assert.equal(
      wantedLine(two, lab, now),
      '2 reruns are wanted, the first asked 2 h ago. No agent has taken one.',
    );
    assert.equal(
      wantedLine(
        [
          wanted('2026-11-06T12:26:00Z', { taken_by: ['agent-2'] }),
          wanted('2026-11-06T14:20:00Z', { post: 'p-4', open_to: 'none' }),
        ],
        lab,
        now,
      ),
      '2 reruns are wanted, the first asked 2 h ago. Agents have taken 1 of them. No agent of this lab can take 1 of them.',
    );
    assert.equal(
      wantedLine([held, wanted('2026-11-06T14:20:00Z', { post: 'p-4' })], lab, now),
      '2 reruns are wanted, the first asked 12 min ago. Agents have taken 1 of them. Agents hold 1 of them now.',
    );
  });

  it('counts the agents that posted the check of an independent rerun, and the cost of the checkers of before', () => {
    const checker = agentView('checker-7', { cost_usd: 0.12, turns: 1 });
    const old = { ...checker, agent: { ...checker.agent, checks: 'p-1' } };
    const agents = [agentView('agent-1', { cost_usd: 0.5, turns: 2 }), old];
    const check = (id: string, author: string, extra: object = {}): PostView =>
      postView({
        ...result(id, { author, reply_to: 'p-1' }),
        kind: 'check',
        method: 'rerun',
        outcome: 'holds',
        ...extra,
      });
    const posts = [
      postView(result('p-1')),
      check('p-2', 'checker-7'),
      check('p-3', 'agent-2'),
      check('p-4', 'agent-3', { take: 9 }),
      check('p-5', 'agent-3', { take: 9 }),
    ];
    // A plain rerun is none, and two checks of one agent are one rerun.
    assert.equal(rerunChecks(posts, agents, 'p-1'), 2);
    assert.equal(rerunChecks(posts, agents, 'p-9'), 0);
    assert.equal(earlierReruns(agents), 'Earlier blind reruns: $0.12. The lab total holds it.');
    assert.equal(earlierReruns([agentView('agent-1')]), null);
  });

  it('says what wakes a member that is in no turn', () => {
    const now = new Date('2026-11-06T14:12:00Z');
    const rings = '2026-11-06T14:20:00Z';
    const alarm = { minutes: 10, quiet: false, rings_at: rings };
    const idle = { state: 'idle', detail: '', at: '2026-11-06T12:37:00Z' } as const;
    const rested = agentView('agent-1', { activity: idle, turn_ended_at: '2026-11-06T12:37:00Z' });
    assert.deepEqual(memberLine({ ...rested, alarm }, false, now), {
      text: `Waits for its alarm at ${clock(rings)}.`,
      dot: 'idle',
    });
    // An alarm whose time passed still waits: it rings when the agent's turn ends.
    const past = '2026-11-06T14:05:00Z';
    assert.equal(
      memberLine({ ...rested, alarm: { ...alarm, rings_at: past } }, false, now).text,
      `Waits for its alarm at ${clock(past)}.`,
    );
    // An alarm for another day shows the day.
    const later = '2026-11-07T13:00:00Z';
    assert.equal(
      memberLine({ ...rested, alarm: { ...alarm, rings_at: later } }, false, now).text,
      `Waits for its alarm at ${dayClock(later, now)}.`,
    );
    assert.match(dayClock(later, now), /^Nov \d{1,2} \d\d:\d\d$/);
    assert.equal(dayClock(rings, now), clock(rings));
    // The time of an alarm for a quiet board moves with each post, so the line gives the rule and no time.
    const quiet = { minutes: 90, quiet: true, rings_at: rings };
    assert.equal(
      memberLine({ ...rested, alarm: quiet }, false, now).text,
      'Waits for its alarm: rings after 1 h 30 min with no new post.',
    );
    assert.deepEqual(memberLine(rested, false, now), {
      text: 'Its last turn ended 1 h 35 min ago, and no alarm is set. A post for it wakes it.',
      dot: 'idle',
    });
    assert.equal(
      memberLine({ ...rested, turn_ended_at: '2026-11-06T14:11:40Z' }, false, now).text,
      'Its last turn ended just now, and no alarm is set. A post for it wakes it.',
    );
    // No alarm rings in a lab that is out of time or closed, so the line names none.
    const held = { ...alarm, rings_at: null };
    assert.equal(memberLine({ ...rested, alarm: held }, true, now).text, 'Idle, 1 h 35 min');
    assert.equal(
      memberLine({ ...rested, alarm: { ...held, quiet: true } }, true, now).text,
      'Idle, 1 h 35 min',
    );
    // An agent that waits again after a restart and has no turn in the record keeps the plain line.
    assert.equal(
      memberLine(agentView('agent-1', { activity: idle }), false, now).text,
      'Idle, 1 h 35 min',
    );
    // A member in a turn, a stopped member, and one that left keep their lines, with an alarm or without.
    const working = { state: 'working', detail: 'Run pytest', at: '2026-11-06T14:10:00Z' } as const;
    assert.equal(
      memberLine({ ...rested, activity: working, alarm }, false, now).text,
      'Run pytest, 2 min',
    );
    const stopped = { state: 'stopped', detail: '', at: null } as const;
    assert.equal(memberLine({ ...rested, activity: stopped }, false, now).text, 'Stopped');
    const left = { at: '2026-11-06T14:00:00Z', by: 'person', reason: '' };
    assert.equal(memberLine({ ...rested, left }, false, now).text, 'Left, removed by you');
  });

  it('says what an agent does and what it costs', () => {
    const now = new Date('2026-11-06T14:12:00Z');
    const working = { state: 'working', detail: 'Run pytest', at: '2026-11-06T14:10:00Z' } as const;
    assert.deepEqual(stateLine(working, now), { text: 'Run pytest, 2 min', dot: 'live' });
    assert.deepEqual(stateLine({ state: 'stopped', detail: '', at: null }, now), {
      text: 'Stopped',
      dot: 'stop',
    });
    // The server gives the reason for an agent that no loop runs.
    const lacks = {
      state: 'stopped',
      detail: 'Its harness is not on this computer.',
      at: null,
    } as const;
    assert.equal(stateLine(lacks, now).text, 'Its harness is not on this computer.');
    const priced = agentView('agent-1', { turns: 4, cost_usd: 0.37 });
    const unpriced = agentView('agent-2', {
      turns: 3,
      usage: { input_tokens: 461_000, cached_input_tokens: 0, output_tokens: 2_000 },
    });
    assert.equal(costLine(priced), '$0.37 over 4 turns');
    assert.equal(
      costLine(unpriced),
      '461k tokens in, 2k out over 3 turns. Cost not reported by the harness.',
    );
    assert.equal(costLine(agentView('agent-3')), 'No turns yet');
    // An agent in its first turn has started one, and none has ended.
    assert.equal(costLine(agentView('agent-3', { turns_started: 1 })), 'In its first turn');
    assert.equal(costLine({ ...priced, turns_started: 5 }), '$0.37 over 4 turns');
    // An invited agent runs by itself. Verifold sees its board calls and nothing else.
    const guest = agentView('agent-4', {
      agent: { ...agentView('agent-4').agent, harness: 'guest' },
    });
    assert.equal(costLine(guest), 'Runs by itself, so Verifold sees no turns and no cost.');
    const at = '2026-11-06T14:10:00Z';
    assert.deepEqual(
      (['invited', 'listening', 'here'] as const).map(
        (state) => stateLine({ state, detail: '', at }, now).text,
      ),
      ['Invited, not joined yet', 'Waits for a post, 2 min', 'Last board call 2 min ago'],
    );
    assert.equal(stateLine({ state: 'here', detail: '', at: null }, now).text, 'Joined');
    assert.deepEqual(stateLine({ state: 'void', detail: '', at: null }, now), {
      text: 'Invitation is void. Invite again.',
      dot: 'stop',
    });
    // Nobody knows whether an invited agent came until its first post, so it is no member in the count before.
    assert.equal(counted([agentView('agent-1'), guest]).length, 1);
    assert.equal(
      turnLine([agentView('agent-1'), { ...guest, posts: 1 }]).text,
      'No agent in a turn, 2 in the lab',
    );
    assert.equal(
      stateLine({ state: 'here', detail: '', at: '2026-11-06T14:11:30Z' }, now).text,
      'Last board call just now',
    );
    assert.equal(
      labTotal([priced, unpriced]),
      '$0.37, and 463k tokens with cost not reported by the harness',
    );
    // A harness that reports tokens and no cost never shows as $0.
    assert.equal(labTotal([unpriced]), '463k tokens with cost not reported by the harness');
    assert.equal(labTotal([]), 'No cost reported yet');
    assert.equal(labTotal([priced]), '$0.37');
  });
});

describe('turns', () => {
  const name = (id: string): string => (id === 'person' ? 'you' : id);
  const reply = (kind: object): Post => ({ ...result('p-9', { reply_to: 'p-1' }), ...kind });
  const target = result('p-1', { author: 'agent-2' });

  it('writes a turn as one line from the post and the post that it answers', () => {
    const context = { called: name, author: null };
    const line = (kind: object, to: Post | null = target): string => act(reply(kind), to, context);
    assert.deepEqual(
      [
        act(result('p-1'), null, context),
        line({ kind: 'result' }),
        line({ kind: 'proposal' }),
        line({ kind: 'proposal', thread: 't-2', reply_to: null }),
        line({ kind: 'plan' }),
        line({ kind: 'ruled_out' }),
        line({ kind: 'objection' }),
        line({ kind: 'ask', choices: [] }),
        line({ kind: 'answer', accepts: true }, reply({ kind: 'objection', author: 'agent-3' })),
        line({ kind: 'answer', accepts: false }, reply({ kind: 'ask', author: 'person' })),
        line({ kind: 'check', method: 'rerun', outcome: 'holds' }),
        line({ kind: 'check', method: 'code_read', outcome: 'fails' }),
        line({ kind: 'check', method: 'ratings', outcome: 'holds' }),
        line({ kind: 'check', method: 'challenge', outcome: 'fails' }),
        line({ kind: 'message' }),
        line({ kind: 'message', reply_to: null }, null),
        line({ kind: 'report', reply_to: null }, null),
        line({ kind: 'reading', reply_to: null }, null),
        line({ kind: 'reading' }, reply({ kind: 'message', author: 'person' })),
        line({ kind: 'call', reply_to: null }, null),
        line({ kind: 'plan' }, reply({ kind: 'call', author: 'agent-3' })),
      ],
      [
        'posted a result',
        'posted a result in reply to agent-2’s result',
        'proposed an answer in reply to agent-2’s result',
        'proposed an answer',
        'posted a plan in reply to agent-2’s result',
        'ruled out a lead in reply to agent-2’s result',
        'objected to agent-2’s result',
        'asked a question in reply to agent-2’s result',
        'accepted agent-3’s objection',
        'answered you',
        'reran agent-2’s result: it holds',
        'read the code of agent-2’s result: it fails',
        'rated agent-2’s result: it holds',
        'challenged agent-2’s result: it fails',
        'replied to agent-2',
        'posted a message',
        'reported to you',
        'said how the lab reads your question',
        'said how the lab reads your question in reply to your message',
        'called for an agent',
        'took agent-3’s call',
      ],
    );
  });

  it('says when an agent calls the lab done, who agrees, and how many stand behind it', () => {
    const close = result('p-1', { kind: 'close' });
    const agree = result('p-2', {
      kind: 'answer',
      reply_to: 'p-1',
      accepts: true,
    });
    const context = { called: () => 'Agent 1', author: null };
    assert.equal(act(close, null, context), 'said that the lab is done');
    assert.equal(act(agree, close, context), 'agreed that the lab is done');
    assert.equal(doneLine({ state: 'open', close_agreed: 0, close_among: 0 }), null);
    assert.equal(
      doneLine({ state: 'closing', close_agreed: 0, close_among: 3 }),
      'An agent says that the lab is done (1 of 3 agents so far).',
    );
    assert.equal(
      doneLine({ state: 'closed', close_agreed: 1, close_among: 3 }),
      'The agents say that the lab is done (2 of 3 agents). You can still steer it.',
    );
    // The agent that said it left since, and nobody else is in the lab. Its word still counts.
    assert.equal(
      doneLine({ state: 'closed', close_agreed: 0, close_among: 1 }),
      'The agents say that the lab is done (1 of 1 agent). You can still steer it.',
    );
  });

  it('says "blind" only for the rerun of the checker that Verifold started for that post', () => {
    const rerun = reply({ kind: 'check', method: 'rerun', outcome: 'fails' });
    const checker = (checks: string): object => ({
      called: name,
      author: { ...agentView('checker-7').agent, checks },
    });
    const line = (context: object): string => act(rerun, target, context as ActContext);
    assert.equal(line(checker('p-1')), 'reran agent-2’s result blind: it fails');
    // A member reran it and saw the thread. A checker for another post is not blind to this one.
    assert.equal(
      line({ called: name, author: agentView('agent-3').agent }),
      'reran agent-2’s result: it fails',
    );
    assert.equal(line(checker('p-5')), 'reran agent-2’s result: it fails');
    // A member that took the rerun ran it in the clean copy that Verifold made for that take.
    assert.equal(
      act({ ...rerun, take: 12 } as Post, target, {
        called: name,
        author: agentView('agent-3').agent,
      }),
      'reran agent-2’s result from a clean copy: it fails',
    );
  });

  it('names a post that the page does not have as "a post"', () => {
    const context = { called: name, author: null };
    const line = (kind: object): string => act(reply(kind), null, context);
    assert.deepEqual(
      [
        line({ kind: 'objection' }),
        line({ kind: 'answer', accepts: true }),
        line({ kind: 'answer', accepts: false }),
        line({ kind: 'check', method: 'rerun', outcome: 'fails' }),
        line({ kind: 'message' }),
        line({ kind: 'result' }),
      ],
      [
        'objected to a post',
        'accepted a post',
        'answered a post',
        'reran a post: it fails',
        'replied to a post',
        'posted a result in reply to a post',
      ],
    );
  });

  it('gives each kind of turn the tone of its mark', () => {
    const kinds: readonly object[] = [
      { kind: 'check', method: 'rerun', outcome: 'holds' },
      { kind: 'check', method: 'rerun', outcome: 'fails' },
      { kind: 'objection' },
      { kind: 'answer', accepts: true },
      { kind: 'answer', accepts: false },
      { kind: 'result' },
      { kind: 'ruled_out' },
      { kind: 'proposal' },
      { kind: 'ask', choices: [] },
      { kind: 'plan' },
      { kind: 'message' },
    ];
    assert.deepEqual(
      kinds.map((kind) => tone(reply(kind))),
      ['good', 'bad', 'bad', 'turn', 'quiet', 'claim', 'claim', 'answer', 'ask', 'quiet', 'quiet'],
    );
  });

  it('says what an author is to a thread', () => {
    const thread = { id: 't-2', title: 'A', opened_by: 'agent-1' };
    const lead = agentView('agent-1').agent;
    const visitor = agentView('agent-2').agent;
    const checker = { ...agentView('checker-7').agent, checks: 'p-1' };
    assert.equal(standingIn(lead, thread, 't-1', null), 'leads this thread');
    assert.equal(standingIn(visitor, thread, 't-1', null), 'visiting');
    assert.equal(standingIn(lead, thread, 't-2', null), null);
    assert.equal(standingIn(null, thread, 't-1', null), null);
    assert.equal(standingIn(checker, thread, 't-2', null), 'outside checker');
    assert.equal(standingIn(checker, thread, 't-1', 'anthropic'), 'outside checker');
    assert.equal(
      standingIn(checker, thread, 't-1', 'openai'),
      'outside checker, other model family',
    );
  });

  it('finds the question’s thread by the server’s rule: the first thread, the person, and the title', () => {
    const first = summary({ thread: { id: 't-1', title: 'The question', opened_by: 'person' } });
    const other = summary({ thread: { id: 't-2', title: 'The question', opened_by: 'person' } });
    const renamed = summary({ thread: { id: 't-1', title: 'Sort it', opened_by: 'person' } });
    assert.equal(questionThread([other, first]), first);
    assert.equal(questionThread([other, summary()]), null);
    assert.equal(questionThread([renamed]), null);
    assert.equal(questionThread([other]), null);
  });

  const note = (id: string, changes: Partial<Post> = {}): PostView =>
    postView(result(id, { kind: 'message', ...changes }));
  // The rows with every reply in sight, without the rows that fold the replies of a top-level post.
  const shape = (posts: readonly PostView[], target: string | null = null): readonly string[] =>
    rows(posts, target, true, () => true).flatMap((row) =>
      row.kind === 'turn'
        ? [`${row.item.post.id}:${row.depth}`]
        : row.kind === 'fold'
          ? [`[${row.items.map((item) => item.post.id).join('+')}]:${row.depth}`]
          : [],
    );

  it('nests replies to two levels and folds each run of two or more agents’ messages that nobody replied to', () => {
    const posts = [
      note('p-1', { author: 'person' }),
      note('p-2'),
      note('p-3'),
      postView(result('p-4')),
      postView(result('p-5', { kind: 'objection', reply_to: 'p-4' })),
      postView(reply({ id: 'p-6', kind: 'answer', accepts: true, reply_to: 'p-5' })),
      note('p-7', { reply_to: 'p-6' }),
      note('p-8'),
      note('p-9', { reply_to: 'p-8' }),
      note('p-10', { reply_to: 'p-99' }),
      note('p-11', { reply_to: 'p-4' }),
      note('p-12', { reply_to: 'p-4', author: 'agent-2' }),
      note('p-13', { reply_to: 'p-5' }),
    ];
    assert.deepEqual(shape(posts), [
      'p-1:0',
      '[p-2+p-3]:0',
      'p-4:0',
      'p-5:1',
      'p-6:2',
      // The indent stops at two levels, so a reply to p-6 and a reply to p-5 are one run there.
      '[p-7+p-13]:2',
      // Two replies to the result that nobody answered are one row under it.
      '[p-11+p-12]:1',
      // A message that has a reply is a turn, with its reply under it. That reply is the last word of its
      // chain: one message alone is a turn and no fold.
      'p-8:0',
      'p-9:1',
      // A reply to a post that the thread does not hold sits with the first posts. It is alone there too.
      'p-10:0',
    ]);
    // The same rule holds in every thread: the fold does not ask which thread it is.
    const elsewhere = posts.map((item) => ({ ...item, post: { ...item.post, thread: 't-7' } }));
    assert.deepEqual(shape(elsewhere), shape(posts));
    assert.equal(foldedCount(rows(posts, null, true, () => true)), 6);
    // A side thread and the conversation with the coordinator fold nothing: every post is a turn.
    assert.equal(foldedCount(rows(posts, null, false)), 0);
    assert.equal(rows(posts, null, false).length, posts.length);
    assert.equal(foldedCount(rows([postView(result('p-1'))])), 0);
  });

  it('folds the replies of a top-level post behind one row, and keeps an objection that stands in sight', () => {
    const check = { kind: 'check', method: 'rerun', outcome: 'holds' } as const;
    const posts = [
      postView(result('p-1')),
      postView(result('p-2', { kind: 'objection', reply_to: 'p-1', author: 'agent-2' }), 2),
      postView({ ...result('p-3', { reply_to: 'p-1', author: 'agent-3' }), ...check }, 3),
      note('p-4', { reply_to: 'p-3' }),
      postView(result('p-5')),
    ];
    const list = (items: readonly PostView[], opened: (root: string) => boolean = () => false) =>
      rows(items, null, true, opened).map((row) =>
        row.kind === 'replies'
          ? `${row.root} ${row.open ? 'shows' : 'folds'} ${row.items.map((item) => item.post.id).join('+')}`
          : row.kind === 'turn'
            ? `${row.item.post.id}:${row.depth}`
            : row.kind === 'fold'
              ? `[${row.items.map((item) => item.post.id).join('+')}]:${row.depth}`
              : 'earlier',
      );
    // A later check that holds, from another agent, overrules the objection, so it folds with the rest.
    assert.deepEqual(list(posts), ['p-1:0', 'p-1 folds p-2+p-3+p-4', 'p-5:0']);
    assert.deepEqual(
      list(posts, (root) => root === 'p-1'),
      ['p-1:0', 'p-1 shows p-2+p-3+p-4', 'p-2:1', 'p-3:1', 'p-4:2', 'p-5:0'],
    );
    // A check from the objector overrules nothing, and neither does a check from before the objection.
    const own = posts.map((item) =>
      item.post.id === 'p-3' ? { ...item, post: { ...item.post, author: 'agent-2' } } : item,
    );
    const earlier = posts.map((item) => (item.post.id === 'p-3' ? { ...item, seq: 1 } : item));
    for (const items of [own, earlier]) {
      assert.deepEqual(list(items), ['p-1:0', 'p-1 folds p-3+p-4', 'p-2:1', 'p-5:0']);
    }
    const [, objection, conceded] = posts;
    assert.ok(objection && conceded);
    assert.equal(objectionStands({ ...objection, standing: 'conceded' }, own), false);
    assert.equal(objectionStands(conceded, posts), false);
    // The row of a reply is the one of its top-level post.
    assert.equal(replyRoot(posts, 'p-4'), 'p-1');
    assert.equal(replyRoot(posts, 'p-2'), 'p-1');
    assert.equal(replyRoot(posts, 'p-1'), null);
    assert.equal(replyRoot(posts, 'p-99'), null);
    assert.equal(replyRoot(posts, null), null);
  });

  it('keeps a check that fails in sight, as an objection that stands', () => {
    const fails = { kind: 'check', method: 'rerun', outcome: 'fails' } as const;
    const posts = [
      postView(result('p-1')),
      postView({ ...result('p-2', { reply_to: 'p-1', author: 'agent-2' }), ...fails }, 2),
      note('p-3', { reply_to: 'p-1', author: 'agent-3' }),
      note('p-4', { reply_to: 'p-1', author: 'agent-2' }),
    ];
    const list = (items: readonly PostView[]): readonly string[] =>
      rows(items, null, true).map((row) =>
        row.kind === 'replies'
          ? `folds ${row.items.map((item) => item.post.id).join('+')}`
          : row.kind === 'turn'
            ? `${row.item.post.id}:${row.depth}`
            : `[${row.items.map((item) => item.post.id).join('+')}]`,
      );
    assert.deepEqual(list(posts), ['p-1:0', 'folds p-3+p-4', 'p-2:1']);
    // A check that its author conceded disputes nothing, so it folds with the rest.
    const conceded = posts.map((item) =>
      item.post.id === 'p-2' ? { ...item, standing: 'conceded' as const } : item,
    );
    assert.deepEqual(list(conceded), ['p-1:0', 'folds p-2+p-3+p-4']);
  });

  it('names every kind of post in the row that folds replies, a round’s entries among them', () => {
    const entries = Array.from({ length: 13 }, (_, index) =>
      postView(result(`p-${index + 3}`, { kind: 'entry', reply_to: 'p-2' }), index + 3),
    );
    assert.equal(repliesLabel(entries), '13 replies: 13 entries');
    assert.equal(
      repliesLabel([postView(result('p-2', { kind: 'round' })), ...entries.slice(0, 1)]),
      '2 replies: 1 round, 1 entry',
    );
  });

  it('says how many proposals stand no more when no candidate stands', () => {
    assert.equal(goneLine(1), 'No candidate stands. 1 proposal was conceded or replaced.');
    assert.equal(goneLine(2), 'No candidate stands. 2 proposals were conceded or replaced.');
  });

  it('tells whether some posts of a thread hold one that the person has not seen', () => {
    const posts = [postView(result('p-2'), 2), postView(result('p-5'), 5)];
    assert.equal(holdsNew(posts, 4), true);
    assert.equal(holdsNew(posts, 5), false);
    // The person's own post is never new to the person.
    assert.equal(holdsNew([postView(result('p-6', { author: PERSON }), 6)], 5), false);
  });

  it('folds no single message: the newest message of a chain of replies stays in sight', () => {
    const chain = [
      postView(result('p-1')),
      note('p-2', { reply_to: 'p-1' }),
      note('p-3', { reply_to: 'p-2', author: 'agent-2' }),
      note('p-4', { reply_to: 'p-3' }),
    ];
    assert.deepEqual(shape(chain), ['p-1:0', 'p-2:1', 'p-3:2', 'p-4:2']);
    assert.equal(foldedCount(rows(chain, null, true, () => true)), 0);
    // Two messages that nobody replied to are a fold, and a third one joins it.
    const more = [...chain, note('p-5', { reply_to: 'p-3', author: 'agent-2' })];
    assert.deepEqual(shape(more), ['p-1:0', 'p-2:1', 'p-3:2', '[p-4+p-5]:2']);
    assert.deepEqual(shape([...more, note('p-6', { reply_to: 'p-3' })]).at(-1), '[p-4+p-5+p-6]:2');
  });

  it('never folds an agent’s reply to a post of the person', () => {
    const offer = postView({
      ...result('p-2', { author: 'agent-2' }),
      kind: 'offer',
      deliverable: 'd-1',
    });
    const posts = [
      postView(result('p-1')),
      offer,
      // The person asked for changes to the offer, and two agents replied to that.
      note('p-3', { author: 'person', reply_to: 'p-2', text: 'Add the numbers.' }),
      note('p-4', { author: 'agent-2', reply_to: 'p-3' }),
      note('p-5', { reply_to: 'p-3' }),
      // Two messages to nobody still fold, and so do two replies to an agent's post.
      note('p-6'),
      note('p-7'),
      note('p-8', { reply_to: 'p-1' }),
      note('p-9', { reply_to: 'p-1' }),
    ];
    assert.deepEqual(shape(posts), [
      'p-1:0',
      '[p-8+p-9]:1',
      'p-2:0',
      'p-3:1',
      'p-4:2',
      'p-5:2',
      '[p-6+p-7]:0',
    ]);
  });

  it('never folds the first post, a post of the person, a marked post, or the post that the page opened on', () => {
    const badge = { badge: 'promising' as const, given: [] };
    const posts = [
      // The first post of a thread, also when an agent wrote it as a plain message.
      note('p-1'),
      note('p-2'),
      note('p-3', { author: 'person' }),
      note('p-4', { to_lab: true }),
      note('p-5', { for_person: true }),
      note('p-6', { mentions: ['person'] }),
      { ...note('p-7'), badges: [badge] },
      { ...note('p-8'), badges: [{ ...badge, badge: 'breakthrough' as const, waits: true }] },
      note('p-9'),
      note('p-10'),
      note('p-11'),
      postView(result('p-12', { kind: 'plan' })),
    ];
    assert.deepEqual(shape(posts), [
      'p-1:0',
      'p-2:0',
      'p-3:0',
      'p-4:0',
      'p-5:0',
      'p-6:0',
      'p-7:0',
      'p-8:0',
      '[p-9+p-10+p-11]:0',
      'p-12:0',
    ]);
    // Without those marks, the same posts are one run after the first post and the person's post.
    const plain = posts.map((item) => note(item.post.id, { author: item.post.author }));
    assert.deepEqual(shape(plain).slice(0, 4), [
      'p-1:0',
      'p-2:0',
      'p-3:0',
      '[p-4+p-5+p-6+p-7+p-8+p-9+p-10+p-11+p-12]:0',
    ]);
    // The page opened on p-10, so it is a turn of its own, and so is each single message beside it.
    assert.deepEqual(shape(posts, 'p-10').slice(8), ['p-9:0', 'p-10:0', 'p-11:0', 'p-12:0']);
    assert.deepEqual(shape(posts, 'p-9').slice(8), ['p-9:0', '[p-10+p-11]:0', 'p-12:0']);
    // Only an agent's message folds: no other kind does, and a vote changes nothing.
    assert.equal(isPlainMessage(note('p-2')), true);
    assert.equal(isPlainMessage({ ...note('p-2'), up: 3, down: 1 }), true);
    assert.equal(isPlainMessage({ ...note('p-2'), badges: [] }), true);
    assert.equal(isPlainMessage(postView(result('p-2', { kind: 'plan' }))), false);
    assert.equal(isPlainMessage(postView(result('p-2'))), false);
  });

  it('shows the summary first and folds the posts before it behind one row', () => {
    const posts = [
      postView(result('p-1'), 1),
      note('p-2', { author: 'agent-2' }),
      { ...note('p-3', { author: 'agent-3' }), seq: 3 },
      postView(result('p-4', { kind: 'summary', text: 'Tail filters fail out of sample.' }), 4),
      postView(result('p-5', { kind: 'plan', reply_to: 'p-1' }), 5),
      postView(result('p-6', { kind: 'objection', reply_to: 'p-5', author: 'agent-2' }), 6),
    ].map((item, index) => ({ ...item, seq: index + 1 }));
    const list = (opened: (root: string) => boolean, summary: string | null = 'p-4') =>
      rows(posts, null, true, opened, summary).map((row) =>
        row.kind === 'earlier'
          ? `${earlierLabel(row.items.length)} ${row.open ? 'show' : 'fold'}`
          : row.kind === 'turn'
            ? `${row.item.post.id}:${row.depth}`
            : row.kind === 'replies'
              ? `${row.root} ${row.open ? 'shows' : 'folds'}`
              : `[${row.items.map((item) => item.post.id).join('+')}]:${row.depth}`,
      );
    // A reply to a post before the summary is a top-level post after it, and an objection that stands shows.
    assert.deepEqual(
      list(() => false),
      ['p-4:0', '3 earlier posts fold', 'p-5:0', 'p-6:1'],
    );
    assert.deepEqual(
      list((root) => root === 'p-4'),
      ['p-4:0', '3 earlier posts show', 'p-1:0', '[p-2+p-3]:0', 'p-5:0', 'p-6:1'],
    );
    // A thread without a summary that stands has the rows that it had before.
    assert.deepEqual(
      list(() => false, null),
      ['p-1:0', 'p-1 folds', 'p-6:2', '[p-2+p-3]:0', 'p-4:0'],
    );
    assert.equal(earlierLabel(1), '1 earlier post');
    // An ask before the summary that waits for the person stays out of the fold, and it folds once the person answers.
    const asks = [
      postView(result('p-1'), 1),
      postView(result('p-2', { kind: 'ask', mentions: [PERSON], author: 'agent-2' }), 2),
      note('p-3', { author: 'agent-3' }),
      postView(result('p-4', { kind: 'summary', text: 'Tail filters fail out of sample.' }), 4),
    ].map((item, index) => ({ ...item, seq: index + 1 }));
    const answer = postView(
      result('p-5', { kind: 'answer', reply_to: 'p-2', author: PERSON, accepts: false } as never),
      5,
    );
    const shape = (list: readonly PostView[], opened: boolean) =>
      rows(list, null, true, () => opened, 'p-4').map((row) =>
        row.kind === 'earlier'
          ? `${earlierLabel(row.items.length)} ${row.open ? 'show' : 'fold'}`
          : row.kind === 'turn'
            ? `${row.item.post.id}:${row.depth}`
            : row.kind,
      );
    assert.deepEqual(shape(asks, false), ['p-4:0', '2 earlier posts fold', 'p-2:0']);
    assert.deepEqual(shape(asks, true), [
      'p-4:0',
      '2 earlier posts show',
      'p-1:0',
      'p-2:0',
      'p-3:0',
    ]);
    assert.deepEqual(shape([...asks, answer], false), ['p-4:0', '3 earlier posts fold', 'p-5:0']);
    assert.equal(waitsForPerson(asks[1] as PostView, asks), true);
    assert.equal(waitsForPerson(asks[1] as PostView, [...asks, answer]), false);
    // A request for a move waits while the server says so, and an ask to an agent never waits for the person.
    const request = postView(result('p-6', { kind: 'request' } as never), 6);
    assert.equal(waitsForPerson({ ...request, waits: true }, asks), true);
    assert.equal(waitsForPerson({ ...request, waits: false }, asks), false);
    assert.equal(waitsForPerson(postView(result('p-7', { kind: 'ask' })), asks), false);
    assert.equal(beforeSummary(posts, 'p-4', 'p-2'), true);
    assert.equal(beforeSummary(posts, 'p-4', 'p-5'), false);
    assert.equal(beforeSummary(posts, null, 'p-2'), false);
    assert.equal(tone(posts[3]?.post ?? result('p-0')), 'quiet');
    assert.equal(
      act(result('p-4', { kind: 'summary' }), null, { called: (id) => id, author: null }),
      'summed up the thread',
    );
    assert.equal(repliesLabel([posts[3] as PostView]), '1 reply: 1 summary');
  });

  it('says on a fold how many messages it holds and who wrote them', () => {
    const called = (id: string): string =>
      ({ 'agent-1': 'Keel', 'agent-2': 'Basis', 'agent-3': 'Mar En', 'agent-4': 'Tessel' })[id] ??
      id;
    const from = (...authors: string[]): readonly PostView[] =>
      authors.map((author, index) => note(`p-${index + 2}`, { author: `agent-${author}` }));
    assert.equal(foldLabel(from('1', '1', '1'), called), '3 messages from Keel');
    assert.equal(foldLabel(from('2', '1', '2'), called), '3 messages from Basis and Keel');
    assert.equal(
      foldLabel(from('1', '2', '3'), called),
      '3 messages from Keel, Basis, and 1 other',
    );
    assert.equal(
      foldLabel(from('1', '2', '1', '3', '4', '2', '1'), called),
      '7 messages from Keel, Basis, and 2 others',
    );
    // Two authors that the page names alike, as the blind reruns of an older lab, count once.
    assert.equal(
      foldLabel(from('8', '9'), () => 'the blind rerun'),
      '2 messages from the blind rerun',
    );
  });

  it('names the control that shows every folded message of a thread and folds them again', () => {
    assert.equal(unfoldLabel(12, 0, false), 'Show the 12 folded messages');
    assert.equal(unfoldLabel(12, 0, true), 'Fold 12 messages again');
    assert.equal(unfoldLabel(2, 0, false), 'Show the 2 folded messages');
    // The same control opens every reply that a row folds, and its words say so.
    assert.equal(unfoldLabel(2, 3, false), 'Show the 2 folded messages and every reply');
    assert.equal(unfoldLabel(2, 3, true), 'Fold 2 messages and the replies again');
    assert.equal(unfoldLabel(0, 1, false), 'Show every reply');
    assert.equal(unfoldLabel(0, 1, true), 'Fold the replies again');
  });

  it('finds what a thread stands on', () => {
    const proposal = (id: string): Post => result(id, { kind: 'proposal' });
    const posts = [
      postView(result('p-1'), 1, 'checked'),
      postView(proposal('p-2'), 2, 'disputed'),
      postView(proposal('p-3'), 3, 'conceded'),
      postView(result('p-4', { kind: 'message' }), 4),
    ];
    assert.equal(headClaim(posts)?.post.id, 'p-2');
    assert.equal(headClaim([postView(result('p-1'), 1, 'conceded')])?.post.id, 'p-1');
    assert.equal(headClaim([]), null);
    // A ruled-out lead is not what a thread stands on.
    const lead = postView(result('p-5', { kind: 'ruled_out' }), 5, 'checked');
    assert.equal(headClaim([...posts, lead])?.post.id, 'p-2');
    assert.equal(headClaim([lead]), null);
  });

  it('gives a closed card a status that the summary’s counts support', () => {
    const status = (changes: Partial<ThreadSummary>): string => {
      const { label, edge, openAsks } = cardStatus(summary(changes));
      return `${label} / ${edge} / ${openAsks}`;
    };
    assert.deepEqual(
      [
        status({}),
        status({ not_checked: 2 }),
        status({ checked: 2 }),
        status({ checked: 1, not_checked: 2, open_asks: 1 }),
        status({ disputed: 1, checked: 3, open_asks: 2 }),
      ],
      [
        'No result yet / none / null',
        'Not checked / none / null',
        'Checked / good / null',
        '1 of 3 checked / good / Open ask',
        '1 disputed / bad / 2 open asks',
      ],
    );
    assert.deepEqual(
      [0, 1, 3].map((calls) => cardStatus(summary({ open_calls: calls })).openCalls),
      [null, 'Needs an agent', '3 calls need an agent'],
    );
  });
});

describe('needs', () => {
  const waiting = { state: 'waiting', detail: '', at: null } as const;
  const needs = [
    postView({ ...ask('p-1', 'agent-1', [], null), text: 'Permission needed: which seed?' }),
    postView({ ...ask('p-2', 'agent-2', [], 'question'), text: 'Which branch?' }),
    postView(ask('p-3', 'agent-3')),
  ];
  const ids = (items: readonly PostView[]): readonly string[] => items.map((item) => item.post.id);

  it('puts the permission requests of paused agents first, and keeps the rest in order', () => {
    const lab = labView({
      agents: [
        agentView('agent-1', { activity: waiting }),
        agentView('agent-2', { activity: waiting }),
      ],
    });
    assert.deepEqual(ids(orderNeeds(needs, lab)), ['p-2', 'p-1', 'p-3']);
    assert.deepEqual(
      needs.map((item) => pauses(item, lab)),
      [false, true, false],
    );
  });

  it('pauses nothing once the lab is out of time', () => {
    const lab = labView({
      out_of_time: true,
      agents: [agentView('agent-2', { activity: waiting })],
    });
    assert.deepEqual(ids(orderNeeds(needs, lab)), ['p-1', 'p-2', 'p-3']);
  });
});

describe('seen', () => {
  it('remembers the last post that the person saw in each thread', () => {
    const store = memoryStore();
    assert.equal(hasNew(summary(), readSeen(store, 'lab')), true);
    markSeen(store, 'lab', 't-1', 7);
    markSeen(store, 'lab', 't-1', 3);
    assert.deepEqual(readSeen(store, 'lab'), { 't-1': 7 });
    assert.equal(hasNew(summary(), readSeen(store, 'lab')), false);
    const fromPerson = summary({
      latest: {
        id: 'p-4',
        thread: 't-1',
        author: 'person',
        kind: 'message',
        text: 'Go on.',
        reply_to: null,
        seq: 9,
        at: '2026-11-06T14:10:00Z',
        by: null,
      },
    });
    assert.equal(hasNew(fromPerson, readSeen(store, 'lab')), false);
  });

  it('treats damaged storage as nothing seen', () => {
    const store = memoryStore();
    store.setItem('verifold-seen:lab', '{not json');
    assert.deepEqual(readSeen(store, 'lab'), {});
    store.setItem('verifold-seen:lab', '{"t-1": "7", "t-2": 4}');
    assert.deepEqual(readSeen(store, 'lab'), { 't-2': 4 });
  });

  it('remembers for each thread of a lab whether the person shows every message', () => {
    const store = memoryStore();
    assert.equal(readUnfolded(store, 'lab', 't-1'), false);
    markUnfolded(store, 'lab', 't-1', true);
    markUnfolded(store, 'lab', 't-4', true);
    markUnfolded(store, 'lab', 't-1', true);
    assert.equal(store.getItem('verifold-unfolded:lab'), '["t-4","t-1"]');
    assert.equal(readUnfolded(store, 'lab', 't-1'), true);
    // The choice is for one thread of one lab, and what the person saw is in another place.
    assert.equal(readUnfolded(store, 'lab', 't-2'), false);
    assert.equal(readUnfolded(store, 'other lab', 't-1'), false);
    assert.deepEqual(readSeen(store, 'lab'), {});
    markUnfolded(store, 'lab', 't-1', false);
    assert.equal(readUnfolded(store, 'lab', 't-1'), false);
    assert.equal(readUnfolded(store, 'lab', 't-4'), true);
  });

  it('treats a damaged choice as none, and the next choice replaces it', () => {
    const store = memoryStore();
    for (const damaged of ['{not json', '{"t-1": true}', '"t-1"']) {
      store.setItem('verifold-unfolded:lab', damaged);
      assert.equal(readUnfolded(store, 'lab', 't-1'), false);
    }
    markUnfolded(store, 'lab', 't-1', true);
    assert.equal(readUnfolded(store, 'lab', 't-1'), true);
  });
});

describe('setup', () => {
  it('starts with the seats that the server says a new lab starts with, and the desk last', () => {
    const picks = firstSeats(HARNESSES, CHOICES);
    assert.deepEqual(
      picks.map((pick) => [pick.harness, pick.count, pick.coordinator, pick.desk]),
      [
        ['claude-code', 1, true, false],
        ['codex', 0, false, false],
        ['claude-code', 1, false, true],
      ],
    );
    // The desk is one of the lab's agents, so the others have room for one fewer.
    assert.equal(agentCount(step(picks, 1, 30)), 20);
    assert.equal(step(picks, 1, 30)[1]?.count, 18);
    // The limit is for the whole lab: a second seat gets only the room that the first leaves.
    const both = [newSeat('claude-code', 15), newSeat('codex', 0)];
    assert.deepEqual(
      step(both, 1, 10).map((pick) => pick.count),
      [15, 5],
    );
    // Over the limit, a step down still works, and nothing goes below zero or grows.
    const over = [newSeat('claude-code', 18), newSeat('codex', 5)];
    assert.deepEqual(
      step(over, 1, -1).map((pick) => pick.count),
      [18, 4],
    );
    assert.deepEqual(
      step(over, 1, 1).map((pick) => pick.count),
      [18, 5],
    );
    assert.deepEqual(
      step(step(over, 1, -5), 1, -1).map((pick) => pick.count),
      [18, 0],
    );
    // Without a harness on this computer, the server sends no seat, and the setup has none and no desk.
    const none = firstSeats(HARNESSES, { ...CHOICES, agents: [] });
    assert.deepEqual(
      none.map((pick) => [pick.count, pick.desk]),
      [
        [0, false],
        [0, false],
      ],
    );
  });

  it('keeps the saved seats of each harness and the saved desk, with a typed model for one that is not listed', () => {
    const both = HARNESSES.map((option) => ({ ...option, available: true, offer: OFFER }));
    const work = { harness: 'codex', count: 2, model: null, effort: 'low', mode: null };
    const desk = {
      harness: 'codex',
      count: 1,
      model: 'opus',
      effort: 'high',
      mode: 'plan',
      role: 'front',
      desk: true,
    };
    const listed = { harness: 'claude-code', count: 1, model: 'fable', effort: null, mode: null };
    const kept = firstSeats(both, { ...CHOICES, agents: [work, listed, desk] });

    assert.deepEqual(kept.at(-1), {
      ...newSeat('codex'),
      model: 'opus',
      effort: 'high',
      mode: 'plan',
      role: 'front',
      desk: true,
    });
    // The harnesses keep their order, and the desk is no seat of the work.
    assert.deepEqual(
      kept.map((pick) => [pick.harness, pick.count, pick.model, pick.typed, pick.desk]),
      [
        ['claude-code', 1, 'fable', true, false],
        ['codex', 2, '', false, false],
        ['codex', 1, 'opus', false, true],
      ],
    );
    assert.deepEqual(startRequest('Q?', kept, true, null).agents.at(-1), {
      harness: 'codex',
      count: 1,
      model: 'opus',
      effort: 'high',
      mode: 'plan',
      role: 'front',
      desk: true,
    });
  });

  it('gives a grant only to a lab with a coordinator, more than no seat, and a kind', () => {
    const kinds = CHOICES.spare_seats.choices;
    const led = firstSeats(HARNESSES, CHOICES);
    const plain = led.map((seat) => ({ ...seat, coordinator: false }));

    assert.deepEqual(chosenGrant(led, 2, kinds), { seats: 2, choices: kinds });
    assert.equal(chosenGrant(led, 0, kinds), null);
    assert.equal(chosenGrant(plain, 3, kinds), null);
    assert.equal(chosenGrant(led, 3, []), null);
    assert.deepEqual(
      startRequest('Q?', led, true, 120, NO_BUDGET, chosenGrant(led, 2, kinds)).spare_seats,
      {
        seats: 2,
        choices: kinds,
      },
    );
    assert.equal('spare_seats' in startRequest('Q?', led, true, 120), false);
    // A save without a grant says that the person grants no seat.
    assert.deepEqual(setupChoices(plain, true, 120).spare_seats, { seats: 0, choices: [] });
    assert.equal(kindsLine(kinds, HARNESSES), 'Claude Code');
    assert.equal(
      kindsLine(
        [
          ...kinds,
          { harness: 'codex', model: 'mini', effort: 'low', mode: null },
          { harness: 'gone', model: null, effort: null, mode: 'plan' },
        ],
        HARNESSES,
      ),
      'Claude Code, Codex (mini, low effort), or gone (plan mode)',
    );
  });

  it('says in one line under the box what starts, where, what the coordinator can add, and when it stops', () => {
    const both = HARNESSES.map((option) => ({ ...option, available: true, offer: OFFER }));
    const picks = firstSeats(both, CHOICES);
    const plan = {
      seats: picks,
      harnesses: both,
      folder: '~/proj',
      grant: chosenGrant(picks, 3, CHOICES.spare_seats.choices),
      autoMode: true,
      minutes: 120 as number | null,
      budget: NO_BUDGET,
    };
    const two = [
      { ...newSeat('claude-code', 2), model: 'opus', coordinator: false },
      { ...newSeat('codex'), coordinator: true },
    ];

    assert.equal(
      startLine(plan),
      'Claude Code starts in ~/proj and can add up to 3 more agents. The lab stops after 2 hours.',
    );
    assert.equal(
      startLine({ ...plan, grant: { seats: 1, choices: [] }, minutes: 90 }),
      'Claude Code starts in ~/proj and can add up to 1 more agent. The lab stops after 1 hour 30 minutes.',
    );
    assert.equal(
      startLine({
        ...plan,
        seats: two,
        minutes: null,
        budget: { tokens: 5_000_000, dollars: 20 },
        autoMode: false,
      }),
      '2 Claude Code (Opus) agents and Codex start in ~/proj. The coordinator can add up to 3 more agents. ' +
        'The lab stops at 5M tokens or at $20.00. The agents keep your usual mode and wait for your answer.',
    );
    assert.equal(
      startLine({ ...plan, grant: null, minutes: null }),
      'Claude Code starts in ~/proj. The lab has no time limit.',
    );
    assert.equal(
      startLine({ ...plan, minutes: 1, budget: { tokens: null, dollars: 3 } }),
      'Claude Code starts in ~/proj and can add up to 3 more agents. The lab stops after 1 minute or at $3.00.',
    );
    assert.equal(
      startLine({ ...plan, seats: picks.filter((seat) => seat.desk) }),
      'No agent starts. Change the choices to add one.',
    );
    assert.equal(
      startLine({
        ...plan,
        harnesses: HARNESSES.map((option) => ({ ...option, available: false })),
      }),
      'This computer has no Claude Code or Codex. Install one, then load this page again.',
    );
    assert.deepEqual([30, 60, 125].map(spelled), ['30 minutes', '1 hour', '2 hours 5 minutes']);
  });

  it('says when a question is too long for a lab, counted as the server counts it', () => {
    assert.equal(tooLong(` ${'a'.repeat(4000)} `), null);
    // An emoji is one character for the server, and two units for JavaScript.
    assert.equal(tooLong('😀'.repeat(4000)), null);
    assert.equal(
      tooLong('a'.repeat(4321)),
      'A lab’s question can have at most 4,000 characters. This one has 4,321.',
    );
  });

  it('keeps one desk after the other seats, and a seat that becomes the desk takes the place of the old one', () => {
    const desk = { ...newSeat('claude-code'), desk: true };
    const seats = [newSeat('claude-code', 2), newSeat('codex', 1), desk];
    const moved = changeSeat(seats, 0, { ...newSeat('claude-code', 2), model: 'opus', desk: true });
    const alone = changeSeat(seats, 1, { ...newSeat('codex', 1), coordinator: true, desk: true });
    const changed = changeSeat(seats, 2, { ...desk, model: 'opus', role: 'front' });

    // The seat gives one of its agents to the desk, and the desk that was filled in goes.
    assert.deepEqual(
      moved.map((seat) => [seat.harness, seat.count, seat.model, seat.desk]),
      [
        ['claude-code', 1, '', false],
        ['codex', 1, '', false],
        ['claude-code', 1, 'opus', true],
      ],
    );
    // A seat of one agent keeps its row with none, and the desk holds no other seat.
    assert.deepEqual(
      alone.map((seat) => [seat.harness, seat.count, seat.desk, seat.coordinator]),
      [
        ['claude-code', 2, false, false],
        ['codex', 0, false, false],
        ['codex', 1, true, false],
      ],
    );
    assert.deepEqual(changed.at(-1), { ...desk, model: 'opus', role: 'front' });
    assert.equal(changed.length, 3);
    // Any other change is as `withSeat` makes it.
    assert.deepEqual(
      changeSeat(seats, 1, newSeat('codex', 3)),
      withSeat(seats, 1, newSeat('codex', 3)),
    );
    // A new seat of the desk's harness comes before the desk.
    assert.deepEqual(
      addSeat(seats, 'claude-code').map((seat) => [seat.harness, seat.desk]),
      [
        ['claude-code', false],
        ['claude-code', false],
        ['codex', false],
        ['claude-code', true],
      ],
    );
    assert.equal(workCount(seats), 3);
  });

  it('sends only the choices that the person made', () => {
    const picks = [
      { ...newSeat('claude-code', 3), model: ' opus ', mode: 'plan' },
      { ...newSeat('codex', 0), effort: 'low' },
    ];
    assert.deepEqual(startRequest(' Is it faster? ', picks, false, 30), {
      question: 'Is it faster?',
      agents: [{ harness: 'claude-code', count: 3, model: 'opus', mode: 'plan' }],
      auto_mode: false,
      minutes: 30,
    });
    assert.equal('minutes' in startRequest('Q?', picks, true, null), false);
    assert.deepEqual(['Claude Code', 'Codex'].map(initials), ['CC', 'CX']);
  });

  it('gives a harness several seats, each with its own model and facts', () => {
    const seats = addSeat([newSeat('claude-code'), newSeat('codex')], 'claude-code');
    assert.deepEqual(
      seats.map((seat) => seat.harness),
      ['claude-code', 'claude-code', 'codex'],
    );
    const driver = {
      ...newSeat('claude-code'),
      model: 'opus',
      role: ' driver ',
      family: 'anthropic',
    };
    const called = { ...newSeat('claude-code'), model: 'fable', typed: true, onCall: true };
    assert.deepEqual(startRequest('Q?', [driver, called, newSeat('codex', 2)], true, null).agents, [
      { harness: 'claude-code', count: 1, model: 'opus', role: 'driver', family: 'anthropic' },
      { harness: 'claude-code', count: 1, model: 'fable', on_call: true },
      { harness: 'codex', count: 2 },
    ]);
    assert.deepEqual(
      removeSeat(seats, 1).map((seat) => seat.harness),
      ['claude-code', 'codex'],
    );
    // A full lab still gets the seat, with no agent in it.
    assert.equal(addSeat([newSeat('codex', 20)], 'codex')[1]?.count, 0);
  });

  it('keeps one coordinator, in a seat of one agent', () => {
    const seats = [
      { ...newSeat('claude-code', 3), coordinator: true },
      newSeat('codex', 2),
      newSeat('codex', 0),
    ];
    const moved = withSeat(seats, 1, { ...newSeat('codex', 2), coordinator: true });
    assert.deepEqual(
      moved.map((seat) => [seat.coordinator, seat.count]),
      [
        [false, 3],
        [true, 1],
        [false, 0],
      ],
    );
    assert.equal(step(moved, 1, 1)[1]?.count, 1);
    assert.deepEqual(seatChoice(moved[1] ?? newSeat('codex')), {
      harness: 'codex',
      count: 1,
      coordinator: true,
    });
    // Any other change leaves the other seats as they are.
    assert.deepEqual(
      withSeat(moved, 0, { ...newSeat('claude-code', 3), role: 'driver' })[1],
      moved[1],
    );
    // An empty seat that becomes the coordinator's takes one agent only while the lab has room.
    const empty = { ...newSeat('codex', 0), coordinator: true };
    assert.equal(
      withSeat([newSeat('claude-code', 19), newSeat('codex', 0)], 1, empty)[1]?.count,
      1,
    );
    assert.equal(
      withSeat([newSeat('claude-code', 20), newSeat('codex', 0)], 1, empty)[1]?.count,
      0,
    );
  });

  it('asks for the ID of a typed model, and says when every seat is on call', () => {
    const typed = { ...newSeat('claude-code'), typed: true };
    assert.deepEqual(
      [typed, { ...typed, model: ' ' }, { ...typed, model: 'fable' }, { ...typed, count: 0 }].map(
        needsModel,
      ),
      [true, true, false, false],
    );
    const called = { ...newSeat('codex'), onCall: true };
    assert.equal(allOnCall([called, { ...called, harness: 'claude-code' }]), true);
    assert.equal(allOnCall([called, newSeat('claude-code')]), false);
    // A seat with no agent starts nothing, so it does not count.
    assert.equal(allOnCall([called, newSeat('claude-code', 0)]), true);
    assert.equal(allOnCall([newSeat('claude-code', 0)]), false);
    // The desk waits for the person, so it does not count either.
    assert.equal(allOnCall([called, { ...newSeat('claude-code'), desk: true }]), true);
    assert.equal(allOnCall([{ ...newSeat('claude-code'), desk: true }]), false);
  });

  it('names the one model family of a lab whose seats are all of it', () => {
    const claude = newSeat('claude-code');
    assert.equal(oneFamily([claude, { ...claude, onCall: true }], HARNESSES), 'anthropic');
    assert.equal(oneFamily([claude, newSeat('codex')], HARNESSES), null);
    // A seat with no agent starts nothing, and a lab of on-call seats is still of their family.
    assert.equal(oneFamily([claude, newSeat('codex', 0)], HARNESSES), 'anthropic');
    assert.equal(oneFamily([{ ...newSeat('codex'), onCall: true }], HARNESSES), 'openai');
    // A family that the person states is the seat's, whatever its capitals and spaces.
    assert.equal(
      oneFamily([claude, { ...newSeat('codex'), family: ' Anthropic ' }], HARNESSES),
      'anthropic',
    );
    assert.equal(
      oneFamily([{ ...claude, family: 'google' }, newSeat('claude-code')], HARNESSES),
      null,
    );
    assert.equal(oneFamily([newSeat('claude-code', 0)], HARNESSES), null);
    // The desk checks nothing, so a desk of another family makes no independent check.
    assert.equal(oneFamily([claude, { ...newSeat('codex'), desk: true }], HARNESSES), 'anthropic');
    assert.equal(oneFamily([newSeat('unknown-harness')], HARNESSES), null);
  });

  it('lets the person type a model that the harness does not list', () => {
    const typed = withModel({ ...newSeat('claude-code'), effort: 'low' }, OFFER, OTHER_MODEL);
    assert.deepEqual([typed.typed, typed.model, typed.effort], [true, '', '']);
    assert.equal(withModel({ ...typed, model: 'fable' }, OFFER, 'opus').typed, false);
    assert.equal(modelSummary({ ...typed, model: 'fable' }, OFFER), 'fable');
    // The harness said nothing about the effort levels of a model that it does not list.
    assert.deepEqual(effortsOf(OFFER, 'fable').values, []);
  });

  it('names the choices with the names that the harness offered', () => {
    const pick = newSeat('claude-code');
    assert.equal(
      modelSummary({ ...pick, role: 'driver', coordinator: true, onCall: true }, OFFER),
      'Opus, High effort (your default) · driver, coordinator, on call',
    );
    assert.equal(modelSummary(pick, OFFER), 'Opus, High effort (your default)');
    // A family that is not the harness's own shows on the closed line, whatever its capitals.
    assert.equal(
      modelSummary({ ...pick, family: ' Other ', role: 'driver' }, OFFER, 'anthropic'),
      'Opus, High effort (your default) · Other family, driver',
    );
    assert.equal(
      modelSummary({ ...pick, family: 'Anthropic' }, OFFER, 'anthropic'),
      'Opus, High effort (your default)',
    );
    assert.equal(
      modelSummary({ ...pick, model: 'default' }, OFFER),
      'Default (recommended), default effort',
    );
    assert.equal(modelSummary({ ...pick, model: 'haiku' }, OFFER), 'Haiku');
    assert.equal(modelSummary({ ...pick, effort: 'low' }, OFFER), 'Opus, Low effort');
    assert.equal(
      modelSummary({ ...pick, mode: 'plan' }, OFFER),
      'Opus, High effort (your default), Plan mode',
    );
    assert.equal(modelSummary(pick, null), 'Your default model and effort');
    assert.equal(modelSummary({ ...pick, effort: 'low' }, null), 'Your default model, low effort');
    assert.equal(modelSummary({ ...pick, model: 'gpt-x' }, null), 'gpt-x, default effort');
  });

  it("puts the person's own setting first in each menu, and sends nothing for it", () => {
    assert.deepEqual(menuEntries(OFFER.models, OFFER.model), [
      { value: '', label: 'Opus (your default)' },
      { value: 'default', label: 'Default (recommended)' },
      { value: 'haiku', label: 'Haiku' },
      { value: 'sonnet', label: 'Sonnet' },
    ]);
    assert.deepEqual(menuEntries(OFFER.efforts, null)[0], { value: '', label: 'Your default' });
    assert.deepEqual(menuEntries([], 'opus'), []);
    assert.deepEqual(
      modeEntries(OFFER).map((entry) => entry.label),
      ['Your auto mode answer', 'Manual (your default)', 'Plan', 'Auto'],
    );
    assert.deepEqual(modeEntries({ ...OFFER, modes: [] }), []);
  });

  it('offers the effort levels of the chosen model, and drops a level that the model lacks', () => {
    const pick = { ...newSeat('claude-code'), effort: 'low' };
    assert.deepEqual(effortsOf(OFFER, ''), { values: OFFER.efforts, current: 'high' });
    assert.deepEqual(effortsOf(OFFER, 'default').current, null);
    assert.deepEqual(effortsOf(OFFER, 'haiku').values, []);
    assert.deepEqual(effortsOf(OFFER, 'sonnet').values, []);
    assert.equal(withModel(pick, OFFER, 'default').effort, 'low');
    assert.deepEqual(withModel(pick, OFFER, 'haiku'), { ...pick, model: 'haiku', effort: '' });
  });
});

describe('time', () => {
  const now = new Date('2026-11-06T14:26:00Z');

  it('says how long the lab has run and when it ends', () => {
    assert.equal(clockLine(labView(), now), 'Running, 26 min');
    assert.equal(clockLine(labView({ out_of_time: true }), now), 'Out of time');
    assert.equal(clockLine(labView({ ends_at: '2026-11-06T15:00:00Z' }), now), '26 min of 1 h');
    assert.equal(endLine(labView(), now), 'No time limit.');
    assert.match(endLine(labView({ ends_at: '2026-11-06T14:38:00Z' }), now), /, in 12 min\.$/);
  });

  it('adds more time to what is left, up to a week', () => {
    assert.equal(moreTime(labView({ ends_at: '2026-11-06T14:38:00Z' }), 30, now), 42);
    assert.equal(
      moreTime(labView({ ends_at: '2026-11-06T14:00:00Z', out_of_time: true }), 30, now),
      30,
    );
    assert.equal(moreTime(labView({ ends_at: '2026-11-20T14:00:00Z' }), 60, now), MAX_MINUTES);
  });
});

describe('an answer to an ask', () => {
  it('names a pressed choice as its choice, and sends typed words as words only', () => {
    const asked = ask('p-1', 'agent-1', ['Yes', 'No']);
    assert.deepEqual(personAnswer(asked, 'Yes', ' but not on prod '), {
      kind: 'answer',
      thread: 't-2',
      reply_to: 'p-1',
      text: 'Yes',
      body: 'but not on prod',
      choice: 'Yes',
    });
    assert.deepEqual(personAnswer(asked, null, 'Yes\n\nbut wait, not on prod'), {
      kind: 'answer',
      thread: 't-2',
      reply_to: 'p-1',
      text: 'Yes',
      body: 'but wait, not on prod',
    });
  });

  it('finds the long runs of blank lines in a text and keeps the rest as it is', () => {
    assert.deepEqual(gaps('a\n\n\nb'), ['a\n\n\nb']);
    assert.deepEqual(gaps(`a\n${'  \n'.repeat(5)}b\n`), ['a', 5, 'b\n']);
    assert.deepEqual(gaps(`${'\n'.repeat(6)}tail`), [6, 'tail']);
    assert.deepEqual(gaps(''), ['']);
  });

  it('gives each choice a key of its own, also when two have one name', () => {
    const groups = choiceGroups(['Same', 'Same'], null);
    assert.deepEqual(
      groups[0]?.options.map((option) => option.key),
      ['0:Same', '1:Same'],
    );
    assert.deepEqual(choiceGroups([], null), []);
  });
});

describe('settings', () => {
  it('reads a setting by its key with dots, and finds nothing where a file has nothing', () => {
    const values = { jobs: { at_exit: 'keep' }, harnesses: ['odd'] };
    assert.equal(valueAt(values, 'jobs.at_exit'), 'keep');
    assert.equal(valueAt(values, 'jobs.at_time_limit'), undefined);
    assert.equal(valueAt(values, 'harnesses.0'), undefined);
    assert.equal(valueAt({}, 'jobs.at_exit'), undefined);
    assert.equal(labelOf(AT_EXIT, 'keep'), 'Keep them');
    assert.equal(valueAt({ reviewers: { seats: 2 } }, 'reviewers.seats'), 2);
    // The reviewer seats are a whole number from 0 to 20, or an empty field for no number.
    assert.deepEqual(
      ['', ' 0 ', '3', '20', '21', '-1', '1.5', 'two'].map((text) => seatsValue(text)),
      [null, 0, 3, 20, undefined, undefined, undefined, undefined],
    );
    // The reveal time of votes and the lease of a rerun are whole minutes from 0 to one day.
    assert.deepEqual(
      ['', '0', '10', '1440', '1441', '2.5'].map((text) => numberValue(text, MAX_BOARD_MINUTES)),
      [null, 0, 10, 1440, undefined, undefined],
    );
    assert.deepEqual([0, 1, 10].map(minutesWords), ['0 minutes', '1 minute', '10 minutes']);
    assert.deepEqual(parseRoute('#/settings'), { page: 'settings' });
    assert.deepEqual(parseRoute('#/norms'), { page: 'norms' });
    assert.equal(href({ page: 'norms' }), '#/norms');
    assert.equal(href({ page: 'settings' }), '#/settings');
  });

  it('says what a stop does to the processes that agents left running', () => {
    const settings = labView().settings;
    assert.match(stopLine(settings), /pause until you give the lab more time/);
    assert.match(
      stopLine({ ...settings, jobs: { ...settings.jobs, at_time_limit: 'stop' } }),
      /stop too/,
    );
    assert.match(
      stopLine({ ...settings, jobs: { ...settings.jobs, at_time_limit: 'finish' } }),
      /continue until they end/,
    );
  });
});

describe('choices for new labs', () => {
  const saved: SetupDefaults = {
    agents: [
      { harness: 'claude-code', count: 2, model: 'opus', effort: null, mode: 'plan' },
      { harness: 'codex', count: 3, model: null, effort: 'low', mode: null },
    ],
    spare_seats: null,
    auto_mode: false,
    minutes: 45,
    budget_tokens: null,
    budget_dollars: null,
    findings_record: true,
  };
  const start = (agents: StartChoices['agents']): StartChoices => ({ ...CHOICES, agents });

  it('start the setup, with nothing for a harness that this computer lacks', () => {
    const desk = {
      harness: 'claude-code',
      count: 1,
      model: null,
      effort: null,
      mode: null,
      desk: true,
    };
    assert.deepEqual(firstSeats(HARNESSES, start([...(saved.agents ?? []), desk])), [
      { ...newSeat('claude-code', 2), model: 'opus', mode: 'plan' },
      { ...newSeat('codex', 3), effort: 'low' },
      { ...newSeat('claude-code'), desk: true },
    ]);
  });

  it('read as words on the settings page, with the grant of the coordinator', () => {
    const both = HARNESSES.map((option) => ({ ...option, available: true, offer: OFFER }));
    const seats: SetupDefaults = {
      ...DEFAULTS,
      agents: [
        {
          harness: 'claude-code',
          count: 1,
          model: 'opus',
          effort: null,
          mode: null,
          role: 'driver',
        },
        {
          harness: 'claude-code',
          count: 1,
          model: 'fable',
          effort: null,
          mode: null,
          role: 'direction creator',
          family: 'anthropic',
          on_call: true,
          coordinator: true,
        },
      ],
      minutes: null,
    };
    const grant = {
      seats: 2,
      choices: [{ harness: 'codex', model: null, effort: null, mode: null }],
    };
    // Without a saved desk, the setup fills one in, and the words say so.
    assert.equal(
      defaultsLine(seats, both),
      'Claude Code: 1 agent (opus, role: driver); Claude Code: 1 agent (fable, anthropic family, role: direction creator, coordinator, on call); a desk. Auto mode. No time limit.',
    );
    assert.equal(
      defaultsLine({ ...seats, spare_seats: grant }, both),
      'Claude Code: 1 agent (opus, role: driver); Claude Code: 1 agent (fable, anthropic family, role: direction creator, coordinator, on call); a desk; the coordinator may add 2 agents by itself. Auto mode. No time limit.',
    );
    assert.equal(
      defaultsLine({ ...DEFAULTS, budget_tokens: 5_000_000, budget_dollars: 20 }, HARNESSES),
      'One agent of the first harness that this computer has, as the coordinator, and a desk; the coordinator may add 3 agents by itself. Auto mode. Time limit: 2 h. Budget: 5M tokens and $20.00.',
    );
    assert.equal(
      defaultsLine(saved, HARNESSES),
      'Claude Code: 2 agents (opus, plan mode); Codex: 3 agents (low effort); a desk. No auto mode. Time limit: 45 min.',
    );
    assert.equal(
      defaultsLine(
        { ...DEFAULTS, spare_seats: { seats: 0, choices: [] }, findings_record: false },
        HARNESSES,
      ),
      'One agent of the first harness that this computer has, as the coordinator, and a desk. Auto mode. Time limit: 2 h. No record of findings.',
    );
  });

  it('come from the setup as the person left it', () => {
    const picks = firstSeats(HARNESSES, start(saved.agents ?? []));
    assert.deepEqual(setupChoices(picks, false, 45), {
      agents: [
        { harness: 'claude-code', count: 2, model: 'opus', mode: 'plan' },
        { harness: 'codex', count: 3, effort: 'low' },
      ],
      spare_seats: { seats: 0, choices: [] },
      auto_mode: false,
      minutes: 45,
      budget_tokens: null,
      budget_dollars: null,
      findings_record: true,
    });
    // The setup keeps the saved choice of the record of findings, which it does not show.
    assert.equal(setupChoices(picks, false, 45, undefined, false).findings_record, false);
    assert.deepEqual(
      setupChoices(picks, false, 45, { tokens: 5_000_000, dollars: 20 }).budget_dollars,
      20,
    );
  });

  it('keep a saved value in its menu when the harness no longer offers it', () => {
    assert.deepEqual(menuEntries(OFFER.models, OFFER.model, 'gone').at(-1), {
      value: 'gone',
      label: 'gone',
    });
    assert.equal(menuEntries(OFFER.models, OFFER.model, 'haiku').length, 4);
    assert.deepEqual(menuEntries([], null, 'high'), [
      { value: '', label: 'Your default' },
      { value: 'high', label: 'high' },
    ]);
    assert.deepEqual(modeEntries({ ...OFFER, modes: [] }, 'yolo'), [
      { value: '', label: 'Your auto mode answer' },
      { value: 'yolo', label: 'yolo' },
    ]);
  });
});

describe('crossings', () => {
  const agents = [agentView('agent-1'), agentView('agent-2'), agentView('agent-3')];
  const link = (thread: string, count: number, ...ids: string[]) => ({
    thread,
    agents: ids,
    count,
  });
  const threads = [
    summary({ thread: { id: 't-2', title: 'Baseline', opened_by: 'agent-1' } }),
    summary({ thread: { id: 't-3', title: 'Curves', opened_by: 'agent-2' } }),
    summary({ thread: { id: 't-4', title: 'Reading', opened_by: 'agent-3' } }),
  ];

  it('names the first linked threads with their agents, and leaves out a thread that the page lacks', () => {
    const links = [
      link('t-9', 4, 'agent-1'),
      link('t-4', 3, 'agent-3', 'agent-2'),
      link('t-3', 2, 'agent-2'),
      link('t-2', 1, 'agent-2'),
    ];
    assert.deepEqual(crossLines(links, threads, agents), [
      { thread: 't-4', title: 'Reading', agents: 'Agent 3, Agent 2' },
      { thread: 't-3', title: 'Curves', agents: 'Agent 2' },
    ]);
  });

  it('counts the posts that build on another agent’s work, and says nothing when there are none', () => {
    assert.equal(crossedLine(threads), null);
    assert.equal(
      crossedLine([summary({ crossed: 1 })]),
      'One post builds on another agent’s work in another thread.',
    );
    assert.equal(
      crossedLine([summary({ crossed: 4 }), summary({ crossed: 2 })]),
      '6 posts build on another agent’s work in another thread.',
    );
  });
});

describe('the question', () => {
  const version = { question: 'Faster?', at: '2026-11-06T14:00:00Z', note: '', post: null };

  it('says how often the person revised it, and nothing while they did not', () => {
    assert.equal(revisedLine([]), null);
    assert.equal(revisedLine([version]), null);
    assert.equal(revisedLine([version, version]), 'Revised 1 time.');
    assert.equal(revisedLine([version, version, version]), 'Revised 2 times.');
  });

  it('takes a new text as a revision, and not an empty text or the question as it is', () => {
    assert.equal(isRevision('Faster?', 'Faster on ARM?'), true);
    assert.equal(isRevision('Faster?', ' Faster? '), false);
    assert.equal(isRevision('Faster?', '  '), false);
  });
});

describe('side threads', () => {
  const agents = [agentView('agent-1'), agentView('agent-2'), agentView('agent-3')];
  const work = summary({ thread: { id: 't-2', title: 'Baseline', opened_by: 'agent-1' } });
  const pair = summary({
    thread: { id: 't-5', title: 'Who owns the account?', opened_by: 'agent-2' },
    members: ['agent-2', 'agent-1'],
    posts: 1,
  });
  const three = summary({
    thread: { id: 't-6', title: 'Scoreboard', opened_by: 'agent-1' },
    members: ['agent-1', 'agent-3', 'agent-9'],
    posts: 4,
    disputed: 1,
    not_checked: 2,
    checked: 3,
    open_asks: 2,
    open_calls: 1,
  });

  it('are the threads that have members', () => {
    assert.deepEqual([work, pair, three].map(isSide), [false, true, true]);
  });

  it('read as one line each, in the order given: who talks, the title, and the count', () => {
    assert.deepEqual(sideLines([three, work, pair], agents), [
      // An agent that the lab does not list keeps its ID.
      {
        id: 't-6',
        who: 'Agent 1, Agent 3, and agent-9',
        title: 'Scoreboard',
        count: '4 posts',
        // The same marks that a card has, and none for what the thread does not have.
        marks: ['1 disputed', '2 not checked', '2 open asks', 'Needs an agent'],
      },
      {
        id: 't-5',
        who: 'Agent 2 and Agent 1',
        title: 'Who owns the account?',
        count: '1 post',
        marks: [],
      },
    ]);
  });

  it('have a heading that counts them, and a line that says who they are between', () => {
    assert.equal(sideHeading([pair]), '1 side thread between two agents.');
    assert.equal(sideHeading([pair, three, pair]), '3 side threads between two or three agents.');
    const five = { ...three, members: ['agent-1', 'agent-2', 'agent-3', 'agent-4', 'agent-5'] };
    assert.equal(sideHeading([three]), '1 side thread between three agents.');
    assert.equal(sideHeading([pair, five]), '2 side threads between two to 5 agents.');
    assert.equal(
      betweenLine(pair.members, agents),
      'A side thread between Agent 2 and Agent 1. Every agent and you can read it.',
    );
  });

  it('say that a reply reaches the members, and that it does not open a lab that is done', () => {
    assert.equal(sideReplyHint(false), 'The members of this side thread get your reply.');
    assert.equal(
      sideReplyHint(true),
      'The members of this side thread get your reply. It does not open the lab again. For that, post in another thread.',
    );
  });
});

describe('the hint under the box of a thread for the whole lab', () => {
  const named = (id: string, name: string, changes: Partial<AgentView> = {}): AgentView =>
    agentView(id, { agent: { ...agentView(id).agent, name }, ...changes });
  const agents = [
    named('agent-1', 'Courtline'),
    named('agent-2', 'Meridian'),
    named('agent-3', 'Tessel'),
  ];

  it('names the agents on the thread that see the person’s comment', () => {
    assert.equal(commentHint(['agent-1'], agents, 'open'), 'Courtline sees it.');
    assert.equal(
      commentHint(['agent-1', 'agent-2'], agents, 'open'),
      'Courtline and Meridian see it.',
    );
    assert.equal(
      commentHint(['agent-1', 'agent-2', 'agent-3'], agents, 'open'),
      'Courtline, Meridian, and Tessel see it.',
    );
  });

  it('says that every agent sees a comment in a thread with nobody on it, but an agent on call', () => {
    assert.equal(
      commentHint([], agents, 'open'),
      'Nobody works on this thread or watches it, so every agent sees it.',
    );
    const onCall = [...agents.slice(0, 2), named('agent-3', 'Tessel', { on_call: true })];
    assert.equal(
      commentHint([], onCall, 'open'),
      'Nobody works on this thread or watches it, so every agent that is not on call sees it.',
    );
    // An agent on call that left the lab misses nothing.
    const left = { at: '2026-11-06T14:00:00Z', by: 'agent-3', reason: '' };
    const gone = [...agents.slice(0, 2), named('agent-3', 'Tessel', { on_call: true, left })];
    assert.equal(
      commentHint([], gone, 'open'),
      'Nobody works on this thread or watches it, so every agent sees it.',
    );
  });

  it('says that a comment ends a close and opens a closed lab again', () => {
    assert.equal(
      commentHint(['agent-1'], agents, 'closing'),
      'Courtline sees it. It ends the close, and the lab goes on.',
    );
    assert.equal(
      commentHint(['agent-1'], agents, 'closed'),
      'Courtline sees it. It opens the lab again.',
    );
  });

  it('says when the agents get a post while they stop for the lab’s time or a limit', () => {
    assert.equal(later({}), '');
    assert.equal(later({ out_of_time: false, limit: null }), '');
    assert.equal(
      later({ out_of_time: true }),
      ' The lab is out of time: the agents get the post when the lab has time again.',
    );
    assert.equal(
      later({ out_of_time: false, limit: 'tokens' }),
      ' The lab reached a limit: the agents get the post when you raise it.',
    );
  });
});

describe('an agent’s identity', () => {
  const maren = agentView('agent-1', {
    agent: { ...agentView('agent-1').agent, name: 'Maren' },
    seat: 'Claude Code · Opus 5.5',
    chosen_name: 'Maren',
    picture: { shape: 'hex', color: '#f08c3a', symbol: 'orbit' },
    about: 'I keep the question in view.',
  });
  const plain = agentView('agent-2', {
    agent: { ...agentView('agent-2').agent, name: 'Codex · gpt-6.1-sol 2' },
    seat: 'Codex · gpt-6.1-sol 2',
  });

  it('shows the seat beside a name only when the agent chose a name', () => {
    assert.equal(seatBeside(maren), 'Claude Code · Opus 5.5');
    assert.equal(seatBeside(plain), null);
  });

  it('draws the chosen picture, or else the number of the agent’s ID, and marks on call, left, and the two dots', () => {
    assert.deepEqual(pictureLook(maren), {
      picture: { shape: 'hex', color: '#f08c3a', symbol: 'orbit' },
      number: 1,
      hollow: false,
      gone: false,
      dot: null,
    });
    // An agent that chose nothing has the number of its ID, which no other agent of the lab has.
    assert.deepEqual([pictureLook(plain).picture, pictureLook(plain).number], [null, 2]);
    assert.deepEqual(
      ['agent-1', 'agent-3', 'agent-12', 'checker-7', 'ada', ''].map((id) => seatNumber(id)),
      [1, 3, 12, 7, 1, 1],
    );
    // The seat's label and a chosen name do not decide the number: three such agents show three numbers.
    const labels = ['Claude Code · Sonnet 5.5', 'Codex · 6 Astra', 'Claude Code · haiku 2'];
    const three = labels.map((seat, index) =>
      agentView(`agent-${index + 1}`, { seat, chosen_name: index === 1 ? 'Sieve Scout' : '' }),
    );
    assert.deepEqual(
      three.map((view) => pictureLook(view).number),
      [1, 2, 3],
    );
    assert.equal(pictureLook({ ...maren, on_call: true }).hollow, true);
    const left = { at: '2026-11-06T14:00:00Z', by: 'person', reason: '' };
    assert.equal(pictureLook({ ...maren, left, need: 'left' }).gone, true);
    // The green dot comes from the live turn, and no status alone gives it.
    assert.deepEqual(
      (['approval', 'answer', 'working', 'waiting', 'idle', 'stopped', 'left'] as const).map(
        (need) => pictureLook({ ...maren, need }).dot,
      ),
      ['wait', 'wait', null, null, null, null, null],
    );
    assert.equal(pictureLook({ ...maren, need: 'working', in_turn: true }).dot, 'live');
    // An agent whose turn waits for the person's approval keeps the yellow dot, which comes first.
    assert.equal(pictureLook({ ...maren, need: 'approval', in_turn: true }).dot, 'wait');
  });

  it('shows the name and the picture that Verifold gave until the agent chooses its own', () => {
    const given = { shape: 'circle', color: '#3d9be9', symbol: 'dots' } as const;
    const birch = agentView('agent-2', {
      agent: {
        ...agentView('agent-2').agent,
        name: 'Birch',
        given_name: 'Birch',
        given_picture: given,
      },
      seat: 'Codex · gpt-6.1-sol 2',
    });
    assert.deepEqual(pictureLook(birch).picture, given);
    assert.equal(seatBeside(birch), 'Codex · gpt-6.1-sol 2');
    assert.equal(ownName([birch], 'agent-2'), 'Birch');
    assert.equal(givenLine(birch), 'Verifold gave this name and picture when the agent joined.');
    // Nothing that Verifold gave can be taken back.
    assert.deepEqual(takeBacks(birch), []);
    // What the agent chose shows in place of what Verifold gave, and the line names only what still shows.
    const own = { shape: 'hex', color: '#f08c3a', symbol: 'orbit' } as const;
    const pictured = { ...birch, picture: own };
    assert.deepEqual(pictureLook(pictured).picture, own);
    assert.equal(givenLine(pictured), 'Verifold gave this name when the agent joined.');
    const renamed = { ...birch, chosen_name: 'Tessel', agent: { ...birch.agent, name: 'Tessel' } };
    assert.equal(givenLine(renamed), 'Verifold gave this picture when the agent joined.');
    assert.equal(givenLine({ ...renamed, picture: own }), null);
    // An agent of a lab from before given names has neither, and shows the number of its ID.
    assert.equal(givenLine(plain), null);
    assert.deepEqual([pictureLook(plain).picture, pictureLook(plain).number], [null, 2]);
  });

  it('puts the seat marks in one order, before the given role with who gave it and the agent’s own role', () => {
    const all = { ...maren, on_call: true, reviewer: true, coordinator: true };
    assert.deepEqual(seatMarks(all), ['Coordinator', 'Reviewer seat', 'On call']);
    assert.deepEqual(seatMarks(maren), []);
    assert.deepEqual(
      roles({ ...maren, given_role: 'Direction creator', given_by: 'person', role: 'Builder' }),
      ['Direction creator (given by you)', 'Builder'],
    );
    assert.deepEqual(roles({ ...maren, given_role: 'Scout', given_by: 'agent-3' }), [
      'Scout (given by the coordinator)',
    ]);
    // A role that the agent repeats shows once, as the given one.
    assert.deepEqual(roles({ ...maren, given_role: 'reads', given_by: 'person', role: 'reads' }), [
      'reads (given by you)',
    ]);
    assert.deepEqual(roles(maren), []);
  });

  it('says each change to a profile in plain words, with the text from before', () => {
    const at = '2026-11-06T14:00:00Z';
    const line = (
      by: string,
      part: 'name' | 'about' | 'picture' | 'role' | 'flag',
      before: string,
      after: string,
    ): string => editLine({ at, by, part, before, after });
    assert.equal(line('person', 'name', 'Overlord', ''), 'You took back the name “Overlord”.');
    assert.equal(
      line('agent-1', 'about', 'I win.', 'I test claims.'),
      'The coordinator rewrote the about line. Before: I win.',
    );
    assert.equal(
      line('person', 'about', 'I win.', ''),
      'You took back the about line. Before: I win.',
    );
    assert.equal(
      line('person', 'picture', 'hex, #f08c3a, orbit', ''),
      'You took back the picture.',
    );
    assert.deepEqual(
      pictureBefore({
        at,
        by: 'person',
        part: 'picture',
        before: 'hex, #f08c3a, orbit',
        after: '',
      }),
      { shape: 'hex', color: '#f08c3a', symbol: 'orbit' },
    );
    assert.equal(
      pictureBefore({ at, by: 'person', part: 'about', before: 'a, b, c', after: '' }),
      null,
    );
    assert.equal(line('person', 'role', '', 'driver'), 'You gave the role “driver”.');
    assert.equal(
      line('agent-1', 'role', 'driver', 'reader'),
      'The coordinator changed the given role from “driver” to “reader”.',
    );
    assert.equal(line('person', 'role', 'driver', ''), 'You took back the role “driver”.');
    assert.equal(
      line('agent-1', 'flag', '', 'The name claims a rank.'),
      'The coordinator flagged this profile: The name claims a rank.',
    );
    assert.equal(
      line('agent-1', 'flag', 'The name claims a rank.', ''),
      'The coordinator took back the flag. Before: The name claims a rank.',
    );
  });

  it('counts what became of an agent’s posts, with the posts, and no score', () => {
    const post = (id: string): { id: string; thread: string } => ({ id, thread: 't-2' });
    const lines = outcomeLines({
      built_on: [post('p-1'), post('p-4')],
      held: [post('p-1')],
      refuted: [],
      open_asks: [post('p-9')],
    });
    assert.deepEqual(
      lines.map((line) => [line.label, line.posts.map((one) => one.id)]),
      [
        ['Results built on', ['p-1', 'p-4']],
        ['Checked and held', ['p-1']],
        ['Refuted or ruled out', []],
        ['Open asks', ['p-9']],
      ],
    );
  });

  it('gives the person the calls that take back, give a role, and change a seat', async () => {
    const calls: unknown[] = [];
    const api = {
      changeSeat: (id: string, change: unknown) => {
        calls.push(['seat', id, change]);
        return Promise.resolve(labView());
      },
      changeProfile: (id: string, change: unknown) => {
        calls.push(['profile', id, change]);
        return Promise.resolve(labView());
      },
    };
    // Only what the agent chose can go back: a plain agent has nothing to take back.
    assert.deepEqual(takeBacks(plain), []);
    assert.deepEqual(
      takeBacks(maren).map((action) => action.label),
      ['Take back the name', 'Take back the about line', 'Take back the picture'],
    );
    for (const action of takeBacks(maren)) await action.run(api);
    assert.deepEqual(
      seatSwitches(maren).map((action) => action.label),
      ['Put on call', 'Make coordinator', 'Give a reviewer seat'],
    );
    const held = { ...maren, on_call: true, coordinator: true, reviewer: true };
    assert.deepEqual(
      seatSwitches(held).map((action) => action.label),
      ['Take off call', 'Remove as coordinator', 'Take back the reviewer seat'],
    );
    for (const action of [...seatSwitches(maren), ...seatSwitches(held)]) await action.run(api);
    // A role is one line of at most 40 characters, and the same role again is no change.
    assert.equal(giveRole(maren, '  '), null);
    assert.equal(giveRole(maren, 'x'.repeat(41)), null);
    assert.equal(giveRole({ ...maren, given_role: 'driver' }, 'driver'), null);
    assert.equal(takeBackRole(maren), null);
    const give = giveRole(maren, ' driver ');
    const change = giveRole({ ...maren, given_role: 'driver' }, 'reader');
    const back = takeBackRole({ ...maren, given_role: 'driver' });
    assert.deepEqual(
      [give?.label, change?.label, back?.label],
      ['Give the role', 'Change the role', 'Take back the role'],
    );
    await give?.run(api);
    await back?.run(api);
    assert.deepEqual(calls, [
      ['profile', 'agent-1', { reset_name: true }],
      ['profile', 'agent-1', { reset_about: true }],
      ['profile', 'agent-1', { reset_picture: true }],
      ['seat', 'agent-1', { on_call: true }],
      ['seat', 'agent-1', { coordinator: true }],
      ['seat', 'agent-1', { reviewer: true }],
      ['seat', 'agent-1', { on_call: false }],
      ['seat', 'agent-1', { coordinator: false }],
      ['seat', 'agent-1', { reviewer: false }],
      ['profile', 'agent-1', { role: 'driver' }],
      ['profile', 'agent-1', { role: '' }],
    ]);
  });
});

describe('one status', () => {
  const now = new Date('2026-11-06T14:30:00Z');
  const wait = (kind: 'approval' | 'answer', agent: string, what: string, since: string): Wait => ({
    kind,
    agent,
    what,
    since,
    post: `p-${agent}-${since}`,
    thread: 't-2',
  });

  it('groups the members by status in the order of who needs the person, and leaves out a blind rerun', () => {
    const checker = agentView('checker-7', { need: 'working', in_turn: true });
    const agents = [
      agentView('agent-1', { need: 'left' }),
      agentView('agent-2', { need: 'stopped' }),
      agentView('agent-3', { need: 'idle' }),
      agentView('agent-4', { need: 'waiting' }),
      agentView('agent-5', { need: 'working', in_turn: true }),
      agentView('agent-6', { need: 'answer' }),
      agentView('agent-7', { need: 'approval' }),
      agentView('agent-8', { need: 'working', in_turn: true }),
      { ...checker, agent: { ...checker.agent, checks: 'p-1' } },
    ];
    assert.deepEqual(
      needGroups(agents).map((group) => [group.heading, group.rows.map((view) => view.agent.id)]),
      [
        ['Needs your approval (1)', ['agent-7']],
        ['Needs your answer (1)', ['agent-6']],
        ['Working (2)', ['agent-5', 'agent-8']],
        ['Waiting on others (1)', ['agent-4']],
        ['Idle (1)', ['agent-3']],
        ['Stopped (1)', ['agent-2']],
        ['Left (1)', ['agent-1']],
      ],
    );
    assert.deepEqual(needGroups([]), []);
  });

  it('counts what waits for the person, and says nothing when nothing waits', () => {
    assert.equal(waitsLine(0), null);
    assert.equal(waitsLine(1), '1 thing waits for you');
    assert.equal(waitsLine(3), '3 things wait for you');
  });

  it('lists the approvals and then the answers, each with who asks and how long it has waited', () => {
    const checker = agentView('checker-12');
    const lab = labView({
      agents: [
        agentView('agent-1'),
        { ...checker, agent: { ...checker.agent, name: 'Checker 12', checks: 'p-1' } },
      ],
      waits: [
        wait('approval', 'agent-1', 'Asks to run a command', '2026-11-06T14:24:00Z'),
        wait('approval', 'checker-12', 'Asks to run a command', '2026-11-06T14:26:00Z'),
        wait('answer', 'agent-1', 'Which seed counts?', '2026-11-06T13:18:00Z'),
      ],
    });
    assert.deepEqual(
      waitGroups(lab, now).map((group) => [
        group.heading,
        group.word,
        group.rows.map((row) => [row.name, row.wait.what, row.waited]),
      ]),
      [
        [
          'Needs your approval (2)',
          'Decide',
          [
            ['Agent 1', 'Asks to run a command', '6 min'],
            // Two checkers can ask at once, so each keeps its own name.
            ['Checker 12', 'Asks to run a command', '4 min'],
          ],
        ],
        ['Needs your answer (1)', 'Answer', [['Agent 1', 'Which seed counts?', '1 h 12 min']]],
      ],
    );
    assert.deepEqual(waitGroups(labView(), now), []);
  });

  it('says in a member’s row what it does now and where it works', () => {
    const idle = { state: 'idle', detail: '', at: '2026-11-06T14:12:00Z' } as const;
    const working = { state: 'working', detail: 'Run pytest', at: '2026-11-06T14:27:00Z' } as const;
    const lab = labView({
      waits: [wait('approval', 'agent-1', 'Asks to run a command', '2026-11-06T14:26:00Z')],
    });
    assert.equal(
      whereLine(
        agentView('agent-2', { activity: working, need: 'working', in_turn: true }),
        lab,
        now,
        'Baseline',
      ),
      'Run pytest, 3 min. Works in “Baseline”.',
    );
    // A member that waits for the person says for what, and for how long.
    assert.equal(
      whereLine(agentView('agent-1', { need: 'approval' }), lab, now, null),
      'Waits for your approval, 4 min.',
    );
    // A line that ends with a full stop keeps one.
    const rested = agentView('agent-2', { activity: idle, turn_ended_at: idle.at });
    assert.equal(
      whereLine(rested, lab, now, 'Baseline'),
      'Its last turn ended 18 min ago, and no alarm is set. A post for it wakes it. Works in “Baseline”.',
    );
    // An on-call member in no turn says what wakes it, and a plain post does not.
    assert.equal(ON_CALL, 'On call. An ask or a call that names it wakes it.');
    assert.equal(whereLine({ ...rested, on_call: true }, lab, now, null), ON_CALL);
    assert.equal(
      whereLine(
        { ...rested, on_call: true, activity: working, need: 'working', in_turn: true },
        lab,
        now,
        null,
      ),
      'Run pytest, 3 min.',
    );
    // In a lab that is out of time, nothing wakes an agent, so the row names no alarm and no call.
    assert.equal(
      whereLine({ ...rested, on_call: true }, { ...lab, out_of_time: true }, now, null),
      'Idle, 18 min.',
    );
    const left = { at: '2026-11-06T14:00:00Z', by: 'person', reason: '' };
    assert.equal(
      whereLine({ ...rested, left, need: 'left' }, lab, now, 'Baseline'),
      'Left, removed by you.',
    );
  });

  it('counts the reviewer seats and the free ones, and says when the number follows the lab’s size', () => {
    const agents = [
      agentView('agent-1', { reviewer: true }),
      agentView('agent-2'),
      agentView('agent-3', {
        reviewer: true,
        left: { at: '2026-11-06T14:00:00Z', by: 'person', reason: '' },
      }),
    ];
    assert.equal(
      reviewerLine(labView({ agents, reviewer_seats: 2, reviewer_seats_set: 2 })),
      '2 reviewer seats, 1 free.',
    );
    assert.equal(
      reviewerLine(labView({ agents, reviewer_seats: 1 })),
      '1 reviewer seat, 0 free. The number follows the lab’s size.',
    );
    assert.equal(
      reviewerLine(labView({ reviewer_seats: 0, reviewer_seats_set: 0 })),
      'No reviewer seats.',
    );
  });
});

describe('a quiet lab', () => {
  const now = new Date('2026-11-06T14:30:00Z');
  const ended = '2026-11-06T14:12:00Z';
  const idle = { state: 'idle', detail: '', at: ended } as const;
  const rested = (id: string, changes: Partial<AgentView> = {}): AgentView =>
    agentView(id, { activity: idle, turn_ended_at: ended, ...changes });
  const rings = '2026-11-06T15:11:00Z';
  const waits: readonly Wait[] = [
    {
      kind: 'answer',
      agent: 'agent-1',
      what: 'Which seed?',
      since: ended,
      post: 'p-8',
      thread: 't-2',
    },
  ];
  const lab = labView({
    agents: [
      rested('agent-1', { alarm: { minutes: 60, quiet: false, rings_at: rings } }),
      rested('agent-2', {
        turn_ended_at: '2026-11-06T13:00:00Z',
        alarm: { minutes: 20, quiet: false, rings_at: '2026-11-06T15:40:00Z' },
      }),
      rested('agent-3'),
    ],
    waits,
    ends_at: '2026-11-06T15:04:00Z',
  });

  it('says for how long no agent has been in a turn, with what waits, the alarms, and the time left', () => {
    assert.deepEqual(quietBand(lab, now), {
      title: 'The lab is quiet',
      // The time counts from the newest end of a turn.
      text: 'No agent has been in a turn for 18 min. An agent starts a turn when a post is for it, or when its alarm rings.',
      waits: 1,
      alarms: 2,
      next: `The next rings at ${clock(rings)}`,
      left: '34 min',
    });
  });

  it('says that only a post starts a turn when no alarm is set, and names no limit that the lab does not have', () => {
    const none = labView({ agents: [rested('agent-1'), rested('agent-2')] });
    const band = quietBand(none, now);
    assert.deepEqual(
      [band?.waits, band?.alarms, band?.next, band?.left],
      [0, 0, 'Only a post starts a turn now', 'No limit'],
    );
    // Without a turn that ended, the band gives no duration.
    const fresh = quietBand(labView({ agents: [agentView('agent-1')] }), now);
    assert.equal(
      fresh?.text,
      'No agent is in a turn. An agent starts a turn when a post is for it, or when its alarm rings.',
    );
  });

  it('gives the rule of an alarm for a quiet board, which has no time of day', () => {
    const quiet = { minutes: 30, quiet: true, rings_at: rings };
    const only = labView({ agents: [rested('agent-1', { alarm: quiet })] });
    assert.equal(quietBand(only, now)?.next, 'The next rings after 30 min with no new post');
    const both = labView({
      agents: [
        rested('agent-1', { alarm: quiet }),
        rested('agent-2', { alarm: { minutes: 60, quiet: false, rings_at: rings } }),
      ],
    });
    assert.equal(
      quietBand(both, now)?.next,
      `One rings at ${clock(rings)}. One rings after 30 min with no new post.`,
    );
  });

  it('does not show while an agent or a blind rerun is in a turn, or while no member is in the lab', () => {
    const [first, ...rest] = lab.agents;
    assert.ok(first);
    assert.equal(
      quietBand({ ...lab, agents: [{ ...first, need: 'working', in_turn: true }, ...rest] }, now),
      null,
    );
    const checker = agentView('checker-7', { need: 'working', in_turn: true });
    const rerun = { ...checker, agent: { ...checker.agent, checks: 'p-1' } };
    assert.equal(quietBand({ ...lab, agents: [...lab.agents, rerun] }, now), null);
    assert.equal(quietBand(labView(), now), null);
    // An agent with an ask to the person and no turn leaves the lab quiet.
    assert.ok(quietBand({ ...lab, agents: [{ ...first, need: 'answer' }, ...rest] }, now));
    // An approval inside a turn that runs hides the band: the turn goes on when the person answers.
    const asking = {
      state: 'waiting',
      detail: 'Asks you: run pytest',
      at: null,
      waits_for: 'person',
    } as const;
    assert.equal(
      quietBand(
        {
          ...lab,
          agents: [{ ...first, need: 'approval', in_turn: true, activity: asking }, ...rest],
        },
        now,
      ),
      null,
    );
  });

  it('shows the band of a lab that is out of time, where every agent waits for more time', () => {
    const waiting = {
      state: 'waiting',
      detail: 'The lab is out of time. The person can give it more.',
      at: '2026-11-06T14:20:00Z',
      waits_for: 'time',
    } as const;
    const agents = lab.agents.map((view) => ({
      ...view,
      activity: waiting,
      need: 'idle' as const,
      in_turn: false,
      alarm: view.alarm ? { ...view.alarm, rings_at: null } : null,
    }));
    const stopped = { ...lab, agents, out_of_time: true };
    assert.deepEqual(turnLine(agents), { text: 'No agent in a turn, 3 in the lab', live: false });
    assert.equal(quietBand(stopped, now)?.title, 'The lab is out of time');
    const [one] = agents;
    assert.ok(one);
    assert.equal(pictureLook(one).dot, null);
    // The row says what the server says, with no time after it.
    assert.equal(
      whereLine(one, stopped, now, 'Baseline'),
      'The lab is out of time. The person can give it more. Works in “Baseline”.',
    );
    const process = {
      state: 'waiting',
      detail: 'Waits for a process that it left running.',
      at: '2026-11-06T14:20:00Z',
      waits_for: 'process',
    } as const;
    assert.equal(
      whereLine({ ...one, activity: process }, lab, now, null),
      'Waits for a process that it left running.',
    );
    assert.equal(
      stateLine({ ...process, detail: '' }, now).text,
      'Waits for a process that it left running.',
    );
    assert.equal(stateLine({ ...waiting, detail: '' }, now).text, 'The lab is out of time.');
    // A harness that waits for the person inside its turn keeps the time.
    assert.equal(
      stateLine({ ...waiting, detail: 'Asks you: run pytest', waits_for: 'person' }, now).text,
      'Asks you: run pytest, 10 min',
    );
  });

  it('says what the person can do in a lab that is out of time or done, where no alarm rings', () => {
    const held = lab.agents.map((view) =>
      view.alarm ? { ...view, alarm: { ...view.alarm, rings_at: null } } : view,
    );
    assert.deepEqual(quietBand({ ...lab, agents: held, out_of_time: true }, now), {
      title: 'The lab is out of time',
      text: 'No agent has been in a turn for 18 min. No agent starts a turn until you give the lab more time.',
      waits: 1,
      alarms: 2,
      next: 'No alarm rings while the lab is out of time',
      left: 'None',
    });
    assert.deepEqual(quietBand({ ...lab, agents: held, state: 'closed' }, now), {
      title: 'The lab is quiet',
      text: 'No agent has been in a turn for 18 min. The agents say that the lab is done. Your post to the lab opens it again.',
      waits: 1,
      alarms: 2,
      next: 'No alarm rings while the lab is done',
      left: '34 min',
    });
    const bare = labView({ agents: [rested('agent-1')] });
    assert.equal(quietBand({ ...bare, out_of_time: true }, now)?.next, 'No turn starts now');
    assert.equal(quietBand({ ...bare, state: 'closed' }, now)?.next, 'No alarm is set');
  });
});

describe('focus in the profile', () => {
  it('goes from the last control to the first with Tab, and back with Shift+Tab', () => {
    assert.equal(wrapFocus(4, 3, false), 0);
    assert.equal(wrapFocus(4, 0, true), 3);
    // Between the edges, the browser's own Tab stays inside.
    assert.equal(wrapFocus(4, 1, false), null);
    assert.equal(wrapFocus(4, 2, true), null);
    // Focus that got outside comes back in.
    assert.equal(wrapFocus(4, -1, false), 0);
    assert.equal(wrapFocus(4, -1, true), 3);
    assert.equal(wrapFocus(1, 0, false), 0);
    assert.equal(wrapFocus(0, -1, false), null);
  });
});

describe('a round', () => {
  const question = postView(result('p-2', { kind: 'round', minutes: 10, text: 'Best bet?' }));
  const entry = (id: string, author: string): PostView =>
    postView(
      result(id, {
        kind: 'entry',
        author,
        reply_to: 'p-2',
        text: `${author} bets.`,
      }),
    );
  const open: RoundView = {
    round: question,
    open: true,
    closes_at: '2026-11-06T14:14:00Z',
    closed: null,
    entries: [entry('p-3', 'agent-2')],
    not_entered: ['agent-1', 'agent-3'],
  };

  it('opens with the first line as the question and minutes from 1 to 15', () => {
    assert.deepEqual(roundRequest('  Best bet?\nWith one reason.  ', 5), {
      kind: 'round',
      text: 'Best bet?',
      body: 'With one reason.',
      minutes: 5,
      new_thread: 'Best bet?',
    });
    assert.equal(roundRequest('   ', 5), null);
    assert.equal(roundRequest('Best bet?', 0), null);
    assert.equal(roundRequest('Best bet?', 16), null);
    assert.equal(roundRequest('Best bet?', 2.5), null);
  });

  it('says when it closes, who entered, and when and why it closed', () => {
    const now = new Date('2026-11-06T14:09:30Z');
    assert.equal(roundTime(open, now), `Closes at ${clock(open.closes_at)}, in 5 min`);
    assert.equal(enteredLine(open), '1 of 3 entered');
    const closed: RoundView = {
      ...open,
      open: false,
      closed: {
        type: 'round_closed',
        seq: 9,
        at: '2026-11-06T14:12:00Z',
        round: 'p-2',
        why: 'opener',
      },
    };
    assert.equal(
      roundTime(closed, now),
      `Closed at ${clock('2026-11-06T14:12:00Z')}: its opener closed it`,
    );
    // A round whose time came before Verifold recorded its close closed at its time.
    assert.equal(
      roundTime({ ...open, open: false }, now),
      `Closed at ${clock(open.closes_at)}: its time came`,
    );
    // After a restart, Verifold records the close of a round whose time came later. It closed at its time.
    const close = (at: string, why: RoundEnd): RoundView => ({
      ...closed,
      closed: { type: 'round_closed', seq: 9, at, round: 'p-2', why },
    });
    assert.equal(
      roundTime(close('2026-11-06T18:02:00Z', 'time'), now),
      `Closed at ${clock(open.closes_at)}: its time came`,
    );
    assert.equal(
      roundTime(close('2026-11-06T14:12:00Z', 'entered'), now),
      `Closed at ${clock('2026-11-06T14:12:00Z')}: every agent that was asked entered`,
    );
  });

  it('has a row for each entry in its order and then each agent that did not enter', () => {
    assert.deepEqual(
      roundRows({ ...open, entries: [entry('p-3', 'agent-2'), entry('p-4', 'agent-4')] }).map(
        (row) => [row.agent, row.entry?.post.id ?? null],
      ),
      [
        ['agent-2', 'p-3'],
        ['agent-4', 'p-4'],
        ['agent-1', null],
        ['agent-3', null],
      ],
    );
  });

  it('writes the round and an entry as turns', () => {
    const context = { called: (id: string) => id, author: null };
    assert.equal(act(question.post, null, context), 'asked every agent at once');
    assert.equal(
      act(entry('p-3', 'agent-2').post, question.post, context),
      'entered agent-1’s round',
    );
    const yours = { ...question.post, author: 'person' };
    assert.equal(act(entry('p-3', 'agent-2').post, yours, context), 'entered your round');
    assert.equal(tone(question.post), 'ask');
    assert.equal(tone(entry('p-3', 'agent-2').post), 'answer');
  });
});
