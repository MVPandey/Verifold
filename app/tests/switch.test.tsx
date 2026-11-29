import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import type { ReactElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

import { NO_CANDIDATES, NO_MAP } from '../src/api/client.ts';
import type { Api } from '../src/api/client.ts';
import type {
  AgentView,
  AllowanceView,
  HeadlineView,
  LabView,
  MapView,
  MeasureView,
  Missed,
  OpenToRead,
  Post,
  PostLine,
  PostView,
  ThreadSummary,
  ThreadView,
} from '../src/api/types.ts';
import { amount } from '../src/model/allowances.ts';
import { dayClock } from '../src/model/format.ts';
import { ageLine, numberLine, recordEnd, soFarLine } from '../src/model/home.ts';
import { lineSentence, missingThread } from '../src/model/line.ts';
import { href, parseRoute } from '../src/model/route.ts';
import type { HomeRoute, Route } from '../src/model/route.ts';
import { idleLine, linesOf, onLine, quietWords, stateOf, theWork } from '../src/model/work.ts';
import { LabPages, openLab } from '../src/ui/App.tsx';
import { Box } from '../src/ui/Box.tsx';
import type { PageProps } from '../src/ui/hooks.ts';
import { AskCard, Home, NeedsYou } from '../src/ui/Home.tsx';
import { Plan } from '../src/ui/Plan.tsx';
import { ReadOnly } from '../src/ui/ReadOnly.tsx';
import { TimePanel, Top } from '../src/ui/Top.tsx';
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

/** The lab opened at 14:00 on Nov 6, so a lab that runs reads "16 h 7 min in" now. */
const NOW = new Date('2026-11-07T06:07:00Z');

/** Return the ISO time `minutes` from now: in the past for a negative number. */
function at(minutes: number): string {
  return new Date(NOW.getTime() + minutes * 60_000).toISOString();
}

const FINCH = agentView('agent-2', {
  agent: { ...agentView('agent-2').agent, name: 'Finch' },
  // In a turn and on the line, so a lab that runs shows Finch at work with the green dot.
  in_turn: true,
  turn_ended_at: at(-50),
});
const ROWAN = agentView('agent-3', {
  agent: { ...agentView('agent-3').agent, name: 'Rowan' },
  turn_ended_at: at(-5),
});
const AGENTS: readonly AgentView[] = [FINCH, ROWAN];

/** The record of a lab that is open to read. */
const OPENED: OpenToRead = { at: at(-1), served_elsewhere: false, cut: 0 };

/** The agents as a server that runs no agent sends them: nobody is in a turn, and nothing is seen of them. */
const UNSEEN: readonly AgentView[] = AGENTS.map((view) => ({
  ...view,
  in_turn: false,
  activity: { state: 'unknown', detail: '', at: null },
}));

function line(id: string): PostLine {
  return {
    id: `p-${id.slice(2)}0`,
    thread: id,
    author: 'agent-2',
    kind: 'plan',
    text: 'On it.',
    seq: 1,
  };
}

/** The question's thread, and two threads of the line "Polls", each with an agent's latest plan in it. */
const THREADS: readonly ThreadSummary[] = [
  summary({
    thread: { id: 't-1', title: 'The question', opened_by: 'person' },
    last_at: at(-300),
    latest: line('t-1'),
  }),
  summary({
    thread: { id: 't-5', title: 'Weekly polls', opened_by: 'agent-2' },
    last_at: at(-12),
    latest: line('t-5'),
    team: ['agent-2'],
  }),
  summary({
    thread: { id: 't-6', title: 'Approval ratings', opened_by: 'agent-3' },
    last_at: at(-40),
    latest: line('t-6'),
    team: ['agent-3'],
  }),
];

const MAP: MapView = {
  ...NO_MAP,
  branches: [
    {
      id: 'b-3',
      title: 'Polls',
      added_by: 'p-50',
      idea_list: [
        {
          id: 'p-500',
          thread: 't-5',
          author: 'agent-2',
          at: at(-600),
          text: 'An idea.',
          tries: [],
        },
        {
          id: 'p-501',
          thread: 't-6',
          author: 'agent-3',
          at: at(-600),
          text: 'An idea.',
          tries: [],
        },
      ],
    },
  ],
};

function lab(changes: Partial<LabView> = {}): LabView {
  return labView({ question: 'Which polls move the market?', agents: AGENTS, ...changes });
}

/** The same lab, open to read. */
function readLab(changes: Partial<LabView> = {}): LabView {
  return lab({ agents: UNSEEN, open_to_read: OPENED, ...changes });
}

function data(given: LabView, changes: Partial<PageProps['data']> = {}): PageProps['data'] {
  return {
    setup: {
      folder: '~/code/polls',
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
    candidates: NO_CANDIDATES,
    conversation: null,
    map: MAP,
    version: 1,
    error: null,
    reload: () => undefined,
    ...changes,
  };
}

/** Render `element` in a lab that is open to read. */
function read(element: ReactElement): string {
  return renderToStaticMarkup(<ReadOnly.Provider value>{element}</ReadOnly.Provider>);
}

/** Render the lab's pages at an address, as the app does after a load or a reload of that address. */
function land(hash: string, given: PageProps['data'] = data(lab())): string {
  Object.assign(globalThis, { window: { localStorage: { getItem: () => '{}' } } });
  return renderToStaticMarkup(
    <LabPages api={{} as Api} data={given} now={NOW} route={parseRoute(hash)} />,
  );
}

/** Return which page an address lands on, by what the page shows. */
function landsOn(hash: string): string {
  const html = land(hash);
  if (html.includes('<div class="h-frame">')) return 'lab';
  if (html.includes('<article class="file-page">')) return 'file';
  if (!html.includes('<main class="wall">')) {
    const nav = /<a href="(#\/[a-z]+)" aria-current="page">/.exec(html);
    return nav?.[1] ?? 'page';
  }
  if (html.includes('aria-current="page">Map</a>')) return 'map';
  if (html.includes('aria-current="page">Dashboard</a>')) return 'dashboard';
  return html.includes('class="f-card c-') && html.includes(' open">') ? 'thread' : 'wall';
}

describe('where an address lands', () => {
  const addresses: readonly (readonly [string, Route, string])[] = [
    ['#/', { page: 'home' }, 'lab'],
    ['', { page: 'home' }, 'lab'],
    ['#/home', { page: 'home' }, 'lab'],
    ['#/nowhere', { page: 'home' }, 'lab'],
    ['#/home/line/b-3', { page: 'home', line: 'b-3' }, 'lab'],
    ['#/home/line/b-3/t-5/p-50', { page: 'home', line: 'b-3', thread: 't-5', post: 'p-50' }, 'lab'],
    ['#/home/thread/t-1', { page: 'home', thread: 't-1' }, 'lab'],
    ['#/threads', { page: 'wall' }, 'wall'],
    ['#/thread/t-5', { page: 'thread', id: 't-5', post: null }, 'thread'],
    ['#/thread/t-5/p-50', { page: 'thread', id: 't-5', post: 'p-50' }, 'thread'],
    ['#/map', { page: 'map' }, 'map'],
    ['#/dashboard', { page: 'dashboard' }, 'dashboard'],
    ['#/needs', { page: 'needs' }, '#/needs'],
    ['#/norms', { page: 'norms' }, '#/norms'],
    ['#/settings', { page: 'settings' }, '#/settings'],
    ['#/file/p-7/out%2Fanswer.md', { page: 'file', post: 'p-7', path: 'out/answer.md' }, 'file'],
  ];

  it('lands a person who opens a lab on the lab’s page, and every other address on its own page', () => {
    for (const [hash, route, page] of addresses) {
      assert.deepEqual(parseRoute(hash), route, hash);
      assert.equal(landsOn(hash), page, hash);
    }
  });

  it('shows the same page after a reload, because the page comes from the address alone', () => {
    for (const [hash, route, page] of addresses) {
      // The address that the app writes for a page reads back as that page.
      assert.deepEqual(parseRoute(href(route)), route, hash);
      assert.equal(landsOn(href(route)), page, hash);
      assert.equal(land(hash), land(hash), hash);
    }
    // The lab's page has one address, and its older one still shows it.
    assert.equal(href({ page: 'home' }), '#/');
    assert.equal(land('#/home'), land('#/'));
  });

  it('returns to each page with the back button, which gives the app the earlier address again', () => {
    // A person opens the lab, a line, a thread in it, the wall of all the threads, a thread there, and the map.
    const visits = [
      '#/',
      '#/home/line/b-3',
      '#/home/line/b-3/t-5',
      '#/threads',
      '#/thread/t-6',
      '#/map',
    ];
    const seen = visits.map((hash) => land(hash));
    // Each press of the back button gives the app the address before, and the app shows that page as it was.
    for (const [step, hash] of [...visits.entries()].reverse()) {
      assert.equal(land(hash), seen[step], hash);
    }
    assert.deepEqual(
      visits.map((hash) => landsOn(hash)),
      ['lab', 'lab', 'lab', 'wall', 'thread', 'map'],
    );
  });

  it('opens the lab’s page after a lab starts from the setup screen, whatever page the address named', () => {
    for (const before of ['', '#/', '#/needs', '#/thread/t-5', '#/threads', '#/home/line/b-3']) {
      const location = { hash: before };
      openLab(location);
      assert.equal(location.hash, '#/');
      assert.deepEqual(parseRoute(location.hash), { page: 'home' });
    }
  });
});

describe('the way back to the lab', () => {
  it('leads from every page with the top bar to the lab’s page, by its name and by the wordmark', () => {
    for (const hash of [
      '#/needs',
      '#/norms',
      '#/settings',
      '#/map',
      '#/dashboard',
      '#/threads',
      '#/thread/t-5',
    ]) {
      const html = land(hash);
      assert.ok(html.includes('<a class="f-brand" href="#/">verifold</a>'), hash);
      assert.ok(html.includes('<nav class="f-nav" aria-label="Pages"><a href="#/">Lab</a>'), hash);
    }
    assert.ok(land('#/file/p-7/answer.md').includes('<a href="#/">Back to the lab</a>'));
    assert.equal(landsOn('#/'), 'lab');
  });

  it('keeps a thread that another page links to on the wall, and the lab’s own links on the lab’s page', () => {
    // The pages with the top bar link to a thread as before, and it opens on the wall.
    const wall = land('#/threads');
    assert.ok(wall.includes('href="#/thread/t-5"'));
    assert.equal(landsOn('#/thread/t-5'), 'thread');
    // The wall's tabs stay on the wall.
    const tabs = land('#/map');
    assert.ok(tabs.includes('<a href="#/threads">Wall</a>'));
    // The lab's page links to its lines and threads on itself.
    const first = land('#/');
    assert.ok(first.includes('<a class="w-name" href="#/home/line/b-3">Polls</a>'));
    assert.ok(land('#/home/line/b-3').includes('href="#/home/line/b-3/t-5"'));
  });

  it('has no link to the wall at the foot of the lab’s page, and the wall is one press away under “Time and agents”', () => {
    const first = land('#/');
    assert.equal(first.includes('Go to the lab page'), false);
    assert.equal(first.includes('href="#/threads"'), false);
  });
});

/** An agent's own ask with two choices, and one without. */
function agentAsk(id: string, choices: readonly string[]): PostView {
  const post = {
    ...ask(id, 'agent-2', choices, null),
    thread: 't-5',
    text: 'Do you approve these three bids?',
  } as Post;
  return { ...postView(post), at: at(-5) };
}

const IN_FORCE: AllowanceView = {
  allowance: 'a-1',
  terms: {
    holder: 'agent-3',
    purpose: 'Place post-only bids',
    unit: '$',
    per_action: '10',
    total: '100',
    ends_at: at(600),
    check_above: null,
  },
  state: 'in_force',
  drafted_at: at(-300),
  by: 'person',
  on: 'p-70',
  started_at: at(-290),
  ended_at: null,
  drawn: '4.25',
  stopped: false,
  actions: [],
};

/** A thread that the box can comment in. */
const OPEN: ThreadView = {
  thread: { id: 't-5', title: 'Weekly polls', opened_by: 'agent-2' },
  watching: false,
  members: [],
  person_reaches: ['agent-2'],
  posts: [],
};

describe('the lab’s page in a lab that is open to read', () => {
  it('has no box at its foot, no target to choose, and no answer to cancel', () => {
    const box = (given: LabView, extra: Partial<Parameters<typeof Box>[0]> = {}): string =>
      read(
        <Box
          api={{} as Api}
          data={data(given)}
          now={NOW}
          thread={OPEN}
          answering={null}
          onCancel={() => undefined}
          onAnswered={() => undefined}
          onTalk={() => undefined}
          talkOpen={false}
          {...extra}
        />,
      );
    const runs = renderToStaticMarkup(
      <Box
        api={{} as Api}
        data={data(lab())}
        now={NOW}
        thread={OPEN}
        answering={agentAsk('p-90', [])}
        onCancel={() => undefined}
        onAnswered={() => undefined}
        onTalk={() => undefined}
        talkOpen={false}
      />,
    );
    assert.ok(runs.includes('<textarea'));
    assert.ok(runs.includes('Cancel'));
    for (const html of [box(readLab()), box(readLab(), { answering: agentAsk('p-90', []) })]) {
      for (const control of [
        '<textarea',
        '<form',
        'b-choose',
        'Comment in this thread',
        'Cancel',
        'Your answer to',
      ]) {
        assert.equal(html.includes(control), false, control);
      }
      assert.equal(html, '<footer class="h-foot"><div class="h-in b-read"></div></footer>');
    }
    // The whole page has none of them either, on the first screen and with a thread open.
    for (const place of [{ page: 'home' }, { page: 'home', line: 'b-3', thread: 't-5' }] as const) {
      const html = read(<Home api={{} as Api} data={data(readLab())} now={NOW} place={place} />);
      for (const control of ['<textarea', '<form', 'b-choose', 'type="submit"']) {
        assert.equal(html.includes(control), false, control);
      }
    }
  });

  it('keeps the link to the talk with the desk, to read it', () => {
    const desk = agentView('agent-9', { desk: true });
    const chat: ThreadView = {
      thread: { id: 't-40', title: 'Desk chat', opened_by: 'person', desk: true },
      watching: false,
      members: [],
      person_reaches: null,
      posts: [
        {
          ...postView({
            ...ask('p-80', 'person'),
            kind: 'message',
            thread: 't-40',
            text: 'Hold.',
          }),
          at: at(-600),
        },
      ],
    };
    const html = read(
      <Box
        api={{} as Api}
        data={data(readLab({ agents: [...UNSEEN, desk] }), {
          desk: { desk: 'agent-9', thread: chat, actions: [] },
        })}
        now={NOW}
        thread={null}
        answering={null}
        onCancel={() => undefined}
        onAnswered={() => undefined}
        onTalk={() => undefined}
        talkOpen={false}
      />,
    );
    assert.ok(html.includes('>Your talk with the desk (1)</button>'));
    assert.equal(html.includes('<textarea'), false);
    // The band shows the newest message only while it is fresh, and a record that is open to read is no live talk.
    assert.equal(html.includes('b-band'), false);
  });

  it('shows an ask with no choice, no “Answer”, and no “Answer in your own words”', () => {
    const card = (item: PostView): Parameters<typeof AskCard>[0] => ({
      need: { item, kind: 'ask', ends: null, line: 'Do you approve these three bids?' },
      api: {} as Api,
      agents: AGENTS,
      now: NOW,
      onAnswered: () => undefined,
      writing: false,
      onWrite: () => undefined,
    });
    const withChoices = agentAsk('p-90', ['Approve them', 'Keep them on paper']);
    const without = agentAsk('p-91', []);
    const runs = renderToStaticMarkup(<AskCard {...card(withChoices)} />);
    assert.ok(runs.includes('>Approve them</button>'));
    assert.ok(runs.includes('>Answer in your own words</button>'));
    assert.ok(renderToStaticMarkup(<AskCard {...card(without)} />).includes('>Answer</button>'));
    for (const item of [withChoices, without]) {
      const html = read(<AskCard {...card(item)} />);
      for (const word of [
        'Approve them',
        'Keep them on paper',
        '>Answer<',
        'Answer in your own words',
        'h-choices',
      ]) {
        assert.equal(html.includes(word), false, word);
      }
      // The ask itself stays, with who asks and its age.
      assert.ok(html.includes('Do you approve these three bids?'));
      assert.ok(html.includes('<b>Finch</b>'));
      assert.ok(html.includes('waits until you answer'));
    }
  });

  it('has no “Pause all actions” while an allowance is in force', () => {
    const given = { allowances: [IN_FORCE] };
    const runs = renderToStaticMarkup(<Home api={{} as Api} data={data(lab(given))} now={NOW} />);
    assert.ok(runs.includes('Pause all actions'));
    const html = read(<Home api={{} as Api} data={data(readLab(given))} now={NOW} />);
    assert.equal(html.includes('Pause all actions'), false);
    assert.equal(html.includes('h-pause'), false);
  });

  it('has no step for a lab that ended, and keeps “See what closed”', () => {
    const missed: Missed = {
      kind: 'answer',
      agent: 'agent-2',
      what: 'Do you approve these three bids?',
      since: at(-180),
      post: 'p-90',
      thread: 't-5',
      ended_at: at(-175),
    };
    const ended = { out_of_time: true, ends_at: at(-60), limit: 'disk' as const, missed: [missed] };
    const props = (given: LabView): Parameters<typeof NeedsYou>[0] => ({
      api: {} as Api,
      data: data(given),
      now: NOW,
      answered: [],
      onAnswered: () => undefined,
      writing: null,
      onWrite: () => undefined,
      onClosed: () => undefined,
      onStep: () => undefined,
    });
    const runs = renderToStaticMarkup(<NeedsYou {...props(lab(ended))} />);
    assert.ok(runs.includes('>Give it more time</button>'));
    assert.ok(runs.includes('>Raise the disk limit</button>'));
    const html = read(<NeedsYou {...props(readLab(ended))} />);
    for (const word of ['Give it more time', 'Raise the budget', 'Raise the disk limit']) {
      assert.equal(html.includes(word), false, word);
    }
    assert.ok(html.includes('>See what closed</button>'));
  });

  it('shows the question in the plan with no “Edit”', () => {
    const plan = (given: LabView): ReactElement => (
      <Plan lab={given} now={NOW} api={{} as Api} reload={() => undefined} threads={THREADS} />
    );
    assert.ok(renderToStaticMarkup(plan(lab())).includes('aria-label="Edit the question"'));
    const html = read(plan(readLab()));
    assert.equal(html.includes('Edit the question'), false);
    assert.equal(html.includes('>Edit</button>'), false);
    assert.ok(html.includes('<p class="h-whole">Which polls move the market?</p>'));
  });

  it('says that no live activity shows where a lab that runs says who works now', () => {
    const runs = data(lab());
    const unseen = data(readLab());
    const [polls] = linesOf(THREADS, MAP);
    assert.ok(polls);
    // A lab that runs: Finch is in a turn and Rowan's turn ended 5 min ago, so both are on the line, Finch with the dot.
    assert.equal(stateOf(polls, runs, NOW), 'working');
    assert.deepEqual(
      onLine(polls, runs.lab, NOW).map((face) => [face.view.agent.name, face.live]),
      [
        ['Finch', true],
        ['Rowan', false],
      ],
    );
    assert.equal(
      lineSentence(polls, runs, NOW),
      'Nothing found yet. Finch and Rowan are on it now.',
    );
    // Open to read: the record shows no live activity, so nobody is "Working", no face has the dot, and the
    // sentence says what the record shows.
    assert.equal(stateOf(polls, unseen, NOW), 'unfinished');
    assert.deepEqual(
      onLine(polls, unseen.lab, NOW).map((face) => [face.view.agent.name, face.live]),
      [
        ['Finch', false],
        ['Rowan', false],
      ],
    );
    assert.equal(
      lineSentence(polls, unseen, NOW),
      'Nothing found yet. No live activity shows here. The last post was 12 min ago.',
    );
    // The dot stays off even for an agent that the view put in a turn.
    const inTurn = data(readLab({ agents: AGENTS }));
    assert.ok(onLine(polls, inTurn.lab, NOW).every((face) => !face.live));
    const first = read(<Home api={{} as Api} data={unseen} now={NOW} />);
    assert.equal(first.includes('h-live'), false);
    assert.equal(first.includes('Working'), false);
    assert.equal(first.includes('on it now'), false);
    const opened = read(
      <Home api={{} as Api} data={unseen} now={NOW} place={{ page: 'home', line: 'b-3' }} />,
    );
    assert.ok(opened.includes('No live activity shows here. The last post was 12 min ago.'));
    assert.equal(opened.includes('Nobody is on it now'), false);
  });

  it('says that no live activity shows in the row of the quiet lines and in the line under the list', () => {
    const quiet = THREADS.map((item) => ({ ...item, team: [] }));
    const facts = (given: LabView): PageProps['data'] => data(given, { threads: quiet });
    const twoLines: MapView = {
      ...MAP,
      branches: [
        {
          id: 'b-3',
          title: 'Polls',
          added_by: 'p-50',
          idea_list: MAP.branches[0]?.idea_list?.slice(0, 1) ?? [],
        },
        {
          id: 'b-4',
          title: 'Approval',
          added_by: 'p-51',
          idea_list: MAP.branches[0]?.idea_list?.slice(1) ?? [],
        },
      ],
    };
    const runs = theWork({ ...facts(lab()), map: twoLines }, NOW);
    assert.equal(quietWords(runs.quiet, lab()).nobody, 'nobody on either now');
    const unseen = theWork({ ...facts(readLab()), map: twoLines }, NOW);
    assert.equal(unseen.quiet.length, 2);
    assert.equal(quietWords(unseen.quiet, readLab()).nobody, 'no live activity shows here');
    assert.equal(
      unseen.idle,
      'No live activity shows here. The last turn in the record ended 5 min ago.',
    );
    const html = read(
      <Home api={{} as Api} data={{ ...facts(readLab()), map: twoLines }} now={NOW} />,
    );
    assert.ok(html.includes('<span class="w-last">no live activity shows here</span>'));
    assert.ok(
      html.includes(
        '<p class="w-early w-idle">No live activity shows here. The last turn in the record ended 5 min ago.</p>',
      ),
    );
    assert.equal(html.includes('nobody on'), false);
    assert.equal(idleLine(readLab({ out_of_time: true }), NOW), null);
  });
});

describe('the top of a record that ended long ago', () => {
  // The record of a lab that opened on Nov 6 at 14:00 and whose newest post came at 01:00 the next day, 210 hours
  // before the person opens it to read, as on a real lab that stopped nine days before.
  const end = '2026-11-07T01:00:00Z';
  const later = new Date(Date.parse(end) + 210 * 60 * 60_000);
  const old = THREADS.map((item, index) => ({
    ...item,
    last_at: new Date(Date.parse(end) - index * 60_000).toISOString(),
  }));

  it('says what the record covers, and not how long ago the lab opened', () => {
    assert.equal(recordEnd(readLab(), old), '2026-11-07T01:00:00.000Z');
    assert.equal(recordEnd(readLab(), []), readLab().opened_at);
    const span = ageLine(readLab(), later, old);
    assert.equal(
      span,
      `record from ${dayClock(readLab().opened_at, later)} to ${dayClock(end, later)}`,
    );
    assert.match(span, /^record from Nov 6 \d\d:00 to Nov [67] \d\d:00$/);
    // A lab that runs, and one that ended, keep their words.
    assert.equal(ageLine(lab(), NOW, old), '16 h 7 min in');
    assert.equal(ageLine(lab({ out_of_time: true }), NOW, old), 'ended');
    const html = read(
      <Home api={{} as Api} data={data(readLab(), { threads: old })} now={later} />,
    );
    assert.ok(html.includes(`<span class="h-ran">${span}</span>`));
    assert.equal(html.includes('h in</span>'), false);
    assert.equal(html.includes('221 h'), false);
  });

  it('names the end that the record holds in “Time and agents” and in the top bar, with no time left', () => {
    const ends = '2026-11-07T08:57:00Z';
    const given = readLab({ ends_at: ends });
    const panel = read(
      <TimePanel lab={given} now={later} api={{} as Api} onChange={() => undefined} />,
    );
    assert.ok(panel.includes(`<p>In the record, the lab ends at ${dayClock(ends, later)}.</p>`));
    assert.equal(panel.includes('in 0 min'), false);
    // A lab that runs keeps its countdown.
    const runs = renderToStaticMarkup(
      <TimePanel
        lab={lab({ ends_at: ends })}
        now={NOW}
        api={{} as Api}
        onChange={() => undefined}
      />,
    );
    assert.ok(runs.includes('in 2 h 50 min.</p>'));
    // The top bar of the other pages says what the record covers, as the lab's page does.
    const top = read(
      <Top
        folder="~/code/polls"
        route={{ page: 'wall' }}
        open={{
          lab: given,
          threads: old,
          harnesses: HARNESSES,
          needs: 0,
          now: later,
          api: {} as Api,
          onChange: () => undefined,
        }}
      />,
    );
    assert.ok(top.includes(`<summary>${ageLine(given, later, old)}</summary>`));
    assert.equal(top.includes('Running, '), false);
  });

  it('counts the plan’s “So far” over the record, and keeps the ages, which are true', () => {
    // 14:00 to 01:00 the next day is 11 hours, however long ago that was.
    assert.equal(soFarLine(readLab(), later, old), '11 h, 2 agents, 0 tokens.');
    assert.equal(soFarLine(lab(), NOW, old), '16 h 7 min, 2 agents, 0 tokens.');
    const html = read(
      <Home api={{} as Api} data={data(readLab(), { threads: old })} now={later} />,
    );
    // The line's newest post came at 00:59, 210 h 1 min before the person reads it.
    assert.ok(html.includes('Finch</button>, 210 h 1 min ago'));
  });
});

describe('small truths', () => {
  it('writes a one-sign unit that is not money after its number, and money before it', () => {
    assert.equal(amount('61.5', '%'), '61.5%');
    assert.equal(amount('20', '°'), '20°');
    assert.equal(amount('4.25', '$'), '$4.25');
    assert.equal(amount('1000', '€'), '€1,000');
    assert.equal(amount('1000', '£'), '£1,000');
    assert.equal(amount('4.25', 'USD'), '4.25 USD');
    const share = (value: string): MeasureView => ({
      post: 'p-30',
      thread: 't-5',
      by: 'agent-2',
      label: 'Share of bids filled',
      value,
      unit: '%',
      as_of: at(-60),
      rerun_by: [],
      rerun_failed_by: [],
      standing: 'open',
    });
    const headline: HeadlineView = {
      label: 'Share of bids filled',
      post: 'p-2',
      named_by: 'person',
      named_at: at(-900),
      why: '',
      measure: share('61.5'),
      first: { ...share('58'), post: 'p-12' },
      change: '3.5',
    };
    const number = numberLine(headline, AGENTS, NOW);
    assert.equal(number?.value, '61.50%');
    assert.equal(number?.change?.text, 'up 3.50% since the first report');
    assert.equal(number?.start, 'The first report was 58%.');
    const html = renderToStaticMarkup(
      <Home api={{} as Api} data={data(lab({ headline_number: headline }))} now={NOW} />,
    );
    assert.ok(html.includes('<b>61.50%</b>'));
    assert.equal(html.includes('%61'), false);
  });

  it('carries no time on a post’s line, which the server never sends', () => {
    const shape: PostLine = {
      id: 'p-1',
      thread: 't-1',
      author: 'agent-2',
      kind: 'result',
      text: 'Reran it.',
      seq: 1,
      // @ts-expect-error A line has no time: a thread's `last_at` dates its newest post.
      at: '2026-11-06T14:00:00Z',
    };
    assert.equal(shape.seq, 1);
  });

  it('says that the lab has no such thread when an address names one that it does not have', () => {
    assert.equal(
      missingThread({ page: 'home', thread: 't-99' }, THREADS),
      'This lab has no thread t-99.',
    );
    assert.equal(
      missingThread({ page: 'home', line: 'b-3', thread: 't-99', post: 'p-4' }, THREADS),
      'This lab has no thread t-99.',
    );
    assert.equal(
      missingThread({ page: 'home', line: 't-99' }, THREADS),
      'This lab has no thread t-99.',
    );
    assert.equal(missingThread({ page: 'home', thread: 't-5' }, THREADS), null);
    assert.equal(missingThread({ page: 'home', line: 'b-3' }, THREADS), null);
    assert.equal(missingThread({ page: 'home' }, THREADS), null);
    const page = (place: HomeRoute): string =>
      renderToStaticMarkup(<Home api={{} as Api} data={data(lab())} now={NOW} place={place} />);
    // The first screen, with the notice above "Needs you".
    const first = page({ page: 'home', thread: 't-99' });
    assert.ok(first.includes('<p class="h-missing" role="alert">This lab has no thread t-99.</p>'));
    assert.ok(first.indexOf('h-missing') < first.indexOf('>Needs you</h2>'));
    // The line that the address names, with the notice at the head of its list.
    const inLine = page({ page: 'home', line: 'b-3', thread: 't-99' });
    assert.ok(
      inLine.includes(
        '<div class="l-list-pane"><p class="h-missing" role="alert">This lab has no thread t-99.</p>',
      ),
    );
    assert.equal(page({ page: 'home' }).includes('h-missing'), false);
    assert.equal(page({ page: 'home', line: 'b-3', thread: 't-5' }).includes('h-missing'), false);
  });
});
