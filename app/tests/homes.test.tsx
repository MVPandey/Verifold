import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { isValidElement, useState } from 'react';
import type { ReactElement, ReactNode } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

import { NO_CANDIDATES, NO_MAP } from '../src/api/client.ts';
import type { Api } from '../src/api/client.ts';
import type {
  AllowanceView,
  CandidateView,
  CandidatesView,
  Deliverable,
  DeliverableOffer,
  HeadlineView,
  LabView,
  MeasureView,
  PostRequest,
  PostView,
  ProposalLine,
  RoundView,
} from '../src/api/types.ts';
import {
  answerLines,
  heldItems,
  milestoneLine,
  numberLine,
  othersLine,
} from '../src/model/home.ts';
import type { NextStep } from '../src/model/home.ts';
import { byRole } from '../src/model/roles.ts';
import { parseRoute } from '../src/model/route.ts';
import type { PageProps, ThreadRead } from '../src/ui/hooks.ts';
import { AllowanceCard } from '../src/ui/Allowances.tsx';
import { Answer, AnswerSheet } from '../src/ui/Answer.tsx';
import { CoordinatorSeat } from '../src/ui/Coordinator.tsx';
import { HeadlineChoice } from '../src/ui/Dashboard.tsx';
import { DeliverDoor, Deliverables, OfferBlock } from '../src/ui/Deliverables.tsx';
import { HeldCard, Home, NeedsYou, PauseActions } from '../src/ui/Home.tsx';
import { Candidates, QuestionForm } from '../src/ui/LabPage.tsx';
import { Plan, Running } from '../src/ui/Plan.tsx';
import { RoundOpener, RoundPanel } from '../src/ui/Rounds.tsx';
import { Members, TimePanel } from '../src/ui/Top.tsx';
import { Proposal } from '../src/ui/Votes.tsx';
import {
  DEFAULTS,
  FINDINGS,
  HARNESSES,
  agentView,
  ask,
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

/** The coordinator. Its own name and its seat's label never show outside an opened thread and the profile. */
const QUILL = agentView('agent-1', {
  agent: { ...agentView('agent-1').agent, name: 'Quill' },
  chosen_name: 'Quill',
  seat: 'Codex · gpt-6.2-sol 1',
  coordinator: true,
});
const FINCH = agentView('agent-2', {
  agent: { ...agentView('agent-2').agent, name: 'Finch' },
  chosen_name: 'Finch',
  seat: 'Codex · gpt-6.2-astra 2',
  picture: { shape: 'circle', color: '#2bb3a3', symbol: 'wave' },
});
const COURTLINE = agentView('agent-4', {
  agent: { ...agentView('agent-4').agent, name: 'Courtline' },
  chosen_name: 'Courtline',
});
/** The acting seat, which holds the allowance. */
const REBATE = agentView('agent-5', {
  agent: { ...agentView('agent-5').agent, name: 'Rebate' },
  chosen_name: 'Rebate',
  acting: true,
});
/** The desk, which drafts an allowance on the person's word. */
const TESSEL = agentView('agent-8', {
  agent: { ...agentView('agent-8').agent, name: 'Tessel' },
  chosen_name: 'Tessel',
  seat: 'Claude Code · claude-fable-5-2 8',
  desk: true,
});
const AGENTS = [QUILL, FINCH, COURTLINE, REBATE, TESSEL];

/** The words that the first screen never shows: the seats' own names, harnesses, and models. */
const HIDDEN = ['Quill', 'Tessel', 'Codex', 'Claude Code', 'gpt-6.2', 'fable'];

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

const MILESTONES = { values: ['1000', '10000', '100000', '1000000'], unit: '$' };

function headline(changes: Partial<HeadlineView> = {}): HeadlineView {
  return {
    label: 'Account value',
    post: 'p-2',
    named_by: 'person',
    named_at: at(-900),
    why: '',
    measure: measure(),
    first: measure({ post: 'p-12', value: '400', as_of: at(-960) }),
    change: '-2.40',
    milestones: MILESTONES,
    reached: 0,
    next_milestone: 0,
    ...changes,
  };
}

const TERMS = {
  holder: 'agent-5',
  purpose: 'Place post-only bids on Kalshi',
  unit: '$',
  per_action: '10',
  total: '100',
  ends_at: at(600),
  check_above: null,
};

/** The allowance in force: Rebate may place bids with the person's money. */
const IN_FORCE: AllowanceView = {
  allowance: 'a-1',
  terms: TERMS,
  state: 'in_force',
  drafted_at: at(-300),
  by: 'agent-8',
  on: 'p-70',
  started_at: at(-290),
  ended_at: null,
  drawn: '4.25',
  stopped: false,
  actions: [],
};

/** The desk's draft, which waits for the person's confirmation. */
const DRAFT: AllowanceView = {
  ...IN_FORCE,
  allowance: 'a-2',
  terms: { ...TERMS, purpose: 'Buy the three rewards bids', total: '30' },
  state: 'draft',
  drafted_at: at(-9),
  on: 'p-81',
  started_at: null,
  drawn: '0',
};

/** Finch's offer of a file, which waits for the person's decision. */
const OFFER: DeliverableOffer = {
  post: 'p-140',
  by: 'agent-2',
  at: at(-30),
  note: 'Every order since the start, with fills and fees.',
  body: '',
  files: ['orders/record.csv'],
  revised: 0,
  state: 'waiting',
  decided_at: null,
  standing: 'open',
  disputed_by: null,
  conceded_to: null,
};

/** A deliverable with Finch's offer. */
const OFFERED: Deliverable = {
  id: 'd-1',
  text: 'A record of every order with its fill price.',
  state: 'offered',
  decided_at: null,
  thread: 't-14',
  offers: [OFFER],
  disputed: [],
  open_asks: [],
};

/** Courtline proposes a Breakthrough badge for Finch's finding. */
const PROPOSAL: ProposalLine = {
  post: 'p-90',
  thread: 't-5',
  by: 'agent-4',
  reason: 'Two reruns from clean copies held.',
  at: at(-40),
};

/** Finch's finding with the proposed badge, as its thread holds it. */
const PROPOSED: PostView = {
  ...postView(
    result('p-90', {
      thread: 't-5',
      author: 'agent-2',
      text: 'Final scores settle within 40 minutes of the whistle. Every league we track.',
    }),
    90,
  ),
  at: at(-90),
  badges: [
    {
      badge: 'breakthrough',
      given: [{ by: 'agent-4', reason: 'Two reruns from clean copies held.', at: at(-40) }],
      waits: true,
      seconder: null,
    },
  ],
};

const READ: ThreadRead = {
  view: {
    thread: { id: 't-5', title: 'Final scores', opened_by: 'agent-2' },
    watching: false,
    members: [],
    posts: [PROPOSED],
  },
  error: null,
};

function candidate(id: string, author: string, text: string, minutes: number): CandidateView {
  return {
    candidate: { ...postView(result(id, { thread: 't-1', author, text })), at: at(-minutes) },
    to_earlier_question: false,
    builds_on: [],
    results: 0,
    no_blind_rerun: [],
    rests_on: null,
    entry: null,
  };
}

const MERIDIAN_SAYS = candidate(
  'p-95',
  'agent-4',
  'Collect the liquidity rewards with post-only bids. The account grows about $4 a day.',
  300,
);
const FINCH_SAYS = candidate(
  'p-97',
  'agent-2',
  'Trade earnings-call markets against the consensus. It made $12.40 on paper.',
  120,
);
const TWO: CandidatesView = { standing: [MERIDIAN_SAYS, FINCH_SAYS], gone: [], closes_on: null };

/** The question's thread, which a candidate in it names as its own. */
const QUESTION_THREAD = summary({
  thread: { id: 't-1', title: 'The question', opened_by: 'person' },
});

const ROUND: RoundView = {
  round: { ...postView(result('p-50', { text: 'What is your best bet now?' })), at: at(-20) },
  open: true,
  closes_at: at(10),
  closed: null,
  entries: [],
  not_entered: ['agent-2'],
};

function lab(changes: Partial<LabView> = {}): LabView {
  return labView({
    question: 'Maximize the value of my Kalshi account.',
    agents: AGENTS,
    ...changes,
  });
}

const reload = (): void => undefined;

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
    threads: [QUESTION_THREAD],
    needs: [],
    report: null,
    candidates: NO_CANDIDATES,
    conversation: null,
    desk: null,
    map: NO_MAP,
    version: 1,
    error: null,
    reload,
    ...changes,
  };
}

/** The data as the first screen passes it to its parts: the two seats by their roles. */
function shown(given: PageProps['data']): PageProps['data'] {
  return { ...given, lab: { ...given.lab, agents: byRole(given.lab.agents) } };
}

function page(given: PageProps['data'] = data()): string {
  return renderToStaticMarkup(<Home api={{} as Api} data={given} now={NOW} />);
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
  (button.props['onClick'] as (event: unknown) => void)({ stopPropagation: () => undefined });
}

/** Return the one element of a component's type in a tree. */
function one(tree: readonly Rendered[], type: unknown): Rendered {
  const found = tree.find((element) => element.type === type);
  assert.ok(found, 'The tree has no such element.');
  return found;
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

/** Return what the component of an element renders, with the element's props. */
function inside(element: Rendered): readonly Rendered[] {
  const render = element.type as (props: Record<string, unknown>) => ReactElement | null;
  return treeOf(() => render(element.props));
}

/**
 * Return the page after the last of some moments, with the state that the component kept through them. The probe
 * calls the component as a function, so its state is the probe's own.
 */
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

/** Let the promises that a press started settle. */
function settle(): Promise<void> {
  return new Promise((resolve) => {
    setImmediate(resolve);
  });
}

/** Return an API whose calls of these names each record their name and arguments, and a reload that counts. */
function recorder(names: readonly string[]): {
  readonly api: Api;
  readonly calls: unknown[][];
  readonly reloads: () => number;
  readonly reload: () => void;
} {
  const calls: unknown[][] = [];
  let count = 0;
  const api = Object.fromEntries(
    names.map((name) => [
      name,
      (...args: unknown[]) => {
        calls.push([name, ...args]);
        return Promise.resolve(lab());
      },
    ]),
  ) as unknown as Api;
  return {
    api,
    calls,
    reloads: () => count,
    reload: () => {
      count += 1;
    },
  };
}

/** Return the part of a page's markup from one text to the next, or to the end. */
function between(html: string, from: string, to?: string): string {
  const start = html.indexOf(from);
  assert.ok(start >= 0, `The page has no "${from}".`);
  const end = to ? html.indexOf(to, start) : -1;
  return html.slice(start, end < 0 ? undefined : end);
}

/** Return the first screen with one of its sheets open, by a press on its button or on the prop that opens it. */
function withSheet(given: PageProps['data'], open: (tree: readonly Rendered[]) => void): string {
  const home = (): ReactElement => Home({ api: {} as Api, data: given, now: NOW });
  return live([{ render: home, then: open }, { render: home }]);
}

describe('the milestone on the number line', () => {
  it('names the next milestone that the number has not reached, as the server counts it', () => {
    assert.equal(milestoneLine(headline()), 'First milestone $1,000.');
    assert.equal(
      milestoneLine(headline({ reached: 1, next_milestone: 1 })),
      'Next milestone $10,000.',
    );
    assert.equal(
      milestoneLine(headline({ reached: 3, next_milestone: 3 })),
      'Next milestone $1,000,000.',
    );
  });

  it('says that every milestone is reached, in short and true words', () => {
    assert.equal(
      milestoneLine(headline({ reached: 4, next_milestone: null })),
      'Every milestone reached.',
    );
    assert.equal(
      milestoneLine(
        headline({ milestones: { values: ['1000'], unit: '$' }, reached: 1, next_milestone: null }),
      ),
      'Milestone $1,000 reached.',
    );
  });

  it('says nothing when the person stated none, when nothing is counted, and from an older server', () => {
    assert.equal(milestoneLine(headline({ milestones: null, reached: null })), null);
    // A measure in another unit than the milestones, or no first measure for one milestone.
    assert.equal(milestoneLine(headline({ reached: null, next_milestone: null })), null);
    const older: HeadlineView = {
      label: 'Account value',
      post: 'p-2',
      named_by: 'person',
      named_at: at(-900),
      why: '',
      measure: measure(),
    };
    assert.equal(milestoneLine(older), null);
    assert.equal(numberLine(older, AGENTS, NOW)?.milestone, null);
  });

  it('stands after the first report, with no bar', () => {
    const html = page(data(lab({ headline_number: headline() })));
    assert.ok(
      html.includes(
        '<span class="h-start">The first report was $400.</span><span class="h-start h-mile">First milestone $1,000.</span><span class="h-checked">last checked 12 h ago. <span class="h-rerun quiet">No other agent reran it.</span></span></p>',
      ),
    );
    const top = between(html, '<header class="h-top">', '</header>');
    assert.equal(top.includes('meter'), false);
    assert.equal(top.includes('progress'), false);
    assert.equal(
      page(data(lab({ headline_number: headline({ milestones: null, reached: null }) }))).includes(
        'h-mile',
      ),
      false,
    );
  });
});

describe('what else waits for the person, in Needs you', () => {
  const busy = lab({
    allowances: [DRAFT, IN_FORCE, { ...DRAFT, allowance: 'a-0', state: 'replaced' }],
    deliverables: [
      OFFERED,
      // An offer of a deliverable that the person accepted waits for nothing.
      { ...OFFERED, id: 'd-2', state: 'accepted', offers: [{ ...OFFER, post: 'p-141' }] },
      // Neither does an offer that the person decided about.
      {
        ...OFFERED,
        id: 'd-3',
        state: 'changes_asked',
        offers: [{ ...OFFER, post: 'p-142', state: 'changes_asked' }],
      },
    ],
    proposals: [PROPOSAL],
  });

  it('lists a draft, an offer, and a proposed badge in the order that they came, with their lines', () => {
    const items = heldItems({ ...busy, agents: byRole(busy.agents) });
    assert.deepEqual(
      items.map((item) => [item.kind, item.who, item.line]),
      [
        [
          'proposal',
          'agent-4',
          'Proposes a Breakthrough badge: Two reruns from clean copies held.',
        ],
        ['offer', 'agent-2', 'Offers a file for: A record of every order with its fill price.'],
        ['draft', 'agent-8', 'Allowance for Rebate: Buy the three rewards bids'],
      ],
    );
    assert.deepEqual(heldItems(lab()), []);
  });

  it('shows the first in full and the others in one line each, like an ask, and counts them as waiting', () => {
    const html = page(data(busy));
    assert.ok(html.includes('<h2 class="h-label waits">Needs you</h2>'));
    assert.equal(html.includes('Nothing needs you'), false);
    const needs = between(html, '>Needs you</h2>', '</section>');
    // The proposal came first: its card stands in full, and it reads its post's thread.
    assert.ok(needs.includes('aria-label="Courtline proposes a Breakthrough badge"'));
    assert.ok(needs.includes('proposed 40 min ago'));
    assert.ok(needs.includes('Loading the post.'));
    // The other two stand in one line each, with who, when, and what.
    assert.ok(
      needs.includes(
        '<button type="button" class="h-line">Offers a file for: A record of every order with its fill price.</button>',
      ),
    );
    assert.ok(needs.includes('offered 30 min ago'));
    assert.ok(
      needs.includes(
        '<button type="button" class="h-line">Allowance for Rebate: Buy the three rewards bids</button>',
      ),
    );
    assert.ok(needs.includes('<b>Desk</b>'));
    assert.ok(needs.includes('drafted 9 min ago'));
    for (const word of HIDDEN) assert.equal(html.includes(word), false, word);
  });

  it('comes after an ask that closes, and a press on its line opens it in full', () => {
    const asked: PostView = {
      ...postView({
        ...ask('p-20', 'agent-1', ['Approve', 'Keep on paper'], null),
        text: 'Do you approve these bids?',
        ends_at: at(13),
      } as never),
      at: at(-5),
    };
    const given = data(busy, { needs: [asked] });
    const html = page(given);
    assert.ok(html.indexOf('Do you approve these bids?') < html.indexOf('Proposes a Breakthrough'));
    const props = {
      api: {} as Api,
      data: shown(given),
      now: NOW,
      answered: [],
      onAnswered: () => undefined,
      writing: null,
      onWrite: () => undefined,
      onClosed: () => undefined,
      onStep: () => undefined,
    };
    const opened = live([
      {
        render: () => NeedsYou(props),
        then: (tree) => {
          const line = tree.find((element) => {
            const entry = element.props['entry'] as { readonly key: string } | undefined;
            return entry?.key === 'allowance a-2';
          });
          assert.ok(line);
          (line.props['onOpen'] as () => void)();
        },
      },
      { render: () => NeedsYou(props) },
    ]);
    assert.ok(opened.includes('aria-label="Desk drafted an allowance"'));
    assert.ok(opened.includes('>Confirm allowance</button>'));
    // The ask is one line now.
    assert.ok(
      opened.includes('<button type="button" class="h-line">Do you approve these bids?</button>'),
    );
  });

  it('confirms a draft with the lab page’s card, and lets the person tell the desk what to change', async () => {
    const { api, calls, reloads, reload: counted } = recorder(['startAllowance']);
    const given = { ...shown(data(lab({ allowances: [DRAFT] }))), reload: counted };
    const item = heldItems(given.lab)[0];
    assert.ok(item);
    const card = one(
      treeOf(() => HeldCard({ api, data: given, now: NOW, item })),
      AllowanceCard,
    );
    assert.deepEqual(
      [card.props['api'], card.props['view'], card.props['lab'], card.props['reload']],
      [api, DRAFT, given.lab, counted],
    );
    // With a desk, "Change" puts the cursor in the box at the foot, which writes to the desk.
    assert.equal(typeof card.props['onChange'], 'function');
    const cardProps = card.props as Parameters<typeof AllowanceCard>[0];
    const render = (): ReactElement => AllowanceCard(cardProps);
    assert.ok(renderToStaticMarkup(<AllowanceCard {...cardProps} />).includes('>Change</button>'));
    live([{ render, then: (tree) => press(tree, 'Confirm allowance') }, { render }]);
    await settle();
    assert.deepEqual(calls, [['startAllowance', 'a-2']]);
    assert.equal(reloads(), 1);
    // Without a desk, the draft has no "Change".
    const alone = shown(data(lab({ agents: [QUILL, REBATE], allowances: [DRAFT] })));
    const first = heldItems(alone.lab)[0];
    assert.ok(first);
    const plain = one(
      treeOf(() => HeldCard({ api, data: alone, now: NOW, item: first })),
      AllowanceCard,
    );
    assert.equal('onChange' in plain.props, false);
  });

  it('decides an offer with the lab page’s offer: accept it, or ask for changes in words', async () => {
    const { api, calls } = recorder(['decideDeliverable']);
    const given = shown(data(lab({ deliverables: [OFFERED] })));
    const item = heldItems(given.lab)[0];
    assert.ok(item?.kind === 'offer');
    const html = renderToStaticMarkup(<HeldCard api={api} data={given} now={NOW} item={item} />);
    assert.ok(html.includes('aria-label="Finch offers a file for a deliverable"'));
    assert.ok(html.includes('offers a file for your deliverable'));
    assert.ok(html.includes('<p class="h-q">A record of every order with its fill price.</p>'));
    assert.ok(html.includes('<code'));
    assert.ok(html.includes('orders/record.csv'));
    assert.ok(html.includes('Waits for your decision'));
    const [need] = treeOf(() => HeldCard({ api, data: given, now: NOW, item }));
    assert.ok(need);
    const offer = one(inside(need), OfferBlock);
    assert.deepEqual(
      [offer.props['item'], offer.props['offer'], offer.props['api'], offer.props['lab']],
      [OFFERED, OFFER, api, given.lab],
    );
    const render = (): ReactElement =>
      OfferBlock(offer.props as unknown as Parameters<typeof OfferBlock>[0]);
    live([{ render, then: (tree) => press(tree, 'Accept') }, { render }]);
    let saved = Promise.resolve();
    live([
      { render, then: (tree) => press(tree, 'Ask for changes') },
      {
        render,
        then: (tree) => {
          const form = tree.find((element) => typeof element.props['onSave'] === 'function');
          assert.ok(form);
          saved = (form.props['onSave'] as (text: string) => Promise<void>)('Add the fees.');
        },
      },
      { render },
    ]);
    await saved;
    await settle();
    assert.deepEqual(calls, [
      ['decideDeliverable', 'd-1', 'accept', 'p-140'],
      ['decideDeliverable', 'd-1', 'ask_changes', 'p-140', 'Add the fees.'],
    ]);
  });

  it('seconds a proposed Breakthrough badge with the form of the post’s votes, or declines it', async () => {
    const { api, calls, reloads, reload: counted } = recorder(['badge']);
    const given = { ...shown(data(lab({ proposals: [PROPOSAL] }))), reload: counted };
    const item = heldItems(given.lab)[0];
    assert.ok(item?.kind === 'proposal');
    const html = renderToStaticMarkup(
      <HeldCard api={api} data={given} now={NOW} item={item} read={READ} />,
    );
    // The post that the badge is for, by its author, with the way to it on this page.
    assert.ok(
      html.includes(
        '<button type="button" class="h-open h-name">Finch</button>: Final scores settle within 40 minutes of the whistle.',
      ),
    );
    assert.ok(html.includes('<a href="#/home/thread/t-5/p-90">See it in its thread</a>'));
    assert.ok(html.includes('Proposed as a breakthrough by Courtline. Waits for you.'));
    assert.ok(html.includes('>Second it</button>'));
    // The card reads the post in its thread, which the page reads for it.
    const [need] = treeOf(() => HeldCard({ api, data: given, now: NOW, item, read: READ }));
    assert.ok(need);
    const [card] = inside(need);
    assert.ok(card);
    const form = one(inside(card), Proposal);
    assert.equal(form.props['item'], PROPOSED);
    const render = (): ReactElement => Proposal(form.props as Parameters<typeof Proposal>[0]);
    const submit = (tree: readonly Rendered[]): void => {
      const element = tree.find((shown_) => shown_.type === 'form');
      assert.ok(element);
      (element.props['onSubmit'] as (event: unknown) => void)({ preventDefault: () => undefined });
    };
    live([{ render, then: submit }, { render }]);
    live([{ render, then: (tree) => press(tree, 'Not this one') }, { render }]);
    await settle();
    assert.deepEqual(calls, [
      ['badge', { post: 'p-90', badge: 'breakthrough', action: 'second', reason: '' }],
      ['badge', { post: 'p-90', badge: 'breakthrough', action: 'take_back', giver: 'agent-4' }],
    ]);
    assert.equal(reloads(), 2);
  });
});

describe('the lab’s answer on the first screen', () => {
  const closing = lab({
    state: 'closing',
    close: { id: 'p-99', thread: 't-1', author: 'agent-4' },
    close_agreed: 1,
    close_among: 5,
  });

  it('shows nothing while no candidate and no close stand', () => {
    assert.equal(answerLines(NO_CANDIDATES, lab()), null);
    const html = page();
    assert.equal(html.includes('h-answer'), false);
    assert.equal(html.includes('Candidate answers'), false);
  });

  it('shows the newest candidate’s first line as its author’s words, and counts the others', () => {
    const lines = answerLines(TWO, lab());
    assert.ok(lines);
    assert.equal(lines.shown, FINCH_SAYS);
    assert.equal(lines.others, 1);
    assert.equal(lines.close, null);
    assert.equal(lines.label, 'Candidate answers');
    assert.equal(othersLine(1), '1 more candidate answer.');
    assert.equal(othersLine(2), '2 more candidate answers.');
    assert.equal(othersLine(0), null);
    const html = page(data(lab(), { candidates: TWO }));
    const answer = between(html, '<section class="h-sec h-answer">', '</section>');
    assert.ok(answer.includes('<h2 class="h-label">Candidate answers</h2>'));
    assert.ok(
      answer.includes(
        '<b>Finch</b></button><span class="h-proposed">proposed 2 h ago:</span> <span class="h-words">Trade earnings-call markets against the consensus.</span>',
      ),
    );
    assert.ok(answer.includes('<span>1 more candidate answer.</span>'));
    assert.ok(answer.includes('>See them all</button>'));
    // It stands between Needs you and Today.
    assert.ok(html.indexOf('>Needs you</h2>') < html.indexOf('h-answer'));
    assert.ok(html.indexOf('h-answer') < html.indexOf('>Today</h2>'));
    const alone = page(data(lab(), { candidates: { ...TWO, standing: [MERIDIAN_SAYS] } }));
    assert.ok(alone.includes('>Read it in full</button>'));
    assert.equal(alone.includes('more candidate'), false);
  });

  it('shows the candidate that the close names, with the lab page’s close line as a link to the close', () => {
    const named = { ...TWO, closes_on: MERIDIAN_SAYS };
    const lines = answerLines(named, closing);
    assert.ok(lines);
    assert.equal(lines.shown, MERIDIAN_SAYS);
    assert.equal(lines.close, 'An agent says that the lab is done (2 of 5 agents so far).');
    const html = page(data(closing, { candidates: named }));
    assert.ok(
      html.includes(
        '<a href="#/home/thread/t-1/p-99">An agent says that the lab is done (2 of 5 agents so far).</a>',
      ),
    );
    assert.ok(
      html.includes(
        '<span class="h-words">Collect the liquidity rewards with post-only bids.</span>',
      ),
    );
    const closed = answerLines(named, { ...closing, state: 'closed' });
    assert.equal(closed?.label, 'The lab’s answer');
    assert.equal(closed?.answered, true);
    // A close without a candidate that stands still shows, with its line.
    const bare = answerLines(NO_CANDIDATES, closing);
    assert.ok(bare);
    assert.equal(bare.shown, null);
    assert.ok(
      renderToStaticMarkup(
        <Answer lines={bare} lab={closing} now={NOW} open={false} onOpen={() => undefined} />,
      ).includes('>See the candidates</button>'),
    );
  });

  it('opens the lab page’s full view of the candidates beside the page', () => {
    const named = { ...TWO, closes_on: MERIDIAN_SAYS };
    const given = data({ ...closing, state: 'closed' }, { candidates: named });
    const html = withSheet(given, (tree) => {
      (one(tree, Answer).props['onOpen'] as () => void)();
    });
    const sheet = between(html, '<aside class="h-sheet" aria-label="The lab’s answer">');
    assert.ok(sheet.includes('Collect the liquidity rewards'));
    assert.ok(sheet.includes('1 other candidate'));
    assert.ok(
      sheet.includes(
        'The agents say that the lab is done (2 of 5 agents). You can still steer it.',
      ),
    );
    const lines = answerLines(named, { ...closing, state: 'closed' });
    assert.ok(lines);
    const view = one(
      treeOf(() =>
        AnswerSheet({
          lines,
          candidates: named,
          lab: closing,
          threads: [QUESTION_THREAD],
          agents: byRole(AGENTS),
          now: NOW,
        }),
      ),
      Candidates,
    );
    assert.deepEqual(
      [view.props['view'], view.props['answered'], view.props['open'], view.props['question']],
      [named, true, true, 't-1'],
    );
  });
});

describe('“Pause all actions” in the top', () => {
  it('shows exactly while an allowance is in force', () => {
    const top = (given: LabView): string =>
      between(page(data(given)), '<header class="h-top">', '</header>');
    assert.ok(top(lab({ allowances: [IN_FORCE] })).includes('>Pause all actions</button>'));
    for (const allowances of [
      [],
      [DRAFT],
      [{ ...IN_FORCE, state: 'ended' as const }],
      [{ ...IN_FORCE, state: 'over' as const }],
    ]) {
      assert.equal(top(lab({ allowances })).includes('actions'), false, String(allowances.length));
    }
    // While the person paused every action, the press lets them go on.
    assert.ok(
      top(lab({ allowances: [IN_FORCE], actions_paused: at(-3) })).includes(
        '>Let actions go on</button>',
      ),
    );
  });

  it('pauses every action with the lab page’s call, and lets them go on again', async () => {
    const { api, calls, reloads, reload: counted } = recorder(['pauseActions']);
    const running = (): ReactElement =>
      PauseActions({ api, lab: lab({ allowances: [IN_FORCE] }), reload: counted });
    live([
      { render: running, then: (tree) => press(tree, 'Pause all actions') },
      { render: running },
    ]);
    const paused = (): ReactElement =>
      PauseActions({
        api,
        lab: lab({ allowances: [IN_FORCE], actions_paused: at(-3) }),
        reload: counted,
      });
    live([
      { render: paused, then: (tree) => press(tree, 'Let actions go on') },
      { render: paused },
    ]);
    await settle();
    assert.deepEqual(calls, [
      ['pauseActions', true],
      ['pauseActions', false],
    ]);
    assert.equal(reloads(), 2);
  });
});

describe('the plan: what the lab works to, and the person’s controls for it', () => {
  const planned = lab({
    headline_number: headline({ milestones: { values: ['1000', '10000'], unit: '$' } }),
    deliverables: [OFFERED],
    allowances: [IN_FORCE, DRAFT],
  });

  it('revises the question with the lab page’s form, and keeps the earlier versions', async () => {
    const { api, calls, reloads, reload: counted } = recorder(['reviseQuestion']);
    const render = (): ReactElement => Plan({ lab: planned, now: NOW, api, reload: counted });
    let form: Rendered | undefined;
    const html = live([
      { render, then: (tree) => press(tree, 'Edit') },
      {
        render,
        then: (tree) => {
          form = one(tree, QuestionForm);
        },
      },
      { render },
    ]);
    assert.ok(form);
    assert.equal(form.props['question'], planned.question);
    assert.equal(html.includes('h-whole'), false);
    await (form.props['onSave'] as (text: string, note: string) => Promise<void>)(
      'Grow the account to $1000.',
      'Name the goal.',
    );
    assert.deepEqual(calls, [['reviseQuestion', 'Grow the account to $1000.', 'Name the goal.']]);
    assert.equal(reloads(), 1);
  });

  it('names the headline number and states its milestones with the Dashboard tab’s control', () => {
    const tree = treeOf(() => Plan({ lab: planned, now: NOW, api: {} as Api, reload }));
    const choice = one(tree, HeadlineChoice).props;
    assert.deepEqual([choice['lab'], choice['now'], choice['reload']], [planned, NOW, reload]);
    const html = renderToStaticMarkup(
      <Plan lab={planned} now={NOW} api={{} as Api} reload={reload} />,
    );
    assert.ok(html.includes('Your milestones: $1,000, $10,000. Next: $1,000.'));
    assert.ok(html.includes('>Name it</button>'));
    assert.ok(html.includes('>Set them</button>'));
  });

  it('adds, changes, and removes deliverables in the lab page’s panel, which its line opens', async () => {
    const { api, calls } = recorder(['addDeliverable']);
    const render = (): ReactElement => Plan({ lab: planned, now: NOW, api, reload });
    let panel: Rendered | undefined;
    const html = live([
      {
        render,
        then: (tree) => {
          (one(tree, DeliverDoor).props['onToggle'] as () => void)();
        },
      },
      {
        render,
        then: (tree) => {
          panel = one(tree, Deliverables);
        },
      },
      { render },
    ]);
    assert.ok(panel);
    assert.deepEqual(
      [panel.props['api'], panel.props['list'], panel.props['removed'], panel.props['lab']],
      [api, planned.deliverables, planned.removed_deliverables, planned],
    );
    assert.ok(html.includes('aria-label="Deliverables"'));
    assert.ok(html.includes('aria-label="Edit this deliverable"'));
    assert.ok(html.includes('>Add a deliverable</button>'));
    // The panel's own form adds one, as on the lab page.
    const props = panel.props as unknown as Parameters<typeof Deliverables>[0];
    const shownPanel = (): ReactElement => Deliverables(props);
    let saved = Promise.resolve();
    live([
      { render: shownPanel, then: (tree) => press(tree, 'Add a deliverable') },
      {
        render: shownPanel,
        then: (tree) => {
          const form = tree.find((element) => typeof element.props['onSave'] === 'function');
          assert.ok(form);
          saved = (form.props['onSave'] as (text: string) => Promise<void>)('A one-page answer.');
        },
      },
      { render: shownPanel },
    ]);
    await saved;
    assert.deepEqual(calls, [['addDeliverable', 'A one-page answer.']]);
  });

  it('shows each allowance in force with its meter and the way to end it', async () => {
    const { api, calls } = recorder(['endAllowance']);
    const tree = treeOf(() => Plan({ lab: planned, now: NOW, api, reload }));
    const cards = tree.filter((element) => element.type === AllowanceCard);
    assert.deepEqual(
      cards.map((card) => card.props['view']),
      [IN_FORCE],
    );
    const card = cards[0];
    assert.ok(card);
    const cardProps = card.props as Parameters<typeof AllowanceCard>[0];
    const render = (): ReactElement => AllowanceCard(cardProps);
    const html = renderToStaticMarkup(<AllowanceCard {...cardProps} />);
    assert.ok(html.includes('role="meter"'));
    // The top holds the press that pauses every action, so the card has none.
    assert.equal(html.includes('Pause all actions'), false);
    live([{ render, then: (seen) => press(seen, 'End allowance') }, { render }]);
    await settle();
    assert.deepEqual(calls, [['endAllowance', 'a-1']]);
  });
});

describe('“Time and agents”: the controls that run the lab', () => {
  const map = {
    ...NO_MAP,
    branches: [{ id: 'b-1', title: 'Sports scores', added_by: 'p-5', idea_list: [] }],
  };
  const conversation = {
    coordinator: 'agent-1',
    thread: null,
    waits: [],
    no_reply: [],
    asks: [],
    powers: [{ power: 'time' as const, on: false, since: null, used: 0 }],
    deeds: [],
    moves: [],
    grant: null,
  };

  function running(given: PageProps['data'], api: Api = {} as Api): Parameters<typeof Running>[0] {
    return {
      api,
      data: shown(given),
      now: NOW,
      invitation: null,
      onInvitation: () => undefined,
      step: null,
    };
  }

  it('opens from its own link at the top, beside “The plan”', () => {
    const html = withSheet(data(), (tree) => press(tree, 'Time and agents'));
    assert.ok(html.includes('aria-expanded="true">Time and agents</button>'));
    const sheet = between(html, '<aside class="h-sheet" aria-label="Time and agents">');
    for (const part of ['Time and limits', 'Agents', 'Rounds', 'Other pages']) {
      assert.ok(sheet.includes(`<h3 class="h-kicker">${part}</h3>`), part);
    }
    // The plan holds what the lab works to, and none of these.
    const plan = withSheet(data(), (tree) => press(tree, 'The plan'));
    const planSheet = between(plan, '<aside class="h-sheet" aria-label="The plan">');
    for (const part of ['Time and limits', 'Add an agent', 'Rounds']) {
      assert.equal(planSheet.includes(part), false, part);
    }
  });

  it('holds the time, the limits, and the agents, where an added agent’s seat can be the desk', () => {
    const props = running(data(lab({ ends_at: at(600) })));
    const tree = treeOf(() => Running(props));
    assert.deepEqual(one(tree, TimePanel).props['lab'], props.data.lab);
    assert.deepEqual(one(tree, Members).props['lab'], props.data.lab);
    const html = renderToStaticMarkup(<Running {...props} />);
    assert.ok(html.includes('>30 more min</button>'));
    assert.ok(html.includes('Add an agent'));
    assert.ok(html.includes('Desk. It answers you in the desk chat and acts on your word.'));
    for (const word of ['Quill', 'Tessel']) assert.equal(html.includes(word), false, word);
  });

  it('holds the coordinator’s seat with its conversation, its log of moves, and its powers', () => {
    const props = running(data(lab(), { conversation }));
    const seat = one(
      treeOf(() => Running(props)),
      CoordinatorSeat,
    ).props;
    assert.deepEqual(
      [seat['api'], seat['data'], seat['now'], seat['tab']],
      [props.api, props.data, NOW, null],
    );
    const html = live([
      {
        render: () => Running(props),
        then: (tree) => {
          (one(tree, CoordinatorSeat).props['onTab'] as (tab: string) => void)('powers');
        },
      },
      { render: () => Running(props) },
    ]);
    assert.ok(html.includes('aria-label="Coordinator, the coordinator"'));
    assert.ok(html.includes('>What Coordinator may do</button>'));
    assert.ok(html.includes('>Moves</button>'));
    assert.ok(html.includes('Give the lab more time'));
    // Without a desk, the person talks with the coordinator here.
    const alone = running(data(lab({ agents: [QUILL, FINCH] }), { conversation }));
    assert.ok(
      renderToStaticMarkup(<Running {...alone} />).includes('>Talk to Coordinator</button>'),
    );
    // A lab with no coordinator has none: the member list says how the seat stands.
    const none = running(data(lab({ agents: [FINCH, TESSEL] })));
    assert.equal(
      treeOf(() => Running(none)).some((element) => element.type === CoordinatorSeat),
      false,
    );
    assert.ok(renderToStaticMarkup(<Running {...none} />).includes('No coordinator.'));
  });

  it('opens a round with the lab page’s control, and shows the newest round under it', async () => {
    const posted: PostRequest[] = [];
    let reloads = 0;
    const api = {
      post: (request: PostRequest) => {
        posted.push(request);
        return Promise.resolve(PROPOSED);
      },
    } as unknown as Api;
    const given = { ...data(lab({ round: null })), reload: () => (reloads += 1) };
    const tree = treeOf(() => Running(running(given, api)));
    const opener = one(tree, RoundOpener).props;
    const request = { kind: 'round', text: 'What is your best bet now?', minutes: 10 } as never;
    await (opener['onOpen'] as (sent: PostRequest) => Promise<void>)(request);
    assert.deepEqual(posted, [request]);
    assert.equal(reloads, 1);
    assert.ok(
      renderToStaticMarkup(<Running {...running(given)} />).includes('Ask every agent at once'),
    );
    const open = running(data(lab({ round: ROUND })));
    assert.equal(
      one(
        treeOf(() => Running(open)),
        RoundPanel,
      ).props['round'],
      ROUND,
    );
  });

  it('links to all the threads, to the map and the dashboard while the lab has them, and to the norms and the settings', () => {
    const links = (given: PageProps['data']): string =>
      between(renderToStaticMarkup(<Running {...running(given)} />), '<p class="h-pages">', '</p>');
    const all = links(data(lab({ headline_number: headline() }), { map }));
    assert.equal(
      all,
      '<p class="h-pages"><a href="#/threads">All threads</a><a href="#/map">Map</a><a href="#/dashboard">Dashboard</a><a href="#/norms">Norms</a><a href="#/settings">Settings</a>',
    );
    assert.equal(
      links(data()),
      '<p class="h-pages"><a href="#/threads">All threads</a><a href="#/norms">Norms</a><a href="#/settings">Settings</a>',
    );
    // The link leads to the wall of thread cards with its tabs, the lab's page before this one.
    assert.deepEqual(parseRoute('#/threads'), { page: 'wall' });
  });

  it('opens at the control that a button of an ended lab names', () => {
    const cases: readonly (readonly [Partial<LabView>, NextStep, string])[] = [
      [{ out_of_time: true, ends_at: at(-60) }, 'time', '>30 more min</button>'],
      [{ limit: 'dollars' }, 'budget', '>Set budget</button>'],
      [{ limit: 'disk' }, 'disk', 'Disk limit in GB'],
    ];
    for (const [changes, step, control] of cases) {
      const given = data(lab({ ...changes, waits: [], missed: [] }));
      let opened: unknown = null;
      const html = live([
        {
          render: () => Home({ api: {} as Api, data: given, now: NOW }),
          then: (tree) => {
            (one(tree, NeedsYou).props['onStep'] as (next: NextStep) => void)(step);
          },
        },
        {
          render: () => Home({ api: {} as Api, data: given, now: NOW }),
          then: (tree) => {
            opened = one(tree, Running).props['step'];
          },
        },
        { render: () => Home({ api: {} as Api, data: given, now: NOW }) },
      ]);
      assert.equal(opened, step);
      const sheet = between(html, '<aside class="h-sheet" aria-label="Time and agents">');
      assert.ok(sheet.includes(control), step);
    }
  });
});

describe('the first screen stays as simple as it was', () => {
  it('adds nothing when no answer stands, no allowance is in force, and nothing else waits', () => {
    const html = page(data(lab({ headline_number: headline() })));
    for (const part of ['h-answer', 'Pause all actions', 'h-held', 'Confirm allowance']) {
      assert.equal(html.includes(part), false, part);
    }
    const sections = html.match(/<section class="h-sec[^"]*"/g) ?? [];
    assert.equal(sections.length, 3);
  });

  it('opens a thread on this page from a link in a sheet or a card of the lab page', () => {
    const tree = treeOf(() => Home({ api: {} as Api, data: data(), now: NOW }));
    const beside = tree.find((element) => element.props['className'] === 'h-beside');
    assert.equal(typeof beside?.props['onClickCapture'], 'function');
    const first = tree.find((element) => element.props['className'] === 'h-scroll');
    assert.equal(typeof first?.props['onClickCapture'], 'function');
  });
});
