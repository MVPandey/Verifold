import assert from 'node:assert/strict';
import { afterEach, describe, it } from 'node:test';

import { isValidElement, useState } from 'react';
import type { ReactElement, ReactNode } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

import { NO_CANDIDATES, NO_MAP } from '../src/api/client.ts';
import type { Api } from '../src/api/client.ts';
import type {
  AgentView,
  BranchView,
  DeskAction,
  DeskView,
  HeadlineView,
  LabView,
  MeasureView,
  Obstacle,
  PostRequest,
  PostView,
  RerunLine,
  ThreadSummary,
  ThreadView,
} from '../src/api/types.ts';
import { amount, draftFacts } from '../src/model/allowances.ts';
import { dayClock, grouped, money, readable } from '../src/model/format.ts';
import { numberLine, rerunFact, toldSince } from '../src/model/home.ts';
import { middleOf, wantedMark } from '../src/model/line.ts';
import { byRole } from '../src/model/roles.ts';
import type { HomeRoute } from '../src/model/route.ts';
import { idleLine, linesOf } from '../src/model/work.ts';
import type { PageProps, ThreadRead } from '../src/ui/hooks.ts';
import { Home } from '../src/ui/Home.tsx';
import { Obstacles, ReadingCard, ReportCard } from '../src/ui/LabPage.tsx';
import { Plan, Running } from '../src/ui/Plan.tsx';
import { SideThreads, Work } from '../src/ui/Work.tsx';
import {
  DEFAULTS,
  FINDINGS,
  HARNESSES,
  agentView,
  labView,
  postView,
  result,
  summary,
} from './fixtures.ts';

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
    turn_ended_at: at(-40),
    ...changes,
  });
}

/** The coordinator and the desk show by their roles outside an opened thread. */
const QUILL = named('agent-1', 'Quill', { coordinator: true });
const FINCH = named('agent-2', 'Finch');
const MERIDIAN = named('agent-3', 'Meridian');
const COURTLINE = named('agent-4', 'Courtline');
const TAMARACK = named('agent-5', 'Tamarack');
const TESSEL = named('agent-8', 'Tessel', { desk: true });
const AGENTS = [QUILL, FINCH, MERIDIAN, COURTLINE, TAMARACK, TESSEL];

/** The words that the first screen never shows: the seats' own names, harnesses, and models. */
const HIDDEN = ['Quill', 'Tessel', 'Codex', 'gpt-6.2'];

function measure(changes: Partial<MeasureView> = {}): MeasureView {
  return {
    post: 'p-30',
    thread: 't-3',
    by: 'agent-2',
    label: 'Account value',
    value: '397.6',
    unit: '$',
    as_of: at(-720),
    rerun_by: [],
    rerun_failed_by: [],
    standing: 'open',
    ...changes,
  };
}

function headline(
  changes: Partial<MeasureView> = {},
  more: Partial<HeadlineView> = {},
): HeadlineView {
  return {
    label: 'Account value',
    post: 'p-2',
    named_by: 'person',
    named_at: at(-900),
    why: '',
    measure: measure(changes),
    first: measure({ post: 'p-12', value: '400', as_of: at(-960) }),
    change: '-2.40',
    ...more,
  };
}

const CHAT = { id: 't-20', title: 'The person and the desk', opened_by: 'person', desk: true };

/** A thread of the lab's work, whose newest post came `minutes` ago. */
function thread(
  id: string,
  title: string,
  minutes: number,
  changes: Partial<ThreadSummary> = {},
): ThreadSummary {
  return summary({
    thread: { id, title, opened_by: 'agent-2' },
    last_at: at(-minutes),
    latest: {
      id: `p-${id.slice(2)}0`,
      thread: id,
      author: 'agent-2',
      kind: 'message',
      text: 'On it.',
      seq: 5,
    },
    ...changes,
  });
}

/** The open thread: the coordinator opened it for the person, it has a Breakthrough, two tasks, and links. */
const POLLS = thread('t-10', 'Presidential approval before the Thursday fixing', 8, {
  thread: {
    id: 't-10',
    title: 'Presidential approval before the Thursday fixing',
    opened_by: 'agent-1',
    for_person: true,
  },
  team: ['agent-3'],
  checked: 3,
  not_checked: 9,
  builds_on_threads: [{ thread: 't-6', agents: ['agent-5'], count: 2 }],
  built_on_by_threads: [{ thread: 't-12', agents: ['agent-2'], count: 1 }],
  tasks: [
    {
      task: 'p-120',
      author: 'agent-3',
      text: 'Pull the polling table at 15:00 UTC.',
      state: 'claimed',
      agent: 'agent-5',
      until: at(14),
    },
    {
      task: 'p-121',
      author: 'agent-3',
      text: 'Rerun the settlement rule against the last eight fixings.',
      state: 'open',
      agent: null,
      until: null,
    },
  ],
});
const TSA = thread('t-6', 'Weekly TSA passenger forecasts', 400, { not_checked: 3 });
const SOFR = thread('t-12', 'SOFR futures against the dot plot', 300, { not_checked: 5 });
const FEES = summary({
  thread: { id: 't-30', title: 'Who checks the fee schedule', opened_by: 'agent-2' },
  members: ['agent-2', 'agent-4'],
  posts: 6,
  last_at: at(-50),
  latest: {
    id: 'p-130',
    thread: 't-30',
    author: 'agent-4',
    kind: 'message',
    text: 'Me.',
    seq: 130,
  },
  open_asks: 1,
});
const SPLIT = summary({
  thread: { id: 't-31', title: 'Splitting the earnings markets', opened_by: 'agent-3' },
  members: ['agent-3', 'agent-1', 'agent-5'],
  posts: 11,
  last_at: at(-200),
  latest: {
    id: 'p-60',
    thread: 't-31',
    author: 'agent-3',
    kind: 'message',
    text: 'Done.',
    seq: 60,
  },
});
const QUESTION = summary({ thread: { id: 't-1', title: 'The question', opened_by: 'person' } });
const THREADS = [QUESTION, TSA, POLLS, SOFR, summary({ thread: CHAT }), FEES, SPLIT];

function branch(id: string, title: string, threads: readonly string[]): BranchView {
  return {
    id,
    title,
    added_by: 'p-5',
    idea_list: threads.map((one, index) => ({
      id: `p-${String(500 + index)}${id.slice(2)}`,
      thread: one,
      author: 'agent-2',
      at: at(-600),
      text: 'An idea.',
      tries: [],
    })),
  };
}

const MAP = {
  ...NO_MAP,
  branches: [
    branch('b-3', 'Polls and public data', ['t-6', 't-10']),
    branch('b-5', 'Interest rates', ['t-12']),
  ],
};

const WANTED: RerunLine = {
  post: 'p-101',
  thread: 't-10',
  asked_by: ['agent-4'],
  asked_at: at(-12),
  taken_by: [],
  held_by: [],
  open_to: 'any',
};

function ruledOut(
  id: string,
  threadId: string,
  text: string,
  state: Obstacle['state'] = 'open',
): Obstacle {
  return {
    post: { id, thread: threadId, author: 'agent-5', kind: 'ruled_out', text },
    at: at(-300),
    standing: 'open',
    state,
    builders:
      state === 'open'
        ? []
        : [{ id: 'p-160', thread: threadId, author: 'agent-3', kind: 'plan', text: 'A plan.' }],
  };
}

const OBSTACLES = [
  ruledOut('p-150', 't-12', 'The dot plot is public a week before the market opens.'),
  ruledOut('p-151', 't-6', 'The TSA count comes a day late.', 'taken_up'),
];

function lab(changes: Partial<LabView> = {}): LabView {
  return labView({
    question: 'Maximize the value of my Kalshi account.',
    agents: AGENTS,
    ends_at: at(590),
    ...changes,
  });
}

/** A message of the desk chat, `minutes` ago. */
function chat(id: string, author: string, text: string, minutes: number, body = ''): PostView {
  return {
    ...postView(
      result(id, { kind: 'message', thread: CHAT.id, author, text, body }),
      Number(id.slice(2)),
    ),
    at: at(-minutes),
  };
}

function deed(on: string, kind: DeskAction['kind'], changes: Partial<DeskAction> = {}): DeskAction {
  return {
    on,
    at: at(-800),
    kind,
    post: null,
    thread: null,
    agent: null,
    deliverable: null,
    change: null,
    ends_at: null,
    ...changes,
  };
}

/** The desk chat: two messages of the person on which the desk acted, and one that it only answered. */
const DESK: DeskView = {
  desk: 'agent-8',
  thread: {
    thread: CHAT,
    watching: false,
    members: [],
    posts: [
      chat('p-70', 'person', 'Tell the lab that no order needs my approval.', 840),
      chat('p-71', 'agent-8', 'I posted it in the question’s thread.', 838),
      chat(
        'p-80',
        'person',
        'High risk is fine if the idea is sound.',
        300,
        'Aim for $1,000 first.',
      ),
      chat('p-81', 'agent-8', 'Passed on, and I set your milestones.', 298),
      chat('p-90', 'person', 'Where do we stand?', 20),
      chat('p-91', 'agent-8', 'Two lines found something.', 19),
    ],
  },
  actions: [
    deed('p-70', 'post', { post: 'p-72', thread: 't-1' }),
    deed('p-80', 'post', { post: 'p-82', thread: 't-1' }),
    deed('p-80', 'milestones', { milestones: { values: ['1000', '10000'], unit: '$' } }),
  ],
};

/** The coordinator's reading of the question. */
const READING: PostView = {
  ...postView(
    result('p-40', {
      thread: 't-1',
      author: 'agent-1',
      kind: 'reading',
      text: 'We read the value as dollars at the end of the lab.',
      body: 'Branches: polls, rates.',
    }),
    40,
  ),
  at: at(-850),
};

/** The coordinator's newest report. */
const REPORT: PostView = {
  ...postView(
    result('p-140', {
      thread: 't-1',
      author: 'agent-1',
      kind: 'report',
      text: 'Two lines hold a tested finding.',
      body: 'Polls lead on paper.',
    }),
    140,
  ),
  at: at(-45),
};

function data(given: LabView = lab(), changes: Partial<PageProps['data']> = {}): PageProps['data'] {
  return {
    setup: {
      folder: '~/code/kalshi',
      harnesses: HARNESSES,
      question: given.question,
      defaults: DEFAULTS,
      defaults_from: null,
      findings_deliverable: FINDINGS,
    },
    lab: given,
    threads: THREADS,
    needs: [],
    report: null,
    reading: null,
    candidates: NO_CANDIDATES,
    conversation: null,
    desk: DESK,
    map: MAP,
    version: 1,
    error: null,
    reload: () => undefined,
    ...changes,
  };
}

/** The data as the first screen passes it to its parts: the two seats by their roles. */
function shown(given: PageProps['data']): PageProps['data'] {
  return { ...given, lab: { ...given.lab, agents: byRole(given.lab.agents) } };
}

function page(
  given: PageProps['data'] = data(),
  where?: HomeRoute,
  view: ThreadView | null = null,
): string {
  const read: ThreadRead = { view, error: null };
  return renderToStaticMarkup(
    where ? (
      <Home api={{} as Api} data={given} now={NOW} place={where} read={read} />
    ) : (
      <Home api={{} as Api} data={given} now={NOW} />
    ),
  );
}

/** Return the part of a page's markup from one text to the next, or to the end. */
function between(html: string, from: string, to?: string): string {
  const start = html.indexOf(from);
  assert.ok(start >= 0, `The page has no "${from}".`);
  const end = to ? html.indexOf(to, start + from.length) : -1;
  return html.slice(start, end < 0 ? undefined : end);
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

/** Return the page after the last of some moments, with the state that the component kept through them. */
function live(
  moments: readonly {
    readonly render: () => ReactElement | null;
    readonly then?: (tree: readonly Rendered[]) => void;
  }[],
): string {
  function Probe(): ReactElement | null {
    const [step, next] = useState(0);
    const moment = moments[step];
    if (!moment) return null;
    const shownNow = moment.render();
    if (step < moments.length - 1) {
      moment.then?.(elementsOf(shownNow));
      next(step + 1);
    }
    return shownNow;
  }
  return renderToStaticMarkup(<Probe />);
}

/** Return what a component renders, read while React renders it, so that its hooks run. */
function treeOf(render: () => ReactElement | null): readonly Rendered[] {
  let tree: readonly Rendered[] = [];
  function Probe(): ReactElement | null {
    const shownNow = render();
    tree = elementsOf(shownNow);
    return shownNow;
  }
  renderToStaticMarkup(<Probe />);
  return tree;
}

/** Return the one element of a component's type in a tree. */
function one(tree: readonly Rendered[], type: unknown): Rendered {
  const found = tree.find((element) => element.type === type);
  assert.ok(found, 'The tree has no such element.');
  return found;
}

/** Return the first screen with a sheet open, by a call of the prop that opens it on a part of the page. */
function withSheet(given: PageProps['data'], open: (tree: readonly Rendered[]) => void): string {
  const home = (): ReactElement => Home({ api: {} as Api, data: given, now: NOW });
  return live([{ render: home, then: open }, { render: home }]);
}

/** Let the browser's storage say that the person saw each thread up to these posts. */
function seenUpTo(seen: Readonly<Record<string, number>>): void {
  Object.assign(globalThis, {
    window: { localStorage: { getItem: () => JSON.stringify(seen), setItem: () => undefined } },
  });
}

afterEach(() => {
  Reflect.deleteProperty(globalThis, 'window');
});

describe('the number line says what the number is and whether another agent reran it', () => {
  it('shows the headline’s label in small type with the number', () => {
    const html = page(data(lab({ headline_number: headline() })));
    assert.ok(html.includes('<b>$397.60</b><span class="h-what">Account value</span>'));
    assert.equal(numberLine(headline(), AGENTS, NOW)?.label, 'Account value');
  });

  it('says that no other agent reran it, after when it was last checked', () => {
    const html = page(data(lab({ headline_number: headline() })));
    assert.ok(
      html.includes(
        '<span class="h-checked">last checked 12 h ago. <span class="h-rerun quiet">No other agent reran it.</span></span>',
      ),
    );
  });

  it('says who reran it and that it held, or that it did not hold, in the lab page’s tones', () => {
    const agents = byRole(AGENTS);
    assert.deepEqual(rerunFact(measure({ rerun_by: ['agent-3'] }), agents), {
      text: 'Meridian reran it, and it held.',
      tone: 'good',
    });
    assert.deepEqual(
      rerunFact(measure({ rerun_failed_by: ['agent-4'], standing: 'disputed' }), agents),
      {
        text: 'Courtline reran it, and it did not hold.',
        tone: 'bad',
      },
    );
    assert.deepEqual(
      rerunFact(
        measure({ rerun_by: ['agent-3'], rerun_failed_by: ['agent-4'], standing: 'disputed' }),
        agents,
      ),
      {
        text: 'Meridian reran it, and it held. Courtline reran it, and it did not hold.',
        tone: 'bad',
      },
    );
    assert.deepEqual(rerunFact(measure({ rerun_by: ['agent-3', 'agent-4', 'agent-5'] }), agents), {
      text: 'Meridian, Courtline, and Tamarack reran it, and it held.',
      tone: 'good',
    });
    const html = page(data(lab({ headline_number: headline({ rerun_failed_by: ['agent-4'] }) })));
    assert.ok(
      html.includes('<span class="h-rerun bad">Courtline reran it, and it did not hold.</span>'),
    );
  });

  it('says that it is disputed while no rerun of it failed', () => {
    const agents = byRole(AGENTS);
    assert.deepEqual(rerunFact(measure({ standing: 'disputed' }), agents), {
      text: 'No other agent reran it. It is disputed.',
      tone: 'quiet',
    });
    assert.deepEqual(rerunFact(measure({ rerun_by: ['agent-3'], standing: 'disputed' }), agents), {
      text: 'Meridian reran it, and it held. It is disputed.',
      tone: 'quiet',
    });
  });

  it('names the coordinator by its role, and never by its own name or its seat', () => {
    const html = page(data(lab({ headline_number: headline({ rerun_by: ['agent-1'] }) })));
    assert.ok(html.includes('Coordinator reran it, and it held.'));
    const top = between(html, '<header class="h-top">', '</header>');
    for (const word of HIDDEN) assert.equal(top.includes(word), false, word);
  });

  it('keeps who named the label, and why, in the plan when the coordinator named it', () => {
    const named = lab({
      headline_number: headline({}, { named_by: 'agent-1', why: 'The question asks for dollars.' }),
    });
    const html = renderToStaticMarkup(
      <Plan lab={shown(data(named)).lab} now={NOW} api={{} as Api} reload={() => undefined} />,
    );
    assert.ok(html.includes('Coordinator, the coordinator, named it'));
    assert.ok(html.includes('Why: The question asks for dollars.'));
  });
});

describe('amounts as a person writes them', () => {
  it('puts a comma between each group of three digits, and changes no digit', () => {
    assert.equal(readable('1000'), '1,000');
    assert.equal(readable('10000.5'), '10,000.50');
    assert.equal(readable('-1234.5'), '-1,234.50');
    assert.equal(readable('999.999'), '1,000');
    assert.equal(readable('1234567890123.456'), '1,234,567,890,123.46');
    assert.equal(grouped('-1234567.000001'), '-1,234,567.000001');
    assert.equal(grouped('999'), '999');
  });

  it('leaves a value under 1 and a text that is no plain decimal as they are', () => {
    assert.equal(readable('0.5'), '0.5');
    assert.equal(readable('0.000012345'), '0.00001235');
    assert.equal(readable('-0.0004567'), '-0.0004567');
    assert.equal(grouped('1E+3'), '1E+3');
    assert.equal(grouped('1,000'), '1,000');
  });

  it('writes a unit that is not money after the number, and money with two digits after the point', () => {
    assert.equal(amount('12345', 'tokens'), '12,345 tokens');
    assert.equal(amount('10000.5', 'USD'), '10,000.5 USD');
    assert.equal(amount('10000.5', '$'), '$10,000.5');
    assert.equal(money(1234.5), '$1,234.50');
    assert.equal(money(0.37), '$0.37');
  });

  it('writes the amounts of the first screen with commas: the number, the change, the start, and a draft', () => {
    const big = headline(
      { value: '10000.5' },
      { first: measure({ value: '1000' }), change: '9000.5' },
    );
    const html = page(data(lab({ headline_number: big })));
    assert.ok(html.includes('<b>$10,000.50</b>'));
    assert.ok(html.includes('up $9,000.50 since the first report'));
    assert.ok(html.includes('The first report was $1,000.'));
    const terms = {
      holder: 'agent-5',
      purpose: 'Bids',
      unit: '$',
      per_action: '1000',
      total: '10000',
      ends_at: at(60),
      check_above: '2500',
    };
    assert.deepEqual(draftFacts(terms, NOW).slice(0, 2), [
      'Up to $1,000 an action',
      'Up to $10,000 in all',
    ]);
  });
});

describe('the plan: how the lab reads the question', () => {
  function plan(given: PageProps['data'], api: Api = {} as Api): string {
    const { lab: shownLab } = shown(given);
    return renderToStaticMarkup(
      <Plan
        lab={shownLab}
        now={NOW}
        api={api}
        reload={() => undefined}
        reading={given.reading ?? null}
        desk={given.desk ?? null}
        threads={THREADS}
      />,
    );
  }

  it('shows the lab page’s card of the reading under the question, with its author by its role', () => {
    const html = plan(data(lab(), { reading: READING }));
    assert.ok(html.indexOf('class="h-whole"') < html.indexOf('How the lab reads your question'));
    assert.ok(
      html.indexOf('How the lab reads your question') < html.indexOf('The headline number'),
    );
    assert.ok(html.includes('Coordinator posted it'));
    assert.ok(html.includes('We read the value as dollars at the end of the lab.'));
    // With a desk, the person corrects it through the desk.
    assert.ok(
      html.includes(
        'To correct the reading, say so in the chat with the lab. The desk passes it on to Coordinator',
      ),
    );
    assert.equal(html.includes('Reply to the reading'), false);
    for (const word of HIDDEN) assert.equal(html.includes(word), false, word);
  });

  it('says that the lab has not read the question yet', () => {
    assert.ok(
      plan(data()).includes(
        'The lab has not said how it reads your question. It opened 16 h 7 min ago.',
      ),
    );
  });

  it('takes the person’s reply to the reading in a lab without a desk, as the lab page does', async () => {
    const posted: PostRequest[] = [];
    let reloads = 0;
    const api = {
      post: (request: PostRequest) => {
        posted.push(request);
        return Promise.resolve(READING);
      },
    } as unknown as Api;
    const alone = lab({ agents: [QUILL, FINCH] });
    const tree = treeOf(() =>
      Plan({
        lab: alone,
        now: NOW,
        api,
        reload: () => (reloads += 1),
        reading: READING,
        desk: null,
      }),
    );
    const card = one(tree, ReadingCard).props;
    assert.equal(card['reading'], READING);
    await (card['onReply'] as (text: string, to: unknown) => Promise<void>)(
      'Count the fees too.',
      READING.post,
    );
    assert.equal(posted.length, 1);
    assert.equal(posted[0]?.text, 'Count the fees too.');
    assert.equal(posted[0]?.reply_to, 'p-40');
    assert.equal(reloads, 1);
    assert.ok(
      renderToStaticMarkup(
        <Plan lab={alone} now={NOW} api={api} reload={() => undefined} reading={READING} />,
      ).includes('Reply to the reading'),
    );
  });
});

describe('the plan: what the person told the lab since', () => {
  it('lists the person’s messages on which the desk acted, newest first, with what the desk did', () => {
    const told = toldSince(DESK);
    assert.deepEqual(
      told.map(({ item, actions }) => [item.post.id, actions.map((action) => action.kind)]),
      [
        ['p-80', ['post', 'milestones']],
        ['p-70', ['post']],
      ],
    );
    assert.deepEqual(toldSince(null), []);
    assert.deepEqual(toldSince({ ...DESK, actions: [] }), []);
  });

  it('shows each message as the person’s own words, with its age and the desk’s actions under it', () => {
    const given = shown(data());
    const html = renderToStaticMarkup(
      <Plan
        lab={given.lab}
        now={NOW}
        api={{} as Api}
        reload={() => undefined}
        desk={DESK}
        threads={THREADS}
      />,
    );
    const told = between(
      html,
      '<h3 class="h-kicker">What you told the lab since</h3>',
      '<h3 class="h-kicker">Your deliverables</h3>',
    );
    assert.ok(told.includes('<b>You</b><time class="h-dim"'));
    assert.ok(told.includes('>5 h ago</time>'));
    assert.ok(
      told.includes('<blockquote class="h-yours"><p>High risk is fine if the idea is sound.</p>'),
    );
    assert.ok(told.includes('Aim for $1,000 first.'));
    assert.ok(
      told.includes('Desk posted it for you in <a href="#/home/thread/t-1/p-82">The question</a>'),
    );
    assert.ok(
      told.includes('Desk set the milestones of the headline number for you: $1,000, $10,000'),
    );
    assert.ok(told.indexOf('High risk') < told.indexOf('no order needs my approval'));
    // A message that the desk only answered is not among them.
    assert.equal(told.includes('Where do we stand?'), false);
    for (const word of HIDDEN) assert.equal(html.includes(word), false, word);
  });

  it('is left out while the desk acted on nothing', () => {
    const html = renderToStaticMarkup(
      <Plan
        lab={lab()}
        now={NOW}
        api={{} as Api}
        reload={() => undefined}
        desk={{ ...DESK, actions: [] }}
      />,
    );
    assert.equal(html.includes('What you told the lab since'), false);
  });
});

describe('“Time and agents”: where the lab is', () => {
  function running(given: PageProps['data']): Parameters<typeof Running>[0] {
    return {
      api: {} as Api,
      data: shown(given),
      now: NOW,
      invitation: null,
      onInvitation: () => undefined,
      step: null,
    };
  }

  it('shows the lab page’s card of the newest report after the coordinator, as its author’s words', () => {
    const props = running(data(lab(), { report: REPORT }));
    assert.equal(
      one(
        treeOf(() => Running(props)),
        ReportCard,
      ).props['report'],
      REPORT,
    );
    const html = renderToStaticMarkup(<Running {...props} />);
    const report = between(html, 'Where the lab is', '<h3 class="h-kicker">Rounds</h3>');
    assert.ok(report.includes('Coordinator reported'));
    assert.ok(report.includes('45 min ago'));
    assert.ok(report.includes('Two lines hold a tested finding.'));
    assert.ok(html.indexOf('The coordinator</h3>') < html.indexOf('Where the lab is'));
    for (const word of HIDDEN) assert.equal(html.includes(word), false, word);
  });

  it('shows no report while no agent posted one', () => {
    assert.equal(
      renderToStaticMarkup(<Running {...running(data())} />).includes('Where the lab is'),
      false,
    );
  });
});

describe('an open thread’s head holds the facts of the lab page’s card', () => {
  const open: ThreadView = {
    thread: POLLS.thread,
    watching: false,
    members: [],
    person_reaches: ['agent-3'],
    posts: [],
  };
  const opened = (given: LabView): string =>
    between(
      page(data(given), { page: 'home', line: 'b-3', thread: 't-10' }, open),
      '<section class="l-thread"',
      '<ol class="f-turns">',
    );

  it('shows the Breakthrough badge, who opened it for the person, and the reruns that are wanted', () => {
    const head = opened(lab({ breakthrough_threads: ['t-10'], reruns_wanted: [WANTED] }));
    assert.ok(head.includes('<p class="l-marks">'));
    assert.ok(head.includes('Breakthrough'));
    // Inside an opened thread, every agent has its own name.
    assert.ok(head.includes('Opened for you by Quill'));
    assert.ok(head.includes('A rerun is wanted, asked 12 min ago. No agent has taken it.'));
  });

  it('lists its pieces of work with who is on each, and the threads that it builds on and that build on it', () => {
    const head = opened(lab());
    assert.ok(head.includes('Pull the polling table at 15:00 UTC.'));
    assert.ok(head.includes('Tamarack is on this, 14 min left'));
    assert.ok(head.includes('Nobody has taken this yet'));
    assert.ok(head.includes('<b>Builds on</b>'));
    assert.ok(head.includes('Weekly TSA passenger forecasts</a> (Tamarack)'));
    assert.ok(head.includes('<b>Built on by</b>'));
    assert.ok(head.includes('SOFR futures against the dot plot</a> (Finch)'));
  });

  it('shows none of them for a thread that has none', () => {
    const plain = between(
      page(
        data(lab()),
        { page: 'home', line: 'b-3', thread: 't-6' },
        { ...open, thread: TSA.thread },
      ),
      '<section class="l-thread"',
      '<ol class="f-turns">',
    );
    for (const part of [
      'l-marks',
      'Breakthrough',
      'Opened for you',
      'rerun',
      'f-work',
      'Builds on',
      'Built on by',
    ]) {
      assert.equal(plain.includes(part), false, part);
    }
  });

  it('says who a side thread is between', () => {
    const side = {
      thread: FEES.thread,
      watching: false,
      members: FEES.members,
      person_reaches: null,
      posts: [],
    };
    const html = page(data(lab()), { page: 'home', thread: 't-30' }, side);
    assert.ok(
      html.includes(
        '<p class="l-between">A side thread between Finch and Courtline. Every agent and you can read it.</p>',
      ),
    );
  });

  it('keeps the facts off the first screen', () => {
    const html = page(data(lab({ breakthrough_threads: ['t-10'], reruns_wanted: [WANTED] })));
    for (const part of [
      'Breakthrough',
      'Opened for you',
      'A rerun is wanted',
      'Builds on',
      'Pull the polling table',
    ]) {
      assert.equal(html.includes(part), false, part);
    }
  });
});

describe('the list of an opened line marks a wanted rerun and new posts', () => {
  const list = (given: LabView, where: HomeRoute = { page: 'home', line: 'b-3' }): string =>
    between(page(data(given), where), '<ol class="l-list"', '</ol>');

  it('says that a rerun is wanted on the thread’s entry, in the lab page’s words', () => {
    assert.equal(wantedMark(0), null);
    assert.equal(wantedMark(1), 'A rerun is wanted');
    assert.equal(wantedMark(2), '2 reruns are wanted');
    seenUpTo({ 't-6': 5, 't-10': 5 });
    const single = list(lab({ reruns_wanted: [WANTED] }));
    assert.ok(single.includes('<span class="f-st fs-ask">A rerun is wanted</span>'));
    assert.equal(single.split('A rerun is wanted').length - 1, 1);
    const two = list(lab({ reruns_wanted: [WANTED, { ...WANTED, post: 'p-102' }] }));
    assert.ok(two.includes('<span class="f-st fs-ask">2 reruns are wanted</span>'));
  });

  it('marks a thread with a post that the person has not seen as new, unless it is the open one', () => {
    seenUpTo({ 't-6': 5, 't-10': 4 });
    const html = list(lab());
    const tsa = between(html, 'Weekly TSA passenger forecasts', '</li>');
    const polls = between(html, 'Presidential approval before the Thursday fixing', '</li>');
    assert.equal(tsa.includes('f-new'), false);
    assert.ok(polls.includes('<span class="f-new">New</span>'));
    const opened = list(lab(), { page: 'home', line: 'b-3', thread: 't-10' });
    assert.equal(opened.includes('f-new'), false);
  });
});

describe('side threads and ruled-out leads, one press down', () => {
  it('has one quiet link each under the rows of The work, while the lab has any', () => {
    const html = page(data(lab({ obstacles: OBSTACLES })));
    const work = between(html, '>The work</h2>', '</section>');
    assert.ok(work.includes('<p class="w-lists">'));
    assert.ok(work.includes('aria-expanded="false">2 side threads</button>'));
    assert.ok(work.includes('aria-expanded="false">2 ruled-out leads</button>'));
    const single = page(
      data(lab({ obstacles: OBSTACLES.slice(0, 1) }), { threads: [QUESTION, TSA, POLLS, FEES] }),
    );
    assert.ok(single.includes('>1 side thread</button>'));
    assert.ok(single.includes('>1 ruled-out lead</button>'));
    const none = page(data(lab(), { threads: [QUESTION, TSA, POLLS] }));
    assert.equal(none.includes('w-lists'), false);
  });

  it('opens the side threads beside the page: who talks, how many posts, the title as a link, what waits, and New', () => {
    seenUpTo({ 't-30': 130 });
    const html = withSheet(data(lab()), (tree) => {
      (one(tree, Work).props['onList'] as (list: string) => void)('side');
    });
    const sheet = between(html, '<aside class="h-sheet" aria-label="Side threads">');
    assert.ok(sheet.includes('<p class="h-fact">2 side threads between two or three agents.</p>'));
    assert.ok(sheet.includes('<p class="h-dim">Finch and Courtline · 6 posts</p>'));
    assert.ok(sheet.includes('<a href="#/home/thread/t-30">Who checks the fee schedule</a>'));
    assert.ok(sheet.includes('<span class="f-st fs-ask">Open ask</span>'));
    assert.ok(
      sheet.includes('<p class="h-dim">Meridian, Coordinator, and Tamarack · 11 posts</p>'),
    );
    // The person saw the fee thread to its end, and nothing of the other.
    assert.equal(between(sheet, 'Who checks the fee schedule', '</li>').includes('f-new'), false);
    assert.ok(
      between(sheet, 'Splitting the earnings markets', '</li>').includes(
        '<span class="f-new">New</span>',
      ),
    );
    assert.ok(html.includes('aria-expanded="true">2 side threads</button>'));
    for (const word of HIDDEN) assert.equal(sheet.includes(word), false, word);
    // A side thread opens by itself in the middle of the page.
    assert.deepEqual(middleOf({ page: 'home', thread: 't-30' }, linesOf(THREADS, MAP), THREADS), {
      kind: 'thread',
      thread: 't-30',
      post: null,
      work: false,
    });
    assert.equal(
      renderToStaticMarkup(<SideThreads threads={[QUESTION]} agents={AGENTS} seen={{}} />),
      '',
    );
  });

  it('opens the ruled-out leads beside the page with the lab page’s list, under the sheet’s own title', () => {
    const given = data(lab({ obstacles: OBSTACLES }));
    const html = withSheet(given, (tree) => {
      (one(tree, Work).props['onList'] as (list: string) => void)('out');
    });
    const sheet = between(html, '<aside class="h-sheet" aria-label="Ruled-out leads">');
    assert.ok(sheet.includes('<h2>Ruled-out leads</h2>'));
    assert.ok(sheet.includes('<section class="f-obstacles"'));
    assert.ok(sheet.includes('The dot plot is public a week before the market opens.'));
    assert.ok(sheet.includes('<summary>1 open</summary>'));
    assert.ok(sheet.includes('<summary>1 taken up</summary>'));
    // Its links lead to the lab page, and the sheet opens them on this page.
    assert.ok(sheet.includes('<a href="#/thread/t-12">SOFR futures against the dot plot</a>'));
    assert.equal(
      one(
        treeOf(() => Home({ api: {} as Api, data: given, now: NOW })),
        Work,
      ).props['listed'],
      null,
    );
    assert.equal(
      renderToStaticMarkup(
        <Obstacles obstacles={[]} threads={THREADS} agents={AGENTS} now={NOW} />,
      ),
      '',
    );
  });
});

describe('the line under The work while nobody is working', () => {
  const alarm = (minutes: number, quiet: boolean, rings: string | null): AgentView['alarm'] => ({
    minutes,
    quiet,
    rings_at: rings,
  });

  it('says for how long no agent has worked, when the next alarm rings, and the time left', () => {
    const given = lab({ agents: [QUILL, { ...FINCH, alarm: alarm(20, false, at(83)) }, TESSEL] });
    assert.equal(
      idleLine(given, NOW),
      `No agent has worked in the last 40 min. The next alarm rings at ${dayClock(at(83), NOW)}. The lab has 9 h 50 min left.`,
    );
    const html = page(data(given));
    const work = between(html, '>The work</h2>', '</section>');
    assert.ok(work.includes(`<p class="w-early w-idle">No agent has worked in the last 40 min.`));
  });

  it('names an alarm for a quiet board, both kinds of alarm, or that none is set', () => {
    const quiet = lab({ agents: [{ ...QUILL, alarm: alarm(20, true, null) }] });
    assert.equal(
      idleLine(quiet, NOW),
      'No agent has worked in the last 40 min. An alarm rings after 20 min with no new post. The lab has 9 h 50 min left.',
    );
    const both = lab({
      agents: [
        { ...QUILL, alarm: alarm(20, true, null) },
        { ...FINCH, alarm: alarm(5, false, at(83)) },
      ],
    });
    assert.equal(
      idleLine(both, NOW),
      `No agent has worked in the last 40 min. The next alarm rings at ${dayClock(at(83), NOW)}, or after 20 min with no new post. The lab has 9 h 50 min left.`,
    );
    assert.equal(
      idleLine(lab({ ends_at: null }), NOW),
      'No agent has worked in the last 40 min. No agent has an alarm.',
    );
    const fresh = lab({ agents: [{ ...QUILL, turn_ended_at: null }], ends_at: null });
    assert.equal(idleLine(fresh, NOW), 'No agent is working. No agent has an alarm.');
  });

  it('is gone while an agent works, in a lab that ended, and in a lab without agents, and in a lab open to read says that no live activity shows', () => {
    const busy = lab({ agents: [QUILL, { ...FINCH, in_turn: true }] });
    assert.equal(idleLine(busy, NOW), null);
    assert.equal(page(data(busy)).includes('w-idle'), false);
    assert.equal(idleLine(lab({ out_of_time: true }), NOW), null);
    assert.equal(idleLine(lab({ state: 'closed' }), NOW), null);
    assert.equal(idleLine(lab({ agents: [] }), NOW), null);
    // A lab that is open to read keeps no live activity, so the line says that, and when the record's last turn ended.
    const read = lab({ open_to_read: { at: at(-5), served_elsewhere: false, cut: 0 } });
    assert.equal(
      idleLine(read, NOW),
      'No live activity shows here. The last turn in the record ended 40 min ago.',
    );
    const unturned = lab({
      agents: [{ ...QUILL, turn_ended_at: null }],
      open_to_read: { at: at(-5), served_elsewhere: false, cut: 0 },
    });
    assert.equal(idleLine(unturned, NOW), 'No live activity shows here.');
  });
});

describe('the first screen gains only the label, the rerun fact, and the quiet line', () => {
  it('keeps its three sections, with the reading, the report, and what the person told the lab off it', () => {
    const html = page(
      data(lab({ headline_number: headline() }), {
        reading: READING,
        report: REPORT,
        threads: [QUESTION, TSA, POLLS],
      }),
    );
    assert.equal((html.match(/<section class="h-sec[^"]*"/g) ?? []).length, 3);
    for (const part of [
      'How the lab reads your question',
      'Where the lab is',
      'What you told the lab since',
      'w-lists',
    ]) {
      assert.equal(html.includes(part), false, part);
    }
  });
});
