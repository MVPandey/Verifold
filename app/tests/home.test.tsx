import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { isValidElement, useState } from 'react';
import type { ReactElement, ReactNode } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

import { NO_CANDIDATES } from '../src/api/client.ts';
import type { Api } from '../src/api/client.ts';
import type {
  AllowanceView,
  Deliverable,
  HeadlineView,
  LabView,
  MeasureView,
  Missed,
  Post,
  PostRequest,
  PostView,
  QuestionVersion,
  Wait,
} from '../src/api/types.ts';
import {
  ageLine,
  closedHeading,
  closedSentence,
  closing,
  firstSentence,
  needItems,
  numberLine,
  soFarLine,
  tokenCount,
  uncut,
} from '../src/model/home.ts';
import type { Answered, NeedItem } from '../src/model/home.ts';
import { personAnswer } from '../src/model/posts.ts';
import { href, parseRoute } from '../src/model/route.ts';
import type { PageProps } from '../src/ui/hooks.ts';
import { AskCard, Home, NeedsYou } from '../src/ui/Home.tsx';
import { Plan, Sheet, WhatClosed } from '../src/ui/Plan.tsx';
import { DEFAULTS, FINDINGS, HARNESSES, agentView, ask, labView, postView } from './fixtures.ts';

/** The lab opened at 14:00 on Nov 6, so the page reads "16 h 7 min in". */
const NOW = new Date('2026-11-07T06:07:00Z');

/** Return the ISO time `minutes` from now: in the past for a negative number. */
function at(minutes: number): string {
  return new Date(NOW.getTime() + minutes * 60_000).toISOString();
}

const COORDINATOR = agentView('agent-1', {
  agent: { ...agentView('agent-1').agent, name: 'Coordinator' },
  coordinator: true,
});
/** An agent that chose a name. Its seat's label names its harness and model, which this page never shows. */
const FINCH = agentView('agent-2', {
  agent: { ...agentView('agent-2').agent, name: 'Finch' },
  seat: 'Codex · gpt-6.2-sol',
  picture: { shape: 'circle', color: '#2bb3a0', symbol: 'wave' },
});
const ROWAN = agentView('agent-3', {
  agent: { ...agentView('agent-3').agent, name: 'Rowan' },
  acting: true,
});
const AGENTS = [COORDINATOR, FINCH, ROWAN];

/** An agent's own ask to the person, which no harness carries. */
function agentAsk(
  id: string,
  changes: Partial<Extract<Post, { kind: 'ask' }>> = {},
  minutesAgo = 5,
): PostView {
  const post = {
    ...ask(id, 'agent-1', ['Approve these three bids', 'Keep these three on paper'], null),
    text: 'Do you approve these three post-only bids if they still qualify for rewards?',
    ...changes,
  } as Post;
  return { ...postView(post), at: at(-minutesAgo) };
}

function request(id: string): PostView {
  const post = {
    ...ask(id, 'agent-1'),
    kind: 'request',
    thread: 't-9',
    text: 'The depth run needs about 90 minutes.',
    move: { type: 'time', minutes: 120 },
  } as unknown as Post;
  return { ...postView(post), at: at(-30), waits: true, decision: null };
}

function action(id: string, offerEnds: string): PostView {
  const post = {
    ...ask(id, 'agent-3'),
    kind: 'action',
    text: 'Buy 625 YES on SOFR at 3.88% or lower, at up to 7c',
    cost: '46.60',
    undoable: false,
    offer_ends: offerEnds,
    allowance: null,
    allowed: false,
    needs: 'none',
  } as unknown as Post;
  return { ...postView(post), at: at(-2) };
}

function wait(item: PostView, what: string): Wait {
  return {
    kind: 'approval',
    agent: item.post.author,
    what,
    since: item.at,
    post: item.post.id,
    thread: item.post.thread,
  };
}

function missed(id: string, changes: Partial<Missed> = {}): Missed {
  return {
    kind: 'answer',
    agent: 'agent-1',
    what: 'Approve buying one YES on the mortgage rate above 7.28%? It expires at 9:59.',
    since: at(-180),
    post: id,
    thread: 't-2',
    ended_at: at(-175),
    ...changes,
  };
}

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

function headline(changes: Partial<MeasureView> = {}): HeadlineView {
  return {
    label: 'Account value',
    post: 'p-2',
    named_by: 'person',
    named_at: at(-900),
    why: '',
    measure: measure(changes),
  };
}

function lab(changes: Partial<LabView> = {}): LabView {
  return labView({
    question:
      'Maximize the value of my Kalshi account. It holds real money. Stay within Kalshi’s rules and the law.',
    agents: AGENTS,
    ...changes,
  });
}

function data(given: LabView, needs: readonly PostView[] = []): PageProps['data'] {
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
    threads: [],
    needs,
    report: null,
    candidates: NO_CANDIDATES,
    conversation: null,
    version: 1,
    error: null,
    reload: () => undefined,
  };
}

function page(given: LabView, needs: readonly PostView[] = []): string {
  return renderToStaticMarkup(<Home api={{} as Api} data={data(given, needs)} now={NOW} />);
}

function needsYou(
  given: LabView,
  needs: readonly PostView[],
  answered: readonly Answered[] = [],
): Parameters<typeof NeedsYou>[0] {
  return {
    api: {} as Api,
    data: data(given, needs),
    now: NOW,
    answered,
    onAnswered: () => undefined,
    writing: null,
    onWrite: () => undefined,
    onClosed: () => undefined,
    onStep: () => undefined,
  };
}

/** The props of one ask's card, which a test changes where it needs. */
function askCard(
  need: NeedItem,
  changes: Partial<Parameters<typeof AskCard>[0]> = {},
): Parameters<typeof AskCard>[0] {
  return {
    need,
    api: {} as Api,
    agents: AGENTS,
    now: NOW,
    onAnswered: () => undefined,
    writing: false,
    onWrite: () => undefined,
    ...changes,
  };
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

/** Return the text that an element holds directly, such as a button's label. */
function labelOf(element: Rendered): string {
  const children = element.props['children'];
  return typeof children === 'string' ? children : '';
}

/** Press the button with this label, as the person does. */
function press(tree: readonly Rendered[], label: string): void {
  const button = tree.find((element) => element.type === 'button' && labelOf(element) === label);
  assert.ok(button, `The page has no button "${label}".`);
  (button.props['onClick'] as () => void)();
}

/**
 * Return the page after the last of some moments, with the state that the component kept through them. The probe
 * calls the component as a function, so its state is the probe's own, and does what the person does while it
 * renders, as in render.test.tsx.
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

/** Return an API that keeps each post that the page sends. */
function recorder(): { readonly api: Api; readonly posted: PostRequest[] } {
  const posted: PostRequest[] = [];
  const api = {
    post: (sent: PostRequest) => {
      posted.push(sent);
      return Promise.resolve(postView(agentAsk('p-99').post));
    },
  } as unknown as Api;
  return { api, posted };
}

/** Let the promises that a press started settle. */
function settle(): Promise<void> {
  return new Promise((resolve) => {
    setImmediate(resolve);
  });
}

function only(items: readonly NeedItem[], id: string): NeedItem {
  const found = items.find((item) => item.item.post.id === id);
  assert.ok(found, `No item ${id}.`);
  return found;
}

describe('the route of the first screen', () => {
  it('is the lab’s default page at #/, and #/home still shows it', () => {
    assert.deepEqual(parseRoute('#/'), { page: 'home' });
    assert.deepEqual(parseRoute(''), { page: 'home' });
    assert.deepEqual(parseRoute('#/home'), { page: 'home' });
    assert.equal(href({ page: 'home' }), '#/');
  });
});

describe('the top of the first screen', () => {
  it('shows the question on one line, the lab’s age, and “The plan”', () => {
    const html = page(lab());
    assert.ok(html.includes(`<h1 class="h-question">${lab().question}</h1>`));
    assert.ok(html.includes('<span class="h-ran">16 h 7 min in</span>'));
    assert.ok(html.includes('aria-expanded="false">The plan</button>'));
    // The top comes before Needs you.
    assert.ok(html.indexOf('h-question') < html.indexOf('>Needs you</h2>'));
  });

  it('says “ended” for a lab that ran out of time or closed', () => {
    assert.equal(ageLine(lab({ out_of_time: true }), NOW), 'ended');
    assert.equal(ageLine(lab({ state: 'closed' }), NOW), 'ended');
    assert.equal(ageLine(lab({ limit: 'tokens' }), NOW), 'ended');
    assert.equal(ageLine(lab(), NOW), '16 h 7 min in');
  });

  it('shows the headline number and when it was last checked', () => {
    const html = page(lab({ headline_number: headline() }));
    assert.ok(
      html.includes(
        '<p class="h-number"><b>$397.60</b><span class="h-what">Account value</span><span class="h-checked">last checked 12 h ago. <span class="h-rerun quiet">No other agent reran it.</span></span></p>',
      ),
    );
    assert.deepEqual(numberLine(headline({ as_of: at(-29) }), AGENTS, NOW), {
      value: '$397.60',
      label: 'Account value',
      rerun: { text: 'No other agent reran it.', tone: 'quiet' },
      change: null,
      start: null,
      milestone: null,
      checked: 'checked just now',
    });
    assert.equal(
      numberLine(headline({ as_of: at(-30) }), AGENTS, NOW)?.checked,
      'last checked 30 min ago',
    );
  });

  it('shows no number line in a lab without a headline number or without a report of it', () => {
    assert.equal(page(lab()).includes('h-number'), false);
    assert.equal(
      page(lab({ headline_number: { ...headline(), measure: null } })).includes('h-number'),
      false,
    );
    // An older server sends no first report, so the line has no first report and no change. The person stated no
    // milestone.
    const html = page(lab({ headline_number: headline() }));
    for (const word of ['since the first report', 'The first report was', 'milestone']) {
      assert.equal(html.includes(word), false, word);
    }
  });

  it('says how the number moved since its first report, in three forms, and what the first report was', () => {
    const first = measure({ post: 'p-12', value: '400', as_of: at(-960) });
    const down = page(lab({ headline_number: { ...headline(), first, change: '-2.40' } }));
    assert.ok(
      down.includes(
        '<p class="h-number"><b>$397.60</b><span class="h-what">Account value</span><span class="h-change down">down $2.40 since the first report</span><span class="h-start">The first report was $400.</span><span class="h-checked">last checked 12 h ago. <span class="h-rerun quiet">No other agent reran it.</span></span></p>',
      ),
    );
    const up = numberLine({ ...headline({ value: '412.4' }), first, change: '12.4' }, AGENTS, NOW);
    assert.deepEqual(up?.change, { text: 'up $12.40 since the first report', way: 'up' });
    const same = numberLine({ ...headline({ value: '400' }), first, change: '0.00' }, AGENTS, NOW);
    assert.deepEqual(same?.change, { text: 'no change since the first report', way: 'none' });
    // A number without a unit, and a change below 1.
    const plain = numberLine(
      {
        ...headline({ value: '0.61', unit: '' }),
        first: measure({ post: 'p-12', value: '0.6', unit: '' }),
        change: '0.01',
      },
      AGENTS,
      NOW,
    );
    assert.equal(plain?.change?.text, 'up 0.01 since the first report');
    assert.equal(plain?.start, 'The first report was 0.6.');
  });

  it('shows the first report and no change when the two reports have different units', () => {
    const first = measure({ post: 'p-12', value: '400', unit: 'USD' });
    const line = numberLine({ ...headline(), first, change: null }, AGENTS, NOW);
    assert.equal(line?.change, null);
    assert.equal(line?.start, 'The first report was 400 USD.');
    const html = page(lab({ headline_number: { ...headline(), first, change: null } }));
    assert.equal(html.includes('since the first report'), false);
    assert.ok(html.includes('<span class="h-start">The first report was 400 USD.</span>'));
  });

  it('says “not checked since the first report” while the first report is the only one', () => {
    const only = headline({ value: '400', as_of: at(-6) });
    const html = page(lab({ headline_number: { ...only, first: only.measure, change: '0' } }));
    assert.ok(
      html.includes(
        '<p class="h-number"><b>$400</b><span class="h-what">Account value</span><span class="h-change none">no change since the first report</span><span class="h-start">The first report was $400.</span><span class="h-checked">not checked since the first report. <span class="h-rerun quiet">No other agent reran it.</span></span></p>',
      ),
    );
  });

  it('calls the first report what it is, also when the number began before it, as a real record showed', () => {
    // The account began at 100, and the first report under the label came later, at 119.91. The line says what the
    // record holds: the first report, and the change since it. It says nothing of where the number began.
    const first = measure({ post: 'p-12', value: '119.91', unit: 'USD', as_of: at(-960) });
    const newest = headline({ value: '119.7666', unit: 'USD' });
    const line = numberLine({ ...newest, first, change: '-0.1434' }, AGENTS, NOW);
    assert.equal(line?.value, '119.77 USD');
    assert.equal(line?.start, 'The first report was 119.91 USD.');
    const html = page(lab({ headline_number: { ...newest, first, change: '-0.1434' } }));
    for (const word of ['began', 'since the start', 'the start']) {
      assert.equal(html.includes(word), false, word);
    }
  });

  it('shows the change with no more digits after the point than the two reports that it comes from', () => {
    const report = (value: string, unit = 'USD'): MeasureView =>
      measure({ post: 'p-12', value, unit, as_of: at(-960) });
    const change = (first: string, newest: string, by: string, unit = 'USD'): string | undefined =>
      numberLine(
        { ...headline({ value: newest, unit }), first: report(first, unit), change: by },
        AGENTS,
        NOW,
      )?.change?.text;
    // Both reports show two digits, so the change shows two: 0.1434 reads 0.14, as 119.91 and 119.77 differ by.
    assert.equal(change('119.91', '119.7666', '-0.1434'), 'down 0.14 USD since the first report');
    assert.equal(change('119.91', '119.7666', '-0.1434', '$'), 'down $0.14 since the first report');
    // Two whole reports show no digits after the point, so the change shows none.
    assert.equal(change('100', '102', '2'), 'up 2 USD since the first report');
    // A change too small to show at those digits says that it is smaller than the last digit.
    assert.equal(
      change('100.004', '100.006', '0.002'),
      'up less than 0.01 USD since the first report',
    );
    assert.equal(change('100', '100.4', '0.4'), 'up 0.40 USD since the first report');
    assert.equal(
      change('100.001', '100.002', '0.001'),
      'up less than 1 USD since the first report',
    );
    // Small values show up to four significant digits, and the change keeps the digits of the longer one.
    assert.equal(change('0.1234', '0.124', '0.0006', ''), 'up 0.0006 since the first report');
    assert.equal(change('0.6', '0.61', '0.01', ''), 'up 0.01 since the first report');
  });

  it('opens the plan beside the page, and “Close” closes it', () => {
    const shut = { render: () => Home({ api: {} as Api, data: data(lab()), now: NOW }) };
    const html = live([{ ...shut, then: (tree) => press(tree, 'The plan') }, shut]);
    assert.ok(html.includes('aria-expanded="true">The plan</button>'));
    assert.ok(html.includes('<aside class="h-sheet" aria-label="The plan">'));
    assert.ok(
      html.includes('<h2>The plan</h2><button type="button" class="linkbtn">Close</button>'),
    );
    const closed = live([
      { ...shut, then: (tree) => press(tree, 'The plan') },
      { ...shut, then: (tree) => press(tree, 'The plan') },
      shut,
    ]);
    assert.equal(closed.includes('h-sheet'), false);
    // "Close" in the sheet closes it too.
    let pressedClose = false;
    const sheet = (): ReactElement =>
      Sheet({
        title: 'The plan',
        onClose: () => {
          pressedClose = true;
        },
        children: null,
      });
    live([{ render: sheet, then: (tree) => press(tree, 'Close') }, { render: sheet }]);
    assert.ok(pressedClose);
  });
});

describe('the plan', () => {
  const versions: readonly QuestionVersion[] = [
    { question: 'Grow the Kalshi account.', at: '2026-11-06T14:00:00Z', note: '', post: null },
    {
      question: lab().question,
      at: '2026-11-06T16:00:00Z',
      note: 'Name the rules.',
      post: 'p-8',
      by: 'person',
    },
  ];
  const deliverable: Deliverable = {
    id: 'd-1',
    text: 'A record of every order with its fill price.',
    state: 'none',
    decided_at: null,
    thread: null,
    offers: [],
    disputed: [],
    open_asks: [],
  };
  const allowance: AllowanceView = {
    allowance: 'a-1',
    terms: {
      holder: 'agent-3',
      purpose: 'Place orders on the exchange',
      unit: '$',
      per_action: '10',
      total: '100',
      ends_at: '2026-11-07T21:35:00Z',
      check_above: null,
    },
    state: 'in_force',
    drafted_at: at(-60),
    by: 'agent-1',
    on: null,
    started_at: at(-50),
    ended_at: null,
    drawn: '4.25',
    stopped: false,
    actions: [],
  };
  const many = Array.from({ length: 12 }, (_, index) => agentView(`agent-${String(index + 1)}`));

  it('holds the question in full, its earlier versions, the deliverables, the allowances, and what was used', () => {
    const planned = lab({
      versions,
      deliverables: [deliverable],
      allowances: [allowance, { ...allowance, allowance: 'a-0', state: 'ended' }],
      agents: [...many.slice(0, 2), ROWAN, ...many.slice(3)],
      budget: { ...lab().budget, spent_tokens: 2_300_000_000 },
    });
    const html = renderToStaticMarkup(
      <Plan lab={planned} now={NOW} api={{} as Api} reload={() => undefined} />,
    );
    assert.ok(
      html.includes(
        `<h3 class="h-kicker">Your question<button type="button" class="linkbtn h-edit" aria-label="Edit the question">Edit</button></h3><p class="h-whole">${lab().question}</p>`,
      ),
    );
    assert.ok(html.includes('<h3 class="h-kicker">Earlier versions</h3>'));
    assert.ok(html.includes('<p>Grow the Kalshi account.</p>'));
    // The question as it is now stands once, as the question, and not among the earlier versions.
    assert.equal(html.split(lab().question).length - 1, 1);
    // Why the question changed to what it is now stands under it.
    assert.ok(html.includes(`${lab().question}</p><p class="h-dim">Why: Name the rules.</p>`));
    // The deliverables are the lab page's line, which opens their panel.
    assert.ok(html.includes('<h3 class="h-kicker">Your deliverables</h3>'));
    assert.ok(html.includes('<span><b>1</b> with no file yet</span>'));
    // The allowance in force is the lab page's card with its meter. The one that ended is not in the plan.
    assert.ok(html.includes('<b>Allowance for Rowan: Place orders on the exchange</b>'));
    assert.ok(html.includes('role="meter"'));
    assert.equal(html.split('aria-label="Allowance: ').length - 1, 1);
    assert.ok(html.includes('$4.25 of $100 used'));
    assert.ok(html.includes('>End allowance</button>'));
    assert.ok(html.includes('<p class="h-fact">16 h 7 min, 12 agents, 2.3 billion tokens.</p>'));
    // When the lab ends and what it spent are in "Time and agents".
    assert.equal(html.includes('No time limit.'), false);
    // The control for the headline number is the Dashboard tab's.
    assert.ok(html.includes('<section class="d-choice" aria-label="The headline number">'));
  });

  it('leaves out the parts that the lab does not have', () => {
    const html = renderToStaticMarkup(
      <Plan lab={lab()} now={NOW} api={{} as Api} reload={() => undefined} />,
    );
    for (const part of ['Earlier versions', 'Allowances in force']) {
      assert.equal(html.includes(part), false, part);
    }
    // The person adds a deliverable from the plan, also when the lab has none.
    assert.ok(html.includes('<span class="d-sum">You stated none</span><u>Add</u>'));
    assert.ok(html.includes('So far'));
  });

  it('writes the tokens in words', () => {
    assert.equal(tokenCount(900), '900');
    assert.equal(tokenCount(463_210), '463,210');
    assert.equal(tokenCount(74_200_000), '74.2 million');
    assert.equal(tokenCount(2_000_000_000), '2 billion');
    assert.equal(soFarLine(lab({ agents: [FINCH] }), NOW), '16 h 7 min, 1 agent, 0 tokens.');
  });
});

describe('Needs you', () => {
  it('says that nothing needs the person, with a grey label', () => {
    const html = page(lab());
    assert.ok(html.includes('<h2 class="h-label">Needs you</h2>'));
    assert.ok(html.includes('<p class="h-lead">Nothing needs you now.</p>'));
    assert.equal(html.includes('See what closed'), false);
  });

  it('counts what closed without an answer since the person last wrote or answered, and opens the list of it all', () => {
    // 25 closed after the person's newest post, 12 h ago, and 3 before it.
    const after = Array.from({ length: 25 }, (_, n) =>
      missed(`p-${String(n + 100)}`, { ended_at: at(-60 - n) }),
    );
    const before = Array.from({ length: 3 }, (_, n) =>
      missed(`p-${String(n + 10)}`, { ended_at: at(-800 - n) }),
    );
    const given = lab({ missed: [...after, ...before], person_wrote_at: at(-720) });
    const html = page(given);
    assert.ok(
      html.includes(
        '<p>25 questions closed without your answer since you last wrote or answered, 12 h ago. The lab went on without them.</p></div><p class="h-next"><button type="button" class="linkbtn h-link">See what closed</button></p>',
      ),
    );
    // The list holds everything that closed, so its heading counts all of it. "See what closed" opens it.
    const opened = live([
      {
        render: () => Home({ api: {} as Api, data: data(given), now: NOW }),
        then: (tree) => {
          const needs = tree.find((element) => 'onClosed' in element.props);
          assert.ok(needs);
          (needs.props['onClosed'] as () => void)();
        },
      },
      { render: () => Home({ api: {} as Api, data: data(given), now: NOW }) },
    ]);
    assert.ok(opened.includes('<h2>28 questions closed without your answer</h2>'));
    assert.equal(opened.split('<li>').length - 1, 28);
    assert.equal(
      closedSentence(lab({ missed: [missed('p-4')], person_wrote_at: at(-180) }), NOW),
      '1 question closed without your answer since you last wrote or answered, 3 h ago. The lab went on without it.',
    );
    // Nothing closed after the person's newest post.
    assert.equal(closedSentence(lab({ missed: before, person_wrote_at: at(-720) }), NOW), null);
    assert.equal(
      page(lab({ missed: before, person_wrote_at: at(-720) })).includes('See what closed'),
      false,
    );
    assert.equal(closedSentence(lab(), NOW), null);
  });

  it('counts everything that closed in a lab that ended, and from a server that does not say when the person wrote', () => {
    const all = [missed('p-4'), missed('p-5'), missed('p-6')];
    // A lab that ended did not go on.
    assert.equal(
      closedSentence(lab({ missed: all, out_of_time: true, person_wrote_at: at(-60) }), NOW),
      '3 questions closed without your answer.',
    );
    assert.equal(
      closedSentence(lab({ missed: all }), NOW),
      '3 questions closed without your answer. The lab went on without them.',
    );
  });

  it('says “questions” only for questions, and “requests” for actions and permissions', () => {
    const action = missed('p-7', { kind: 'approval', what: 'Asks you to allow an action' });
    const permission = missed('p-8', { kind: 'approval', what: 'Asks to run a command' });
    assert.equal(
      closedSentence(lab({ missed: [missed('p-4'), missed('p-5'), action, permission] }), NOW),
      '2 questions and 2 requests closed without your answer. The lab went on without them.',
    );
    assert.equal(
      closedSentence(lab({ missed: [action], person_wrote_at: at(-720) }), NOW),
      '1 request closed without your answer since you last wrote or answered, 12 h ago. The lab went on without it.',
    );
    assert.equal(
      closedHeading([missed('p-4'), action]),
      '1 question and 1 request closed without your answer',
    );
  });

  it('lists what closed with who asked and when, its first sentence, and when it closed', () => {
    const html = renderToStaticMarkup(
      <WhatClosed
        lab={lab({ missed: [missed('p-4'), missed('p-3', { agent: 'agent-2' })] })}
        now={NOW}
      />,
    );
    assert.ok(html.includes('<b>Coordinator</b></button><span class="h-dim">asked 3 h ago</span>'));
    assert.ok(
      html.includes(
        '<a href="#/home/thread/t-2/p-4">Approve buying one YES on the mortgage rate above 7.28%?</a>',
      ),
    );
    assert.ok(html.includes('<p class="h-dim">Closed 2 h 55 min ago with no answer.</p>'));
    assert.ok(html.indexOf('p-4') < html.indexOf('p-3'));
    assert.ok(html.includes('<b>Finch</b>'));
  });

  it('shows the asker’s closing words as its own, linked to the post, and cut where the board’s mark begins', () => {
    const words =
      'No answer came in time, so I left the three bids on paper and moved on to the SOFR ladder.';
    const long = `${'The book moved before noon. '.repeat(11)}So the bids`;
    const html = renderToStaticMarkup(
      <WhatClosed
        lab={lab({
          missed: [
            missed('p-4', {
              closing: { id: 'p-41', thread: 't-2', author: 'agent-1', text: words },
            }),
            missed('p-5', {
              agent: 'agent-2',
              closing: {
                id: 'p-52',
                thread: 't-7',
                author: 'agent-2',
                text: `${long.slice(0, 300)}… [cut: 412 characters, \`thread\` shows all of it]`,
              },
            }),
          ],
        })}
        now={NOW}
      />,
    );
    assert.ok(
      html.includes(
        `<p class="h-dim">Closed 2 h 55 min ago. <button type="button" class="h-open h-name">Coordinator</button>: <a class="h-closing" href="#/home/thread/t-2/p-41">${words}</a></p>`,
      ),
    );
    assert.ok(
      html.includes(
        `<a class="h-closing" href="#/home/thread/t-7/p-52">${long.slice(0, 300)}…</a>`,
      ),
    );
    assert.equal(html.includes('[cut:'), false);
    assert.equal(uncut('Plain words.'), 'Plain words.');
  });

  it('shows an agent’s ask with its choices as buttons, its own-words link, and its end', () => {
    const item = agentAsk('p-5', { ends_at: at(13), body: 'The bids are below.' });
    const html = page(lab({ waits: [wait(item, item.post.text)] }), [item]);
    assert.ok(html.includes('<h2 class="h-label waits">Needs you</h2>'));
    assert.ok(html.includes('<b>Coordinator</b></button><span class="h-asks">asks</span>'));
    assert.ok(html.includes('class="linkbtn h-link">read it all</button>'));
    assert.ok(html.includes('class="linkbtn h-link">Answer in your own words</button>'));
    assert.ok(html.includes('<span class="h-pill ends">closes in 13 min</span>'));
    assert.ok(html.includes('class="h-choice">Approve these three bids</button>'));
    assert.ok(html.includes('class="h-choice">Keep these three on paper</button>'));
    assert.ok(html.includes(`<p class="h-q cut">${item.post.text}</p>`));
    assert.equal(html.includes('Nothing needs you now.'), false);
  });

  it('says that an ask without an end waits until the person answers, with its age', () => {
    const item = agentAsk('p-5', { choices: [] }, 125);
    const html = page(lab(), [item]);
    assert.ok(
      html.includes(
        '<span class="h-since">asked 2 h 5 min ago</span><span class="h-pill">waits until you answer</span>',
      ),
    );
    // Without choices, "Answer" opens the box for the person's words.
    assert.ok(html.includes('class="h-choice plain">Answer</button>'));
    assert.equal(html.includes('Answer in your own words'), false);
    assert.equal(html.includes('read it all'), false);
    assert.deepEqual(closing(null, at(-1), NOW), {
      text: 'waits until you answer',
      ends: false,
      asked: 'asked 1 min ago',
    });
  });

  it('answers an agent’s ask with one press on a choice, and shows the person’s answer after it', async () => {
    const item = agentAsk('p-5', { ends_at: at(13) });
    const need = only(needItems([item], lab()), 'p-5');
    const { api, posted } = recorder();
    const answers: Answered[] = [];
    const card = (): ReactElement =>
      AskCard(askCard(need, { api, onAnswered: (answer) => answers.push(answer) }));
    live([
      { render: card, then: (tree) => press(tree, 'Keep these three on paper') },
      { render: card },
    ]);
    await settle();
    assert.deepEqual(posted, [personAnswer(item.post, 'Keep these three on paper', '')]);
    assert.deepEqual(answers, [
      { post: 'p-5', name: 'Coordinator', text: 'Keep these three on paper' },
    ]);
    // The line of the answer stays, and the ask leaves the list.
    const html = renderToStaticMarkup(<NeedsYou {...needsYou(lab(), [item], answers)} />);
    assert.ok(
      html.includes(
        '<p class="h-answered"><b>You answered Coordinator:</b> Keep these three on paper</p>',
      ),
    );
    assert.equal(html.includes('h-ask'), false);
    assert.ok(html.includes('Nothing needs you now.'));
  });

  it('sets the box at the foot to answer in the person’s own words, and has no box of its own', () => {
    const chosen = only(needItems([agentAsk('p-5', { ends_at: at(13) })], lab()), 'p-5');
    const open = only(needItems([agentAsk('p-6', { choices: [] })], lab()), 'p-6');
    for (const [need, label] of [
      [chosen, 'Answer in your own words'],
      [open, 'Answer'],
    ] as const) {
      let wrote = 0;
      const card = (): ReactElement => AskCard(askCard(need, { onWrite: () => (wrote += 1) }));
      const html = live([{ render: card, then: (tree) => press(tree, label) }, { render: card }]);
      assert.equal(wrote, 1, label);
      assert.equal(html.includes('<textarea'), false, label);
      assert.equal(html.includes('<form'), false, label);
      // While the box answers this ask, the card does not offer it again.
      const writing = renderToStaticMarkup(<AskCard {...askCard(need, { writing: true })} />);
      assert.equal(writing.includes(`>${label}</button>`), false, label);
    }
  });

  it('shows the whole ask after “read it all”', () => {
    const item = agentAsk('p-5', {
      text: 'Do you approve these bids? They expire at noon.',
      body: 'The three bids are in the thread.',
    });
    const need = only(needItems([item], lab()), 'p-5');
    const card = (): ReactElement => AskCard(askCard(need));
    const before = renderToStaticMarkup(<AskCard {...askCard(need)} />);
    assert.ok(before.includes('<p class="h-q cut">Do you approve these bids?</p>'));
    const after = live([
      { render: card, then: (tree) => press(tree, 'read it all') },
      { render: card },
    ]);
    assert.ok(after.includes('<p class="h-q">Do you approve these bids? They expire at noon.</p>'));
    assert.ok(after.includes('The three bids are in the thread.'));
    assert.equal(after.includes('read it all'), false);
  });

  it('shows the ask that closes first in full and each other one in one line, soonest first', () => {
    const late = agentAsk('p-7', { ends_at: at(111), text: 'Approve one bid for 30 Walmart.' });
    const soon = agentAsk('p-5', { ends_at: at(15), text: 'Conditional Walmart order.' });
    const middle = agentAsk('p-6', { ends_at: at(35), text: 'Approve 50 YES on SOFR.' });
    const needs = [late, soon, middle];
    const html = page(lab(), needs);
    assert.ok(html.includes('<p class="h-q">Conditional Walmart order.</p>'));
    assert.ok(
      html.includes('<button type="button" class="h-line">Approve 50 YES on SOFR.</button>'),
    );
    assert.ok(
      html.includes(
        '<button type="button" class="h-line">Approve one bid for 30 Walmart.</button>',
      ),
    );
    assert.ok(html.indexOf('Conditional Walmart') < html.indexOf('Approve 50 YES'));
    assert.ok(html.indexOf('Approve 50 YES') < html.indexOf('Approve one bid'));
    assert.ok(html.includes('closes in 1 h 51 min'));
    // On a row, who asks and when it closes come before the sentence, so they stand on the first line at 390 px.
    const row = html.slice(html.indexOf('<div class="h-row">'));
    assert.ok(row.indexOf('h-asker') < row.indexOf('h-when'));
    assert.ok(row.indexOf('h-when') < row.indexOf('h-line'));
    // A press on a line opens it in full in place of the one that was open.
    const props = needsYou(lab(), needs);
    const opened = live([
      {
        render: () => NeedsYou(props),
        then: (tree) => {
          const line = tree.find((element) => {
            const entry = element.props['entry'] as { readonly key: string } | undefined;
            return entry?.key === 'p-6' && 'onOpen' in element.props;
          });
          assert.ok(line);
          (line.props['onOpen'] as () => void)();
        },
      },
      { render: () => NeedsYou(props) },
    ]);
    assert.ok(opened.includes('<p class="h-q">Approve 50 YES on SOFR.</p>'));
    assert.ok(
      opened.includes('<button type="button" class="h-line">Conditional Walmart order.</button>'),
    );
  });

  it('puts the items without an end after the ones with one, with the words of Verifold on their lines', () => {
    const asked = agentAsk('p-5', { ends_at: at(15) });
    const move = request('p-8');
    const acted = action('p-9', at(40));
    const given = lab({
      waits: [
        wait(move, 'Asks for more time for the lab'),
        wait(acted, 'Asks you to allow an action'),
      ],
    });
    const items = needItems([move, acted, asked], given);
    assert.deepEqual(
      items.map((item) => [item.item.post.id, item.kind, item.line]),
      [
        ['p-5', 'ask', asked.post.text],
        ['p-9', 'action', 'Asks you to allow an action'],
        ['p-8', 'request', 'Asks for more time for the lab'],
      ],
    );
  });

  it('keeps the confirm step of a request for a move, an action, and a request of a harness', () => {
    const move = request('p-8');
    const acted = action('p-9', at(40));
    const permission = {
      ...postView(
        ask('p-10', 'agent-2', ['Allow once', 'Reject'], 'permission', {
          type: 'permission',
          kind: 'execute',
          title: '',
          command: 'kalshi orders list --paper',
          given: '',
          answers: [],
          remembered: [],
          grant: null,
          ids: ['once', 'no'],
          notes: [],
          size: 0,
        }),
      ),
      at: at(-3),
    };
    // Each one stands in full when it is the first.
    const moveCard = page(lab(), [move]);
    assert.ok(moveCard.includes('<span class="kind">Asks you for a move</span>'));
    assert.ok(moveCard.includes('>Give 120 min</button>'));
    const actionCard = page(lab(), [acted]);
    assert.ok(actionCard.includes('>Allow this action</button>'));
    const harness = page(lab(), [permission]);
    assert.ok(harness.includes('<span class="kind">Permission request</span>'));
    assert.ok(harness.includes('kalshi orders list --paper'));
    // A press on an answer only picks it. "Send answer" sends it. The card is the Needs page's own.
    assert.ok(harness.includes('<button type="button" aria-pressed="false">Allow once</button>'));
    assert.ok(harness.includes('disabled="">Send answer</button>'));
    assert.ok(harness.includes('<span class="wait">Waiting 3 min</span>'));
  });

  it('answers a request of a harness with the Needs page’s card, and shows the person’s answer after it', async () => {
    const permission = {
      ...postView(ask('p-10', 'agent-2', ['Allow once', 'Reject'], 'permission')),
      at: at(-3),
    };
    const { api, posted } = recorder();
    const answers: Answered[] = [];
    let sent: Promise<void> = Promise.resolve();
    const props = {
      ...needsYou(lab(), [permission]),
      api,
      onAnswered: (answer: Answered) => answers.push(answer),
    };
    live([
      {
        render: () => NeedsYou(props),
        then: (tree) => {
          // The item in full, and the card that it renders, which holds no state of its own.
          const full = tree.find(
            (element) => 'need' in element.props && !('onOpen' in element.props),
          );
          assert.ok(full && typeof full.type === 'function');
          const card = (full.type as (given: unknown) => Rendered)(full.props);
          const onAnswer = card.props['onAnswer'] as (
            choice: string | null,
            words: string,
          ) => Promise<void>;
          sent = onAnswer('Allow once', '');
        },
      },
      { render: () => NeedsYou(props) },
    ]);
    await sent;
    assert.deepEqual(posted, [personAnswer(permission.post, 'Allow once', '')]);
    assert.deepEqual(answers, [{ post: 'p-10', name: 'Finch', text: 'Allow once' }]);
  });

  it('shows an allowance that stopped its holder first', () => {
    const stopped: AllowanceView = {
      allowance: 'a-1',
      terms: {
        holder: 'agent-3',
        purpose: 'Place orders',
        unit: '$',
        per_action: '10',
        total: '100',
        ends_at: at(600),
        check_above: null,
      },
      state: 'in_force',
      drafted_at: at(-60),
      by: 'person',
      on: null,
      started_at: at(-50),
      ended_at: null,
      drawn: '104',
      stopped: true,
      actions: [],
    };
    const html = page(lab({ allowances: [stopped] }), [agentAsk('p-5', { ends_at: at(13) })]);
    assert.ok(html.includes('<h2 class="h-label waits">Needs you</h2>'));
    assert.ok(html.indexOf('Allowance · stopped at its total') < html.indexOf('h-ask'));
  });

  it('names each agent by its name, and never by its harness or its model', () => {
    const item = agentAsk('p-5', { ends_at: at(13), author: 'agent-2' });
    const html = page(lab({ missed: [missed('p-3', { agent: 'agent-2' })] }), [item]);
    assert.ok(html.includes('<b>Finch</b>'));
    assert.equal(html.includes('Codex'), false);
    assert.equal(html.includes('gpt-6.2'), false);
    assert.equal(html.includes('agent-2'), false);
    // The Needs page's card for a request of a harness shows the label of the seat beside a name. Here it does not.
    const permission = {
      ...postView(ask('p-10', 'agent-2', ['Allow once', 'Reject'], 'permission')),
      at: at(-3),
    };
    const card = page(lab(), [permission]);
    assert.ok(card.includes('>Finch</button>'));
    assert.equal(card.includes('Codex'), false);
    assert.equal(card.includes('gpt-6.2'), false);
  });
});

describe('the first sentence', () => {
  it('ends at a stop that a space and a capital letter follow', () => {
    assert.equal(firstSentence('Approve this? It closes at noon.'), 'Approve this?');
    assert.equal(
      firstSentence('Buy one YES on the U.S. 30-year rate above 7.28%, at up to 21¢.'),
      'Buy one YES on the U.S. 30-year rate above 7.28%, at up to 21¢.',
    );
    assert.equal(firstSentence('First line\nSecond line'), 'First line');
    assert.equal(firstSentence('  No stop at all  '), 'No stop at all');
  });
});
