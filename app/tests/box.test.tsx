import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { isValidElement, useState } from 'react';
import type { ReactElement, ReactNode } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

import { NO_CANDIDATES } from '../src/api/client.ts';
import type { Api } from '../src/api/client.ts';
import type {
  AgentView,
  DeskAction,
  DeskView,
  LabView,
  PostRequest,
  PostView,
  ThreadView,
} from '../src/api/types.ts';
import { boxPost, boxWords, deskBand, restTarget } from '../src/model/box.ts';
import type { Target } from '../src/model/box.ts';
import { deed } from '../src/model/desk.ts';
import type { Answered } from '../src/model/home.ts';
import { personAnswer, personMessage } from '../src/model/posts.ts';
import { Box } from '../src/ui/Box.tsx';
import type { PageProps } from '../src/ui/hooks.ts';
import { Home } from '../src/ui/Home.tsx';
import { Talk } from '../src/ui/Talk.tsx';
import { agentView, ask, labView, postView, result, summary } from './fixtures.ts';

const NOW = new Date('2026-11-07T06:07:00Z');

/** Return the ISO time `minutes` from now: in the past for a negative number. */
function at(minutes: number): string {
  return new Date(NOW.getTime() + minutes * 60_000).toISOString();
}

/** An agent that chose a name. Its seat's label names its harness and model, which the foot never shows. */
function named(id: string, name: string, changes: Partial<AgentView> = {}): AgentView {
  const base = agentView(id);
  return agentView(id, {
    agent: {
      ...base.agent,
      name,
      harness: 'claude-code',
      model: { family: 'anthropic', name: 'claude-fable-5-2', effort: null },
    },
    chosen_name: name,
    seat: `Claude Code · claude-fable-5-2 ${id.replace('agent-', '')}`,
    ...changes,
  });
}

const COORDINATOR = named('agent-1', 'Coordinator', { coordinator: true });
const COURTLINE = named('agent-2', 'Courtline');
const MERIDIAN = named('agent-3', 'Meridian');
/** The desk. Its own name never shows on the first screen: the page calls it "Desk". */
const TESSEL = named('agent-4', 'Tessel', { desk: true, turns_started: 2, turns: 2 });
const AGENTS = [COORDINATOR, COURTLINE, MERIDIAN, TESSEL];

const CHAT = { id: 't-9', title: 'The person and the desk', opened_by: 'person', desk: true };
const THREADS = [
  summary({ thread: { id: 't-1', title: 'The question', opened_by: 'person' } }),
  summary({ thread: { id: 't-3', title: 'Presidential approval', opened_by: 'agent-2' } }),
  summary({ thread: CHAT }),
];

/** A message in the desk chat, `minutes` ago. */
function said(id: string, author: string, text: string, minutes: number, seq: number): PostView {
  const post = result(id, { kind: 'message', thread: CHAT.id, author, text });
  return { ...postView(post, seq), at: at(-minutes) };
}

function action(kind: DeskAction['kind'], changes: Partial<DeskAction> = {}): DeskAction {
  return {
    on: 'p-20',
    at: at(-1),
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

function desk(posts: readonly PostView[], actions: readonly DeskAction[] = []): DeskView {
  const thread: ThreadView = { thread: CHAT, watching: false, members: [], posts };
  return { desk: 'agent-4', thread, actions };
}

/** An exchange of 8 messages, the newest one the person's, 2 minutes ago, with the desk's post for it. */
const TALK = desk(
  [
    said('p-10', 'person', 'What does the lab do now?', 300, 10),
    said('p-11', 'agent-4', 'Five lines run.', 299, 11),
    said('p-12', 'person', 'Keep the bids on paper.', 200, 12),
    said('p-13', 'agent-4', 'I told the lab.', 199, 13),
    said('p-14', 'person', 'How much did it spend?', 100, 14),
    said('p-15', 'agent-4', '$4.10 so far.', 99, 15),
    said('p-19', 'agent-4', 'Nothing new since.', 60, 19),
    said('p-20', 'person', 'Encourage the agents to hit the milestone in 8h.', 2, 20),
  ],
  [
    action('post', { on: 'p-12', post: 'p-30', thread: 't-1' }),
    action('post', { post: 'p-31', thread: 't-1' }),
  ],
);

function lab(changes: Partial<LabView> = {}): LabView {
  return labView({ agents: AGENTS, ...changes });
}

function data(
  given: LabView,
  view: DeskView | null = null,
  needs: readonly PostView[] = [],
): PageProps['data'] {
  return {
    setup: null,
    lab: given,
    threads: THREADS,
    needs,
    report: null,
    candidates: NO_CANDIDATES,
    conversation: null,
    desk: view,
    version: 1,
    error: null,
    reload: () => undefined,
  };
}

/** A thread for the whole lab that the person has open, and who the server says hears a comment there. */
function thread(reaches: readonly string[] | null = ['agent-2', 'agent-3']): ThreadView {
  return {
    thread: { id: 't-3', title: 'Presidential approval', opened_by: 'agent-2' },
    watching: false,
    members: [],
    person_reaches: reaches,
    posts: [],
  };
}

/** An agent's own ask to the person, with two choices. */
const ASK: PostView = {
  ...postView({
    ...ask('p-5', 'agent-1', ['Approve these three bids', 'Keep these three on paper'], null),
    text: 'Do you approve these three bids? Each closes at noon.',
  }),
  at: at(-5),
};

type BoxProps = Parameters<typeof Box>[0];

function boxProps(given: PageProps['data'], changes: Partial<BoxProps> = {}): BoxProps {
  return {
    api: {} as Api,
    data: given,
    now: NOW,
    thread: null,
    answering: null,
    onCancel: () => undefined,
    onAnswered: () => undefined,
    onTalk: () => undefined,
    talkOpen: false,
    ...changes,
  };
}

function foot(given: PageProps['data'], changes: Partial<BoxProps> = {}): string {
  return renderToStaticMarkup(<Box {...boxProps(given, changes)} />);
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

/** Return the text that an element holds, as a button's label, with the text of the elements inside it. */
function textOf(node: ReactNode): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return (node as readonly ReactNode[]).map(textOf).join('');
  if (!isValidElement(node)) return '';
  return textOf((node as Rendered).props['children'] as ReactNode);
}

/** Press the button whose text starts with this label, as the person does. */
function press(tree: readonly Rendered[], label: string): void {
  const button = tree.find(
    (element) => element.type === 'button' && textOf(element).startsWith(label),
  );
  assert.ok(button, `No button "${label}".`);
  (button.props['onClick'] as () => void)();
}

/** Type words in the box. */
function type(tree: readonly Rendered[], words: string): void {
  const box = tree.find((element) => element.type === 'textarea');
  assert.ok(box, 'No box.');
  (box.props['onChange'] as (event: { target: { value: string } }) => void)({
    target: { value: words },
  });
}

/** Send what the box holds. */
function submit(tree: readonly Rendered[]): void {
  const form = tree.find((element) => element.type === 'form');
  assert.ok(form, 'No form.');
  (form.props['onSubmit'] as (event: { preventDefault: () => void }) => void)({
    preventDefault: () => undefined,
  });
}

/**
 * Return the page after the last of some moments, with the state that the component kept through them. The probe
 * calls the component as a function, so its state is the probe's own, and does what the person does while it
 * renders, as in home.test.tsx.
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
      return Promise.resolve(ASK);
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

describe('the box at rest: to the desk', () => {
  it('asks the person to tell the desk, with Send and the line that says what the desk does', () => {
    const html = foot(data(lab(), TALK));
    assert.ok(html.startsWith('<footer class="h-foot">'));
    assert.ok(html.includes('placeholder="Tell the desk what you want"'));
    assert.ok(html.includes('disabled="">Send</button>'));
    assert.ok(
      html.includes('<p class="b-hint">Desk answers here and passes your word on to the lab.</p>'),
    );
    // The words that the owner rejected never stand on the page.
    assert.equal(html.includes('Say something to the lab'), false);
    // No line above the box: it goes to the desk.
    assert.equal(html.includes('b-to'), false);
    assert.equal(html.includes('b-choose'), false);
  });

  it('posts the person’s message in the desk chat, as the desk chat’s box does', async () => {
    const { api, posted } = recorder();
    const props = boxProps(data(lab(), TALK), { api });
    live([
      { render: () => Box(props), then: (tree) => type(tree, 'Keep it on paper.\nAll of it.') },
      { render: () => Box(props), then: submit },
      { render: () => Box(props) },
    ]);
    await settle();
    assert.deepEqual(posted, [
      { kind: 'message', text: 'Keep it on paper.', body: 'All of it.', thread: 't-9' },
    ]);
  });

  it('says so when the desk is stopped, without the words of its harness', () => {
    const failed = named('agent-4', 'Tessel', { desk: true, stopped: true });
    assert.equal(
      boxWords(
        restTarget(lab({ agents: [COORDINATOR, failed] }), TALK, null),
        lab({ agents: [COORDINATOR, failed] }),
      ).hint,
      'Verifold stopped Desk, because its harness failed too often. You can start it again in the member list of the lab page.',
    );
    const missing = named('agent-4', 'Tessel', {
      desk: true,
      activity: { state: 'stopped', detail: 'Claude Code is not installed.', at: null },
    });
    const html = foot(data(lab({ agents: [COORDINATOR, missing] }), TALK));
    assert.ok(html.includes('<p class="b-hint">Desk is stopped, so no message wakes it.</p>'));
    assert.equal(html.includes('Claude Code'), false);
  });
});

describe('the box answers an ask', () => {
  it('names the asker and the question above the box, with Cancel, “Your answer”, and Answer', () => {
    const html = foot(data(lab(), TALK, [ASK]), { answering: ASK });
    assert.ok(
      html.includes(
        '<p class="b-to"><span>Your answer to Coordinator: <b>Do you approve these three bids?</b></span><button type="button" class="linkbtn h-link">Cancel</button></p>',
      ),
    );
    assert.ok(html.includes('placeholder="Your answer"'));
    assert.ok(html.includes('disabled="">Answer</button>'));
    assert.ok(html.includes('<p class="b-hint">It goes to Coordinator.</p>'));
    assert.equal(html.includes('Tell the desk'), false);
  });

  it('posts what the answer card’s own box posted, and tells the page who got the answer', async () => {
    const { api, posted } = recorder();
    const answers: Answered[] = [];
    const props = boxProps(data(lab(), TALK, [ASK]), {
      api,
      answering: ASK,
      onAnswered: (answer) => answers.push(answer),
    });
    const words = 'Only the Hunger Games bid.\nThe others wait.';
    live([
      { render: () => Box(props), then: (tree) => type(tree, words) },
      { render: () => Box(props), then: submit },
      { render: () => Box(props) },
    ]);
    await settle();
    assert.deepEqual(posted, [personAnswer(ASK.post, null, words)]);
    assert.deepEqual(answers, [
      { post: 'p-5', name: 'Coordinator', text: 'Only the Hunger Games bid.' },
    ]);
  });

  it('is set by “Answer in your own words” in Needs you, and Cancel sets the box back to the desk', () => {
    const given = data(lab(), TALK, [ASK]);
    const home = (): ReactElement => Home({ api: {} as Api, data: given, now: NOW });
    const write = (tree: readonly Rendered[]): void => {
      const needs = tree.find((element) => 'onWrite' in element.props);
      assert.ok(needs);
      (needs.props['onWrite'] as (post: string) => void)('p-5');
    };
    const box = (tree: readonly Rendered[]): Rendered => {
      const found = tree.find((element) => element.type === Box);
      assert.ok(found);
      return found;
    };
    const writing = live([{ render: home, then: write }, { render: home }]);
    assert.ok(
      writing.includes('Your answer to Coordinator: <b>Do you approve these three bids?</b>'),
    );
    // While the box answers it, the card does not offer the person's own words again.
    assert.equal(writing.includes('Answer in your own words'), false);
    const cancelled = live([
      { render: home, then: write },
      { render: home, then: (tree) => (box(tree).props['onCancel'] as () => void)() },
      { render: home },
    ]);
    assert.ok(cancelled.includes('placeholder="Tell the desk what you want"'));
    assert.ok(cancelled.includes('Answer in your own words'));
    // Once answered, the line of the answer stays, the ask leaves the list, and the box goes back to the desk.
    const answered = live([
      { render: home, then: write },
      {
        render: home,
        then: (tree) =>
          (box(tree).props['onAnswered'] as (answer: Answered) => void)({
            post: 'p-5',
            name: 'Coordinator',
            text: 'Only the Hunger Games bid.',
          }),
      },
      { render: home },
    ]);
    assert.ok(answered.includes('<b>You answered Coordinator:</b> Only the Hunger Games bid.</p>'));
    assert.ok(answered.includes('placeholder="Tell the desk what you want"'));
    assert.equal(answered.includes('b-to'), false);
  });

  it('answers no ask that waits no more', () => {
    // The ask closes while the person writes, so the box is the desk's again.
    let needs: readonly PostView[] = [ASK];
    const home = (): ReactElement =>
      Home({ api: {} as Api, data: data(lab(), TALK, needs), now: NOW });
    const html = live([
      {
        render: home,
        then: (tree) => {
          const found = tree.find((element) => 'onWrite' in element.props);
          assert.ok(found);
          (found.props['onWrite'] as (post: string) => void)('p-5');
        },
      },
      {
        render: home,
        then: () => {
          needs = [];
        },
      },
      { render: home },
    ]);
    assert.ok(html.includes('placeholder="Tell the desk what you want"'));
    assert.equal(html.includes('b-to'), false);
  });
});

describe('the box comments in an open thread', () => {
  it('offers the thread and the desk, chooses the thread, and names who sees the comment', () => {
    const html = foot(data(lab(), TALK), { thread: thread() });
    assert.ok(
      html.includes(
        '<div class="b-choose" role="group" aria-label="Where your words go"><button type="button" aria-pressed="true">Comment in this thread: <b>Presidential approval</b></button><button type="button" aria-pressed="false">Tell the desk</button></div>',
      ),
    );
    assert.ok(html.includes('placeholder="Say something in this thread"'));
    assert.ok(html.includes('disabled="">Post</button>'));
    assert.ok(html.includes('<p class="b-hint">Courtline and Meridian see it.</p>'));
    // The server lists nobody: every agent sees it.
    assert.ok(
      foot(data(lab(), TALK), { thread: thread([]) }).includes(
        'Nobody works on this thread or watches it, so every agent sees it.',
      ),
    );
  });

  it('posts a comment in the thread, and after “Tell the desk” a message to the desk about the thread', async () => {
    const { api, posted } = recorder();
    const props = boxProps(data(lab(), TALK), { api, thread: thread() });
    live([
      { render: () => Box(props), then: (tree) => type(tree, 'Use the 15:00 table.') },
      { render: () => Box(props), then: submit },
      { render: () => Box(props) },
    ]);
    const html = live([
      { render: () => Box(props), then: (tree) => press(tree, 'Tell the desk') },
      { render: () => Box(props), then: (tree) => type(tree, 'What did Courtline find?') },
      { render: () => Box(props), then: submit },
      { render: () => Box(props) },
    ]);
    await settle();
    assert.deepEqual(posted, [
      personMessage('Use the 15:00 table.', 't-3'),
      { kind: 'message', text: 'What did Courtline find?', thread: 't-9', about: 't-3' },
    ]);
    assert.ok(html.includes('aria-pressed="true">Tell the desk</button>'));
    assert.ok(html.includes('placeholder="Tell the desk what you want"'));
    assert.ok(html.includes('>Send</button>'));
    assert.ok(html.includes('Desk answers here and passes your word on to the lab.'));
  });

  it('keeps a draft for each place, so words for the thread do not go to the desk', () => {
    const props = boxProps(data(lab(), TALK), { thread: thread() });
    const desk = live([
      { render: () => Box(props), then: (tree) => type(tree, 'For the thread.') },
      { render: () => Box(props), then: (tree) => press(tree, 'Tell the desk') },
      { render: () => Box(props) },
    ]);
    assert.equal(desk.includes('For the thread.'), false);
    const back = live([
      { render: () => Box(props), then: (tree) => type(tree, 'For the thread.') },
      { render: () => Box(props), then: (tree) => press(tree, 'Tell the desk') },
      { render: () => Box(props), then: (tree) => press(tree, 'Comment in this thread') },
      { render: () => Box(props) },
    ]);
    assert.ok(back.includes('>For the thread.</textarea>'));
  });

  it('takes no comment in a thread with its own rules, such as a side thread', () => {
    const html = foot(data(lab(), TALK), { thread: thread(null) });
    assert.equal(html.includes('b-choose'), false);
    assert.ok(html.includes('placeholder="Tell the desk what you want"'));
  });

  it('says what a comment does to a closed lab and to a lab out of time', () => {
    const target: Target = { kind: 'thread', view: thread() };
    assert.equal(
      boxWords(target, lab({ state: 'closed' })).hint,
      'Courtline and Meridian see it. It opens the lab again.',
    );
    assert.equal(
      boxWords(target, lab({ out_of_time: true })).hint,
      'Courtline and Meridian see it. The lab is out of time: the agents get the post when the lab has time again.',
    );
  });
});

describe('the box in a lab without a desk', () => {
  const older = lab({ agents: [COORDINATOR, COURTLINE, MERIDIAN] });

  it('writes to the whole lab, as the lab page’s “Steer the lab” does, and says who sees it', async () => {
    const html = foot(data(older, null));
    assert.ok(html.includes('placeholder="Tell the lab what you want"'));
    assert.ok(html.includes('disabled="">Send to the lab</button>'));
    assert.ok(
      html.includes(
        '<p class="b-hint">Your message opens a new thread, and every agent sees it.</p>',
      ),
    );
    // No talk with a desk and no band.
    assert.equal(html.includes('Your talk with the desk'), false);
    assert.equal(html.includes('b-band'), false);
    const { api, posted } = recorder();
    const props = boxProps(data(older, null), { api });
    live([
      { render: () => Box(props), then: (tree) => type(tree, 'Drop the crypto line.') },
      { render: () => Box(props), then: submit },
      { render: () => Box(props) },
    ]);
    await settle();
    assert.deepEqual(posted, [personMessage('Drop the crypto line.')]);
    assert.deepEqual(posted[0], {
      kind: 'message',
      text: 'Drop the crypto line.',
      new_thread: 'Drop the crypto line.',
    });
  });

  it('leaves out the agents on call, and says what the message does to a close', () => {
    const onCall = lab({ agents: [COORDINATOR, { ...COURTLINE, on_call: true }] });
    assert.equal(
      boxWords({ kind: 'lab' }, onCall).hint,
      'Your message opens a new thread, and every agent that is not on call sees it.',
    );
    assert.equal(
      boxWords({ kind: 'lab' }, lab({ agents: [COORDINATOR], state: 'closed' })).hint,
      'Your message opens a new thread, and every agent sees it. It opens the lab again.',
    );
    assert.equal(
      boxWords({ kind: 'lab' }, lab({ agents: [COORDINATOR], state: 'closing' })).hint,
      'Your message opens a new thread, and every agent sees it. It ends the close, and the lab goes on.',
    );
    // With a thread open, the second choice is the whole lab.
    assert.ok(foot(data(older, null), { thread: thread() }).includes('>Tell the lab</button>'));
  });

  it('says that the desk left, and keeps the talk with it', () => {
    const gone = named('agent-4', 'Tessel', {
      desk: true,
      left: { at: at(-40), by: 'person', reason: '' },
    });
    const given = lab({ agents: [COORDINATOR, COURTLINE, gone] });
    const html = foot(data(given, { ...TALK, desk: null }));
    assert.ok(
      html.includes(
        '<p class="b-hint">Desk left the lab. Your message opens a new thread, and every agent sees it.</p>',
      ),
    );
    assert.ok(html.includes('placeholder="Tell the lab what you want"'));
    assert.ok(html.includes('>Your talk with the desk (8)</button>'));
  });
});

describe('the box in a lab that ended', () => {
  it('stays, because the desk still answers, and says when the agents get the word', () => {
    // The desk takes turns while the lab is out of time, at a limit, or closed.
    const out = foot(data(lab({ out_of_time: true }), TALK));
    assert.ok(out.includes('placeholder="Tell the desk what you want"'));
    assert.ok(
      out.includes(
        '<p class="b-hint">Desk answers here and passes your word on to the lab. The lab is out of time: the agents get the post when the lab has time again.</p>',
      ),
    );
    assert.equal(out.includes('reads no more messages'), false);
    assert.ok(
      foot(data(lab({ limit: 'dollars' }), TALK)).includes(
        'Desk answers here and passes your word on to the lab. The lab reached a limit: the agents get the post when you raise it.',
      ),
    );
    const closed = foot(data(lab({ state: 'closed' }), TALK));
    assert.ok(
      closed.includes(
        '<p class="b-hint">Desk answers here and passes your word on to the lab.</p>',
      ),
    );
    // An answer still reaches its asker.
    assert.equal(
      boxWords({ kind: 'answer', ask: ASK.post }, lab({ out_of_time: true })).hint,
      'It goes to Coordinator. The lab is out of time: the agents get the post when the lab has time again.',
    );
  });

  it('says that a message to the whole lab opens a closed lab again', () => {
    const html = foot(
      data(lab({ agents: [COORDINATOR], state: 'closed', out_of_time: true }), null),
    );
    assert.ok(
      html.includes(
        '<p class="b-hint">Your message opens a new thread, and every agent sees it. It opens the lab again. The lab is out of time: the agents get the post when the lab has time again.</p>',
      ),
    );
  });
});

describe('the band above the box', () => {
  it('shows the person’s message, the desk’s actions with the threads’ titles, and its reply', () => {
    const view = desk(
      [...(TALK.thread?.posts ?? []), said('p-32', 'agent-4', 'I relayed your request.', 0, 32)],
      TALK.actions,
    );
    const html = foot(data(lab(), view));
    assert.ok(html.includes('<ol class="b-band" aria-label="Your newest message to the desk">'));
    assert.ok(
      html.includes(
        '<b class="b-you">You</b><span class="b-said">Encourage the agents to hit the milestone in 8h.</span><time dateTime="2026-11-07T06:05:00.000Z">2 min ago</time>',
      ),
    );
    // Only the action on the newest message, with the title of its thread as the link to its post.
    assert.ok(
      html.includes(
        '<span class="b-said">Desk posted it for you in <a href="#/home/thread/t-1/p-31">The question</a></span>',
      ),
    );
    assert.equal(html.split('posted it for you').length - 1, 1);
    assert.ok(
      html.includes(
        '<b>Desk</b><span class="b-said b-reply">I relayed your request.</span><time dateTime="2026-11-07T06:07:00.000Z">just now</time>',
      ),
    );
    assert.equal(html.includes('t-1</'), false);
  });

  it('shows for 30 minutes after the person’s newest message to the desk, and while no reply came', () => {
    const view = (minutes: number): DeskView =>
      desk([
        said('p-20', 'person', 'What is the account worth?', minutes, 20),
        said('p-21', 'agent-4', '$397.60.', minutes - 1, 21),
      ]);
    assert.ok(deskBand(view(29), AGENTS, NOW));
    assert.equal(deskBand(view(30), AGENTS, NOW), null);
    assert.equal(foot(data(lab(), view(30))).includes('b-band'), false);
    // A message without a reply keeps the band.
    const silent = desk([said('p-20', 'person', 'What is the account worth?', 32, 20)]);
    assert.ok(foot(data(lab(), silent)).includes('b-band'));
    // A reply before the person's newest message is no reply to it.
    assert.equal(
      deskBand(
        desk([said('p-19', 'agent-4', 'Hi.', 50, 19), said('p-20', 'person', 'Hi.', 3, 20)]),
        AGENTS,
        NOW,
      )?.reply ?? null,
      null,
    );
    assert.equal(deskBand(desk([]), AGENTS, NOW), null);
    assert.equal(deskBand(null, AGENTS, NOW), null);
  });

  it('says how long the desk has not answered after 15 minutes, and what the desk does, in facts', () => {
    const view = (minutes: number): DeskView =>
      desk([said('p-20', 'person', 'What is the account worth?', minutes, 20)]);
    const silence = (minutes: number, seat: AgentView = TESSEL): string | null =>
      deskBand(view(minutes), [COORDINATOR, seat], NOW)?.silence ?? null;
    assert.equal(silence(14), null);
    assert.equal(silence(32), 'Desk has not answered for 32 min. It has not started since.');
    assert.equal(
      silence(32, { ...TESSEL, turn_ended_at: at(-40) }),
      'Desk has not answered for 32 min. It has not started since.',
    );
    assert.equal(
      silence(32, { ...TESSEL, turn_ended_at: at(-12) }),
      'Desk has not answered for 32 min. Its last turn ended 12 min ago.',
    );
    assert.equal(
      silence(32, { ...TESSEL, in_turn: true }),
      'Desk has not answered for 32 min. It is in a turn.',
    );
    assert.equal(
      silence(32, { ...TESSEL, turns_started: 0, turns: 0 }),
      'Desk has not answered for 32 min. It has not started a turn yet.',
    );
    assert.equal(
      silence(32, { ...TESSEL, stopped: true }),
      'Desk has not answered for 32 min. It is stopped.',
    );
    assert.equal(
      silence(32, { ...TESSEL, left: { at: at(-20), by: 'agent-4', reason: '' } }),
      'Desk has not answered for 32 min. It left the lab.',
    );
    const waits = (providerLimit: boolean): AgentView => ({
      ...TESSEL,
      activity: {
        state: 'waiting',
        detail: '',
        at: at(-5),
        waits_for: 'retry',
        retry: { failures: 2, at: '2026-11-07T06:20:00Z', provider_limit: providerLimit },
      },
    });
    assert.match(
      silence(32, waits(true)) ?? '',
      /^Desk has not answered for 32 min\. Its provider’s limit stopped it\. Verifold starts it again at \d\d:\d\d\.$/,
    );
    assert.match(silence(32, waits(false)) ?? '', /Its harness failed\. Verifold starts it/);
    // The line shows in the band, with no button: "Wake the desk" is no action of the product.
    const html = foot(data(lab(), view(32)));
    assert.ok(
      html.includes(
        '<span class="b-said">Desk has not answered for 32 min. It has not started since.</span>',
      ),
    );
    assert.equal(html.includes('Wake'), false);
  });
});

describe('the desk’s actions', () => {
  const titles = (id: string): string | null => (id === 't-1' ? 'The question' : null);
  const words = (kind: DeskAction['kind'], changes: Partial<DeskAction> = {}): string => {
    const said = deed(action(kind, changes), AGENTS, titles);
    return `${said.words}${said.place ? ` ${said.place.title}` : ''}`;
  };

  it('say what the desk did with the thread’s title, and no ID', () => {
    assert.equal(
      words('post', { post: 'p-31', thread: 't-1' }),
      'posted it for you in The question',
    );
    assert.equal(
      words('round', { post: 'p-31', thread: 't-1' }),
      'opened a round for you in The question',
    );
    assert.equal(words('post', { post: 'p-31', thread: 't-8' }), 'posted it for you in a thread');
    assert.equal(
      words('question', { post: 'p-31', thread: 't-1' }),
      'revised the question for you',
    );
    assert.equal(
      words('deliverable', { deliverable: 'd-2', change: 'added' }),
      'stated a deliverable for you',
    );
    assert.equal(
      words('deliverable', { deliverable: 'd-2', change: 'removed' }),
      'removed a deliverable for you',
    );
    assert.equal(
      words('deliverable', { deliverable: 'd-2', change: 'changed' }),
      'changed the sentence of a deliverable for you',
    );
    assert.equal(words('budget', { dollars: 40 }), 'set the budget to $40');
    assert.equal(
      words('interrupt', { agent: 'agent-2' }),
      'ended the turn of Courtline, so it reads its news now',
    );
    assert.equal(
      words('allowance', { allowance: 'a-3' }),
      'drafted an allowance for you. It starts when you confirm it.',
    );
    assert.match(
      words('time', { ends_at: '2026-11-07T20:00:00Z' }),
      /^set the lab to end at \d\d:\d\d$/,
    );
  });
});

describe('the talk with the desk', () => {
  it('counts every message under the box, and the press opens the talk beside the page', () => {
    const html = foot(data(lab(), TALK));
    assert.ok(
      html.includes(
        '<button type="button" class="linkbtn h-link b-talk" aria-expanded="false">Your talk with the desk (8)</button>',
      ),
    );
    const given = data(lab(), TALK);
    const home = (): ReactElement => Home({ api: {} as Api, data: given, now: NOW });
    const opened = live([
      {
        render: home,
        then: (tree) => {
          const box = tree.find((element) => element.type === Box);
          assert.ok(box);
          (box.props['onTalk'] as () => void)();
        },
      },
      { render: home },
    ]);
    assert.ok(opened.includes('<aside class="h-sheet" aria-label="Your talk with the desk">'));
    assert.ok(opened.includes('<h2>Your talk with the desk</h2>'));
    // The sheet has no box of its own: the one box is at the foot.
    assert.equal(opened.split('<textarea').length - 1, 1);
    // No talk yet: no link.
    assert.equal(foot(data(lab(), desk([]))).includes('Your talk with the desk'), false);
  });

  it('shows every message in order, the person’s at the right, with the desk’s actions under the message', () => {
    const html = renderToStaticMarkup(
      <Talk
        desk={TALK}
        agents={AGENTS}
        titles={(id) => (id === 't-1' ? 'The question' : null)}
        now={NOW}
      />,
    );
    assert.equal(html.split('class="t-say me"').length - 1, 4);
    assert.equal(html.split('class="t-say"').length - 1, 4);
    const order = [
      'What does the lab do now?',
      'Five lines run.',
      'Keep the bids on paper.',
      'I told the lab.',
      'Nothing new since.',
      'Encourage the agents',
    ];
    for (const [index, text] of order.slice(1).entries()) {
      assert.ok(html.indexOf(order[index] ?? '') < html.indexOf(text), text);
    }
    // The desk's action stands under the message of the person that it rests on.
    const kept = html.indexOf('Keep the bids on paper.');
    const action = html.indexOf('<a href="#/home/thread/t-1/p-30">The question</a>');
    assert.ok(kept < action && action < html.indexOf('I told the lab.'));
    assert.ok(html.includes('<li class="t-deed">'));
  });

  it('names the thread that a message of the person was about', () => {
    const about = desk([
      {
        ...said('p-20', 'person', 'Is this one done?', 2, 20),
        post: { ...said('p-20', 'person', 'Is this one done?', 2, 20).post, about: 't-1' },
      },
    ]);
    const html = renderToStaticMarkup(
      <Talk desk={about} agents={AGENTS} titles={() => 'The question'} now={NOW} />,
    );
    assert.ok(
      html.includes('<p class="t-about">About <a href="#/home/thread/t-1">The question</a></p>'),
    );
  });
});

describe('the foot names the desk by its role', () => {
  it('shows “Desk”, and never the desk’s own name, a harness, a model, or an agent’s ID', () => {
    const view = desk(
      [...(TALK.thread?.posts ?? []), said('p-32', 'agent-4', 'I relayed your request.', 0, 32)],
      [...TALK.actions, action('interrupt', { agent: 'agent-2' })],
    );
    const given = data(lab(), view, [ASK]);
    const home = (): ReactElement => Home({ api: {} as Api, data: given, now: NOW });
    const page = live([
      {
        render: home,
        then: (tree) => {
          const box = tree.find((element) => element.type === Box);
          assert.ok(box);
          (box.props['onTalk'] as () => void)();
        },
      },
      { render: home },
    ]);
    const shown = [
      page.slice(page.indexOf('<aside class="h-sheet"'), page.indexOf('</aside>')),
      page.slice(page.indexOf('<footer')),
      foot(given, { answering: ASK }),
      foot(given, { thread: thread() }),
    ];
    for (const html of shown) {
      assert.ok(html.length > 0);
      for (const word of ['Tessel', 'Claude Code', 'claude-fable', 'claude-code', 'agent-']) {
        assert.equal(html.includes(word), false, word);
      }
    }
    assert.ok(shown[0]?.includes('<b>Desk</b>'));
    assert.ok(shown[1]?.includes('<b>Desk</b>'));
  });
});

describe('what the box sends', () => {
  it('sends nothing for empty words', () => {
    for (const target of [
      restTarget(lab(), TALK, null),
      { kind: 'lab' } as const,
      { kind: 'thread', view: thread() } as const,
      { kind: 'answer', ask: ASK.post } as const,
    ]) {
      assert.equal(boxPost(target, '  \n '), null, target.kind);
    }
  });
});
