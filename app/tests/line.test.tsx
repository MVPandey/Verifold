import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { describe, it } from 'node:test';

import { isValidElement, useState } from 'react';
import type { ReactElement, ReactNode } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

import { NO_CANDIDATES, NO_MAP } from '../src/api/client.ts';
import type { Api } from '../src/api/client.ts';
import type {
  AgentView,
  BranchView,
  DeskView,
  IdeaView,
  LabView,
  MapView,
  Missed,
  Obstacle,
  Post,
  PostRequest,
  PostView,
  ThreadSummary,
  ThreadView,
} from '../src/api/types.ts';
import {
  entriesOf,
  findingsSentence,
  lineSentence,
  middleOf,
  postAge,
  testsOf,
  threadState,
} from '../src/model/line.ts';
import { personMessage } from '../src/model/posts.ts';
import { href, parseRoute, place } from '../src/model/route.ts';
import type { HomeRoute } from '../src/model/route.ts';
import { linesOf } from '../src/model/work.ts';
import type { Line, WorkFacts } from '../src/model/work.ts';
import type { PageProps, ThreadRead } from '../src/ui/hooks.ts';
import { Box } from '../src/ui/Box.tsx';
import { Home } from '../src/ui/Home.tsx';
import { WhatClosed } from '../src/ui/Plan.tsx';
import { agentView, ask, labView, postView, result, summary } from './fixtures.ts';

/** The lab opened at 14:00 on Nov 6, so it is 16 h 7 min in. */
const NOW = new Date('2026-11-07T06:07:00Z');

/** Return the ISO time `minutes` from now: in the past for a negative number. */
function at(minutes: number): string {
  return new Date(NOW.getTime() + minutes * 60_000).toISOString();
}

/** An agent that chose a name. Its seat's label names its harness and model, which the page never shows. */
function named(id: string, name: string, changes: Partial<AgentView> = {}): AgentView {
  return agentView(id, {
    agent: { ...agentView(id).agent, name },
    chosen_name: name,
    seat: `Codex · gpt-6.2-sol ${id.replace('agent-', '')}`,
    picture: { shape: 'circle', color: '#2bb3a0', symbol: 'wave' },
    turns_started: 3,
    ...changes,
  });
}

const COORDINATOR = named('agent-1', 'Coordinator', { coordinator: true });
const COURTLINE = named('agent-2', 'Courtline', { in_turn: true });
const MERIDIAN = named('agent-3', 'Meridian', { in_turn: true });
const TAMARACK = named('agent-4', 'Tamarack');
const REBATE = named('agent-5', 'Rebate');
/** An agent that chose no name yet: its name is its seat's label, and it has no picture. */
const UNNAMED = agentView('agent-6', {
  agent: { ...agentView('agent-6').agent, name: 'Claude Code · claude-fable-5-2 6' },
  seat: 'Claude Code · claude-fable-5-2 6',
  in_turn: true,
});
const DESK = named('agent-7', 'Tessel', { desk: true });
const AGENTS = [COORDINATOR, COURTLINE, MERIDIAN, TAMARACK, REBATE, UNNAMED, DESK];

/** Return a title of twelve words. */
function twelve(n: number): string {
  return `Thread ${String(n)}: whether the TSA count settles the market within one hour`;
}

/** A thread of the lab's work, whose newest post came `minutes` ago. */
function thread(
  id: string,
  title: string,
  minutes: number,
  changes: Partial<ThreadSummary> & { readonly last_plan_at?: string | null } = {},
): ThreadSummary {
  return summary({
    thread: { id, title, opened_by: 'agent-2' },
    last_at: at(-minutes),
    latest: {
      id: `p-${id.slice(2)}00`,
      thread: id,
      author: 'agent-2',
      kind: 'message',
      text: 'On it.',
      seq: 1,
    },
    ...changes,
  });
}

const QUESTION = summary({
  thread: { id: 't-1', title: 'The question', opened_by: 'person' },
  last_at: at(-1),
});
const CHAT = { id: 't-40', title: 'The person and the desk', opened_by: 'person', desk: true };

function idea(id: string, threadId: string): IdeaView {
  return { id, thread: threadId, author: 'agent-2', at: at(-600), text: 'An idea.', tries: [] };
}

function branch(
  id: string,
  title: string,
  threads: readonly string[],
  changes: Partial<BranchView> = {},
): BranchView {
  return {
    id,
    title,
    added_by: 'p-50',
    idea_list: threads.map((one, index) => idea(`p-${String(500 + index)}${id.slice(2)}`, one)),
    ...changes,
  };
}

function map(branches: readonly BranchView[]): MapView {
  return { ...NO_MAP, branches };
}

/** A ruled-out lead in a thread, `minutes` ago. */
function ruledOut(
  threadId: string,
  minutes: number,
  standing: Obstacle['standing'] = 'open',
): Obstacle {
  return {
    post: {
      id: `p-9${threadId.slice(2)}`,
      thread: threadId,
      author: 'agent-4',
      kind: 'ruled_out',
      text: 'No edge.',
    },
    at: at(-minutes),
    standing,
    state: 'open',
    builders: [],
  };
}

/**
 * The lab of the stills: the line "Polls and public data" with seven threads, one of which builds on another, the
 * line "Company earnings", and the line "Crypto prices", which the coordinator dropped.
 */
const POLLS = [
  thread('t-5', 'Weather observations and executable bids', 180, {
    team: ['agent-3'],
    newest_post_at: { 'agent-3': at(-180) },
    checked: 3,
    not_checked: 48,
  }),
  thread('t-6', 'Weekly TSA passenger forecasts', 400, { not_checked: 3 }),
  thread('t-7', 'OpenRouter request shares versus weekly market prices', 300, {
    not_checked: 3,
    builds_on_threads: [{ thread: 't-5', agents: ['agent-3'], count: 2 }],
  }),
  thread('t-8', 'Texas hourly electricity demand and executable prices', 500, { not_checked: 9 }),
  thread('t-9', 'YouTube weekly view thresholds after a published daily count', 200, {
    not_checked: 3,
    last_result_at: at(-240),
  }),
  thread('t-10', 'Presidential approval before the Thursday fixing', 6, {
    team: ['agent-2', 'agent-6'],
    newest_post_at: { 'agent-2': at(-6), 'agent-6': at(-130), 'agent-4': at(-100) },
    checked: 3,
    not_checked: 27,
  }),
];
const THREADS = [
  QUESTION,
  thread('t-3', 'Earnings calls against the analysts’ consensus', 20, { not_checked: 2 }),
  ...POLLS,
  thread('t-11', 'Crypto funding rates', 900, { not_checked: 1 }),
  thread('t-12', 'Kalshi fee schedule', 50),
  summary({ thread: CHAT, last_at: at(-1) }),
];
const MAP = map([
  branch('b-1', 'Company earnings', ['t-3']),
  branch(
    'b-3',
    'Polls and public data',
    POLLS.map((one) => one.thread.id),
  ),
  // The coordinator's reading dropped "Crypto prices" 13 hours ago. The map gives the reading with the branch.
  branch('b-4', 'Crypto prices', ['t-11'], {
    retired: true,
    retired_by: 'p-60',
    retirement: {
      id: 'p-60',
      thread: 't-1',
      author: 'agent-1',
      at: at(-780),
      text: 'A finding did not hold.',
    },
  }),
]);

function lab(changes: Partial<LabView> = {}): LabView {
  return labView({ agents: AGENTS, obstacles: [ruledOut('t-9', 200)], ...changes });
}

function data(given: LabView = lab(), changes: Partial<PageProps['data']> = {}): PageProps['data'] {
  return {
    setup: null,
    lab: given,
    threads: THREADS,
    needs: [],
    report: null,
    reading: null,
    candidates: NO_CANDIDATES,
    conversation: null,
    desk: {
      desk: 'agent-7',
      thread: { thread: CHAT, watching: false, members: [], posts: [] },
      actions: [],
    },
    map: MAP,
    version: 1,
    error: null,
    reload: () => undefined,
    ...changes,
  };
}

function lineOf(facts: WorkFacts, key: string): Line {
  const found = linesOf(facts.threads, facts.map).find((line) => line.key === key);
  assert.ok(found, `No line ${key}.`);
  return found;
}

/** A post of a thread, `minutes` ago, with the byline that the server gives an agent's post. */
function said(
  id: string,
  author: string,
  kind: Post['kind'],
  minutes: number,
  changes: Partial<Post> = {},
  standing: PostView['standing'] = 'open',
): PostView {
  const name = AGENTS.find((view) => view.agent.id === author)?.agent.name ?? author;
  return {
    ...postView(
      result(id, {
        kind,
        thread: 't-10',
        author,
        text: `Post ${id}.`,
        ...changes,
      } as Partial<Post>),
      Number(id.slice(2)),
      standing,
    ),
    at: at(-minutes),
    by:
      author === 'person'
        ? null
        : { name, seat: `Codex · gpt-6.2-sol ${author.slice(6)}`, marks: [], role: '' },
  };
}

/** The open thread: a plan, a finding that two checks held, and a finding that a check failed. */
const OPEN: ThreadView = {
  thread: {
    id: 't-10',
    title: 'Presidential approval before the Thursday fixing',
    opened_by: 'agent-2',
  },
  watching: false,
  members: [],
  person_reaches: ['agent-2', 'agent-6'],
  posts: [
    said('p-100', 'agent-2', 'plan', 180),
    said('p-101', 'agent-2', 'result', 120, {}, 'checked'),
    said('p-102', 'agent-4', 'check', 100, {
      reply_to: 'p-101',
      outcome: 'holds',
      method: 'rerun',
    }),
    said('p-103', 'agent-1', 'check', 90, {
      reply_to: 'p-101',
      outcome: 'holds',
      method: 'code_read',
    }),
    said('p-104', 'agent-2', 'result', 60, {}, 'disputed'),
    said('p-105', 'agent-5', 'check', 40, {
      reply_to: 'p-104',
      outcome: 'fails',
      method: 'challenge',
    }),
    // A check whose author conceded it counts for nothing.
    said(
      'p-106',
      'agent-3',
      'check',
      30,
      { reply_to: 'p-104', outcome: 'fails', method: 'rerun' },
      'conceded',
    ),
    said('p-107', 'agent-6', 'message', 6),
  ],
};

/** Return a thread with two hundred posts: agents' messages, results, and checks, and a comment of the person. */
function long(): ThreadView {
  const authors = ['agent-2', 'agent-3', 'agent-4', 'agent-5', 'agent-6'];
  const posts = Array.from({ length: 200 }, (_, index): PostView => {
    const id = `p-${String(1000 + index)}`;
    const author = authors[index % authors.length] ?? 'agent-2';
    if (index === 120) return said(id, 'person', 'message', 200 - index);
    if (index % 20 === 0) return said(id, author, 'result', 200 - index, {}, 'checked');
    if (index % 20 === 1) {
      return said(id, 'agent-1', 'check', 200 - index, {
        reply_to: `p-${String(999 + index)}`,
        outcome: 'holds',
        method: 'rerun',
      });
    }
    return said(id, author, 'message', 200 - index);
  });
  return { ...OPEN, posts };
}

type BoxProps = Parameters<typeof Box>[0];

function read(view: ThreadView | null): ThreadRead {
  return { view, error: null };
}

function page(
  where: HomeRoute,
  view: ThreadView | null = null,
  given: PageProps['data'] = data(),
): string {
  return renderToStaticMarkup(
    <Home api={{} as Api} data={given} now={NOW} place={where} read={read(view)} />,
  );
}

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
 * Return the page after the last of some moments, with the state that the component kept through them. The probe
 * calls the component as a function, so its state is the probe's own, and does what the person does while it
 * renders, as in box.test.tsx.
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

function settle(): Promise<void> {
  return new Promise((resolve) => {
    setImmediate(resolve);
  });
}

describe('the addresses of a line and a thread', () => {
  const places: readonly (readonly [string, HomeRoute])[] = [
    ['#/', { page: 'home' }],
    ['#/home/line/b-3', { page: 'home', line: 'b-3' }],
    ['#/home/line/other', { page: 'home', line: 'other' }],
    ['#/home/line/b-3/t-10', { page: 'home', line: 'b-3', thread: 't-10' }],
    ['#/home/line/b-3/t-10/p-104', { page: 'home', line: 'b-3', thread: 't-10', post: 'p-104' }],
    ['#/home/thread/t-1', { page: 'home', thread: 't-1' }],
    ['#/home/thread/t-1/p-31', { page: 'home', thread: 't-1', post: 'p-31' }],
  ];

  it('names a line, a thread in a line, a thread by itself, and one post, and reads each back after a reload', () => {
    for (const [hash, route] of places) {
      assert.deepEqual(parseRoute(hash), route, hash);
      assert.equal(href(route), hash);
    }
    // A post needs its thread, and a field that holds nothing is left out.
    assert.deepEqual(place('b-3', undefined, 'p-4'), { page: 'home', line: 'b-3' });
    assert.deepEqual(place(undefined), { page: 'home' });
  });

  it('opens the first screen for a path under #/home that names nothing, and keeps the other pages', () => {
    for (const hash of [
      '#/home/line/',
      '#/home/line/x-1',
      '#/home/thread/p-3',
      '#/home/line/b-3/p-4',
    ]) {
      assert.deepEqual(parseRoute(hash), { page: 'home' }, hash);
    }
    assert.deepEqual(parseRoute('#/thread/t-10/p-104'), {
      page: 'thread',
      id: 't-10',
      post: 'p-104',
    });
    // The old address of the first screen still opens it.
    assert.deepEqual(parseRoute('#/home'), { page: 'home' });
  });

  it('opens the same middle again after a reload, so the browser’s back button returns to each place', () => {
    const facts = data();
    const lines = linesOf(facts.threads, facts.map);
    for (const [hash] of places) {
      const before = middleOf(parseRoute(hash) as HomeRoute, lines, facts.threads);
      const again = middleOf(parseRoute(hash) as HomeRoute, lines, facts.threads);
      assert.deepEqual(again, before, hash);
    }
    // Each place has its own address: the line, then its thread, then the first screen again by "All the work".
    const thread = page({ page: 'home', line: 'b-3', thread: 't-10' }, OPEN);
    assert.ok(thread.includes('<a class="h-back" href="#/">All the work</a>'));
    assert.ok(thread.includes('<a class="linkbtn h-link" href="#/home/line/b-3">Close</a>'));
    assert.ok(
      thread.includes(
        '<a class="l-title" href="#/home/line/b-3/t-6">Weekly TSA passenger forecasts</a>',
      ),
    );
    // The first screen has no way back, because it is where the way back leads.
    assert.equal(page({ page: 'home' }).includes('All the work'), false);
  });

  it('opens a thread in the line that the address names, or else in the first line that holds it', () => {
    const facts = data();
    const lines = linesOf(facts.threads, facts.map);
    const middle = (route: HomeRoute): unknown => {
      const found = middleOf(route, lines, facts.threads);
      return found.kind === 'line' ? [found.line.key, found.thread, found.post] : found;
    };
    assert.deepEqual(middle({ page: 'home', line: 'b-3' }), ['b-3', null, null]);
    assert.deepEqual(middle({ page: 'home', line: 'b-3', thread: 't-10', post: 'p-4' }), [
      'b-3',
      't-10',
      'p-4',
    ]);
    // A link that names a thread only, and one that names the wrong line, open the line that holds the thread.
    assert.deepEqual(middle({ page: 'home', thread: 't-10' }), ['b-3', 't-10', null]);
    assert.deepEqual(middle({ page: 'home', line: 'b-1', thread: 't-10' }), ['b-3', 't-10', null]);
    // The threads on no branch are the line "Other work".
    assert.deepEqual(middle({ page: 'home', thread: 't-12' }), ['other', 't-12', null]);
    // The question's thread and the desk chat are on no line, so they open by themselves.
    assert.deepEqual(middle({ page: 'home', thread: 't-1', post: 'p-31' }), {
      kind: 'thread',
      thread: 't-1',
      post: 'p-31',
      work: false,
    });
    // A line or a thread that the lab does not have leaves the first screen.
    assert.deepEqual(middle({ page: 'home', line: 'b-9' }), { kind: 'first' });
    assert.deepEqual(middle({ page: 'home', thread: 't-99' }), { kind: 'first' });
    assert.deepEqual(middle({ page: 'home', line: 'b-3', thread: 't-99' }), ['b-3', null, null]);
  });

  it('opens the thread of a row by itself in a lab without a branch', () => {
    const given = data(lab(), { map: NO_MAP });
    const lines = linesOf(given.threads, given.map);
    const row = lines.find((line) => line.key === 't-10');
    assert.deepEqual(row?.to, { page: 'home', thread: 't-10' });
    assert.deepEqual(middleOf({ page: 'home', thread: 't-10' }, lines, given.threads), {
      kind: 'thread',
      thread: 't-10',
      post: null,
      work: true,
    });
    const html = page({ page: 'home', thread: 't-10' }, OPEN, given);
    assert.ok(html.includes('<div class="l-page l-alone"><section class="l-thread"'));
    assert.equal(html.includes('l-list'), false);
    // A thread of the work shows its state in its head, and "Close" leads to the first screen.
    assert.ok(html.includes('Found something'));
    assert.ok(html.includes('<a class="linkbtn h-link" href="#/">Close</a>'));
  });
});

describe('the sentence of an opened line', () => {
  const sentence = (threads: readonly ThreadSummary[], given: LabView = lab()): string => {
    const facts = data(given, {
      threads,
      map: map([
        branch(
          'b-1',
          'Polls',
          threads.map((one) => one.thread.id),
        ),
      ]),
    });
    return lineSentence(lineOf(facts, 'b-1'), facts, NOW);
  };

  it('says that nothing was found, and that nobody is on the line, with when its last post came', () => {
    assert.equal(
      sentence([thread('t-5', 'A', 780)]),
      'Nothing found yet. Nobody is on it now. The last post was 13 h ago.',
    );
    // A line whose threads hold no post has no last post.
    assert.equal(
      sentence([thread('t-5', 'A', 780, { latest: null })]),
      'Nothing found yet. Nobody is on it now.',
    );
    assert.equal(sentence([]), 'Nothing found yet. Nobody is on it now.');
  });

  it('counts the findings while no other agent tested one', () => {
    assert.equal(
      findingsSentence([
        thread('t-5', 'A', 9, { not_checked: 60 }),
        thread('t-6', 'B', 9, { not_checked: 39 }),
      ]),
      '99 findings so far. No other agent has tested one yet.',
    );
    assert.equal(
      findingsSentence([thread('t-5', 'A', 9, { not_checked: 1 })]),
      '1 finding so far. No other agent has tested it yet.',
    );
  });

  it('says how many findings held when they were tested, while none is disputed', () => {
    assert.equal(
      findingsSentence([
        thread('t-5', 'A', 9, { checked: 4, not_checked: 60 }),
        thread('t-6', 'B', 9, { checked: 2, not_checked: 33 }),
      ]),
      '6 of this line’s 99 findings held when they were tested.',
    );
    // A check that holds can be the person's, so the sentence does not say that other agents tested them.
    assert.equal(
      findingsSentence([thread('t-5', 'A', 9, { checked: 1, not_checked: 4 })]),
      '1 of this line’s 5 findings held when it was tested.',
    );
  });

  it('counts no finding that did not hold, because a disputed finding may have an objection and no test', () => {
    // A failed check and an objection that stands both make a finding disputed, and the summary counts them alike.
    assert.equal(
      findingsSentence([thread('t-5', 'A', 9, { checked: 6, disputed: 2, not_checked: 91 })]),
      '99 findings so far. 6 held when they were tested.',
    );
    assert.equal(
      findingsSentence([thread('t-5', 'A', 9, { checked: 1, disputed: 1, not_checked: 1 })]),
      '3 findings so far. 1 held when it was tested.',
    );
    assert.equal(
      findingsSentence([thread('t-5', 'A', 9, { disputed: 1, not_checked: 2 })]),
      '3 findings so far.',
    );
  });

  it('counts the threads that ended in a dead end', () => {
    const threads = [
      // Its newest ruled-out lead came after its newest result and plan.
      thread('t-5', 'A', 9, { last_result_at: at(-300), last_plan_at: at(-250) }),
      thread('t-6', 'B', 9),
      // A plan came after its ruled-out lead, so the work went on.
      thread('t-7', 'C', 9, { last_plan_at: at(-30) }),
      // Its author conceded the ruled-out lead.
      thread('t-8', 'D', 9),
    ];
    const given = lab({
      obstacles: [
        ruledOut('t-5', 200),
        ruledOut('t-6', 100),
        ruledOut('t-7', 60),
        ruledOut('t-8', 50, 'conceded'),
      ],
    });
    assert.equal(
      sentence(threads, given),
      'Nothing found yet. 2 threads ended in a dead end. Nobody is on it now. The last post was 9 min ago.',
    );
    assert.ok(sentence(threads.slice(0, 1), given).includes(' 1 thread ended in a dead end. '));
  });

  it('names the agents on the line now, by the rule of its faces', () => {
    const team = (ids: readonly string[]): ThreadSummary =>
      thread('t-5', 'A', 9, { team: [...ids] });
    assert.equal(
      sentence([team(['agent-3', 'agent-2'])]),
      'Nothing found yet. Courtline and Meridian are on it now.',
    );
    assert.equal(
      sentence([team(['agent-3', 'agent-2', 'agent-6'])]),
      'Nothing found yet. Courtline, Meridian, and Claude Code · claude-fable-5-2 6 are on it now.',
    );
    // Tamarack's last turn ended 2 hours ago, so it is not on the line now.
    const tired = lab({
      agents: AGENTS.map((view) =>
        view === TAMARACK ? { ...view, turn_ended_at: at(-120) } : view,
      ),
    });
    assert.equal(
      sentence([team(['agent-4'])], tired),
      'Nothing found yet. Nobody is on it now. The last post was 9 min ago.',
    );
    // In a lab that ended, nobody is on a line.
    assert.equal(
      sentence([team(['agent-3'])], lab({ state: 'closed' })),
      'Nothing found yet. Nobody is on it now. The last post was 9 min ago.',
    );
  });

  it('shows the words of the reading that dropped a line as its author’s, with when it dropped it', () => {
    const html = page({ page: 'home', line: 'b-4' });
    assert.ok(html.includes('<header class="l-head w-dropped">'));
    assert.ok(
      html.includes(
        'Dropped</span><h2 class="l-name">Crypto prices</h2><span class="l-count">1 thread</span>',
      ),
    );
    assert.ok(
      html.includes(
        '<p class="l-reason"><button type="button" class="h-asker h-open"><span class="h-face">',
      ),
    );
    assert.ok(
      html.includes(
        '<b>Coordinator</b></button><span>dropped it 13 h ago: A finding did not hold.</span></p>',
      ),
    );
    // A line that stands has no such words.
    assert.equal(page({ page: 'home', line: 'b-3' }).includes('l-reason'), false);
  });

  it('heads the line with its state, its name, and the count of its threads, without the time view', () => {
    const html = page({ page: 'home', line: 'b-3' });
    assert.ok(
      html.includes(
        '<header class="l-head w-found"><span class="w-state"><i class="w-mark" aria-hidden="true"></i>Found something</span><h2 class="l-name">Polls and public data</h2><span class="l-count">6 threads</span><p class="l-sentence">6 of this line’s 99 findings held when they were tested. 1 thread ended in a dead end. Courtline, Meridian, and Claude Code · claude-fable-5-2 6 are on it now.</p></header>',
      ),
    );
    assert.equal(html.includes('Along time'), false);
    // The line replaces Needs you and The work.
    assert.equal(html.includes('>Needs you</h2>'), false);
    assert.equal(html.includes('>The work</h2>'), false);
  });
});

describe('the threads of an opened line', () => {
  const facts = data();
  const entries = entriesOf(lineOf(facts, 'b-3'), facts, NOW);

  it('lists the threads in the order of their numbers, each under the older thread that it builds on', () => {
    assert.deepEqual(
      entries.map((entry) => [entry.summary.thread.id, entry.depth]),
      [
        ['t-5', 0],
        ['t-7', 1],
        ['t-6', 0],
        ['t-8', 0],
        ['t-9', 0],
        ['t-10', 0],
      ],
    );
    // A link to a newer thread, or to a thread of another line, moves nothing in. A chain stops three steps in.
    const chain = [
      thread('t-20', 'A', 9),
      thread('t-21', 'B', 9, {
        builds_on_threads: [
          { thread: 't-22', agents: [], count: 9 },
          { thread: 't-3', agents: [], count: 5 },
        ],
      }),
      thread('t-22', 'C', 9, { builds_on_threads: [{ thread: 't-20', agents: [], count: 1 }] }),
      thread('t-23', 'D', 9, { builds_on_threads: [{ thread: 't-22', agents: [], count: 1 }] }),
      thread('t-24', 'E', 9, { builds_on_threads: [{ thread: 't-23', agents: [], count: 1 }] }),
      thread('t-25', 'F', 9, { builds_on_threads: [{ thread: 't-24', agents: [], count: 1 }] }),
    ];
    const given = data(lab(), {
      threads: [...THREADS, ...chain],
      map: map([
        branch(
          'b-9',
          'Chain',
          chain.map((one) => one.thread.id),
        ),
      ]),
    });
    assert.deepEqual(
      entriesOf(lineOf(given, 'b-9'), given, NOW).map((entry) => [
        entry.summary.thread.id,
        entry.depth,
      ]),
      [
        ['t-20', 0],
        ['t-22', 1],
        ['t-23', 2],
        ['t-24', 3],
        ['t-25', 3],
        ['t-21', 0],
      ],
    );
  });

  it('gives each thread one state word, by its stated rule', () => {
    const state = (summary: ThreadSummary, given: PageProps['data'] = facts): string =>
      threadState(summary, given, NOW);
    assert.equal(state(POLLS[0] as ThreadSummary), 'found');
    assert.equal(state(thread('t-9', 'A', 200, { last_result_at: at(-240) })), 'dead');
    // A plan after the ruled-out lead means the work went on.
    assert.equal(state(thread('t-9', 'A', 200, { last_plan_at: at(-100) })), 'quiet');
    assert.equal(state(thread('t-13', 'A', 9, { team: ['agent-2'] })), 'working');
    assert.equal(state(thread('t-13', 'A', 9)), 'quiet');
    // An ask to the person in the thread comes before every other state.
    const waits = data(lab(), {
      needs: [postView({ ...ask('p-70', 'agent-4', ['Yes', 'No'], null), thread: 't-9' })],
    });
    assert.equal(state(thread('t-9', 'A', 200), waits), 'needs');
    // In a lab that ended, a thread that had agents on it is unfinished.
    const over = data(lab({ state: 'closed' }));
    assert.equal(state(thread('t-13', 'A', 9, { team: ['agent-2'] }), over), 'unfinished');
  });

  it('shows who is on a thread with the age of its newest post, and starts an entry with nobody on it with its title', () => {
    // Nothing is seen in a browser that stores nothing, so every entry is new.
    const html = page({ page: 'home', line: 'b-3' });
    const first = html.slice(html.indexOf('<li class="l-entry d0 w-found">'));
    assert.ok(
      first.startsWith(
        '<li class="l-entry d0 w-found"><p class="l-who"><span class="l-agent"><button type="button" class="h-asker h-open"><span class="h-face">',
      ),
    );
    assert.ok(
      first.includes(
        '<b>Meridian</b></button><span class="l-age">no post for 3 h</span></span></p><a class="l-title" href="#/home/line/b-3/t-5">Weather observations and executable bids</a>',
      ),
    );
    assert.ok(
      first.includes(
        '<p class="l-facts"><span class="w-state"><i class="w-mark" aria-hidden="true"></i>Found something</span><span>51 findings</span><span class="l-held"><i aria-hidden="true"></i>3 confirmed</span><span class="f-new">New</span></p></li>',
      ),
    );
    assert.ok(
      html.includes(
        '<li class="l-entry d1 w-quiet"><a class="l-title" href="#/home/line/b-3/t-7">OpenRouter request shares versus weekly market prices</a><p class="l-facts"><span class="w-state"><i class="w-mark" aria-hidden="true"></i>Quiet</span><span>3 findings</span><span class="f-new">New</span></p></li>',
      ),
    );
    assert.ok(
      html.includes('<li class="l-entry d0 w-dead"><a class="l-title" href="#/home/line/b-3/t-9">'),
    );
    assert.ok(
      html.includes(
        'Dead end</span><span>3 findings</span><span class="f-new">New</span></p></li>',
      ),
    );
    // Courtline and the agent without a chosen name are on t-10, each with the age of its own newest post there.
    assert.ok(
      html.includes('<b>Courtline</b></button><span class="l-age">6 min ago</span></span>'),
    );
    assert.ok(
      html.includes(
        '<b>Claude Code · claude-fable-5-2 6</b></button><span class="l-age">no post for 2 h 10 min</span></span>',
      ),
    );
    // The list counts no finding that did not hold, because the summaries do not say which did.
    assert.equal(html.includes('did not hold'), false);
  });

  it('says how old an agent’s newest post is in two forms, and names three agents at most', () => {
    assert.equal(postAge(at(-6), NOW), '6 min ago');
    assert.equal(postAge(at(-59), NOW), '59 min ago');
    assert.equal(postAge(at(-60), NOW), 'no post for 1 h');
    assert.equal(postAge(at(0), NOW), 'just now');
    // An agent on a thread where it has not posted, as the one that opened it with nothing yet.
    assert.equal(postAge(undefined, NOW), 'no post yet');
    const crowd = thread('t-5', 'A', 6, {
      team: ['agent-2', 'agent-3', 'agent-6', 'agent-4', 'agent-5'],
    });
    const agents = AGENTS.map((view) => ({ ...view, in_turn: true }));
    const given = data(lab({ agents }), {
      threads: [crowd],
      map: map([branch('b-1', 'Crowd', ['t-5'])]),
    });
    const html = page({ page: 'home', line: 'b-1' }, null, given);
    assert.equal(html.split('<span class="l-agent">').length - 1, 3);
    assert.ok(html.includes('<span class="l-more">+2</span>'));
  });

  it('lists thirty threads with titles of twelve words, and says “No thread yet.” for a line without one', () => {
    const many = Array.from({ length: 30 }, (_, index) =>
      thread(`t-${String(100 + index)}`, twelve(index + 1), index * 10, { not_checked: index }),
    );
    const given = data(lab(), {
      threads: [...THREADS, ...many],
      map: map([
        ...MAP.branches,
        branch(
          'b-8',
          'Air travel',
          many.map((one) => one.thread.id),
        ),
      ]),
    });
    const html = page({ page: 'home', line: 'b-8' }, null, given);
    assert.ok(html.includes('<span class="l-count">30 threads</span>'));
    assert.equal(html.split('<li class="l-entry ').length - 1, 30);
    for (const [index, one] of many.entries()) {
      assert.ok(html.includes(`>${twelve(index + 1)}</a>`), one.thread.id);
    }
    assert.ok(html.indexOf(twelve(1)) < html.indexOf(twelve(30)));
    assert.ok(html.includes('435 findings so far. No other agent has tested one yet.'));
    const empty = data(lab(), { map: map([...MAP.branches, branch('b-8', 'Air travel', [])]) });
    assert.ok(
      page({ page: 'home', line: 'b-8' }, null, empty).includes(
        '<p class="l-none">No thread yet.</p>',
      ),
    );
  });

  it('opens “Other work” as a line like the others', () => {
    const html = page({ page: 'home', line: 'other' });
    assert.ok(
      html.includes('<h2 class="l-name">Other work</h2><span class="l-count">1 thread</span>'),
    );
    assert.ok(
      html.includes('<a class="l-title" href="#/home/line/other/t-12">Kalshi fee schedule</a>'),
    );
  });

  it('names no harness and no model where the agent has its own name', () => {
    const html = page({ page: 'home', line: 'b-3', thread: 't-10' }, OPEN);
    assert.equal(html.includes('Codex'), false);
    assert.equal(html.includes('gpt-6.2'), false);
    assert.equal(html.includes('agent-'), false);
  });
});

describe('an open thread', () => {
  it('stands beside the list, after it in the markup, with its head over the posts', () => {
    const html = page({ page: 'home', line: 'b-3', thread: 't-10' }, OPEN);
    assert.ok(html.includes('<div class="l-page l-open">'));
    const list = html.indexOf('<ol class="l-list"');
    const pane = html.indexOf(
      '<section class="l-thread" aria-label="Presidential approval before the Thursday fixing">',
    );
    assert.ok(list > 0 && pane > list);
    // The open thread's entry is marked in the list.
    assert.ok(
      html.includes(
        '<a class="l-title" href="#/home/line/b-3/t-10" aria-current="true">Presidential approval before the Thursday fixing</a>',
      ),
    );
    const head = html.slice(pane, html.indexOf('<ol class="f-turns">'));
    assert.ok(
      head.includes(
        '<p class="l-kicker"><span>Polls and public data</span><a class="linkbtn h-link" href="#/home/line/b-3">Close</a></p><h2 class="l-thread-title">Presidential approval before the Thursday fixing</h2>',
      ),
    );
    // The counts are the entry's. The faces of the checks come from the thread's posts.
    assert.ok(
      head.includes(
        'Found something</span><span>30 findings</span><span class="l-held"><i aria-hidden="true"></i>3 confirmed by <span class="l-faces">',
      ),
    );
    assert.ok(
      head.includes(
        '<span class="l-failed"><i aria-hidden="true"></i>1 did not hold, tested by <span class="l-faces"><span title="Rebate">',
      ),
    );
    assert.ok(head.includes('<span title="Tamarack">'));
    assert.ok(head.includes('<span title="Coordinator">'));
    // Meridian conceded its check, so it tested nothing.
    assert.equal(head.includes('title="Meridian"'), false);
    // Every agent that posted, in the order of its first post.
    const posted = head.slice(head.indexOf('<p class="l-posted">'));
    const order = [
      'Courtline',
      'Tamarack',
      'Coordinator',
      'Rebate',
      'Meridian',
      'Claude Code · claude-fable-5-2 6',
    ];
    assert.deepEqual(
      order.map((name) => posted.indexOf(`<b>${name}</b>`) >= 0),
      order.map(() => true),
    );
    assert.deepEqual(
      [...order].sort((a, b) => posted.indexOf(`<b>${a}</b>`) - posted.indexOf(`<b>${b}</b>`)),
      order,
    );
    // The posts are the lab page's turns.
    assert.ok(html.includes('<li id="p-101" class="f-turn'));
  });

  it('takes the whole middle over the list at 390 px', () => {
    const css = readFileSync(new URL('../../src/home.css', import.meta.url), 'utf8');
    const narrow = css.slice(css.indexOf('@media (max-width: 600px)'));
    assert.ok(
      narrow.includes('.l-thread {\n    position: absolute;\n    inset: 0;\n    z-index: 5;'),
    );
    assert.ok(narrow.includes('.l-page {\n    display: block;\n    overflow-y: auto;\n  }'));
    // The middle holds the pane, under the pinned top and over the foot, so the box stays in view.
    const html = page({ page: 'home', line: 'b-3', thread: 't-10' }, OPEN);
    const middle = html.slice(
      html.indexOf('<div class="h-mid">'),
      html.indexOf('<footer class="h-foot">'),
    );
    assert.ok(middle.includes('<section class="l-thread"'));
    assert.ok(html.indexOf('<header class="h-top">') < html.indexOf('<div class="h-mid">'));
  });

  it('shows a thread of two hundred posts with the post that the address names in view', () => {
    const view = long();
    const html = page({ page: 'home', line: 'b-3', thread: 't-10', post: 'p-1150' }, view);
    assert.ok(html.includes('<li id="p-1150" class="f-turn'));
    // The person's comment shows as theirs.
    assert.ok(html.includes('<li id="p-1120" class="f-turn'));
    assert.equal(html.includes('Codex'), false);
    // Every agent that posted shows once in the head, and the checks name the coordinator.
    const head = html.slice(
      html.indexOf('<section class="l-thread"'),
      html.indexOf('<ol class="f-turns">'),
    );
    assert.equal(head.split('<b>Courtline</b>').length - 1, 1);
    assert.ok(head.includes('<span title="Coordinator">'));
    assert.deepEqual(testsOf(view).confirmedBy, ['agent-1']);
  });

  it('says that it loads, or why the read failed, until the thread comes', () => {
    const waiting = page({ page: 'home', line: 'b-3', thread: 't-10' });
    assert.ok(
      waiting.includes(
        '<h2 class="l-thread-title">Presidential approval before the Thursday fixing</h2>',
      ),
    );
    assert.ok(waiting.includes('<p class="f-wait" role="status">Loading the thread.</p>'));
    const failed = renderToStaticMarkup(
      <Home
        api={{} as Api}
        data={data()}
        now={NOW}
        place={{ page: 'home', line: 'b-3', thread: 't-10' }}
        read={{ view: null, error: 'The server is gone.' }}
      />,
    );
    assert.ok(failed.includes('<p class="f-wait" role="status">The server is gone.</p>'));
  });

  it('opens a thread that no line holds by itself, in the column of the first screen, with no state', () => {
    const question: ThreadView = {
      thread: QUESTION.thread,
      watching: false,
      members: [],
      person_reaches: [],
      posts: [said('p-31', 'agent-7', 'message', 1, { thread: 't-1', for_person: true })],
    };
    const html = page({ page: 'home', thread: 't-1', post: 'p-31' }, question);
    assert.ok(
      html.includes(
        '<div class="l-page l-alone"><section class="l-thread" aria-label="The question">',
      ),
    );
    assert.ok(
      html.includes(
        '<p class="l-kicker"><span></span><a class="linkbtn h-link" href="#/">Close</a></p>',
      ),
    );
    assert.equal(html.includes('l-facts'), false);
    assert.ok(html.includes('<li id="p-31" class="f-turn'));
  });
});

describe('the box with a thread open', () => {
  it('offers a comment in the open thread and the desk, and names who sees the comment', () => {
    const html = page({ page: 'home', line: 'b-3', thread: 't-10' }, OPEN);
    assert.ok(
      html.includes(
        '<div class="b-choose" role="group" aria-label="Where your words go"><button type="button" aria-pressed="true">Comment in this thread: <b>Presidential approval before the Thursday fixing</b></button><button type="button" aria-pressed="false">Tell the desk</button></div>',
      ),
    );
    assert.ok(html.includes('placeholder="Say something in this thread"'));
    assert.ok(
      html.includes('<p class="b-hint">Courtline and Claude Code · claude-fable-5-2 6 see it.</p>'),
    );
    // The thread's own lead to the chat is hidden on this page, where the box writes in the thread.
    const css = readFileSync(new URL('../../src/home.css', import.meta.url), 'utf8');
    assert.ok(css.includes('.l-thread .c-lead.in-thread {\n  display: none;\n}'));
  });

  it('writes to the desk while no thread is open, or while the thread has not come yet', () => {
    for (const html of [
      page({ page: 'home', line: 'b-3' }),
      page({ page: 'home', line: 'b-3', thread: 't-10' }),
    ]) {
      assert.equal(html.includes('b-choose'), false);
      assert.ok(html.includes('placeholder="Tell the desk what you want"'));
    }
  });

  it('follows the thread that is open, and takes no comment in the desk chat', () => {
    const other: ThreadView = {
      ...OPEN,
      thread: { id: 't-6', title: 'Weekly TSA passenger forecasts', opened_by: 'agent-4' },
      person_reaches: [],
    };
    const html = page({ page: 'home', line: 'b-3', thread: 't-6' }, other);
    assert.ok(html.includes('Comment in this thread: <b>Weekly TSA passenger forecasts</b>'));
    assert.ok(html.includes('Nobody works on this thread or watches it, so every agent sees it.'));
    // A read of another thread is not the open one.
    assert.equal(
      page({ page: 'home', line: 'b-3', thread: 't-6' }, OPEN).includes('b-choose'),
      false,
    );
    const chat: ThreadView = {
      thread: CHAT,
      watching: false,
      members: [],
      person_reaches: null,
      posts: [],
    };
    assert.equal(page({ page: 'home', thread: 't-40' }, chat).includes('b-choose'), false);
  });

  it('posts the comment in the open thread, and the thread shows it after the lab loads again', async () => {
    const posted: PostRequest[] = [];
    let loads = 0;
    const api = {
      post: (sent: PostRequest) => {
        posted.push(sent);
        return Promise.resolve(OPEN.posts[0]);
      },
    } as unknown as Api;
    const given = data(lab(), {
      reload: () => {
        loads += 1;
      },
    });
    const props = {
      api,
      data: given,
      now: NOW,
      place: { page: 'home', line: 'b-3', thread: 't-10' } as HomeRoute,
      read: read(OPEN),
    };
    // The page gives the box the open thread.
    let foot: BoxProps | null = null;
    live([
      {
        render: () => Home(props),
        then: (tree) => {
          foot = (tree.find((element) => element.type === Box)?.props ?? null) as BoxProps | null;
        },
      },
      { render: () => Home(props) },
    ]);
    assert.ok(foot);
    const given2: BoxProps = foot;
    assert.equal(given2.thread?.thread.id, 't-10');
    // The person types in the box and sends, with the props that the page gave the box.
    live([
      {
        render: () => Box(given2),
        then: (tree) => {
          const area = tree.find((element) => element.type === 'textarea');
          (area?.props['onChange'] as (event: { target: { value: string } }) => void)({
            target: { value: 'Use the 15:00 table.' },
          });
        },
      },
      {
        render: () => Box(given2),
        then: (tree) => {
          const form = tree.find((element) => element.type === 'form');
          (form?.props['onSubmit'] as (event: { preventDefault: () => void }) => void)({
            preventDefault: () => undefined,
          });
        },
      },
      { render: () => Box(given2) },
    ]);
    await settle();
    assert.deepEqual(posted, [personMessage('Use the 15:00 table.', 't-10')]);
    // The page loads the lab again, and the thread's next read holds the comment as the person's.
    assert.equal(loads, 1);
    const after: ThreadView = {
      ...OPEN,
      posts: [
        ...OPEN.posts,
        said('p-108', 'person', 'message', 0, { text: 'Use the 15:00 table.' }),
      ],
    };
    const html = page({ page: 'home', line: 'b-3', thread: 't-10' }, after);
    const mine = html.slice(html.indexOf('<li id="p-108"'));
    assert.ok(mine.includes('<b class="f-who person">You</b>'));
    assert.ok(mine.includes('Use the 15:00 table.'));
  });
});

describe('links that open a thread on this page', () => {
  it('lead from the band above the box to the post in its thread, which opens by itself', () => {
    const chat: DeskView = {
      desk: 'agent-7',
      thread: {
        thread: CHAT,
        watching: false,
        members: [],
        posts: [
          {
            ...postView(
              result('p-20', {
                kind: 'message',
                author: 'person',
                thread: 't-40',
                text: 'Aim for $1,000.',
              }),
              20,
            ),
            at: at(-1),
          },
        ],
      },
      actions: [
        {
          on: 'p-20',
          at: at(-1),
          kind: 'post',
          post: 'p-31',
          thread: 't-1',
          agent: null,
          deliverable: null,
          change: null,
          ends_at: null,
        },
      ],
    };
    const html = page({ page: 'home' }, null, data(lab(), { desk: chat }));
    assert.ok(
      html.includes('Desk posted it for you in <a href="#/home/thread/t-1/p-31">The question</a>'),
    );
    const facts = data();
    const middle = middleOf(
      parseRoute('#/home/thread/t-1/p-31') as HomeRoute,
      linesOf(facts.threads, facts.map),
      facts.threads,
    );
    assert.deepEqual(middle, { kind: 'thread', thread: 't-1', post: 'p-31', work: false });
  });

  it('lead from what closed to the question and the closing words in their line', () => {
    const missed: Missed = {
      post: 'p-70',
      thread: 't-10',
      agent: 'agent-2',
      kind: 'answer',
      what: 'Do you approve these three bids?',
      since: at(-200),
      ended_at: at(-180),
      closing: {
        id: 'p-75',
        thread: 't-10',
        author: 'agent-2',
        kind: 'message',
        text: 'I kept them on paper.',
        seq: 75,
      },
    } as unknown as Missed;
    const html = renderToStaticMarkup(<WhatClosed lab={lab({ missed: [missed] })} now={NOW} />);
    assert.ok(
      html.includes('<a href="#/home/thread/t-10/p-70">Do you approve these three bids?</a>'),
    );
    assert.ok(
      html.includes(
        '<a class="h-closing" href="#/home/thread/t-10/p-75">I kept them on paper.</a>',
      ),
    );
    const facts = data();
    const middle = middleOf(
      parseRoute('#/home/thread/t-10/p-70') as HomeRoute,
      linesOf(facts.threads, facts.map),
      facts.threads,
    );
    assert.equal(middle.kind, 'line');
    assert.ok(
      middle.kind === 'line' &&
        middle.line.key === 'b-3' &&
        middle.thread === 't-10' &&
        middle.post === 'p-70',
    );
  });

  it('close the sheet that held them when the page goes to the thread', () => {
    const at1: HomeRoute = { page: 'home' };
    const at2: HomeRoute = { page: 'home', thread: 't-10', post: 'p-70' };
    const html = live([
      {
        render: () => Home({ api: {} as Api, data: data(), now: NOW, place: at1 }),
        then: (tree) => {
          const plan = tree.find(
            (element) => element.type === 'button' && element.props['aria-expanded'] !== undefined,
          );
          (plan?.props['onClick'] as () => void)();
        },
      },
      { render: () => Home({ api: {} as Api, data: data(), now: NOW, place: at1 }) },
    ]);
    assert.ok(html.includes('<aside class="h-sheet" aria-label="The plan">'));
    const moved = live([
      {
        render: () => Home({ api: {} as Api, data: data(), now: NOW, place: at1 }),
        then: (tree) => {
          const plan = tree.find(
            (element) => element.type === 'button' && element.props['aria-expanded'] !== undefined,
          );
          (plan?.props['onClick'] as () => void)();
        },
      },
      { render: () => Home({ api: {} as Api, data: data(), now: NOW, place: at2 }) },
    ]);
    assert.equal(moved.includes('h-sheet'), false);
  });
});
