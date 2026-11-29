import { useEffect } from 'react';
import type { MouseEvent, ReactElement, ReactNode } from 'react';

import type { AgentView, LabView, ThreadSummary } from '../api/types.ts';
import { ago } from '../model/format.ts';
import { unseated } from '../model/home.ts';
import {
  THREAD_WORDS,
  count,
  entriesOf,
  findingsOf,
  lineSentence,
  postedIn,
  testsOf,
  threadState,
  wantedMark,
  withoutSeats,
} from '../model/line.ts';
import type { Entry } from '../model/line.ts';
import { href, parseRoute, place } from '../model/route.ts';
import type { HomeRoute } from '../model/route.ts';
import { markSeen, readSeen } from '../model/seen.ts';
import { betweenLine, isSide } from '../model/side.ts';
import { wantedLine } from '../model/status.ts';
import { questionThread } from '../model/turns.ts';
import { WORK_WORDS, reasonOf, stateOf } from '../model/work.ts';
import type { Line, WorkFacts } from '../model/work.ts';
import { OpenedForYou } from './Coordinator.tsx';
import { browserStore } from './hooks.ts';
import type { PageProps, ThreadRead } from './hooks.ts';
import { Cross, WorkList } from './LabPage.tsx';
import { New } from './parts.tsx';
import { Asker, FaceButton } from './Plan.tsx';
import { Turns } from './Thread.tsx';
import { BadgeChip } from './Votes.tsx';
import { State } from './Work.tsx';

/** The most agents that an entry names. A count of the others follows them, such as "+2". */
const MOST_NAMES = 3;

/**
 * A line of work, opened in the middle of the page: its state and its name with the count of its threads, the
 * sentence that the app counts, and for a dropped line the words of the reading that dropped it. Under them, the list
 * of its threads, and beside the list the thread that is open. On a narrow screen the open thread takes the whole
 * middle, over the list. When the address named a thread that the lab does not have, the list starts with the notice.
 */
export function LineView(props: {
  readonly facts: WorkFacts;
  readonly now: Date;
  readonly line: Line;
  /** The thread that is open beside the list, or `null`. */
  readonly open: string | null;
  /** The notice for a thread that the lab does not have, or `null`. */
  readonly missing?: string | null;
  /** The open thread. */
  readonly children?: ReactNode;
}): ReactElement {
  const { facts, now, line, open } = props;
  const state = stateOf(line, facts, now);
  const reason = state === 'dropped' ? reasonOf(line) : null;
  const entries = entriesOf(line, facts, now, readSeen(browserStore, facts.lab.opened_at));
  return (
    <div className={`l-page${open ? ' l-open' : ''}`}>
      <header className={`l-head w-${state}`}>
        <State word={WORK_WORDS[state]} />
        <h2 className="l-name">{line.name}</h2>
        <span className="l-count">{count(line.threads.length, 'thread')}</span>
        <p className="l-sentence">{lineSentence(line, facts, now)}</p>
        {reason ? (
          <p className="l-reason">
            <Asker agents={facts.lab.agents} id={reason.author} />
            <span>
              dropped it {ago(reason.at, now)}: {reason.words}
            </span>
          </p>
        ) : null}
      </header>
      <div className="l-split">
        <div className="l-list-pane">
          {props.missing ? (
            <p className="h-missing" role="alert">
              {props.missing}
            </p>
          ) : null}
          {entries.length === 0 ? (
            <p className="l-none">No thread yet.</p>
          ) : (
            <ol className="l-list" aria-label={`Threads of ${line.name}`}>
              {entries.map((entry) => (
                <EntryRow
                  key={entry.summary.thread.id}
                  entry={entry}
                  line={line}
                  agents={facts.lab.agents}
                  open={entry.summary.thread.id === open}
                />
              ))}
            </ol>
          )}
        </div>
        {props.children}
      </div>
    </div>
  );
}

/**
 * One thread of the list: the agents on it now, each with the age of its newest post there, the thread's title, which
 * opens it, and its state with the count of its findings and how many of them held. Two marks follow, as on the lab
 * page's card: that a rerun is wanted, and "New" while the thread has a post that the person has not seen and is not
 * open. An entry with nobody on it starts with its title. A press on an agent opens its profile.
 */
function EntryRow(props: {
  readonly entry: Entry;
  readonly line: Line;
  readonly agents: readonly AgentView[];
  readonly open: boolean;
}): ReactElement {
  const { entry } = props;
  const { thread } = entry.summary;
  const names = entry.on.slice(0, MOST_NAMES);
  const more = entry.on.length - names.length;
  const wanted = wantedMark(entry.wanted);
  return (
    <li className={`l-entry d${String(entry.depth)} w-${entry.state}${props.open ? ' on' : ''}`}>
      {names.length > 0 ? (
        <p className="l-who">
          {names.map((face) => (
            <span key={face.view.agent.id} className="l-agent">
              <Asker agents={props.agents} id={face.view.agent.id} live={face.live} />
              <span className="l-age">{face.age}</span>
            </span>
          ))}
          {more > 0 ? <span className="l-more">+{more}</span> : null}
        </p>
      ) : null}
      <a
        className="l-title"
        href={href(place(props.line.key, thread.id))}
        aria-current={props.open ? 'true' : undefined}
      >
        {thread.title}
      </a>
      <p className="l-facts">
        <State word={THREAD_WORDS[entry.state]} />
        <span>{count(entry.findings, 'finding')}</span>
        {entry.confirmed > 0 ? (
          <span className="l-held">
            <i aria-hidden="true" />
            {entry.confirmed} confirmed
          </span>
        ) : null}
        {wanted ? <span className="f-st fs-ask">{wanted}</span> : null}
        {entry.fresh && !props.open ? <New /> : null}
      </p>
    </li>
  );
}

/**
 * The facts of the lab page's card of a thread that its entry in the list does not show, for the open thread's head:
 * its Breakthrough badge, who opened it for the person, who a side thread is between, the reruns that are wanted in
 * it, its pieces of work with who is on each, and the threads that it builds on and that build on it. Each is the lab
 * page's own part, and each shows only when the thread has it.
 */
function CardFacts(props: {
  readonly summary: ThreadSummary;
  readonly lab: LabView;
  readonly threads: readonly ThreadSummary[];
  readonly agents: readonly AgentView[];
  readonly now: Date;
}): ReactElement {
  const { summary, lab, agents, now } = props;
  const { id, for_person: forPerson } = summary.thread;
  const breakthrough = lab.breakthrough_threads.includes(id);
  const wanted = wantedLine(
    lab.reruns_wanted.filter((rerun) => rerun.thread === id),
    { agents, reviewer_seats: lab.reviewer_seats },
    now,
  );
  return (
    <>
      {breakthrough || forPerson ? (
        <p className="l-marks">
          {breakthrough ? <BadgeChip badge="breakthrough" /> : null}
          <OpenedForYou summary={summary} agents={agents} />
        </p>
      ) : null}
      {isSide(summary) ? <p className="l-between">{betweenLine(summary.members, agents)}</p> : null}
      {wanted ? <p className="o-wanted">{wanted}</p> : null}
      <WorkList tasks={summary.tasks} open agents={agents} now={now} />
      <Cross
        label="Builds on"
        links={summary.builds_on_threads}
        threads={props.threads}
        agents={agents}
      />
      <Cross
        label="Built on by"
        links={summary.built_on_by_threads}
        threads={props.threads}
        agents={agents}
      />
    </>
  );
}

/** Faces alone, for the agents whose checks a thread's head names. */
function Faces(props: {
  readonly ids: readonly string[];
  readonly agents: readonly AgentView[];
}): ReactElement {
  return (
    <span className="l-faces">
      {props.ids.map((id) => {
        const view = props.agents.find((one) => one.agent.id === id);
        return view ? (
          <span key={id} title={view.agent.name}>
            <FaceButton view={view} size={20} />
          </span>
        ) : null;
      })}
    </span>
  );
}

/**
 * Return a handler for presses on the links of a part that the lab page also shows, such as a thread or a profile.
 * A link to a thread or a post on the lab page opens it on this page instead, in the line `line` when that line holds
 * it, or else in the first line that holds it.
 */
export function stayOnPage(line: string | undefined): (event: MouseEvent<HTMLElement>) => void {
  return (event) => {
    const link = event.target instanceof Element ? event.target.closest('a') : null;
    const to = parseRoute(link?.getAttribute('href') ?? '');
    if (to.page !== 'thread') return;
    event.preventDefault();
    window.location.hash = href(place(line, to.id, to.post ?? undefined));
  };
}

/**
 * An open thread: its head, then its posts as the lab page shows them, in the forum's order. The head has the line's
 * name, the thread's title, its state with the counts of its entry in the list, the agents whose checks of its
 * findings held or failed, every agent that posted in it, the facts of the lab page's card, and "Close", which leads
 * back to the list. The person writes in the thread with the box at the foot of the page. The posts that the person
 * has not seen carry their own mark among the posts.
 *
 * A link between posts of the thread stays on this page. The thread is marked as seen once it loads, and the post
 * that the page opened on scrolls into view.
 */
export function ThreadPane(
  props: PageProps & {
    readonly read: ThreadRead;
    readonly id: string;
    /** The line whose list the thread stands beside, or `null` for a thread by itself. */
    readonly line: Line | null;
    /** Whether the thread is one of the lab's lines of work, so that its head shows its state. */
    readonly work: boolean;
    /** The post to scroll to, or `null`. */
    readonly post: string | null;
  },
): ReactElement {
  const { api, data, now, read, id, line, post } = props;
  const { lab } = data;
  const view = read.view?.thread.id === id ? read.view : null;
  const summary: ThreadSummary | null = data.threads.find((one) => one.thread.id === id) ?? null;
  const state = props.work && summary ? threadState(summary, data, now) : null;
  const agents = unseated(lab.agents);
  const last = view?.posts.at(-1)?.seq;
  useEffect(() => {
    if (last !== undefined) markSeen(browserStore, lab.opened_at, id, last);
  }, [id, last, lab.opened_at]);
  const ready = view !== null;
  useEffect(() => {
    if (!ready || post === null) return;
    const target = document.getElementById(post);
    // A post inside a closed fold is not on the screen until the fold opens.
    for (
      let fold = target?.closest('details');
      fold;
      fold = fold.parentElement?.closest('details')
    ) {
      fold.open = true;
    }
    target?.scrollIntoView({ block: 'center' });
  }, [id, post, ready]);
  const back: HomeRoute = place(line?.key);
  const tests = view ? testsOf(view) : null;
  return (
    <section
      className="l-thread"
      aria-label={view?.thread.title ?? summary?.thread.title ?? 'A thread'}
      // The thread's own links lead to its posts on the lab page. Here they open the post in this pane.
      onClick={stayOnPage(line?.key)}
    >
      <div className="l-thread-head">
        <p className="l-kicker">
          <span>{line?.name}</span>
          <a className="linkbtn h-link" href={href(back)}>
            Close
          </a>
        </p>
        <h2 className="l-thread-title">{view?.thread.title ?? summary?.thread.title}</h2>
        {state && summary ? (
          <p className={`l-facts w-${state}`}>
            <State word={THREAD_WORDS[state]} />
            <span>{count(findingsOf(summary), 'finding')}</span>
            {summary.checked > 0 ? (
              <span className="l-held">
                <i aria-hidden="true" />
                {summary.checked} confirmed
                {tests && tests.confirmedBy.length > 0 ? (
                  <>
                    {' '}
                    by <Faces ids={tests.confirmedBy} agents={agents} />
                  </>
                ) : null}
              </span>
            ) : null}
            {tests && tests.failed > 0 ? (
              <span className="l-failed">
                <i aria-hidden="true" />
                {tests.failed} did not hold, tested by{' '}
                <Faces ids={tests.testedBy} agents={agents} />
              </span>
            ) : null}
          </p>
        ) : null}
        {view ? (
          <p className="l-posted">
            {postedIn(view).map((author) => (
              <Asker key={author} agents={agents} id={author} />
            ))}
          </p>
        ) : null}
        {summary ? (
          <CardFacts summary={summary} lab={lab} threads={data.threads} agents={agents} now={now} />
        ) : null}
      </div>
      {view ? (
        <Turns
          // Each thread has its own choice of whether every message shows.
          key={view.thread.id}
          view={withoutSeats(view)}
          target={post}
          lab={lab.opened_at}
          seen={readSeen(browserStore, lab.opened_at)[id] ?? 0}
          agents={agents}
          needs={data.needs}
          question={questionThread(data.threads)?.thread.id ?? null}
          done={lab.state !== 'open'}
          state={lab.state}
          reruns={lab.reruns_wanted}
          seats={lab.reviewer_seats}
          now={now}
          onRerun={(postId) => api.rerun(postId).then(() => data.reload())}
          marks={{
            onVote: (postId, direction, reason) =>
              api.vote(postId, direction, reason).then(() => data.reload()),
            onBadge: (change) => api.badge(change).then(() => data.reload()),
          }}
        />
      ) : (
        <p className="f-wait" role="status">
          {read.error ?? 'Loading the thread.'}
        </p>
      )}
    </section>
  );
}
