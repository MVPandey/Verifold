import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { isValidElement, useState } from 'react';
import type { ReactElement, ReactNode } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

import { NO_CANDIDATES, NO_MAP } from '../src/api/client.ts';
import type { Api } from '../src/api/client.ts';
import type {
  AgentView,
  BranchView,
  Changes,
  LabView,
  MapView,
  ResultCheck,
  ThreadChanges,
  ThreadSummary,
} from '../src/api/types.ts';
import { dayClock } from '../src/model/format.ts';
import { middleOf } from '../src/model/line.ts';
import { parseRoute } from '../src/model/route.ts';
import type { HomeRoute } from '../src/model/route.ts';
import { periodLine, todayOf } from '../src/model/today.ts';
import type { Piece, TodayLine } from '../src/model/today.ts';
import { linesOf } from '../src/model/work.ts';
import type { WorkFacts } from '../src/model/work.ts';
import type { PageProps } from '../src/ui/hooks.ts';
import { Home } from '../src/ui/Home.tsx';
import { Today } from '../src/ui/Today.tsx';
import { agentView, labView, summary } from './fixtures.ts';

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
const MERIDIAN = named('agent-3', 'Meridian');
const FINCH = named('agent-4', 'Finch');
const AGENTS = [COORDINATOR, COURTLINE, MERIDIAN, FINCH];

function thread(id: string, title: string, changes: Partial<ThreadSummary> = {}): ThreadSummary {
  return summary({
    thread: { id, title, opened_by: 'agent-2' },
    last_at: at(-10),
    latest: {
      id: `p-${id.slice(2)}00`,
      thread: id,
      author: 'agent-2',
      kind: 'message',
      text: 'On it.',
      seq: 1,
      at: at(-10),
    },
    ...changes,
  });
}

/**
 * The lab's threads: "Company earnings" with one thread, which Courtline works on, "Polls and public data" with three,
 * "Sports scores" with one of those three, the dropped "Crypto prices", and one thread on no branch.
 */
const THREADS = [
  summary({ thread: { id: 't-1', title: 'The question', opened_by: 'person' }, last_at: at(-1) }),
  thread('t-3', 'Earnings calls against the analysts’ consensus', { team: ['agent-2'] }),
  thread('t-5', 'Weather observations and executable bids', { checked: 2, not_checked: 4 }),
  thread('t-6', 'Weekly TSA passenger forecasts', { not_checked: 3 }),
  thread('t-7', 'Final scores of last week’s games', { checked: 1, not_checked: 1 }),
  thread('t-11', 'Crypto funding rates', { disputed: 1 }),
  thread('t-12', 'Kalshi fee schedule'),
];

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
    idea_list: threads.map((one, index) => ({
      id: `p-${String(500 + index)}${id.slice(2)}`,
      thread: one,
      author: 'agent-2',
      at: at(-900),
      text: 'An idea.',
      tries: [],
    })),
    ...changes,
  };
}

/** The coordinator's reading dropped "Crypto prices" `minutes` ago. */
function map(minutes = 120): MapView {
  return {
    ...NO_MAP,
    branches: [
      branch('b-1', 'Company earnings', ['t-3']),
      branch('b-3', 'Polls and public data', ['t-5', 't-6', 't-7']),
      branch('b-5', 'Sports scores', ['t-7']),
      branch('b-4', 'Crypto prices', ['t-11'], {
        retired: true,
        retired_by: 'p-60',
        retirement: {
          id: 'p-60',
          thread: 't-1',
          author: 'agent-1',
          at: at(-minutes),
          text: 'A finding did not hold.',
        },
      }),
    ],
  };
}

/** The same map without the dropped line. */
const KEPT: MapView = { ...NO_MAP, branches: map().branches.slice(0, 3) };

/** The changes of one thread. */
function changed(id: string, counts: Partial<ThreadChanges> = {}): ThreadChanges {
  return {
    thread: id,
    results: 0,
    confirmed: 0,
    failed: 0,
    confirmed_posts: [],
    failed_posts: [],
    ...counts,
  };
}

/** A result of the thread and the check of `checker` that decides it, `minutes` ago. */
function decided(id: number, threadId: string, checker: string, minutes: number): ResultCheck {
  return {
    result: { id: `p-${String(id)}`, thread: threadId, author: 'agent-2', at: at(-minutes - 30) },
    check: { id: `p-${String(id + 1)}`, thread: threadId, author: checker, at: at(-minutes) },
  };
}

/** A lab that opened 16 h ago, so the period is the whole lab. */
function lab(threads: readonly ThreadChanges[] = [], changes: Partial<LabView> = {}): LabView {
  const opened = changes.opened_at ?? '2026-11-06T14:00:00Z';
  return labView({ agents: AGENTS, changes: { start: opened, threads }, ...changes });
}

function facts(given: LabView = lab(), branches: MapView = map(), threads = THREADS): WorkFacts {
  return { lab: given, threads, needs: [], map: branches };
}

/** Return the words of a sentence without its links. */
function textOf(pieces: readonly Piece[]): string {
  return pieces.map((piece) => (typeof piece === 'string' ? piece : piece.text)).join('');
}

/** Return the line of a line of work in Today without its links, by the line's key, or `null` when it has none. */
function sentence(threads: readonly ThreadChanges[], key: string): string | null {
  const found = todayOf(facts(lab(threads)), NOW).lines.find((item) => item.line.key === key);
  return found ? `${found.line.name}: ${textOf(found.said)}` : null;
}

/** Return the lines of Today as the person reads them, without the tags. */
function shown(given: WorkFacts): readonly string[] {
  const html = renderToStaticMarkup(<Today facts={given} now={NOW} />);
  return [...html.matchAll(/<p class="t-line">(.*?)<\/p>/g)].map((match) =>
    (match[1] ?? '').replace(/<[^>]+>/g, ''),
  );
}

describe('the sentences of Today', () => {
  it('says how many findings held, and who tested them while the server names every test', () => {
    assert.equal(
      sentence(
        [changed('t-3', { confirmed: 1, confirmed_posts: [decided(30, 't-3', 'agent-3', 9)] })],
        'b-1',
      ),
      'Company earnings: 1 finding held when another agent tested it.',
    );
    const three = [
      decided(30, 't-3', 'agent-3', 50),
      decided(32, 't-3', 'agent-4', 40),
      decided(34, 't-3', 'agent-3', 9),
    ];
    assert.equal(
      sentence([changed('t-3', { confirmed: 3, confirmed_posts: three })], 'b-1'),
      'Company earnings: 3 findings held when other agents tested them.',
    );
    const one = three.map((item) => ({ ...item, check: { ...item.check, author: 'agent-3' } }));
    assert.equal(
      sentence([changed('t-3', { confirmed: 3, confirmed_posts: one })], 'b-1'),
      'Company earnings: 3 findings held when another agent tested them.',
    );
    // The server names three tests of each thread at most, so the fourth tester is not known.
    assert.equal(
      sentence([changed('t-3', { confirmed: 4, confirmed_posts: one })], 'b-1'),
      'Company earnings: 4 findings held when they were tested.',
    );
  });

  it('says how many findings did not hold', () => {
    assert.equal(
      sentence(
        [changed('t-3', { failed: 1, failed_posts: [decided(30, 't-3', 'agent-4', 9)] })],
        'b-1',
      ),
      'Company earnings: 1 finding did not hold when another agent tested it.',
    );
    const named = [
      decided(30, 't-3', 'agent-3', 50),
      decided(32, 't-3', 'agent-4', 40),
      decided(34, 't-3', 'agent-1', 9),
    ];
    assert.equal(
      sentence([changed('t-3', { failed: 3, failed_posts: named })], 'b-1'),
      'Company earnings: 3 findings did not hold when other agents tested them.',
    );
    assert.equal(
      sentence([changed('t-3', { failed: 5, failed_posts: named })], 'b-1'),
      'Company earnings: 5 findings did not hold when they were tested.',
    );
  });

  it('says how many findings held and how many did not hold in one sentence', () => {
    const held = [
      decided(30, 't-3', 'agent-3', 50),
      decided(32, 't-3', 'agent-4', 40),
      decided(34, 't-3', 'agent-3', 30),
    ];
    const fell = [decided(40, 't-3', 'agent-1', 9)];
    assert.equal(
      sentence(
        [changed('t-3', { confirmed: 3, failed: 1, confirmed_posts: held, failed_posts: fell })],
        'b-1',
      ),
      'Company earnings: 3 findings held and 1 did not hold when other agents tested them.',
    );
    assert.equal(
      sentence(
        [
          changed('t-3', {
            confirmed: 1,
            failed: 1,
            confirmed_posts: held.slice(0, 1),
            failed_posts: [decided(40, 't-3', 'agent-3', 9)],
          }),
        ],
        'b-1',
      ),
      'Company earnings: 1 finding held and 1 did not hold when another agent tested them.',
    );
    assert.equal(
      sentence(
        [changed('t-3', { confirmed: 4, failed: 1, confirmed_posts: held, failed_posts: fell })],
        'b-1',
      ),
      'Company earnings: 4 findings held and 1 did not hold when they were tested.',
    );
  });

  it('names the person as the tester of the person’s own check, and never calls the person another agent', () => {
    assert.equal(
      sentence(
        [changed('t-3', { confirmed: 1, confirmed_posts: [decided(30, 't-3', 'person', 9)] })],
        'b-1',
      ),
      'Company earnings: 1 finding held when you tested it.',
    );
    assert.equal(
      sentence(
        [
          changed('t-3', {
            failed: 2,
            failed_posts: [decided(30, 't-3', 'person', 40), decided(32, 't-3', 'person', 9)],
          }),
        ],
        'b-1',
      ),
      'Company earnings: 2 findings did not hold when you tested them.',
    );
    const mixed = [decided(30, 't-3', 'person', 40), decided(32, 't-3', 'agent-3', 9)];
    assert.equal(
      sentence([changed('t-3', { confirmed: 2, confirmed_posts: mixed })], 'b-1'),
      'Company earnings: 2 findings held when you and another agent tested them.',
    );
    assert.equal(
      sentence(
        [
          changed('t-3', {
            confirmed: 2,
            failed: 1,
            confirmed_posts: mixed,
            failed_posts: [decided(40, 't-3', 'agent-4', 5)],
          }),
        ],
        'b-1',
      ),
      'Company earnings: 2 findings held and 1 did not hold when you and other agents tested them.',
    );
    // A tester that the server does not name may be the person, so the sentence names nobody.
    assert.equal(
      sentence([changed('t-3', { confirmed: 2, confirmed_posts: mixed.slice(1) })], 'b-1'),
      'Company earnings: 2 findings held when they were tested.',
    );
  });

  it('counts the findings that were posted while nothing on the line was tested', () => {
    assert.equal(
      sentence([changed('t-3', { results: 1 })], 'b-1'),
      'Company earnings: 1 finding was posted.',
    );
    assert.equal(
      sentence([changed('t-3', { results: 5 })], 'b-1'),
      'Company earnings: 5 findings were posted.',
    );
    // Findings that were tested take the place of the ones that were posted.
    assert.equal(
      sentence(
        [
          changed('t-3', {
            results: 5,
            confirmed: 1,
            confirmed_posts: [decided(30, 't-3', 'agent-3', 9)],
          }),
        ],
        'b-1',
      ),
      'Company earnings: 1 finding held when another agent tested it.',
    );
  });

  it('sums the threads of a line, and counts a thread that is on two lines on both', () => {
    const threads = [
      changed('t-5', {
        results: 2,
        confirmed: 2,
        confirmed_posts: [decided(50, 't-5', 'agent-3', 60), decided(52, 't-5', 'agent-4', 50)],
      }),
      changed('t-6', { results: 3 }),
      changed('t-7', { confirmed: 1, confirmed_posts: [decided(70, 't-7', 'agent-3', 9)] }),
    ];
    assert.equal(
      sentence(threads, 'b-3'),
      'Polls and public data: 3 findings held when other agents tested them.',
    );
    assert.equal(
      sentence(threads, 'b-5'),
      'Sports scores: 1 finding held when another agent tested it.',
    );
    // The question's thread is no line of work, so a change there is on no line.
    assert.deepEqual(todayOf(facts(lab([changed('t-1', { results: 1 })]), KEPT), NOW).lines, []);
  });

  it('says who dropped a line in the period, in the words of its reading, under the reading’s author', () => {
    assert.deepEqual(shown(facts()), [
      'Crypto prices: Coordinator dropped it 2 h ago: A finding did not hold.',
    ]);
    const html = renderToStaticMarkup(<Today facts={facts()} now={NOW} />);
    assert.ok(
      html.includes('<b>Coordinator</b></button> dropped it 2 h ago: A finding did not hold.</p>'),
    );
    assert.ok(
      html.includes(
        '<p class="t-line"><a href="#/home/line/b-4">Crypto prices</a>: <button type="button" class="h-asker h-open"><span class="h-face">',
      ),
    );
    // A line that a finding failed on and that was dropped names the line once as a link.
    const failed = [
      changed('t-11', { failed: 1, failed_posts: [decided(110, 't-11', 'agent-4', 180)] }),
    ];
    assert.deepEqual(shown(facts(lab(failed))), [
      'Crypto prices: 1 finding did not hold when another agent tested it. Coordinator dropped Crypto prices 2 h ago: A finding did not hold.',
    ]);
    // A line that was dropped before the period is not in Today.
    const older = lab([], {
      opened_at: '2026-11-05T10:00:00Z',
      changes: { start: at(-24 * 60 - 5), threads: [] },
    });
    assert.deepEqual(todayOf(facts(older, map(30 * 60)), NOW).lines, []);
    assert.equal(todayOf(facts(older, map(60)), NOW).lines.length, 1);
  });
});

describe('the lines of Today', () => {
  /** A change on every line: Company earnings, Polls and public data, Sports scores, and Other work. */
  const EVERY = [
    changed('t-3', { results: 1 }),
    changed('t-5', { results: 2 }),
    changed('t-7', { results: 1 }),
    changed('t-12', { results: 4 }),
  ];

  it('keeps the order of the rows of The work, where a dropped line comes before a quiet one', () => {
    const lines = todayOf(facts(lab(EVERY)), NOW).lines.map((item: TodayLine) => item.line.name);
    assert.deepEqual(lines, [
      'Company earnings',
      'Polls and public data',
      'Sports scores',
      'Crypto prices',
      'Other work',
    ]);
    // The order of the lines themselves puts the dropped line last, and The work does not.
    assert.deepEqual(
      linesOf(THREADS, map()).map((line) => line.name),
      ['Company earnings', 'Polls and public data', 'Sports scores', 'Other work', 'Crypto prices'],
    );
  });

  it('shows three lines, then "and N more", and on a narrow screen one line, then "and N more"', () => {
    const html = renderToStaticMarkup(<Today facts={facts(lab(EVERY))} now={NOW} />);
    assert.equal(html.match(/<li/g)?.length, 3);
    assert.equal(html.match(/<li class="t-later">/g)?.length, 2);
    assert.ok(
      html.includes(
        '<button type="button" class="linkbtn h-link t-more t-wide" aria-expanded="false">and 2 more</button><button type="button" class="linkbtn h-link t-more t-narrow" aria-expanded="false">and 4 more</button>',
      ),
    );
    // With two lines, the wide screen shows both, and the narrow one shows the first.
    const two = renderToStaticMarkup(<Today facts={facts(lab(EVERY.slice(0, 1)))} now={NOW} />);
    assert.equal(two.includes('t-wide'), false);
    assert.ok(two.includes('>and 1 more</button>'));
    // With one line there is nothing more.
    const one = facts(lab(EVERY.slice(0, 1)), KEPT);
    assert.equal(renderToStaticMarkup(<Today facts={one} now={NOW} />).includes('t-more'), false);
  });

  it('shows every line after a press on "and N more"', () => {
    const given = facts(lab(EVERY));
    function Probe(): ReactElement {
      const [pressed, press] = useState(false);
      const section = Today({ facts: given, now: NOW });
      if (!pressed) {
        const more = elementsOf(section).find(
          (element) => typeof element.props['onUnfold'] === 'function',
        );
        (more?.props['onUnfold'] as () => void)();
        press(true);
      }
      return section;
    }
    const html = renderToStaticMarkup(<Probe />);
    assert.equal(html.match(/<li>/g)?.length, 5);
    assert.equal(html.includes('t-more'), false);
  });

  it('says that nothing is to report, and from when the lines are counted', () => {
    const html = renderToStaticMarkup(<Today facts={facts(lab(), KEPT)} now={NOW} />);
    assert.ok(
      html.includes(
        '<h2 class="h-label">Today</h2><div class="h-body"><p class="t-none">Nothing to report yet.</p><p class="t-from">Counted since the lab began.</p></div>',
      ),
    );
    // An older server sends no changes, so the page says nothing of a period.
    const none = labView({ agents: AGENTS });
    assert.ok(
      renderToStaticMarkup(<Today facts={facts(none)} now={NOW} />).includes(
        'Nothing to report yet.</p></div>',
      ),
    );
  });
});

describe('the period of Today', () => {
  const start = at(-24 * 60 - 5);
  const changes: Changes = { start, threads: [] };

  it('counts since the lab began while the lab is younger than a day, also when it ended', () => {
    assert.equal(periodLine(lab(), lab().changes as Changes, NOW), 'Counted since the lab began.');
    const closed = lab([], { state: 'closed' });
    assert.equal(
      periodLine(closed, closed.changes as Changes, NOW),
      'Counted since the lab began.',
    );
  });

  it('counts over the 24 hours up to the lab’s newest post, which names its start, in an older lab', () => {
    const older = lab([], { opened_at: '2026-11-05T10:00:00Z', changes });
    assert.equal(
      periodLine(older, changes, NOW),
      `Counted over the 24 hours since ${dayClock(start, NOW)}.`,
    );
    assert.ok(dayClock(start, NOW).startsWith('Nov '));
  });

  it('counts over the lab’s last 24 hours in a lab that ended', () => {
    // The lab ran out of time three days ago, and its newest post came then.
    const old = new Date(NOW.getTime() - 3 * 24 * 60 * 60_000 - 25 * 60 * 60_000).toISOString();
    const ended: Changes = { start: old, threads: [] };
    const ways: readonly Partial<LabView>[] = [
      { out_of_time: true },
      { state: 'closed' },
      { limit: 'tokens' },
    ];
    for (const over of ways) {
      const given = lab([], { opened_at: '2026-11-01T10:00:00Z', changes: ended, ...over });
      assert.equal(
        periodLine(given, ended, NOW),
        `Counted over the lab’s last 24 hours, since ${dayClock(old, NOW)}.`,
      );
    }
  });
});

describe('the links of Today', () => {
  const held = [decided(50, 't-5', 'agent-3', 60), decided(52, 't-5', 'agent-4', 50)];
  const newer = decided(70, 't-7', 'agent-3', 9);
  const fell = decided(60, 't-6', 'agent-4', 30);

  it('leads from the line’s name to the line, and from what held or did not hold to the newest test that decides it', () => {
    const threads = [
      changed('t-5', { confirmed: 2, confirmed_posts: held }),
      changed('t-6', { failed: 1, failed_posts: [fell] }),
      changed('t-7', { confirmed: 1, confirmed_posts: [newer] }),
    ];
    const html = renderToStaticMarkup(<Today facts={facts(lab(threads))} now={NOW} />);
    assert.ok(
      html.includes(
        '<p class="t-line"><a href="#/home/line/b-3">Polls and public data</a>: <a href="#/home/line/b-3/t-7/p-71">3 findings held</a> and <a href="#/home/line/b-3/t-6/p-61">1 did not hold</a> when other agents tested them.</p>',
      ),
    );
    // The same thread on another line opens the test in that line.
    assert.ok(
      html.includes(
        '<a href="#/home/line/b-5">Sports scores</a>: <a href="#/home/line/b-5/t-7/p-71">1 finding held</a> when another agent tested it.',
      ),
    );
    // Each link opens its place on the page.
    const lines = linesOf(THREADS, map());
    const opened = middleOf(parseRoute('#/home/line/b-3/t-7/p-71') as HomeRoute, lines, THREADS);
    assert.equal(
      opened.kind === 'line' ? [opened.line.key, opened.thread, opened.post].join() : '',
      'b-3,t-7,p-71',
    );
  });

  it('opens the thread by itself in a lab without a branch', () => {
    const threads = [changed('t-6', { failed: 1, failed_posts: [fell] })];
    const html = renderToStaticMarkup(<Today facts={facts(lab(threads), NO_MAP)} now={NOW} />);
    assert.ok(
      html.includes(
        '<a href="#/home/thread/t-6">Weekly TSA passenger forecasts</a>: <a href="#/home/thread/t-6/p-61">1 finding did not hold</a> when another agent tested it.',
      ),
    );
    const opened = middleOf(
      parseRoute('#/home/thread/t-6/p-61') as HomeRoute,
      linesOf(THREADS, NO_MAP),
      THREADS,
    );
    assert.deepEqual(opened, { kind: 'thread', thread: 't-6', post: 'p-61', work: true });
  });
});

describe('Today on the first screen', () => {
  it('stands between Needs you and The work', () => {
    const data: PageProps['data'] = {
      setup: null,
      lab: lab([changed('t-3', { results: 1 })]),
      threads: THREADS,
      needs: [],
      report: null,
      reading: null,
      candidates: NO_CANDIDATES,
      conversation: null,
      desk: null,
      map: map(),
      version: 1,
      error: null,
      reload: () => undefined,
    };
    const html = renderToStaticMarkup(<Home api={{} as Api} data={data} now={NOW} />);
    const [needs, today, work] = ['>Needs you</h2>', '>Today</h2>', '>The work</h2>'].map((label) =>
      html.indexOf(label),
    );
    assert.ok(needs !== undefined && today !== undefined && work !== undefined);
    assert.ok(
      needs > 0 && needs < today && today < work,
      `${String(needs)} ${String(today)} ${String(work)}`,
    );
    assert.ok(
      html.includes('<a href="#/home/line/b-1">Company earnings</a>: 1 finding was posted.'),
    );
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
