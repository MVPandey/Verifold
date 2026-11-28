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
  LabView,
  Missed,
  Picture as PictureChoice,
  Post,
  PostView,
  ThreadSummary,
  ThreadView,
} from '../src/api/types.ts';
import { endedLine, nextSteps, stoppedAgents } from '../src/model/home.ts';
import type { NextStep } from '../src/model/home.ts';
import { ROLE_NAMES, byRole, roleOf, shownAs } from '../src/model/roles.ts';
import type { HomeRoute } from '../src/model/route.ts';
import { moreTime } from '../src/model/time.ts';
import type { PageProps } from '../src/ui/hooks.ts';
import { Home, NeedsYou } from '../src/ui/Home.tsx';
import { LimitsPanel } from '../src/ui/Limits.tsx';
import { LabPaceControls } from '../src/ui/Pace.tsx';
import { Picture, Profiles, RolePicture, SHAPES, SYMBOLS } from '../src/ui/Picture.tsx';
import type { ProfileDoor } from '../src/ui/Picture.tsx';
import { Asker, FaceButton, NameButton, Running } from '../src/ui/Plan.tsx';
import { StartAgain } from '../src/ui/Profile.tsx';
import { DeskFace } from '../src/ui/Talk.tsx';
import { Members, TimePanel } from '../src/ui/Top.tsx';
import {
  DEFAULTS,
  FINDINGS,
  HARNESSES,
  agentView,
  ask,
  labView,
  postView,
  summary,
} from './fixtures.ts';

/** The lab opened at 14:00 on Nov 6, so it is 16 h 7 min in. */
const NOW = new Date('2026-11-07T06:07:00Z');

/** Return the ISO time `minutes` from now: in the past for a negative number. */
function at(minutes: number): string {
  return new Date(NOW.getTime() + minutes * 60_000).toISOString();
}

/** The colors that an agent can choose, as `Color` in the server's `protocol/agents.py`. */
const COLORS = [
  '#f08c3a',
  '#3d9be9',
  '#e05a9c',
  '#3fb56b',
  '#e3b341',
  '#2bb3a3',
  '#e8674f',
  '#7d8bd9',
];

/**
 * The desk. It kept the name that Verifold gave it, and it chose the picture nearest to the desk's own: a square in a
 * violet color with four dots. Its seat's label names its harness and model.
 */
const BIRCH = agentView('agent-1', {
  agent: { ...agentView('agent-1').agent, name: 'Birch', given_name: 'Birch' },
  seat: 'Claude Code · claude-fable-5-2 1',
  desk: true,
  picture: { shape: 'square', color: '#7d8bd9', symbol: 'dots' },
});
/** The coordinator, in a turn. It chose its name and its picture. */
const QUILL = agentView('agent-2', {
  agent: { ...agentView('agent-2').agent, name: 'Quill' },
  chosen_name: 'Quill',
  seat: 'Codex · gpt-6.2-sol 2',
  coordinator: true,
  in_turn: true,
  picture: { shape: 'hex', color: '#e3b341', symbol: 'orbit' },
});
/** An agent in a turn, with no seat of a role. */
const FINCH = agentView('agent-3', {
  agent: { ...agentView('agent-3').agent, name: 'Finch' },
  chosen_name: 'Finch',
  seat: 'Codex · gpt-6.2-astra 3',
  in_turn: true,
  picture: { shape: 'circle', color: '#2bb3a3', symbol: 'wave' },
});
const AGENTS = [BIRCH, QUILL, FINCH];

/** The words of a seat's label, and the agents' own names, which the first screen never shows. */
const HIDDEN = ['Birch', 'Quill', 'Claude Code', 'Codex', 'gpt-6.2', 'fable', '#7d8bd9', '#e3b341'];

const CHAT = { id: 't-9', title: 'Desk chat', opened_by: 'person', desk: true };

/** A thread of the lab's work, whose newest post is the coordinator's, 6 minutes ago. */
function thread(id: string, title: string, changes: Partial<ThreadSummary> = {}): ThreadSummary {
  return summary({
    thread: { id, title, opened_by: 'agent-2' },
    last_at: at(-6),
    latest: {
      id: `p-${id.slice(2)}0`,
      thread: id,
      author: 'agent-2',
      kind: 'result',
      text: 'On it.',
      seq: 9,
    },
    ...changes,
  });
}

const THREADS = [
  thread('t-3', 'Whether final scores settle within the hour', {
    team: ['agent-2', 'agent-3'],
    checked: 1,
    not_checked: 2,
  }),
  thread('t-4', 'Crypto funding rates', { not_checked: 1 }),
  summary({ thread: CHAT, last_at: at(-4) }),
];

function branch(
  id: string,
  title: string,
  threadId: string,
  changes: Partial<BranchView> = {},
): BranchView {
  return {
    id,
    title,
    added_by: 'p-50',
    idea_list: [
      {
        id: `p-6${id.slice(2)}`,
        thread: threadId,
        author: 'agent-3',
        at: at(-300),
        text: 'An idea.',
      },
    ],
    ...changes,
  };
}

const MAP = {
  ...NO_MAP,
  branches: [
    branch('b-1', 'Sports scores', 't-3'),
    branch('b-2', 'Crypto prices', 't-4', {
      retired: true,
      retired_by: 'p-70',
      retirement: {
        id: 'p-70',
        thread: 't-4',
        author: 'agent-2',
        at: at(-120),
        text: 'A finding did not hold.',
      },
    }),
  ],
};

/** A post in the desk chat, `minutes` ago. */
function chat(id: string, author: string, text: string, minutes: number): PostView {
  const post = {
    ...ask(id, author),
    kind: 'message',
    thread: 't-9',
    text,
    mentions: [],
  } as unknown as Post;
  return { ...postView(post, Number(id.slice(2))), at: at(-minutes) };
}

/** The coordinator's own ask to the person, which closes in 13 minutes. */
const ASK: PostView = {
  ...postView({
    ...ask('p-20', 'agent-2', ['Approve these bids', 'Keep them on paper'], null),
    thread: 't-3',
    text: 'Do you approve these three bids?',
    ends_at: at(13),
  } as Post),
  at: at(-5),
};

/** The coordinator's request for more time, which waits until the person answers. */
const REQUEST: PostView = {
  ...postView({
    ...ask('p-21', 'agent-2'),
    kind: 'request',
    thread: 't-3',
    text: 'The depth run needs about 90 minutes.',
    move: { type: 'time', minutes: 120 },
  } as unknown as Post),
  at: at(-30),
};

const MISSED: Missed = {
  kind: 'answer',
  agent: 'agent-2',
  what: 'Approve one bid on SOFR?',
  since: at(-180),
  post: 'p-40',
  thread: 't-3',
  ended_at: at(-175),
  closing: { id: 'p-41', thread: 't-3', author: 'agent-2', text: 'I kept it on paper.' },
};

function lab(changes: Partial<LabView> = {}): LabView {
  return labView({
    question: 'Maximize the value of my Kalshi account.',
    agents: AGENTS,
    changes: { start: '2026-11-06T14:00:00Z', threads: [] },
    waits: [
      {
        kind: 'approval',
        agent: 'agent-2',
        what: 'Asks for more time for the lab',
        since: at(-30),
        post: 'p-21',
        thread: 't-3',
      },
    ],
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
    threads: THREADS,
    needs: [ASK, REQUEST],
    report: null,
    candidates: NO_CANDIDATES,
    conversation: null,
    desk: {
      desk: 'agent-1',
      thread: {
        thread: CHAT,
        watching: false,
        members: [],
        posts: [
          chat('p-81', 'person', 'What is the account worth now?', 5),
          chat('p-82', 'agent-1', 'It stands at $397.60.', 4),
        ],
      },
      actions: [
        {
          on: 'p-81',
          at: at(-5),
          kind: 'interrupt',
          post: null,
          thread: null,
          agent: 'agent-2',
          deliverable: null,
          change: null,
          ends_at: null,
        },
      ],
    },
    map: MAP,
    version: 1,
    error: null,
    reload,
    ...changes,
  };
}

/** The open thread t-3: a post of the coordinator, with the byline that the server gives it. */
const OPEN: ThreadView = {
  thread: THREADS[0]?.thread ?? CHAT,
  watching: false,
  members: [],
  person_reaches: ['agent-2'],
  posts: [
    {
      ...postView({ ...ASK.post, id: 'p-30', kind: 'message', text: 'I ran the depth test.' }, 30),
      at: at(-6),
      by: { name: 'Quill', seat: 'Codex · gpt-6.2-sol 2', marks: [], role: '' },
    },
  ],
};

function page(
  given: PageProps['data'] = data(),
  where: HomeRoute = { page: 'home' },
  view: ThreadView | null = null,
  door?: ProfileDoor,
): string {
  const home = (
    <Home api={{} as Api} data={given} now={NOW} place={where} read={{ view, error: null }} />
  );
  return renderToStaticMarkup(door ? <Profiles value={door}>{home}</Profiles> : home);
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

/**
 * Return the page after the last of some moments, with the state that the component kept through them, as in
 * home.test.tsx. `door` is the profile door that the moments render under.
 */
function live(
  moments: readonly {
    readonly render: () => ReactElement | null;
    readonly then?: (tree: readonly Rendered[]) => void;
  }[],
  door: ProfileDoor = { shown: null, show: () => undefined },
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
  return renderToStaticMarkup(
    <Profiles value={door}>
      <Probe />
    </Profiles>,
  );
}

/** Return what a component renders, read while React renders it, so that its hooks run. */
function treeOf(render: () => ReactElement | null): readonly Rendered[] {
  let tree: readonly Rendered[] = [];
  function Probe(): ReactElement | null {
    const shown = render();
    tree = elementsOf(shown);
    return shown;
  }
  renderToStaticMarkup(<Probe />);
  return tree;
}

/** Return the first screen with one of its sheets open: a press on its button or on the prop that opens it. */
function withSheet(given: PageProps['data'], open: (tree: readonly Rendered[]) => void): string {
  const home = (): ReactElement => Home({ api: {} as Api, data: given, now: NOW });
  return live([{ render: home, then: open }, { render: home }]);
}

/** Let the promises that a press started settle. */
function settle(): Promise<void> {
  return new Promise((resolve) => {
    setImmediate(resolve);
  });
}

/** Return the part of a page's markup from one text to the next, or to the end. */
function between(html: string, from: string, to?: string): string {
  const start = html.indexOf(from);
  assert.ok(start >= 0, `The page has no "${from}".`);
  const end = to ? html.indexOf(to, start) : -1;
  return html.slice(start, end < 0 ? undefined : end);
}

describe('the desk and the coordinator by their roles', () => {
  it('names the holders of the two seats of now by their roles, and keeps every other agent as it is', () => {
    const shown = byRole(AGENTS);
    assert.deepEqual(
      shown.map((view) => [view.agent.name, view.seat, view.shown_as]),
      [
        ['Desk', 'Desk', 'desk'],
        ['Coordinator', 'Coordinator', 'coordinator'],
        ['Finch', 'Finch', null],
      ],
    );
    assert.deepEqual(shown.map(shownAs), ['desk', 'coordinator', null]);
    // The agents as the record has them show by their own names.
    assert.deepEqual(AGENTS.map(shownAs), [null, null, null]);
    // An agent that left holds no seat now.
    const left = { ...BIRCH, left: { at: at(-60), by: 'person', reason: '' } } as AgentView;
    assert.equal(roleOf(left), null);
    assert.equal(byRole([left])[0]?.agent.name, 'Birch');
    assert.deepEqual(ROLE_NAMES, { desk: 'Desk', coordinator: 'Coordinator' });
  });

  it('shows the roles everywhere on the first screen: Needs you, Today, the work, the band, and the box', () => {
    const html = page();
    for (const word of HIDDEN) assert.equal(html.includes(word), false, word);
    // The coordinator's ask in full, and its request on one line.
    assert.ok(html.includes('<b>Coordinator</b></button><span class="h-asks">asks</span>'));
    assert.ok(
      html.includes(
        '<div class="h-row"><button type="button" class="h-asker h-open"><span class="h-face"><svg class="i-pic i-role coordinator"',
      ),
    );
    // Today: who dropped a line.
    assert.ok(
      between(html, '>Today</h2>', '>The work</h2>').includes(
        '<b>Coordinator</b></button> dropped it 2 h ago: A finding did not hold.',
      ),
    );
    // The work: the faces on a row, who posted last, and the dropped line's reason.
    const work = between(html, '>The work</h2>');
    assert.ok(
      work.includes(
        '<button type="button" class="h-open" aria-label="Coordinator"><span class="h-face"><svg class="i-pic i-role coordinator"',
      ),
    );
    assert.ok(work.includes('<button type="button" class="h-open" aria-label="Finch">'));
    assert.ok(
      work.includes('<button type="button" class="h-open h-name">Coordinator</button>, 6 min ago'),
    );
    assert.ok(
      work.includes(
        '<button type="button" class="h-open h-name">Coordinator</button>: A finding did not hold.',
      ),
    );
    // The band: the desk's deed names the coordinator, and the desk's reply is the desk's.
    const band = between(html, '<ol class="b-band"', '</ol>');
    assert.ok(band.includes('Desk ended the turn of Coordinator, so it reads its news now'));
    assert.ok(band.includes('<svg class="i-pic i-role desk"'));
    assert.ok(
      band.includes('<b>Desk</b><span class="b-said b-reply">It stands at $397.60.</span>'),
    );
  });

  it('shows the roles in what closed, in the talk with the desk, and in the box’s answer', () => {
    const closed = withSheet(data(lab({ missed: [MISSED] })), (tree) => {
      (one(tree, NeedsYou).props['onClosed'] as () => void)();
    });
    const sheet = between(closed, '<aside class="h-sheet"');
    assert.ok(
      sheet.includes('<b>Coordinator</b></button><span class="h-dim">asked 3 h ago</span>'),
    );
    assert.ok(
      sheet.includes('<button type="button" class="h-open h-name">Coordinator</button>: <a'),
    );
    const talk = withSheet(data(), (tree) => {
      const box = tree.find((element) => 'onTalk' in element.props);
      assert.ok(box);
      (box.props['onTalk'] as () => void)();
    });
    const said = between(talk, '<aside class="h-sheet"');
    assert.ok(said.includes('Desk ended the turn of Coordinator'));
    assert.ok(said.includes('<svg class="i-pic i-role desk"'));
    for (const word of HIDDEN) assert.equal(talk.includes(word), false, word);
    // The box that answers the coordinator's ask in words names it by its role.
    const answering = live([
      {
        render: () => Home({ api: {} as Api, data: data(), now: NOW }),
        then: (tree) => {
          (one(tree, NeedsYou).props['onWrite'] as (post: string) => void)('p-20');
        },
      },
      { render: () => Home({ api: {} as Api, data: data(), now: NOW }) },
    ]);
    assert.ok(
      answering.includes('Your answer to Coordinator: <b>Do you approve these three bids?</b>'),
    );
    assert.ok(answering.includes('<p class="b-hint">It goes to Coordinator.</p>'));
  });

  it('shows the roles on an opened line, and keeps the agents’ own names inside an opened thread', () => {
    const line = page(data(), { page: 'home', line: 'b-1' });
    assert.ok(line.includes('Coordinator and Finch are on it now.'));
    assert.ok(
      line.includes(
        '<span class="l-agent"><button type="button" class="h-asker h-open"><span class="h-face"><svg class="i-pic i-role coordinator"',
      ),
    );
    for (const word of HIDDEN) assert.equal(line.includes(word), false, word);
    const dropped = page(data(), { page: 'home', line: 'b-2' });
    assert.ok(
      dropped.includes(
        '<b>Coordinator</b></button><span>dropped it 2 h ago: A finding did not hold.</span>',
      ),
    );
    // With the thread open, the list beside it and the box show the role. The thread itself shows the post's author.
    const open = page(data(), { page: 'home', line: 'b-1', thread: 't-3' }, OPEN);
    const inside = between(open, '<section class="l-thread"', '</section>');
    const outside = open.replace(inside, '');
    assert.ok(inside.includes('Quill'));
    assert.ok(inside.includes('fill="#e3b341"'));
    assert.equal(inside.includes('i-role'), false);
    assert.equal(outside.includes('Quill'), false);
    assert.ok(outside.includes('<p class="b-hint">Coordinator sees it.</p>'));
  });

  it('draws each role with a picture that no agent can choose', () => {
    const agents = Object.keys(SHAPES).flatMap((shape) =>
      COLORS.flatMap((color) =>
        Object.keys(SYMBOLS).map((symbol) =>
          renderToStaticMarkup(
            <Picture picture={{ shape, color, symbol } as PictureChoice} size={24} />,
          ),
        ),
      ),
    );
    assert.equal(agents.length, 6 * 8 * 10);
    const all = agents.join('');
    for (const role of ['desk', 'coordinator'] as const) {
      const drawn = renderToStaticMarkup(<RolePicture role={role} size={24} />);
      const shape = /<g class="i-role-shape">(.*?)<\/g>/.exec(drawn)?.[1] ?? '';
      const symbol = /<g class="i-role-symbol"[^>]*>(.*?)<\/g>/.exec(drawn)?.[1] ?? '';
      assert.ok(shape && symbol, role);
      assert.equal(agents.includes(drawn), false, role);
      // Neither its shape nor its symbol is one that an agent's picture has, and it has none of their colors.
      assert.equal(all.includes(shape), false, role);
      assert.equal(all.includes(symbol), false, role);
      for (const color of COLORS) assert.equal(drawn.includes(color), false, `${role} ${color}`);
    }
    // The two roles look different from each other too.
    assert.notEqual(
      renderToStaticMarkup(<RolePicture role="desk" size={24} />),
      renderToStaticMarkup(<RolePicture role="coordinator" size={24} />).replace(
        'coordinator',
        'desk',
      ),
    );
  });
});

describe('a press on a face or a name', () => {
  it('opens that agent’s profile, from a face, a name, who asks, and the desk’s face', () => {
    const opened: (string | null)[] = [];
    const door: ProfileDoor = { shown: null, show: (id) => opened.push(id) };
    const agents = byRole(AGENTS);
    const coordinator = agents[1];
    assert.ok(coordinator);
    for (const render of [
      () => Asker({ agents, id: 'agent-2' }),
      () => FaceButton({ view: coordinator, size: 24 }),
      () => NameButton({ agents, id: 'agent-2' }),
    ]) {
      live(
        [
          {
            render,
            then: (tree) => {
              const button = tree.find((element) => element.type === 'button');
              assert.ok(button);
              (button.props['onClick'] as (event: unknown) => void)({
                stopPropagation: () => undefined,
              });
            },
          },
          { render },
        ],
        door,
      );
    }
    live(
      [
        {
          render: () => DeskFace({ agents }),
          then: (tree) => {
            const button = tree.find((element) => element.type === 'button');
            assert.ok(button);
            (button.props['onClick'] as () => void)();
          },
        },
        { render: () => DeskFace({ agents }) },
      ],
      door,
    );
    assert.deepEqual(opened, ['agent-2', 'agent-2', 'agent-2', 'agent-1']);
  });

  it('shows the profile on this page with the agent’s own name, its seat’s label, and the mark of its seat', () => {
    const html = page(data(), { page: 'home' }, null, { shown: 'agent-1', show: () => undefined });
    const profile = between(html, '<div class="i-over">');
    assert.ok(profile.includes('aria-label="Profile of Birch"'));
    assert.ok(
      profile.includes(
        '<p class="i-profile-name">Birch</p><p class="i-prov">Claude Code · claude-fable-5-2 1</p>',
      ),
    );
    assert.ok(profile.includes('<span class="i-seat">Desk</span>'));
    // The profile draws the agent's own picture. The page outside it names the agent by its role only.
    assert.ok(profile.includes('fill="#7d8bd9"'));
    const outside = html.replace(profile, '');
    for (const word of HIDDEN) assert.equal(outside.includes(word), false, word);
    // Nobody's profile shows until a press.
    assert.equal(page().includes('i-over'), false);
  });
});

describe('the controls that run the lab, in the plan', () => {
  const timed = lab({
    ends_at: at(600),
    budget: { ...lab().budget, dollars: 50, spent_dollars: 3.4 },
  });

  it('holds the time, the stop, the budget, the disk limit, the pace, and the agents, one press from the first screen', () => {
    const html = withSheet(data(timed), (tree) => press(tree, 'The plan'));
    const sheet = between(html, '<aside class="h-sheet" aria-label="The plan">');
    for (const part of [
      '<h3 class="h-kicker">Time and limits</h3>',
      'Ends at ',
      '>30 more min</button>',
      '>1 more hour</button>',
      '>Stop the lab</button>',
      'Spent 0 tokens and $3.40 of $50.00.',
      '>Set budget</button>',
      'Disk limit in GB',
      'Tokens per hour for the lab',
      '<h3 class="h-kicker">Agents</h3>',
      '<details class="f-pop f-members" name="top">',
      'Add an agent',
      'Invite an agent',
    ]) {
      assert.ok(sheet.includes(part), part);
    }
    // The controls come after what the lab works to.
    assert.ok(sheet.indexOf('Your question') < sheet.indexOf('Time and limits'));
    // The member list names the two seats by their roles and shows no seat's label beside a name.
    const members = between(sheet, '<details class="f-pop f-members"');
    assert.ok(members.includes('>Coordinator</button>'));
    assert.ok(members.includes('>Desk</button>'));
    for (const word of ['Birch', 'Quill', 'gpt-6.2', 'fable']) {
      assert.equal(members.includes(word), false, word);
    }
    // No new bar and no new row on the first screen itself.
    const first = page(data(timed));
    for (const word of ['Stop the lab', 'Set budget', 'Add an agent']) {
      assert.equal(first.includes(word), false, word);
    }
  });

  it('passes today’s panels the lab, the API, and the reload of the page, so they do what they do on the lab page', async () => {
    const calls: unknown[] = [];
    const api = {
      setTime: (minutes: number) => {
        calls.push(['time', minutes]);
        return Promise.resolve(timed);
      },
      setBudget: (budget: unknown) => {
        calls.push(['budget', budget]);
        return Promise.resolve(timed);
      },
    } as unknown as Api;
    const shown = { ...timed, agents: byRole(timed.agents) };
    const props = {
      lab: shown,
      threads: THREADS,
      harnesses: HARNESSES,
      now: NOW,
      api,
      onChange: reload,
      invitation: null,
      onInvitation: () => undefined,
      step: null,
    };
    const tree = treeOf(() => Running(props));
    const time = one(tree, TimePanel).props;
    assert.deepEqual(
      [time['lab'], time['api'], time['onChange'], time['now']],
      [shown, api, reload, NOW],
    );
    const members = one(tree, Members).props;
    assert.deepEqual(
      [members['lab'], members['api'], members['harnesses'], members['threads']],
      [shown, api, HARNESSES, THREADS],
    );
    // The clock panel: more time, and the stop after its confirmation.
    const panel = (): ReactElement => TimePanel({ lab: shown, now: NOW, api, onChange: reload });
    live([{ render: panel, then: (seen) => press(seen, '30 more min') }, { render: panel }]);
    live([
      { render: panel, then: (seen) => press(seen, 'Stop the lab') },
      { render: panel, then: (seen) => press(seen, 'Stop every agent now') },
      { render: panel },
    ]);
    await settle();
    assert.deepEqual(calls, [
      ['time', moreTime(shown, 30, new Date())],
      ['time', 0],
    ]);
    // The budget and the pace are the lab page's own panels, with the same lab and API.
    const inside = treeOf(panel);
    assert.deepEqual(
      [one(inside, LimitsPanel).props['api'], one(inside, LimitsPanel).props['lab']],
      [api, shown],
    );
    assert.deepEqual(
      [one(inside, LabPaceControls).props['api'], one(inside, LabPaceControls).props['lab']],
      [api, shown],
    );
  });
});

describe('a lab that has ended', () => {
  const ran = '2026-11-07T07:00:00Z';

  it('says why in the product’s terms and how long it ran, under the number line', () => {
    assert.equal(
      endedLine(lab({ out_of_time: true, ends_at: ran }), NOW),
      'It is out of time. It ran for 17 h.',
    );
    assert.equal(
      endedLine(lab({ limit: 'dollars' }), NOW),
      'It reached its budget in dollars. It began 16 h 7 min ago.',
    );
    assert.equal(
      endedLine(lab({ limit: 'tokens' }), NOW),
      'It reached its budget in tokens. It began 16 h 7 min ago.',
    );
    assert.equal(
      endedLine(lab({ limit: 'disk' }), NOW),
      'It reached its disk limit. It began 16 h 7 min ago.',
    );
    assert.equal(
      endedLine(lab({ state: 'closed' }), NOW),
      'The agents closed it. It began 16 h 7 min ago.',
    );
    assert.equal(
      endedLine(lab({ state: 'closed', out_of_time: true, ends_at: ran }), NOW),
      'The agents closed it. It is out of time. It ran for 17 h.',
    );
    assert.equal(endedLine(lab(), NOW), null);
    assert.equal(endedLine(lab({ state: 'closing' }), NOW), null);
    const html = page(data(lab({ out_of_time: true, ends_at: ran })));
    assert.ok(
      html.includes(
        '<p class="h-ended"><b>The lab has ended.</b> It is out of time. It ran for 17 h.</p>',
      ),
    );
    assert.ok(html.includes('<span class="h-ran">ended</span>'));
    assert.equal(page().includes('h-ended'), false);
  });

  it('says that nothing needs the person, with a button for each control that the lab needs and the list of what closed', () => {
    const over = (changes: Partial<LabView>): string =>
      page(data(lab({ waits: [], missed: [MISSED], ...changes }), { needs: [] }));
    const time = over({ out_of_time: true, ends_at: ran });
    assert.ok(
      time.includes(
        '<p class="h-lead">Nothing needs you.</p><p>1 question closed without your answer.</p>',
      ),
    );
    assert.ok(
      time.includes(
        '<p class="h-next"><button type="button" class="h-choice">Give it more time</button><button type="button" class="linkbtn h-link">See what closed</button></p>',
      ),
    );
    assert.ok(over({ limit: 'dollars' }).includes('>Raise the budget</button>'));
    assert.ok(over({ limit: 'disk' }).includes('>Raise the disk limit</button>'));
    // A lab that its agents closed needs no control: a message of the person opens it again.
    const closed = over({ state: 'closed' });
    assert.ok(closed.includes('Nothing needs you.'));
    assert.equal(closed.includes('h-choice'), false);
    assert.ok(closed.includes('See what closed'));
    assert.deepEqual(nextSteps(lab({ out_of_time: true, limit: 'tokens' })), ['time', 'budget']);
    assert.deepEqual(nextSteps(lab({ state: 'closed' })), []);
    // No sentence says that the lab reads no messages: the desk and the box still take them.
    for (const html of [time, closed]) {
      assert.equal(html.includes('reads no'), false);
      assert.equal(html.includes('Nothing needs you now.'), false);
      assert.ok(html.includes('<form class="b-box"'));
    }
  });

  it('keeps the buttons while something still waits, and a press opens the plan at the control', () => {
    const given = data(lab({ out_of_time: true, ends_at: ran }));
    const html = page(given);
    assert.ok(html.includes('>Give it more time</button>'));
    assert.equal(html.includes('Nothing needs you'), false);
    const steps: NextStep[] = [];
    const needs = (): ReactElement =>
      NeedsYou({
        api: {} as Api,
        data: given,
        now: NOW,
        answered: [],
        onAnswered: () => undefined,
        writing: null,
        onWrite: () => undefined,
        onClosed: () => undefined,
        onStep: (step) => steps.push(step),
      });
    live([{ render: needs, then: (tree) => press(tree, 'Give it more time') }, { render: needs }]);
    assert.deepEqual(steps, ['time']);
    // The page opens the plan with the controls, for the control that the lab needs.
    const opened = live([
      {
        render: () => Home({ api: {} as Api, data: given, now: NOW }),
        then: (tree) => {
          (one(tree, NeedsYou).props['onStep'] as (step: NextStep) => void)('time');
        },
      },
      {
        render: () => Home({ api: {} as Api, data: given, now: NOW }),
        then: (tree) => {
          assert.equal(one(tree, Running).props['step'], 'time');
        },
      },
      { render: () => Home({ api: {} as Api, data: given, now: NOW }) },
    ]);
    assert.ok(opened.includes('<aside class="h-sheet" aria-label="The plan">'));
    assert.ok(opened.includes('>30 more min</button>'));
  });
});

describe('an agent that Verifold stopped', () => {
  const failed = { ...FINCH, stopped: true, in_turn: false, error: 'Codex exited with code 1.' };

  it('stands first in Needs you, in red, with the product’s words and the way to start it again', () => {
    const html = page(data(lab({ agents: [BIRCH, QUILL, failed] })));
    assert.ok(html.includes('<h2 class="h-label fault">Needs you</h2>'));
    assert.ok(
      html.includes(
        '<article class="h-ask h-fault" aria-label="Verifold stopped Finch"><div class="h-head"><button type="button" class="h-asker h-open">',
      ),
    );
    assert.ok(
      html.includes(
        '<p class="f-where">Its harness failed too often, so Verifold stopped it. <button class="linkbtn" type="button">Start again</button></p></article>',
      ),
    );
    assert.ok(html.indexOf('h-fault') < html.indexOf('h-asks'));
    // The words of the harness's failure can name the harness, so they stay on the profile.
    assert.equal(html.includes('exited with code'), false);
    // The desk by its role.
    const desk = page(data(lab({ agents: [{ ...BIRCH, stopped: true }, QUILL, FINCH] })));
    assert.ok(desk.includes('aria-label="Verifold stopped Desk"'));
    assert.ok(desk.includes('You can start it again under Needs you.'));
    // An agent that left, and one that runs, stand there for nothing.
    const left = { ...failed, left: { at: at(-60), by: 'person', reason: '' } } as AgentView;
    assert.deepEqual(stoppedAgents([left, FINCH]), []);
    assert.equal(page(data(lab({ agents: [BIRCH, QUILL, left] }))).includes('h-fault'), false);
  });

  it('starts the agent again with the lab page’s own call', async () => {
    const started: string[] = [];
    const api = {
      startAgain: (id: string) => {
        started.push(id);
        return Promise.resolve(lab());
      },
    } as unknown as Api;
    const given = data(lab({ agents: [BIRCH, QUILL, failed] }));
    const needs = treeOf(() =>
      NeedsYou({
        api,
        data: { ...given, lab: { ...given.lab, agents: byRole(given.lab.agents) } },
        now: NOW,
        answered: [],
        onAnswered: () => undefined,
        writing: null,
        onWrite: () => undefined,
        onClosed: () => undefined,
        onStep: () => undefined,
      }),
    );
    const start = one(needs, StartAgain).props;
    assert.deepEqual([start['api'], start['agent'], start['onChange']], [api, 'agent-3', reload]);
    const again = (): ReactElement => StartAgain({ api, agent: 'agent-3', onChange: reload });
    live([{ render: again, then: (tree) => press(tree, 'Start again') }, { render: again }]);
    await settle();
    assert.deepEqual(started, ['agent-3']);
  });
});
