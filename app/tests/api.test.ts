import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  ApiError,
  NO_BUDGET,
  NO_CANDIDATES,
  NO_DESK,
  NO_MAP,
  createApi,
} from '../src/api/client.ts';
import { parseChange } from '../src/api/events.ts';
import { takeToken } from '../src/api/token.ts';

interface Call {
  readonly input: string;
  readonly init: RequestInit;
}

function serverThatAnswers(
  status: number,
  body: string,
): { calls: Call[]; fetcher: (input: string, init: RequestInit) => Promise<Response> } {
  const calls: Call[] = [];
  return {
    calls,
    fetcher: (input, init) => {
      calls.push({ input, init });
      return Promise.resolve(new Response(body, { status }));
    },
  };
}

describe('the API client', () => {
  it('sends the token and JSON, and returns the parsed answer', async () => {
    const server = serverThatAnswers(200, '{"folder": "~/code/sort-bench"}');
    const api = createApi('secret', server.fetcher);

    await api.setTime(30);
    const setup = await api.setup();

    assert.equal(setup.folder, '~/code/sort-bench');
    const [time, read] = server.calls;
    assert.equal(time?.input, '/api/time');
    assert.equal(time?.init.method, 'POST');
    assert.equal(time?.init.body, '{"minutes":30}');
    assert.deepEqual(time?.init.headers, {
      Authorization: 'Bearer secret',
      'Content-Type': 'application/json',
    });
    assert.equal(read?.init.method, 'GET');
  });

  it('names the headline number, and states its milestones or takes them back', async () => {
    const server = serverThatAnswers(200, '{}');
    const api = createApi('secret', server.fetcher);

    await api.nameHeadline('Account value');
    await api.setMilestones({ values: ['1000', '10000'], unit: 'USD' });
    await api.setMilestones(null);

    assert.deepEqual(
      server.calls.map((call) => [call.input, call.init.body]),
      [
        ['/api/headline', '{"label":"Account value"}'],
        ['/api/headline/milestones', '{"milestones":{"values":["1000","10000"],"unit":"USD"}}'],
        ['/api/headline/milestones', '{"milestones":null}'],
      ],
    );
  });

  it('reads the norms and saves one file by its name', async () => {
    const server = serverThatAnswers(200, '{"files": [], "told": "p-4"}');
    const api = createApi('secret', server.fetcher);

    await api.norms();
    const saved = await api.saveNorms('LAB.md', '# Norms', 'r1');

    assert.equal(saved.told, 'p-4');
    assert.deepEqual(
      server.calls.map((call) => [call.input, call.init.method, call.init.body]),
      [
        ['/api/norms', 'GET', undefined],
        ['/api/norms', 'POST', '{"name":"LAB.md","text":"# Norms","revision":"r1"}'],
      ],
    );
  });

  it('asks for an invitation with a name, or with none', async () => {
    const server = serverThatAnswers(200, '{"agent": "agent-3", "name": "Reader", "text": "URL"}');
    const api = createApi('secret', server.fetcher);

    const invitation = await api.invite({
      name: 'Reader',
      role: 'reads',
      family: 'openai',
      on_call: true,
    });
    await api.invite();
    await api.inviteAgain('agent-3');

    assert.deepEqual(invitation, { agent: 'agent-3', name: 'Reader', text: 'URL' });
    assert.deepEqual(
      server.calls.map((call) => [call.input, call.init.body]),
      [
        ['/api/invitations', '{"name":"Reader","role":"reads","family":"openai","on_call":true}'],
        ['/api/invitations', '{}'],
        ['/api/invitations/agent-3', '{}'],
      ],
    );
  });

  it("changes an agent's seat, and asks the harnesses what they offer", async () => {
    const server = serverThatAnswers(200, '{"agents": []}');
    const api = createApi('secret', server.fetcher);

    await api.changeSeat('agent 2', { on_call: true });
    await api.changeSeat('agent-1', { coordinator: false });
    await api.askOffers();
    await api.setCoordinatorSeat(false);
    await api.changeSeat('agent-1', { reviewer: true });
    await api.changeProfile('agent 2', {
      reset_name: true,
      reset_about: true,
      reset_picture: true,
    });
    await api.changeProfile('agent-1', { role: '' });
    await api.setReviewerSeats(3);
    await api.setReviewerSeats(null);

    assert.deepEqual(
      server.calls.map((call) => [call.input, call.init.body]),
      [
        ['/api/agents/agent%202/seat', '{"on_call":true}'],
        ['/api/agents/agent-1/seat', '{"coordinator":false}'],
        ['/api/offers', '{}'],
        ['/api/coordinator', '{"open":false}'],
        ['/api/agents/agent-1/seat', '{"reviewer":true}'],
        [
          '/api/agents/agent%202/profile',
          '{"reset_name":true,"reset_about":true,"reset_picture":true}',
        ],
        ['/api/agents/agent-1/profile', '{"role":""}'],
        ['/api/reviewers', '{"seats":3}'],
        ['/api/reviewers', '{"seats":null}'],
      ],
    );
  });

  it('confirms and ends an allowance, pauses every action, answers an action, and changes an acting seat', async () => {
    const server = serverThatAnswers(200, '{"agents": []}');
    const api = createApi('secret', server.fetcher);

    await api.startAllowance('a-1');
    await api.endAllowance('a-1');
    await api.pauseActions(true);
    await api.decideAction('p-12', false);
    await api.decideAction('p-12', true, ' Only this once. ');
    await api.decideAction('p-12', false, '\n');
    await api.decideAction('p-12', null, 'Yes, if the spread holds.');
    await api.changeSeat('agent-1', { acting: true, mode: 'plan' });

    assert.deepEqual(
      server.calls.map((call) => [call.input, call.init.body]),
      [
        ['/api/allowances/a-1/start', '{}'],
        ['/api/allowances/a-1/end', '{}'],
        ['/api/actions/pause', '{"paused":true}'],
        ['/api/actions/p-12/decision', '{"yes":false}'],
        ['/api/actions/p-12/decision', '{"yes":true,"words":"Only this once."}'],
        // Blank words are none. Words alone send no press, so the server keeps a no.
        ['/api/actions/p-12/decision', '{"yes":false}'],
        ['/api/actions/p-12/decision', '{"words":"Yes, if the spread holds."}'],
        ['/api/agents/agent-1/seat', '{"acting":true,"mode":"plan"}'],
      ],
    );
  });

  it('removes an agent with a DELETE, starts one again, and reads a lab from before agents could leave or stop', async () => {
    const lab = '{"agents": [{"agent": {"id": "agent-1"}}]}';
    const server = serverThatAnswers(200, lab);
    const api = createApi('secret', server.fetcher);

    await api.removeAgent('agent 2');
    const read = await api.lab();
    await api.startAgain('agent 2');

    const [removal, , start] = server.calls;
    assert.equal(start?.input, '/api/agents/agent%202/start');
    assert.equal(start?.init.method, 'POST');
    assert.equal(read.agents[0]?.stopped, false);
    assert.equal(removal?.input, '/api/agents/agent%202');
    assert.equal(removal?.init.method, 'DELETE');
    assert.equal(removal?.init.body, undefined);
    assert.equal(read.agents[0]?.left, null);
    assert.equal(read.close_among, 1);
    // A lab from before identity and statuses reads as one where no agent chose anything and nothing waits.
    const [old] = read.agents;
    assert.deepEqual(
      [old?.seat, old?.about, old?.picture, old?.given_role, old?.given_by, old?.reviewer],
      ['', '', null, '', null, false],
    );
    assert.deepEqual([old?.need, old?.flag, old?.edits], ['idle', '', []]);
    assert.deepEqual([old?.in_turn, old?.about_by, old?.chosen_name], [false, null, '']);
    // A server from before the notes of a seat sends none.
    assert.deepEqual([old?.notes, old?.notes_at], ['', null]);
    // A server from before it says of no agent which post of the person reached it.
    assert.equal(old?.heard, null);
    assert.deepEqual(old?.outcomes, { built_on: [], held: [], refuted: [], open_asks: [] });
    assert.deepEqual(
      [read.waits, read.thread_needs, read.reviewer_seats, read.reviewer_seats_set],
      [[], {}, 0, null],
    );
  });

  it('asks the server to open the agents’ folder, or the folder of one agent', async () => {
    const server = serverThatAnswers(200, '{"path": "/p/.verifold/agents", "opened": false}');
    const api = createApi('secret', server.fetcher);

    const folder = await api.openFolder();
    await api.openFolder('agent-3');

    assert.deepEqual(folder, { path: '/p/.verifold/agents', opened: false });
    assert.deepEqual(
      server.calls.map((call) => [call.input, call.init.method, call.init.body]),
      [
        ['/api/folder', 'POST', '{}'],
        ['/api/folder', 'POST', '{"agent":"agent-3"}'],
      ],
    );
  });

  it('reads the candidates, and none from a server from before the candidates route', async () => {
    const none = createApi(
      'secret',
      serverThatAnswers(200, '{"standing": [], "gone": [], "closes_on": null}').fetcher,
    );
    const before = createApi('secret', serverThatAnswers(404, '{"detail": "Not Found"}').fetcher);
    const broken = createApi('secret', serverThatAnswers(500, 'Internal Server Error').fetcher);

    assert.deepEqual(await none.candidates(), NO_CANDIDATES);
    assert.deepEqual(await before.candidates(), NO_CANDIDATES);
    await assert.rejects(broken.candidates(), ApiError);
  });

  it('reads the map, and an empty one from a server from before the map', async () => {
    const shown = createApi(
      'secret',
      serverThatAnswers(
        200,
        '{"branches": [{"id": "b-1", "title": "Rates", "added_by": "p-2"}], "sealed": 0, "left_out": 0}',
      ).fetcher,
    );
    const before = createApi('secret', serverThatAnswers(404, '{"detail": "Not Found"}').fetcher);
    const broken = createApi('secret', serverThatAnswers(500, 'Internal Server Error').fetcher);

    assert.deepEqual((await shown.map()).branches[0]?.title, 'Rates');
    assert.deepEqual(await before.map(), NO_MAP);
    await assert.rejects(broken.map(), ApiError);
  });

  it('reads a lab and a desk from a server from before budgets, disk limits, and the desk', async () => {
    const lab = '{"agents": [], "settings": {"version": 1}}';
    const read = await createApi('secret', serverThatAnswers(200, lab).fetcher).lab();
    const before = createApi('secret', serverThatAnswers(404, '{"detail": "Not Found"}').fetcher);
    const broken = createApi('secret', serverThatAnswers(500, 'Internal Server Error').fetcher);

    // The panel of the lab's time reads these, and the page must still load.
    assert.deepEqual([read.budget, read.limit, read.disk], [NO_BUDGET, null, null]);
    assert.deepEqual(read.settings.disk, { limit_gb: 0 });
    assert.deepEqual(await before.desk(), NO_DESK);
    await assert.rejects(broken.desk(), ApiError);
  });

  it('reads the settings from a server from before the disk limit, so the settings page loads', async () => {
    const file = (path: string) => ({
      path,
      values: {},
      revision: 'r-1',
      settings: { version: 1 },
      defaults: {},
    });
    const view = JSON.stringify({
      all_projects: file('/all'),
      project: file('/one'),
      lab: { version: 1 },
    });
    const server = serverThatAnswers(200, view);
    const api = createApi('secret', server.fetcher);
    const revisions = { project: 'r-1', all_projects: 'r-1' };
    const change = { level: 'project', key: 'votes.reveal_minutes', value: 5, revisions } as const;

    for (const read of [await api.settings(), await api.changeSetting(change)]) {
      // The page reads each level's disk limit, and a server without one has no disk limit.
      assert.deepEqual(read.all_projects.settings.disk, { limit_gb: 0 });
      assert.deepEqual(read.project.settings.disk, { limit_gb: 0 });
      assert.deepEqual(read.lab?.disk, { limit_gb: 0 });
      assert.equal(read.project.path, '/one');
    }
    const before = await createApi(
      'secret',
      serverThatAnswers(
        200,
        JSON.stringify({ all_projects: file('/all'), project: file('/one'), lab: null }),
      ).fetcher,
    ).settings();
    assert.equal(before.lab, null);
  });

  it('reads the lab’s reading of the question, and none from a server from before the reading route', async () => {
    const server = serverThatAnswers(200, 'null');
    const before = createApi('secret', serverThatAnswers(404, '{"detail": "Not Found"}').fetcher);
    const broken = createApi('secret', serverThatAnswers(500, 'Internal Server Error').fetcher);

    assert.equal(await createApi('secret', server.fetcher).reading(), null);
    assert.deepEqual(
      server.calls.map((call) => call.input),
      ['/api/reading'],
    );
    assert.equal(await before.reading(), null);
    await assert.rejects(broken.reading(), ApiError);
  });

  it('turns a refusal into an error with the server reason', async () => {
    const refusals = [
      [409, '{"detail": "This folder has a lab already."}', 'This folder has a lab already.'],
      [422, '{"detail": [{"msg": "Field required"}]}', 'Field required'],
      [500, 'Internal Server Error', 'The server refused the request (500).'],
    ] as const;
    for (const [status, body, reason] of refusals) {
      const api = createApi('secret', serverThatAnswers(status, body).fetcher);
      await assert.rejects(api.lab(), (error: unknown) => {
        assert.ok(error instanceof ApiError);
        assert.deepEqual([error.status, error.message], [status, reason]);
        return true;
      });
    }
  });

  it('sends a revision of the question, and reads a lab from before revisions as a lab without versions', async () => {
    const server = serverThatAnswers(200, '{"question": "Faster?", "agents": []}');
    const api = createApi('secret', server.fetcher);

    const lab = await api.reviseQuestion('Faster on ARM?', 'x86 only so far.');
    const read = await api.lab();

    assert.equal(server.calls[0]?.input, '/api/question');
    assert.equal(
      server.calls[0]?.init.body,
      '{"question":"Faster on ARM?","note":"x86 only so far."}',
    );
    assert.equal(lab.question, 'Faster?');
    assert.deepEqual(read.versions, []);
  });

  it('reads threads from a server from before side threads as threads without members', async () => {
    const summaries =
      '[{"thread": {"id": "t-1", "title": "A", "opened_by": "agent-1"}, "posts": 2}]';
    const threads = await createApi('secret', serverThatAnswers(200, summaries).fetcher).threads();
    const view = '{"thread": {"id": "t-1", "title": "A", "opened_by": "agent-1"}, "posts": []}';
    const thread = await createApi('secret', serverThatAnswers(200, view).fetcher).thread('t-1');
    const side =
      '{"thread": {"id": "t-2", "title": "B", "opened_by": "agent-1"}, "members": ["agent-1"]}';
    const kept = await createApi('secret', serverThatAnswers(200, side).fetcher).thread('t-2');

    assert.deepEqual([threads[0]?.members, thread.members], [[], []]);
    assert.deepEqual(kept.members, ['agent-1']);
  });

  it('reads threads from a server from before the newest plan and the newest posts by author', async () => {
    const old = '[{"thread": {"id": "t-1", "title": "A", "opened_by": "agent-1"}, "posts": 2}]';
    const now =
      '[{"thread": {"id": "t-1", "title": "A", "opened_by": "agent-1"}, "posts": 2,' +
      ' "last_plan_at": "2026-11-06T14:09:00Z", "newest_post_at": {"agent-2": "2026-11-06T14:12:00Z"}}]';
    const [before] = await createApi('secret', serverThatAnswers(200, old).fetcher).threads();
    const [after] = await createApi('secret', serverThatAnswers(200, now).fetcher).threads();

    assert.deepEqual([before?.last_plan_at, before?.newest_post_at], [null, {}]);
    assert.deepEqual(
      [after?.last_plan_at, after?.newest_post_at],
      ['2026-11-06T14:09:00Z', { 'agent-2': '2026-11-06T14:12:00Z' }],
    );
  });

  it('escapes thread IDs in the path', async () => {
    const server = serverThatAnswers(200, '{}');
    await createApi('secret', server.fetcher).thread('t-1/../../x');
    assert.equal(server.calls[0]?.input, '/api/threads/t-1%2F..%2F..%2Fx');
  });
});

describe('the token', () => {
  it('comes from the link once, and from the tab after that', () => {
    const items = new Map<string, string>();
    const store = {
      getItem: (key: string) => items.get(key) ?? null,
      setItem: (key: string, value: string) => void items.set(key, value),
    };

    assert.equal(takeToken('#/', store), null);
    assert.equal(takeToken('#token=abc', store), 'abc');
    assert.equal(takeToken('#/needs', store), 'abc');
  });
});

describe('the event stream', () => {
  it('reads the change in each event, and ignores anything else', () => {
    assert.deepEqual(parseChange('{"seq": 4, "activity": 2}'), { seq: 4, activity: 2 });
    assert.deepEqual(['', 'nope', '{"seq": "4", "activity": 2}', '[]', 7].map(parseChange), [
      null,
      null,
      null,
      null,
      null,
    ]);
  });
});

describe('an unreachable server', () => {
  it('gives an error that says verifold cannot be reached', async () => {
    const api = createApi('secret', () => Promise.reject(new TypeError('Failed to fetch')));
    await assert.rejects(api.lab(), (error: unknown) => {
      assert.ok(error instanceof ApiError);
      assert.deepEqual(
        [error.status, error.message],
        [0, "Can't reach verifold. Check that it is still running."],
      );
      return true;
    });
  });
});
