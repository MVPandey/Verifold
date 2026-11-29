import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import type { ReactElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

import { NO_CANDIDATES, createApi } from '../src/api/client.ts';
import type { Api } from '../src/api/client.ts';
import type {
  AgentView,
  AllowanceView,
  OpenToRead,
  PostView,
  ThreadView,
} from '../src/api/types.ts';
import { memberLine, stateLine } from '../src/model/agents.ts';
import { clock, dayClock } from '../src/model/format.ts';
import type { ActionPost } from '../src/model/allowances.ts';
import { openToRead, readLine } from '../src/model/readonly.ts';
import { quietBand, turnLine } from '../src/model/status.ts';
import { clockLine, endLine, recordLine } from '../src/model/time.ts';
import { ActionRequest, AllowanceCard, usePress } from '../src/ui/Allowances.tsx';
import { DashboardTab } from '../src/ui/Dashboard.tsx';
import { DeliverDoor, Deliverables } from '../src/ui/Deliverables.tsx';
import { Composer } from '../src/ui/parts.tsx';
import { LabPage, QuestionForm } from '../src/ui/LabPage.tsx';
import { NeedsPage } from '../src/ui/NeedsPage.tsx';
import { NormsForm } from '../src/ui/NormsPage.tsx';
import { ProfileSheet } from '../src/ui/Profile.tsx';
import { ReadOnly, ReadOnlyLine } from '../src/ui/ReadOnly.tsx';
import { RoundOpener } from '../src/ui/Rounds.tsx';
import { Turns } from '../src/ui/Thread.tsx';
import { Top } from '../src/ui/Top.tsx';
import { Proposal, Votes } from '../src/ui/Votes.tsx';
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

const now = new Date('2026-11-06T14:26:00Z');
const opened: OpenToRead = { at: '2026-11-06T14:20:00Z', served_elsewhere: false, cut: 0 };
const unseen = { activity: { state: 'unknown', detail: '', at: null } } as const;
const agents: readonly AgentView[] = [
  agentView('agent-1', {
    ...unseen,
    acting: true,
    turns: 3,
    turn_ended_at: '2026-11-06T14:10:00Z',
  }),
  agentView('agent-2', unseen),
];
const lab = labView({ agents, open_to_read: opened, ends_at: '2026-11-06T18:00:00Z' });

/** Render `element` twice: in a lab that runs, and in a lab that is open to read. */
function both(element: ReactElement): { readonly runs: string; readonly read: string } {
  return {
    runs: renderToStaticMarkup(element),
    read: renderToStaticMarkup(<ReadOnly.Provider value>{element}</ReadOnly.Provider>),
  };
}

/** The controls that send something to the server. A page of a lab that is open to read has none of them. */
const SENDS = ['<textarea', '<form', '<select', 'type="submit"'];

function sends(html: string): readonly string[] {
  return SENDS.filter((control) => html.includes(control));
}

describe('a lab that is open to read', () => {
  it('is open to read when the lab view says so, and the line at the top says what the page shows', () => {
    assert.equal(openToRead(labView()), null);
    assert.equal(openToRead(null), null);
    assert.deepEqual(openToRead(lab), opened);

    assert.equal(
      readLine(opened, now),
      'Open to read. Nothing can be sent from here, and no agent runs from here. This is the lab’s ' +
        `record as it was at ${clock(opened.at)}, with no live activity.`,
    );
    const beside = readLine({ ...opened, served_elsewhere: true, cut: 12 }, now);
    assert.ok(
      beside.includes('Another Verifold runs this lab, so its record can have grown since.'),
    );
    assert.ok(
      beside.includes('The record ends inside an event, and this page leaves that event out.'),
    );
    assert.equal(
      renderToStaticMarkup(<ReadOnlyLine open={opened} now={now} />),
      `<p class="read-only" role="status">${readLine(opened, now).replace('’', '’')}</p>`,
    );
  });

  it('reads the fact from the server, and from an older server reads none', async () => {
    const answer = (body: object): Api =>
      createApi('secret', () => Promise.resolve(new Response(JSON.stringify(body))));
    const plain = { ...labView(), open_to_read: undefined };

    assert.equal((await answer(plain).lab()).open_to_read, null);
    assert.deepEqual((await answer(lab).lab()).open_to_read, opened);
  });

  it('says that no live activity shows, and what the record says of each agent', () => {
    const [first, second] = agents;
    assert.ok(first && second);

    assert.equal(
      memberLine(first, false, now).text,
      'No live activity shows here. Its last turn in the record ended 16 min ago.',
    );
    assert.equal(
      memberLine(second, false, now).text,
      'No live activity shows here. No turn of it ended in the record.',
    );
    assert.equal(stateLine(second.activity, now).text, 'No live activity shows here.');
    assert.deepEqual(turnLine(agents), { text: '2 agents, no live activity', live: false });
    const quiet = quietBand(lab, now);
    assert.equal(quiet?.title, 'The lab is open to read');
    assert.equal(
      quiet.text,
      'The last turn in the record ended 16 min ago. The record keeps no live activity, and nothing ' +
        'here starts a turn.',
    );
    assert.equal(quiet.next, 'No alarm rings from here');
  });

  it('shows no box to write in', () => {
    const box = both(
      <Composer
        variant="steer"
        label="Steer the lab"
        placeholder="Say something"
        button="Send to the lab"
        hint=""
        onSend={() => Promise.resolve()}
      />,
    );

    assert.ok(box.runs.includes('<textarea'));
    assert.equal(box.read, '');
  });

  it('shows the lab page with its question, its threads, and its rail, and nothing to send, edit, or open', () => {
    Object.assign(globalThis, { window: { localStorage: { getItem: () => '{}' } } });
    const wait = {
      kind: 'answer',
      agent: 'agent-1',
      what: 'Which data?',
      since: '2026-11-06T14:20:00Z',
      post: 'p-9',
      thread: 't-1',
    } as const;
    const page = both(
      <LabPage
        api={{} as Api}
        data={{
          setup: null,
          lab: { ...lab, waits: [wait] },
          threads: [summary()],
          needs: [],
          report: null,
          candidates: NO_CANDIDATES,
          version: 1,
          error: null,
          reload: () => undefined,
        }}
        now={now}
        open={null}
        post={null}
      />,
    );

    for (const control of ['Send to the lab', 'Edit the question', 'Ask every agent at once']) {
      assert.ok(page.runs.includes(control), control);
      assert.equal(page.read.includes(control), false, control);
    }
    assert.deepEqual(sends(page.read), []);
    assert.ok(page.read.includes(lab.question));
    assert.ok(page.read.includes('The lab is open to read'));
    // What waits for the person is in the rail, and nothing there is to answer.
    assert.ok(page.runs.includes('<em>Answer</em>'));
    assert.ok(page.read.includes(`<b>${agents[0]?.agent.name ?? ''}</b> ${wait.what}`));
    assert.ok(page.read.includes('<em>Open</em>'));
    assert.equal(page.read.includes('<em>Answer</em>'), false);
  });

  it('offers no round, no new question, and no second of a proposal', () => {
    const round = both(<RoundOpener round={null} now={now} onOpen={() => Promise.resolve()} />);
    const question = both(
      <QuestionForm
        question={lab.question}
        onSave={() => Promise.resolve()}
        onClose={() => undefined}
      />,
    );
    const proposed = postView({ ...result('p-4'), author: 'agent-2' }, 4);
    const proposal = both(
      <Proposal
        item={proposed}
        line={{
          badge: 'breakthrough',
          given: [{ by: 'agent-1', at: '2026-11-06T14:05:00Z', reason: 'It changes the plan.' }],
          waits: true,
        }}
        agents={agents}
        actions={{ onVote: () => Promise.resolve(), onBadge: () => Promise.resolve() }}
        run={() => undefined}
      />,
    );

    assert.ok(round.runs.includes('Ask every agent at once'));
    assert.equal(round.read, '');
    assert.ok(question.runs.includes('<textarea'));
    assert.deepEqual(sends(question.read), []);
    assert.ok(question.read.includes('the question does not change from here'));
    assert.ok(proposal.runs.includes('Second it'));
    assert.equal(proposal.read.includes('Second it'), false);
    assert.ok(proposal.read.includes('It changes the plan.'));
  });

  it('shows a thread with its votes and no vote, rerun, or reply to press', () => {
    const posted = postView(
      {
        ...result('p-1'),
        author: 'agent-2',
        evidence: [{ type: 'file', path: 'notes.md', commit: 'c'.repeat(40) }],
      },
      1,
    );
    const view: ThreadView = {
      thread: { id: 't-1', title: 'A', opened_by: 'agent-2' },
      watching: false,
      members: [],
      posts: [{ ...posted, up: 2 }],
    };
    const thread = both(
      <Turns
        view={view}
        target={null}
        lab="2026-11-06T14:00:00Z"
        seen={0}
        agents={agents}
        needs={[]}
        question={null}
        done={false}
        state="open"
        reruns={[]}
        seats={0}
        now={now}
        onRerun={() => Promise.resolve()}
        marks={{ onVote: () => Promise.resolve(), onBadge: () => Promise.resolve() }}
        onSend={() => Promise.resolve()}
      />,
    );
    const votes = both(
      <Votes
        item={{ ...posted, up: 2 }}
        agents={agents}
        actions={{ onVote: () => Promise.resolve(), onBadge: () => Promise.resolve() }}
      />,
    );

    assert.ok(thread.runs.includes('Ask for an independent rerun'));
    assert.ok(thread.runs.includes('<textarea'));
    assert.equal(thread.read.includes('Ask for an independent rerun'), false);
    assert.deepEqual(sends(thread.read), []);
    assert.ok(thread.read.includes(posted.post.text));
    assert.ok(votes.read.includes('2'));
    assert.ok(votes.runs.split('<button').length > votes.read.split('<button').length);
  });

  it('shows what waits for the person with no answer to press: an ask, an action, and an allowance', () => {
    const asked = postView(ask('p-8', 'agent-2', ['Allow', 'No']), 8);
    const post = result('p-12', {
      kind: 'action',
      text: 'Buy 625 YES at up to 7c',
      builds_on: ['p-1'],
      cost: '46.60',
      undoable: false,
      offer_ends: '2026-11-06T18:38:00Z',
      allowance: 'a-1',
      allowed: false,
      needs: 'per_action',
    }) as ActionPost;
    const acted = { ...postView(post, 12), post };
    const allowance: AllowanceView = {
      allowance: 'a-1',
      terms: {
        holder: 'agent-1',
        purpose: 'Place orders on the exchange',
        unit: '$',
        per_action: '10',
        total: '100',
        ends_at: '2026-11-06T21:35:00Z',
        check_above: null,
      },
      state: 'in_force',
      drafted_at: '2026-11-06T14:01:00Z',
      by: 'agent-2',
      on: 'p-7',
      started_at: '2026-11-06T14:02:00Z',
      ended_at: null,
      drawn: '4.25',
      stopped: false,
      actions: [],
    };
    const data = {
      setup: {
        folder: '~/code/sort-bench',
        harnesses: HARNESSES,
        question: lab.question,
        defaults: DEFAULTS,
        defaults_from: null,
        findings_deliverable: FINDINGS,
      },
      lab,
      threads: [],
      needs: [asked, acted] as readonly PostView[],
      report: null,
      candidates: NO_CANDIDATES,
      version: 1,
      error: null,
      reload: () => undefined,
    };
    const needs = both(<NeedsPage api={{} as Api} data={data} now={now} />);
    const action = both(
      <ActionRequest api={{} as Api} item={acted} lab={lab} now={now} reload={() => undefined} />,
    );
    const card = both(
      <AllowanceCard
        api={{} as Api}
        view={allowance}
        lab={lab}
        now={now}
        reload={() => undefined}
        open
      />,
    );

    assert.ok(needs.runs.includes('Send answer'));
    assert.equal(needs.read.includes('Send answer'), false);
    assert.deepEqual(sends(needs.read), []);
    assert.ok(needs.read.includes('Permission needed: run p-8'.replace('Permission needed: ', '')));
    assert.ok(action.runs.includes('Allow this action'));
    assert.equal(action.read.includes('Allow this action'), false);
    assert.ok(action.read.includes('Buy 625 YES at up to 7c'));
    assert.ok(action.read.includes('See the thread'));
    assert.ok(card.runs.includes('End allowance'));
    assert.equal(card.read.includes('End allowance'), false);
    assert.ok(card.read.includes('Place orders on the exchange'));
  });

  it('turns off every press that waits on the press hook, also in a page that does not ask whether the lab is open', () => {
    function Probe(): ReactElement {
      const press = usePress();
      return (
        <button type="button" disabled={press.busy}>
          Send
        </button>
      );
    }
    const probe = both(<Probe />);

    assert.equal(probe.runs, '<button type="button">Send</button>');
    assert.equal(probe.read, '<button type="button" disabled="">Send</button>');
  });

  it('shows the top bar and an agent’s profile with no control that adds, invites, gives time, or stops', () => {
    const [first] = agents;
    assert.ok(first);
    const top = both(
      <Top
        folder="~/code/sort-bench"
        route={{ page: 'lab' }}
        open={{
          lab,
          threads: [summary()],
          harnesses: HARNESSES,
          needs: 0,
          now,
          api: {} as Api,
          onChange: () => undefined,
        }}
      />,
    );
    const sheet = both(
      <ProfileSheet
        view={first}
        lab={lab}
        threads={[summary()]}
        now={now}
        api={{} as Api}
        invitation={null}
        onInvitation={() => undefined}
        onChange={() => undefined}
        onClose={() => undefined}
      />,
    );

    for (const control of [
      'Invite an agent',
      '30 more min',
      'Stop the lab',
      'Open the agents’ folder',
    ]) {
      assert.ok(top.runs.includes(control), control);
      assert.equal(top.read.includes(control), false, control);
    }
    assert.ok(top.read.includes('2 agents, no live activity'));
    // No server runs the lab, so the clock says what the record covers, and the time panel counts no time down.
    assert.ok(top.runs.includes(`<summary>${clockLine(lab, now)}</summary>`));
    assert.ok(top.read.includes(`<summary>${recordLine(lab, [summary()], now)}</summary>`));
    const opening = dayClock(lab.opened_at, now);
    assert.equal(
      recordLine(lab, [summary()], now),
      `Record from ${opening} to ${dayClock(summary().last_at, now)}`,
    );
    assert.equal(recordLine(lab, [], now), `Record from ${opening} to ${opening}`);
    assert.ok(top.runs.includes(endLine(lab, now)));
    assert.equal(top.read.includes(endLine(lab, now)), false);
    assert.ok(
      top.read.includes(
        `<p>In the record, the lab ends at ${dayClock(lab.ends_at ?? '', now)}.</p>`,
      ),
    );
    assert.ok(sheet.runs.includes('What you can do'));
    assert.equal(sheet.read.includes('What you can do'), false);
  });

  it('shows the dashboard tab and the deliverables with what stands and no way to change them', () => {
    const tab = both(
      <DashboardTab
        api={{} as Api}
        lab={{ ...lab, dashboard: null, measure_labels: ['Account value'] }}
        now={now}
        reload={() => undefined}
      />,
    );
    const deliverables = both(
      <Deliverables
        api={{} as Api}
        list={[
          {
            id: 'd-1',
            text: 'A one-page answer.',
            state: 'none',
            decided_at: null,
            thread: null,
            offers: [],
            disputed: [],
            open_asks: [],
          },
        ]}
        lab={{ state: 'open', out_of_time: false, deliverables_told_at: null }}
        agents={agents}
        now={now}
        reload={() => undefined}
        onClose={() => undefined}
      />,
    );

    assert.ok(tab.runs.includes('Name it'));
    assert.equal(tab.read.includes('Name it'), false);
    assert.ok(tab.read.includes('The lab has no headline number.'));
    assert.deepEqual(sends(tab.read), []);
    for (const control of ['Add a deliverable', 'Edit this deliverable']) {
      assert.ok(deliverables.runs.includes(control), control);
      assert.equal(deliverables.read.includes(control), false, control);
    }
    assert.ok(deliverables.read.includes('A one-page answer.'));
    // With no deliverable, the door to the panel offers none to add.
    const door = both(<DeliverDoor list={[]} open={false} onToggle={() => undefined} />);
    assert.ok(door.runs.includes('<u>Add</u>'));
    assert.ok(door.read.includes('<u>Open</u>'));
  });

  it('shows the norms as pages without Edit', () => {
    const norms = both(
      <NormsForm
        file={{
          name: 'LAB.md',
          path: '.verifold/LAB.md',
          text: '# Norms',
          saved: true,
          revision: 'r1',
          changed_at: null,
          changed_by: null,
          missing: [],
          error: null,
        }}
        now={now}
        onSave={() => Promise.resolve({ told: null, noPost: null })}
        onStale={() => Promise.resolve()}
      />,
    );

    assert.ok(norms.runs.includes('>Edit</button>'));
    assert.equal(norms.read.includes('>Edit</button>'), false);
    assert.ok(norms.read.includes('Norms'));
  });
});
