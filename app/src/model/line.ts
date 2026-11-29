import { PERSON } from '../api/types.ts';
import type { Obstacle, PostView, ThreadSummary, ThreadView } from '../api/types.ts';
import { UNSEEN } from './agents.ts';
import { ago, duration, minutesBetween } from './format.ts';
import { ended } from './home.ts';
import type { HomeRoute } from './route.ts';
import { hasNew } from './seen.ts';
import type { Seen } from './seen.ts';
import { openToRead } from './readonly.ts';
import { memberNames } from './side.ts';
import { WORK_WORDS, onLine, stateOf, threadLine } from './work.ts';
import type { Line, OnLine, WorkFacts, WorkState } from './work.ts';

/**
 * The state of a thread, as one word on its entry: the states of a line and Dead end. A thread is never Dropped, because
 * a reading retires a branch and not a thread.
 */
export type ThreadState = WorkState | 'dead';

/** The word of each state of a thread. */
export const THREAD_WORDS = {
  ...WORK_WORDS,
  dead: 'Dead end',
} as const satisfies Record<ThreadState, string>;

/** Return a count with its noun, as "1 finding" or "51 findings". */
export function count(size: number, noun: string): string {
  return `${size} ${size === 1 ? noun : `${noun}s`}`;
}

/**
 * Return how many findings a thread holds: its results, without the ones whose authors conceded an objection. The
 * thread's summary counts each other result once, as checked, disputed, or not checked.
 */
export function findingsOf(summary: ThreadSummary): number {
  return summary.checked + summary.disputed + summary.not_checked;
}

/**
 * Return whether a thread ended in a dead end: its newest post of the kinds plan, result, and ruled out is a ruled-out
 * lead. The lab's obstacles hold each ruled-out lead of a thread for the whole lab, but not one that withdraws its
 * author's own call, task, close, round, or version of the dashboard. A lead that its author conceded is left out.
 */
export function deadEnd(summary: ThreadSummary, obstacles: readonly Obstacle[]): boolean {
  const ruled = obstacles
    .filter((item) => item.post.thread === summary.thread.id && item.standing !== 'conceded')
    .map((item) => Date.parse(item.at));
  if (ruled.length === 0) return false;
  const work = [summary.last_result_at, summary.last_plan_at]
    .filter((time) => time !== null)
    .map((time) => Date.parse(time));
  return Math.max(...ruled) > Math.max(Number.NEGATIVE_INFINITY, ...work);
}

/**
 * Return the state of a thread. The rules are tested in this order, and the first that holds wins.
 *
 * 1. Needs you: something that waits for the person is in the thread.
 * 2. Dead end: its newest post of the kinds plan, result, and ruled out is a ruled-out lead.
 * 3. Found something, Working, Unfinished, and Quiet, by the rules of a line, for the thread as a line of its own.
 */
export function threadState(summary: ThreadSummary, facts: WorkFacts, now: Date): ThreadState {
  const state = stateOf(threadLine(summary), facts, now);
  if (state === 'needs') return state;
  return deadEnd(summary, facts.lab.obstacles) ? 'dead' : state;
}

/** An agent on a thread now, with how old its own newest post in the thread is. */
export interface OnThread extends OnLine {
  /** "6 min ago", "no post for 3 h", or "no post yet". */
  readonly age: string;
}

/** One thread in the list of an opened line. */
export interface Entry {
  readonly summary: ThreadSummary;
  /** How far it stands in: 0, or up to `MOST_DEPTH` under the thread that it builds on. */
  readonly depth: number;
  readonly state: ThreadState;
  /** The agents on the thread now, by the rule of a line's faces. */
  readonly on: readonly OnThread[];
  readonly findings: number;
  /** How many of its findings held under another agent's check. */
  readonly confirmed: number;
  /** How many reruns of its posts are wanted. */
  readonly wanted: number;
  /** Whether it has a post that the person has not seen. */
  readonly fresh: boolean;
}

/** Return the small mark of the reruns that are wanted in a thread, in the lab page's words, or `null` for none. */
export function wantedMark(count: number): string | null {
  if (count === 0) return null;
  return count === 1 ? 'A rerun is wanted' : `${String(count)} reruns are wanted`;
}

/** The deepest step that a thread stands in under the threads that it builds on. */
const MOST_DEPTH = 3;

/** Under this age in minutes, an agent's newest post shows its age. From it, the entry says how long none came. */
const HOUR = 60;

/** Return how old an agent's newest post in a thread is, as "6 min ago" or "no post for 3 h", or "no post yet". */
export function postAge(at: string | undefined, now: Date): string {
  if (at === undefined) return 'no post yet';
  const minutes = minutesBetween(at, now);
  return minutes < HOUR ? ago(at, now) : `no post for ${duration(minutes)}`;
}

/**
 * Return the threads of a line in the order of its list. A thread stands one step in, under the thread of the line
 * that it builds on most among the line's older threads, by the threads' links. Every other thread stands at the left.
 * Threads at one level keep the order of their numbers. `seen` is the last post that the person saw in each thread.
 */
export function entriesOf(
  line: Line,
  facts: WorkFacts,
  now: Date,
  seen: Seen = {},
): readonly Entry[] {
  const ids = line.threads.map((summary) => summary.thread.id);
  const parent = new Map(
    line.threads.map((summary, index) => {
      const link = summary.builds_on_threads.find((other) => {
        const at = ids.indexOf(other.thread);
        return at >= 0 && at < index;
      });
      return [summary.thread.id, link?.thread ?? null];
    }),
  );
  const under = (id: string | null, depth: number): readonly Entry[] =>
    line.threads
      .filter((summary) => parent.get(summary.thread.id) === id)
      .flatMap((summary) => [
        {
          summary,
          depth: Math.min(depth, MOST_DEPTH),
          state: threadState(summary, facts, now),
          on: onLine(threadLine(summary), facts.lab, now).map((face) => ({
            ...face,
            age: postAge(summary.newest_post_at[face.view.agent.id], now),
          })),
          findings: findingsOf(summary),
          confirmed: summary.checked,
          wanted: facts.lab.reruns_wanted.filter((rerun) => rerun.thread === summary.thread.id)
            .length,
          fresh: hasNew(summary, seen),
        },
        ...under(summary.thread.id, depth + 1),
      ]);
  return under(null, 0);
}

/**
 * Return what the findings of a line come to, in one or two sentences, counted over its threads. A finding is a
 * result that its author did not concede. One held when a check of it from someone other than its author holds and
 * no check of it failed and no objection to it stands. The threads' summaries count the other findings as disputed,
 * a failed check and a standing objection alike, so the sentence counts no finding that did not hold. While a finding
 * is disputed, it says only how many held.
 *
 * A check that holds can be the person's, and the summaries do not say whose checks they count, so the sentence does
 * not say who tested the findings that held.
 */
export function findingsSentence(threads: readonly ThreadSummary[]): string {
  const sum = (field: (summary: ThreadSummary) => number): number =>
    threads.reduce((total, summary) => total + field(summary), 0);
  const [findings, held, disputed] = [
    sum(findingsOf),
    sum((summary) => summary.checked),
    sum((summary) => summary.disputed),
  ];
  if (findings === 0) return 'Nothing found yet.';
  const all = count(findings, 'finding');
  const tested = `when ${held === 1 ? 'it was' : 'they were'} tested`;
  if (disputed > 0) return held > 0 ? `${all} so far. ${held} held ${tested}.` : `${all} so far.`;
  if (held === 0) {
    return `${all} so far. No other agent has tested ${findings === 1 ? 'it' : 'one'} yet.`;
  }
  return `${held} of this line’s ${all} held ${tested}.`;
}

/**
 * Return the sentence under an opened line's name: what its findings come to, how many of its threads ended in a dead
 * end, and who is on it now, or that nobody is and when its last post came. In a lab that ended, nobody is on it. In a
 * lab that is open to read, the record shows no live activity, so the sentence says that in place of who is on it.
 */
export function lineSentence(line: Line, facts: WorkFacts, now: Date): string {
  const dead = line.threads.filter((summary) => deadEnd(summary, facts.lab.obstacles)).length;
  const unseen = openToRead(facts.lab) !== null;
  const on = ended(facts.lab) || unseen ? [] : onLine(line, facts.lab, now);
  const newest = line.threads
    .filter((summary) => summary.latest)
    .map((summary) => summary.last_at)
    .reduce<string | null>(
      (found, time) => (found === null || Date.parse(time) > Date.parse(found) ? time : found),
      null,
    );
  const last = newest ? ` The last post was ${ago(newest, now)}.` : '';
  const who =
    on.length > 0
      ? `${memberNames(
          on.map((face) => face.view.agent.id),
          facts.lab.agents,
        )} ${on.length === 1 ? 'is' : 'are'} on it now.`
      : `${unseen ? UNSEEN : 'Nobody is on it now.'}${last}`;
  return [
    findingsSentence(line.threads),
    dead > 0 ? `${count(dead, 'thread')} ended in a dead end.` : null,
    who,
  ]
    .filter((part) => part !== null)
    .join(' ');
}

/** Who tested the findings of an opened thread, from the thread's own posts. */
export interface Tests {
  /** The agents whose checks hold on the findings that held. */
  readonly confirmedBy: readonly string[];
  /** How many findings a check of another agent failed, and the agents whose checks of them failed. */
  readonly failed: number;
  readonly testedBy: readonly string[];
}

/** Return the outcome of a check, or `null` for a post of another kind. */
function outcome(item: PostView): 'holds' | 'fails' | null {
  return item.post.kind === 'check' ? item.post.outcome : null;
}

/**
 * Return who tested the findings of a thread. A finding held when it stands as checked or held up. It did not hold
 * when a check of it failed. A check or a finding that its author conceded counts for nothing. A check in another
 * thread is not among the thread's posts, so its author is missing here.
 */
export function testsOf(view: ThreadView): Tests {
  const standing = view.posts.filter((item) => item.standing !== 'conceded');
  const results = standing.filter((item) => item.post.kind === 'result');
  const checks = (result: PostView, found: 'holds' | 'fails'): readonly PostView[] =>
    standing.filter((item) => item.post.reply_to === result.post.id && outcome(item) === found);
  const authors = (items: readonly PostView[]): readonly string[] => [
    ...new Set(items.map((item) => item.post.author)),
  ];
  const held = results.filter((item) => item.standing === 'checked' || item.standing === 'held_up');
  const failed = results.filter((item) => checks(item, 'fails').length > 0);
  return {
    confirmedBy: authors(held.flatMap((item) => checks(item, 'holds'))),
    failed: failed.length,
    testedBy: authors(failed.flatMap((item) => checks(item, 'fails'))),
  };
}

/** Return the agents that posted in a thread, each once, in the order of their first posts. */
export function postedIn(view: ThreadView): readonly string[] {
  return [
    ...new Set(view.posts.map((item) => item.post.author).filter((author) => author !== PERSON)),
  ];
}

/**
 * Return a thread whose posts carry no seat's label. A post keeps the label of the seat that wrote it, and the label
 * names the seat's harness and model, which this page never shows beside an agent's name.
 */
export function withoutSeats(view: ThreadView): ThreadView {
  return {
    ...view,
    posts: view.posts.map((item) => (item.by ? { ...item, by: { ...item.by, seat: '' } } : item)),
  };
}

/** What the middle of the first screen shows. */
export type Middle =
  | { readonly kind: 'first' }
  /** A line of work, with the thread that is open beside its list, or `null`. */
  | {
      readonly kind: 'line';
      readonly line: Line;
      readonly thread: string | null;
      readonly post: string | null;
    }
  /**
   * A thread by itself: a line of one thread, or a thread that no line holds. `work` says whether it is a thread of
   * the lab's work, which a line holds.
   */
  | {
      readonly kind: 'thread';
      readonly thread: string;
      readonly post: string | null;
      readonly work: boolean;
    };

const FIRST: Middle = { kind: 'first' };

/** Return whether a line is one thread by itself, as each line of a lab without a branch is. */
function alone(line: Line): boolean {
  return line.threads.length === 1 && line.threads[0]?.thread.id === line.key;
}

/**
 * Return what the middle shows for a place on the first screen.
 *
 * A thread opens in the line that the place names when that line holds it, or else in the first line that holds it.
 * A line of one thread, and a thread that no line holds, open as the thread by itself. A place that names a line or a
 * thread that the lab does not have opens the first screen.
 */
export function middleOf(
  route: HomeRoute,
  lines: readonly Line[],
  threads: readonly ThreadSummary[],
): Middle {
  const post = route.post ?? null;
  const named = lines.find((line) => line.key === route.line);
  const id = route.thread ?? (named && alone(named) ? named.key : null);
  if (id === null) return named ? { kind: 'line', line: named, thread: null, post: null } : FIRST;
  const holds = (line: Line): boolean => line.threads.some((summary) => summary.thread.id === id);
  const list = (line: Line): boolean => !alone(line) && holds(line);
  const holder = named && list(named) ? named : lines.find(list);
  if (holder) return { kind: 'line', line: holder, thread: id, post };
  if (threads.some((summary) => summary.thread.id === id)) {
    return { kind: 'thread', thread: id, post, work: lines.some(holds) };
  }
  return named && !alone(named) ? { kind: 'line', line: named, thread: null, post: null } : FIRST;
}

/**
 * Return the notice for a place that names a thread that the lab does not have, as "This lab has no thread t-99.", or
 * `null`. A line's key that is a thread's ID names that thread. The page then shows the first screen, or the line that
 * the place names, under the notice.
 */
export function missingThread(route: HomeRoute, threads: readonly ThreadSummary[]): string | null {
  const id = route.thread ?? (route.line?.startsWith('t-') ? route.line : undefined);
  if (id === undefined || threads.some((summary) => summary.thread.id === id)) return null;
  return `This lab has no thread ${id}.`;
}
