import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { isValidElement, useState } from 'react';
import type { ReactElement, ReactNode } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

import { NO_MAP } from '../src/api/client.ts';
import { GUEST } from '../src/api/types.ts';
import type {
  AgentView,
  BranchView,
  ConversationView,
  IdeaView,
  MapView,
  Post,
  PostLine,
  PostView,
  ThreadSummary,
  TryLine,
} from '../src/api/types.ts';
import { OTHER_WORK, earlyLine, linesOf, quietWords, stateOf, theWork } from '../src/model/work.ts';
import type { Line, WorkFacts, WorkRow } from '../src/model/work.ts';
import { Work } from '../src/ui/Work.tsx';
import { agentView, ask, labView, postView, result, summary } from './fixtures.ts';

/** The lab opened at 14:00 on Nov 6, so it is 16 h 7 min in. */
const NOW = new Date('2026-11-07T06:07:00Z');

/** Return the ISO time `minutes` from now: in the past for a negative number. */
function at(minutes: number): string {
  return new Date(NOW.getTime() + minutes * 60_000).toISOString();
}

const COORDINATOR = agentView('agent-1', {
  agent: { ...agentView('agent-1').agent, name: 'Coordinator' },
  coordinator: true,
  seat: 'Claude Code · claude-fable-5-2 1',
  picture: { shape: 'arch', color: '#e88fb0', symbol: 'ring' },
});
/** An agent that chose a name. Its seat's label names its harness and model, which the page never shows. */
const FINCH = agentView('agent-2', {
  agent: { ...agentView('agent-2').agent, name: 'Finch' },
  chosen_name: 'Finch',
  seat: 'Codex · gpt-6.2-sol 2',
  picture: { shape: 'circle', color: '#2bb3a0', symbol: 'wave' },
});
/** An agent that chose no name yet: its name is its seat's label, and it has no picture. */
const UNNAMED = agentView('agent-3', {
  agent: { ...agentView('agent-3').agent, name: 'Claude Code · claude-fable-5-2 3' },
  seat: 'Claude Code · claude-fable-5-2 3',
});
const MERIDIAN = agentView('agent-4', {
  agent: { ...agentView('agent-4').agent, name: 'Meridian' },
  chosen_name: 'Meridian',
  picture: { shape: 'hex', color: '#3f8fd8', symbol: 'bars' },
});
const DESK = agentView('agent-5', {
  agent: { ...agentView('agent-5').agent, name: 'Desk' },
  desk: true,
});
const AGENTS = [COORDINATOR, FINCH, UNNAMED, MERIDIAN, DESK];

/** A title of twelve words. */
const LONG_TITLE = 'Whether final sports scores on Kalshi settle within one hour of games';

/** A thread's newest post, as a line. */
function latest(threadId: string, author: string): PostLine {
  return {
    id: 'p-90',
    thread: threadId,
    author,
    kind: 'result',
    text: 'Reran it.',
    seq: 90,
    at: at(-6),
  };
}

/** A thread for the whole lab, whose newest post is Finch's, 6 minutes ago. */
function thread(id: string, title: string, changes: Partial<ThreadSummary> = {}): ThreadSummary {
  return summary({
    thread: { id, title, opened_by: 'agent-2' },
    last_at: at(-6),
    latest: latest(id, 'agent-2'),
    ...changes,
  });
}

function idea(id: string, threadId: string, tries: readonly TryLine[] = []): IdeaView {
  return {
    id,
    thread: threadId,
    author: 'agent-2',
    at: at(-300),
    text: 'Final scores settle the market within the hour.',
    tries,
  };
}

/** A plan or a result that tries an idea, in its own thread. */
function attempt(post: string, threadId: string, kind: 'plan' | 'result' = 'plan'): TryLine {
  return {
    post,
    thread: threadId,
    kind,
    author: 'agent-4',
    text: 'Pull the settlement log.',
    at: at(-60),
  };
}

function branch(
  id: string,
  title: string,
  ideas: readonly IdeaView[] = [],
  changes: Partial<BranchView> = {},
): BranchView {
  return { id, title, added_by: 'p-2', idea_list: ideas, ...changes };
}

function map(branches: readonly BranchView[], noBranch: readonly IdeaView[] = []): MapView {
  return { ...NO_MAP, branches, no_branch: noBranch };
}

function facts(changes: Partial<WorkFacts> = {}): WorkFacts {
  return { lab: labView({ agents: AGENTS }), threads: [], needs: [], map: NO_MAP, ...changes };
}

/** An agent's own ask to the person, in a thread. */
function waiting(id: string, threadId: string, changes: Partial<Post> = {}): PostView {
  return postView({
    ...ask(id, 'agent-2', ['Yes', 'No'], null),
    thread: threadId,
    ...changes,
  } as Post);
}

/** A reading of the question that retires a branch. */
function reading(id: string, author: string, changes: Partial<Post> = {}): PostView {
  return postView({
    ...result(id),
    kind: 'reading',
    author,
    thread: 't-1',
    text: 'The lab reads the question as four markets where a public source settles the price.',
    retires: ['b-4'],
    ...changes,
  } as Post);
}

function only(lines: readonly Line[], key: string): Line {
  const found = lines.find((line) => line.key === key);
  assert.ok(found, `No line ${key}.`);
  return found;
}

/** The lab of the tests: four branches, the fourth retired, and threads on them, on two of them, and on none. */
function kalshi(): WorkFacts {
  return facts({
    threads: [
      thread('t-1', 'Maximize the value of my Kalshi account', {
        thread: { id: 't-1', title: 'The question', opened_by: 'person' },
      }),
      thread('t-3', LONG_TITLE),
      thread('t-4', 'Settlement log for the NFL markets'),
      thread('t-5', 'Thursday approval poll'),
      thread('t-6', 'Bitcoin daily close'),
      thread('t-7', 'Fed funds futures against the SOFR ladder'),
      thread('t-8', 'Ideas that fit no branch yet'),
    ],
    map: map([
      branch('b-1', 'Sports scores', [idea('p-10', 't-3', [attempt('p-30', 't-4', 'result')])]),
      branch('b-2', 'Polls and public data', [idea('p-11', 't-5'), idea('p-12', 't-3')]),
      branch('b-3', 'Interest rates'),
      branch('b-4', 'Crypto prices', [idea('p-13', 't-6')], { retired: true, retired_by: 'p-60' }),
    ]),
  });
}

describe('the lines of work', () => {
  it('puts a thread on a branch through an idea that it holds, and through a plan or a result that tries one', () => {
    const lines = linesOf(kalshi().threads, kalshi().map);
    // t-3 holds an idea of Sports scores, and t-4 a result that tries it.
    assert.deepEqual(
      only(lines, 'b-1').threads.map((item) => item.thread.id),
      ['t-3', 't-4'],
    );
    // A thread can be on two branches: t-3 holds an idea of each.
    assert.deepEqual(
      only(lines, 'b-2').threads.map((item) => item.thread.id),
      ['t-3', 't-5'],
    );
    // A branch without an idea has no thread yet.
    assert.deepEqual(only(lines, 'b-3').threads, []);
    // The posts that the map puts on a line: its ideas, and the tries of them.
    assert.deepEqual([...only(lines, 'b-1').posts], ['p-10', 'p-30']);
  });

  it('gathers the threads on no branch in one row, after the branches in force and before the retired ones', () => {
    const lines = linesOf(kalshi().threads, kalshi().map);
    assert.deepEqual(
      lines.map((line) => line.name),
      ['Sports scores', 'Polls and public data', 'Interest rates', OTHER_WORK, 'Crypto prices'],
    );
    // The question's thread is no line of work.
    assert.deepEqual(
      only(lines, 'other').threads.map((item) => item.thread.id),
      ['t-7', 't-8'],
    );
    assert.equal(OTHER_WORK.toLowerCase().includes('branch'), false);
    // A press on a branch leads to the map for now, and on the other work to the lab page.
    assert.deepEqual(only(lines, 'b-1').to, { page: 'map' });
    assert.deepEqual(only(lines, 'other').to, { page: 'lab' });
    // Without a thread on no branch, there is no such row.
    const placed = kalshi().threads.filter((item) => !['t-7', 't-8'].includes(item.thread.id));
    assert.equal(
      linesOf(placed, kalshi().map).some((line) => line.key === 'other'),
      false,
    );
  });

  it('has one row for each thread of the work in a lab without a branch, in the order of the threads', () => {
    const threads = [
      thread('t-1', 'The question', {
        thread: { id: 't-1', title: 'The question', opened_by: 'person' },
      }),
      thread('t-12', LONG_TITLE),
      thread('t-3', 'Settlement log for the NFL markets'),
      thread('t-4', 'Finch and Meridian', { members: ['agent-2', 'agent-4'] }),
      thread('t-5', 'Talk with the coordinator', {
        thread: { id: 't-5', title: 'Talk', opened_by: 'person', conversation: true },
      }),
      thread('t-6', 'Desk chat', {
        thread: { id: 't-6', title: 'Desk', opened_by: 'person', desk: true },
      }),
      thread('t-7', 'Offers', {
        thread: { id: 't-7', title: 'Offers', opened_by: 'person', deliverable: 'd-1' },
      }),
    ];
    const lines = linesOf(threads, NO_MAP);
    assert.deepEqual(
      lines.map((line) => [line.key, line.name]),
      [
        ['t-3', 'Settlement log for the NFL markets'],
        ['t-12', LONG_TITLE],
      ],
    );
    assert.deepEqual(only(lines, 't-3').to, { page: 'thread', id: 't-3', post: null });
    assert.deepEqual(linesOf([], NO_MAP), []);
  });
});

describe('the state word of a line', () => {
  const lines = linesOf(kalshi().threads, kalshi().map);
  const sports = only(lines, 'b-1');
  const crypto = only(lines, 'b-4');
  const state = (line: Line, changes: Partial<WorkFacts> = {}): string =>
    stateOf(line, { ...kalshi(), ...changes }, NOW);
  const withThreads = (changes: Readonly<Record<string, Partial<ThreadSummary>>>): Line => ({
    ...sports,
    threads: sports.threads.map((item) => ({ ...item, ...changes[item.thread.id] })),
  });

  it('is Needs you when something that waits for the person is in one of the line’s threads', () => {
    assert.equal(state(sports, { needs: [waiting('p-50', 't-4')] }), 'needs');
    assert.equal(state(sports, { needs: [waiting('p-50', 't-9')] }), 'quiet');
  });

  it('is Needs you when it replies to or builds on a post that the map puts on the line', () => {
    // The coordinator asks in its conversation about the result that tries the idea.
    const replies = waiting('p-50', 't-2', { reply_to: 'p-30' });
    const builds = waiting('p-51', 't-2', { builds_on: ['p-10'] });
    assert.equal(state(sports, { needs: [replies] }), 'needs');
    assert.equal(state(sports, { needs: [builds] }), 'needs');
    assert.equal(state(only(lines, 'b-3'), { needs: [replies, builds] }), 'quiet');
  });

  it('is Dropped when a reading retired the branch, unless something on it waits for the person', () => {
    assert.equal(state(crypto), 'dropped');
    assert.equal(state(crypto, { needs: [waiting('p-50', 't-6')] }), 'needs');
  });

  it('is Found something when a result of the line holds under another agent’s check, unless it was dropped', () => {
    assert.equal(state(withThreads({ 't-4': { checked: 1 } })), 'found');
    // A disputed result is no finding, and neither is one that nobody checked.
    assert.equal(state(withThreads({ 't-4': { disputed: 1, not_checked: 2 } })), 'quiet');
    const droppedFinding = {
      ...crypto,
      threads: crypto.threads.map((item) => ({ ...item, checked: 2 })),
    };
    assert.equal(state(droppedFinding), 'dropped');
    assert.equal(
      state(withThreads({ 't-4': { checked: 1 } }), { needs: [waiting('p-50', 't-3')] }),
      'needs',
    );
  });

  it('is Working while an agent of the line’s team is in a turn or ended its last turn less than 30 minutes ago', () => {
    const team = withThreads({ 't-4': { team: ['agent-4'] } });
    const lab = (meridian: Partial<AgentView>): WorkFacts['lab'] =>
      labView({ agents: [COORDINATOR, FINCH, UNNAMED, { ...MERIDIAN, ...meridian }, DESK] });
    assert.equal(state(team, { lab: lab({ in_turn: true }) }), 'working');
    assert.equal(state(team, { lab: lab({ turn_ended_at: at(-29) }) }), 'working');
    assert.equal(state(team, { lab: lab({ turn_ended_at: at(-30) }) }), 'quiet');
    // An agent in a turn that works on another line does not count.
    assert.equal(
      state(withThreads({ 't-4': { team: ['agent-1'] } }), { lab: lab({ in_turn: true }) }),
      'quiet',
    );
    // Found something comes before Working.
    const found = withThreads({ 't-4': { team: ['agent-4'], checked: 1 } });
    assert.equal(state(found, { lab: lab({ in_turn: true }) }), 'found');
  });

  it('is Unfinished in a lab that ended, on a line where an agent’s latest plan or result still is', () => {
    const over = labView({ agents: AGENTS, out_of_time: true });
    assert.equal(state(withThreads({ 't-4': { team: ['agent-4'] } }), { lab: over }), 'unfinished');
    assert.equal(state(sports, { lab: over }), 'quiet');
    assert.equal(state(withThreads({ 't-4': { checked: 1 } }), { lab: over }), 'found');
    // A closed lab has ended too, and Working is no word there.
    const closed = labView({
      agents: AGENTS.map((view) => ({ ...view, in_turn: true })),
      state: 'closed',
    });
    assert.equal(
      state(withThreads({ 't-4': { team: ['agent-4'] } }), { lab: closed }),
      'unfinished',
    );
  });

  it('is Quiet when none of the others holds', () => {
    assert.equal(state(sports), 'quiet');
    assert.equal(state(only(lines, 'b-3')), 'quiet');
  });
});

describe('the order of the rows', () => {
  const words = (rows: readonly WorkRow[]): readonly string[] =>
    rows.map((row) => `${row.state} ${row.line.name}`);
  /** The lab of the tests, with Meridian in a turn, and each thread's team and its checked results. */
  const withTeams = (
    teams: Readonly<Record<string, readonly string[]>>,
    checked: readonly string[] = [],
  ): WorkFacts => {
    const lab = kalshi();
    return {
      ...lab,
      lab: labView({
        agents: AGENTS.map((view) => (view === MERIDIAN ? { ...view, in_turn: true } : view)),
      }),
      threads: lab.threads.map((item) => ({
        ...item,
        team: teams[item.thread.id] ?? [],
        checked: checked.includes(item.thread.id) ? 1 : 0,
      })),
    };
  };

  it('keeps the readings’ order when a state word changes, puts the dropped lines after the others, and folds the Quiet ones last', () => {
    // Meridian works in t-3, which holds an idea of Sports scores and one of Polls and public data, and in t-7.
    const teams = { 't-3': ['agent-4'], 't-7': ['agent-4'] };
    const before = theWork(withTeams(teams), NOW);
    assert.deepEqual(words(before.rows), [
      'working Sports scores',
      'working Polls and public data',
      'working Other work',
      'dropped Crypto prices',
      'quiet Interest rates',
    ]);
    assert.deepEqual(words(before.quiet), []);
    // Sports scores finds something and the others stay as they were: no row moves.
    const after = theWork(withTeams(teams, ['t-4']), NOW);
    assert.deepEqual(words(after.rows), [
      'found Sports scores',
      'working Polls and public data',
      'working Other work',
      'dropped Crypto prices',
      'quiet Interest rates',
    ]);
  });

  it('keeps one Quiet line as a row at the end, and folds two or more into one row', () => {
    const one = theWork(withTeams({ 't-3': ['agent-4'], 't-7': ['agent-4'] }), NOW);
    assert.deepEqual(words(one.rows).at(-1), 'quiet Interest rates');
    assert.deepEqual(one.quiet, []);
    const two = theWork(withTeams({ 't-3': ['agent-4'] }), NOW);
    assert.deepEqual(words(two.quiet), ['quiet Interest rates', 'quiet Other work']);
    assert.deepEqual(quietWords(two.quiet), {
      names: 'Interest rates · Other work',
      nobody: 'nobody on either now',
    });
    const all = theWork(kalshi(), NOW);
    assert.deepEqual(quietWords(all.quiet), {
      names: 'Sports scores · Polls and public data · Interest rates · Other work',
      nobody: 'nobody on them now',
    });
    assert.deepEqual(words(all.rows), ['dropped Crypto prices']);
  });

  it('holds a lab with 30 branches in the readings’ order', () => {
    const titles = Array.from(
      { length: 30 },
      (_, n) => `Price gaps between two markets, pair ${String(n + 1)}`,
    );
    const threads = titles.map((title, n) => thread(`t-${String(n + 2)}`, title));
    const branches = titles.map((title, n) =>
      branch(`b-${String(n + 1)}`, title, [idea(`p-${String(n + 100)}`, `t-${String(n + 2)}`)]),
    );
    // Every third line has an agent on it now. The others are Quiet.
    const teams = new Set(threads.filter((_, n) => n % 3 === 0).map((item) => item.thread.id));
    const work = theWork(
      {
        ...facts({ lab: labView({ agents: AGENTS.map((view) => ({ ...view, in_turn: true })) }) }),
        threads: threads.map((item) => ({
          ...item,
          team: teams.has(item.thread.id) ? ['agent-2'] : [],
        })),
        map: map(branches),
      },
      NOW,
    );
    assert.equal(work.rows.length, 10);
    assert.equal(work.quiet.length, 20);
    assert.deepEqual(
      work.rows.map((row) => row.line.key),
      Array.from({ length: 10 }, (_, n) => `b-${String(n * 3 + 1)}`),
    );
    assert.ok(quietWords(work.quiet).names.startsWith('Price gaps between two markets, pair 2 · '));
  });
});

describe('the row of a line', () => {
  /** The lab of the tests, with Finch in a turn and Meridian just after one on Sports scores. */
  function busy(changes: Partial<WorkFacts> = {}): WorkFacts {
    const lab = kalshi();
    return {
      ...lab,
      lab: labView({
        agents: [
          COORDINATOR,
          { ...FINCH, in_turn: true },
          UNNAMED,
          { ...MERIDIAN, turn_ended_at: at(-4) },
          DESK,
        ],
      }),
      threads: lab.threads.map((item) =>
        item.thread.id === 't-4' ? { ...item, team: ['agent-2', 'agent-4'], checked: 1 } : item,
      ),
      ...changes,
    };
  }
  const html = (given: WorkFacts): string => renderToStaticMarkup(<Work facts={given} now={NOW} />);

  it('shows the state word and its mark, the name, the faces with the live dot, and who posted last', () => {
    const page = html(busy());
    assert.ok(page.includes('<h2 class="h-label">The work</h2>'));
    const row = page.slice(page.indexOf('<a class="w-row w-found" href="#/map">'));
    assert.ok(
      row.startsWith(
        '<a class="w-row w-found" href="#/map"><span class="w-state"><i class="w-mark" aria-hidden="true"></i>Found something</span><span class="w-name">Sports scores</span><span class="w-faces"><span class="h-face">',
      ),
    );
    // Finch is in a turn, so its face has the dot. Meridian is not, and its face has none.
    const faces = row.slice(0, row.indexOf('</span><span class="w-last">'));
    assert.equal(faces.split('<span class="h-face">').length - 1, 2);
    assert.equal(faces.split('<i class="h-live"></i>').length - 1, 1);
    assert.ok(
      row.includes(
        '<span class="w-last">Finch, 6 min ago</span><i class="w-go" aria-hidden="true"></i></a>',
      ),
    );
  });

  it('names each agent by its name, and shows no harness, no model, and no tooltip on a face', () => {
    const page = html(busy());
    assert.ok(page.includes('Finch, 6 min ago'));
    assert.equal(page.includes('Codex'), false);
    assert.equal(page.includes('gpt-6.2'), false);
    assert.equal(page.includes('title='), false);
    // An agent without a chosen name has its seat's label as its name until it chooses one, and a numbered face.
    const unnamed = html(
      busy({
        threads: busy().threads.map((item) =>
          item.thread.id === 't-4'
            ? { ...item, team: ['agent-3'], last_at: at(-2), latest: latest('t-4', 'agent-3') }
            : item,
        ),
        lab: labView({
          agents: [COORDINATOR, FINCH, { ...UNNAMED, in_turn: true }, MERIDIAN, DESK],
        }),
      }),
    );
    assert.ok(
      unnamed.includes('<span class="w-last">Claude Code · claude-fable-5-2 3, 2 min ago</span>'),
    );
    assert.ok(unnamed.includes('<svg class="i-pic none" width="24" height="24"'));
  });

  it('shows at most five faces and counts the others', () => {
    const many = Array.from({ length: 8 }, (_, n) =>
      agentView(`agent-${String(n + 10)}`, { in_turn: true }),
    );
    const page = html(
      busy({
        lab: labView({ agents: [...AGENTS, ...many] }),
        threads: busy().threads.map((item) =>
          item.thread.id === 't-4' ? { ...item, team: many.map((view) => view.agent.id) } : item,
        ),
      }),
    );
    assert.ok(page.includes('<span class="w-more">+3</span>'));
  });

  it('shows the words of the reading that dropped a line as its author’s', () => {
    const why = reading('p-60', 'agent-1', { why: 'a finding did not hold' });
    const newest = html(busy({ reading: why }));
    assert.ok(
      newest.includes(
        '<span class="w-name">Crypto prices</span><span class="w-faces"></span><span class="w-last"><b>Coordinator</b>: a finding did not hold</span>',
      ),
    );
    // A reading of the coordinator that is no longer the newest is in the log of its moves.
    const conversation: ConversationView = {
      coordinator: 'agent-1',
      thread: null,
      waits: [],
      no_reply: [],
      asks: [],
      powers: [],
      deeds: [],
      moves: [
        {
          post: why,
          kind: 'reading',
          at: at(-780),
          by: 'agent-1',
          why: 'a finding did not hold',
          agent: null,
          yes_by: null,
        },
      ],
    };
    assert.ok(
      html(busy({ reading: reading('p-70', 'agent-1'), conversation })).includes(
        '<b>Coordinator</b>: a finding did not hold',
      ),
    );
    // A reading without a line of why, of an agent while nobody held the coordinator seat, gives its headline.
    assert.ok(
      html(busy({ reading: reading('p-60', 'agent-4') })).includes(
        '<b>Meridian</b>: The lab reads the question as four markets where a public source settles the price.',
      ),
    );
    // An older reading of another agent is not in the app, so the row says who posted last.
    assert.ok(
      html(busy({ reading: reading('p-70', 'agent-4') })).includes(
        '<span class="w-name">Crypto prices</span><span class="w-faces"></span><span class="w-last">Finch, 6 min ago</span>',
      ),
    );
  });

  it('folds two or more Quiet lines into one row, which a press unfolds', () => {
    const given = busy();
    const folded = html(given);
    assert.ok(
      folded.includes(
        '<button type="button" class="w-row w-quiet w-fold" aria-expanded="false"><span class="w-state"><i class="w-mark" aria-hidden="true"></i>Quiet</span><span class="w-name">Polls and public data · Interest rates · Other work</span><span class="w-faces"></span><span class="w-last">nobody on them now</span><i class="w-go down" aria-hidden="true"></i></button>',
      ),
    );
    const opened = live([
      {
        render: () => Work({ facts: given, now: NOW }),
        then: (tree) => {
          const fold = tree.find((element) => 'onUnfold' in element.props);
          assert.ok(fold);
          (fold.props['onUnfold'] as () => void)();
        },
      },
      { render: () => Work({ facts: given, now: NOW }) },
    ]);
    assert.equal(opened.includes('w-fold'), false);
    for (const [key, name] of [
      ['#/map', 'Polls and public data'],
      ['#/map', 'Interest rates'],
      ['#/', 'Other work'],
    ]) {
      assert.ok(
        opened.includes(
          `<a class="w-row w-quiet" href="${key}"><span class="w-state"><i class="w-mark" aria-hidden="true"></i>Quiet</span><span class="w-name">${name}</span>`,
        ),
        name,
      );
    }
    // The order stays: the found line, the dropped one, then the Quiet ones.
    assert.ok(opened.indexOf('Sports scores') < opened.indexOf('Crypto prices'));
    assert.ok(opened.indexOf('Crypto prices') < opened.indexOf('Polls and public data'));
  });

  it('says that the lab has no line of work yet', () => {
    const page = html(facts());
    assert.ok(page.includes('<p class="w-none">No line of work yet.</p>'));
    assert.equal(page.includes('w-list'), false);
  });
});

describe('the line under the list in the lab’s first half hour', () => {
  const started = (view: AgentView): AgentView => ({ ...view, turns_started: 1 });
  const opened = at(-6);

  it('says when the lab began and how many of its agents have started, without the desk', () => {
    const lab = labView({
      opened_at: opened,
      agents: [started(COORDINATOR), started(FINCH), UNNAMED, started(MERIDIAN), DESK],
    });
    assert.equal(earlyLine(lab, NOW), 'The lab began 6 min ago. 3 of 4 agents have started.');
    const one = labView({ opened_at: opened, agents: [started(FINCH), DESK] });
    assert.equal(earlyLine(one, NOW), 'The lab began 6 min ago. 1 of 1 agent has started.');
    const none = labView({ opened_at: at(0), agents: [FINCH, MERIDIAN] });
    assert.equal(earlyLine(none, NOW), 'The lab began just now. 0 of 2 agents have started.');
    // An invited agent starts no turn, so its first post counts.
    const invited = { ...FINCH, agent: { ...FINCH.agent, harness: GUEST }, posts: 1 };
    assert.equal(
      earlyLine(labView({ opened_at: opened, agents: [invited] }), NOW),
      'The lab began 6 min ago. 1 of 1 agent has started.',
    );
    const page = renderToStaticMarkup(<Work facts={facts({ lab })} now={NOW} />);
    assert.ok(
      page.includes(
        '<p class="w-none">No line of work yet.</p><p class="w-early">The lab began 6 min ago. 3 of 4 agents have started.</p>',
      ),
    );
  });

  it('is gone after the first half hour and in a lab that ended', () => {
    assert.equal(earlyLine(labView({ opened_at: at(-30), agents: AGENTS }), NOW), null);
    assert.equal(
      earlyLine(labView({ opened_at: opened, agents: AGENTS, out_of_time: true }), NOW),
      null,
    );
    assert.equal(earlyLine(labView({ agents: AGENTS }), NOW), null);
  });
});

/** An element that a component rendered, before React renders the components inside it. */
type Rendered = ReactElement<Record<string, unknown>>;

/** Return every element in what a component rendered, in the order of the page. */
function elementsOf(node: ReactNode): readonly Rendered[] {
  if (Array.isArray(node)) return (node as readonly ReactNode[]).flatMap(elementsOf);
  if (!isValidElement(node)) return [];
  const element = node as Rendered;
  return [element, ...elementsOf(element.props['children'] as ReactNode)];
}

/**
 * Return the page after the last of some moments, with the state that the component kept through them, as in
 * home.test.tsx.
 */
function live(
  moments: readonly {
    readonly render: () => ReactElement;
    readonly then?: (tree: readonly Rendered[]) => void;
  }[],
): string {
  function Probe(): ReactElement | null {
    const [step, next] = useState(0);
    const moment = moments[step];
    if (!moment) return null;
    const shown = moment.render();
    if (step < moments.length - 1) {
      moment.then?.(elementsOf(shown));
      next(step + 1);
    }
    return shown;
  }
  return renderToStaticMarkup(<Probe />);
}
