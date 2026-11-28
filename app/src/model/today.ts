import { PERSON } from '../api/types.ts';
import type { Changes, LabView, ResultCheck, ThreadChanges } from '../api/types.ts';
import { dayClock } from './format.ts';
import { ended } from './home.ts';
import { count } from './line.ts';
import { place } from './route.ts';
import type { HomeRoute } from './route.ts';
import { reasonOf, theWork } from './work.ts';
import type { Line, Reason, WorkFacts } from './work.ts';

/** The most lines that "Today" shows before "and N more". */
export const MOST_LINES = 3;

/** A part of a sentence: plain words, or words that lead to a place on the page. */
export type Piece = string | { readonly text: string; readonly to: HomeRoute };

/** One line of "Today": what changed on one line of work in the period. */
export interface TodayLine {
  readonly line: Line;
  /**
   * The counted words that follow the line's name and a colon, or nothing when the only change is that a reading
   * dropped the line.
   */
  readonly said: readonly Piece[];
  /** The reading that dropped the line in the period, with its author and its own words, or `null`. */
  readonly dropped: Reason | null;
}

/** What "Today" shows. */
export interface Today {
  /** The lines of work that changed in the period, in the order of the rows of "The work". */
  readonly lines: readonly TodayLine[];
  /** The line under the section: from when the lines are counted. `null` from an older server. */
  readonly from: string | null;
}

/** What changed on a line of work in the period, summed over its threads. */
interface Counts {
  readonly results: number;
  readonly confirmed: number;
  readonly failed: number;
  readonly confirmedPosts: readonly ResultCheck[];
  readonly failedPosts: readonly ResultCheck[];
}

/**
 * Return "Today": one line for each line of work that changed in the lab's last 24 hours, or since the lab began when
 * it is younger. A line of work changed when one of its threads is in the server's changes, or when a reading dropped
 * it in the period. The lines keep the order of the rows of "The work", so the app ranks nothing.
 */
export function todayOf(facts: WorkFacts, now: Date): Today {
  const { changes } = facts.lab;
  if (!changes) return { lines: [], from: null };
  const start = Date.parse(changes.start);
  const work = theWork(facts, now);
  const lines = [...work.rows, ...work.quiet].flatMap(({ line }): readonly TodayLine[] => {
    const said = sentenceOf(line, countsOf(line, changes.threads));
    const dropped =
      line.retirement && Date.parse(line.retirement.at) >= start
        ? reasonOf(line, facts.lab.agents)
        : null;
    return said.length > 0 || dropped ? [{ line, said, dropped }] : [];
  });
  return { lines, from: periodLine(facts.lab, changes, now) };
}

/**
 * Return the line under "Today": the lines are counted since the lab began, or over the 24 hours up to the lab's
 * newest post. That post can be older than now, so the line names the start and not "the last 24 hours".
 */
export function periodLine(lab: LabView, changes: Changes, now: Date): string {
  if (Date.parse(changes.start) <= Date.parse(lab.opened_at)) return 'Counted since the lab began.';
  const since = dayClock(changes.start, now);
  return ended(lab)
    ? `Counted over the lab’s last 24 hours, since ${since}.`
    : `Counted over the 24 hours since ${since}.`;
}

/** Return the changes of a line's threads, summed. A thread that is on two lines counts on both. */
function countsOf(line: Line, threads: readonly ThreadChanges[]): Counts {
  const ids = new Set(line.threads.map((summary) => summary.thread.id));
  const mine = threads.filter((changed) => ids.has(changed.thread));
  const sum = (field: (changed: ThreadChanges) => number): number =>
    mine.reduce((total, changed) => total + field(changed), 0);
  return {
    results: sum((changed) => changed.results),
    confirmed: sum((changed) => changed.confirmed),
    failed: sum((changed) => changed.failed),
    confirmedPosts: mine.flatMap((changed) => changed.confirmed_posts),
    failedPosts: mine.flatMap((changed) => changed.failed_posts),
  };
}

/**
 * Return the counted words of a line of work, which follow the line's name and a colon, or nothing when no finding of
 * it was posted or tested in the period.
 *
 * - "Sports scores: 3 findings held when other agents tested them."
 * - "Crypto prices: 1 finding did not hold when another agent tested it."
 * - "Polls and public data: 3 findings held and 1 did not hold when other agents tested them."
 * - "Interest rates: 5 findings were posted." This shows only while no finding of the line was tested.
 *
 * The words of what held or did not hold lead to the newest test that decides it. Who tested comes from the tests that
 * the server names, at most three for each thread. When it does not name all of them, the words do not say who.
 */
function sentenceOf(line: Line, counts: Counts): readonly Piece[] {
  const { confirmed: held, failed } = counts;
  const tested = held + failed;
  if (tested === 0) {
    const posted = counts.results;
    return posted > 0
      ? [`${count(posted, 'finding')} ${posted === 1 ? 'was' : 'were'} posted.`]
      : [];
  }
  const heldWords: Piece = {
    text: `${count(held, 'finding')} held`,
    to: deciding(line, counts.confirmedPosts),
  };
  const failedWords = (words: string): Piece => ({
    text: words,
    to: deciding(line, counts.failedPosts),
  });
  const what =
    failed === 0
      ? [heldWords]
      : held === 0
        ? [failedWords(`${count(failed, 'finding')} did not hold`)]
        : [heldWords, ' and ', failedWords(`${String(failed)} did not hold`)];
  const who = testers([...counts.confirmedPosts, ...counts.failedPosts], tested);
  return [...what, ` ${whenTested(tested, who)}.`];
}

/**
 * Return who made the tests that decide some findings, as "another agent", "other agents", "you", or "you and other
 * agents", or `null` when the server names fewer tests than findings. A test is the person's own when the person
 * posted the check.
 */
function testers(posts: readonly ResultCheck[], findings: number): string | null {
  if (posts.length < findings) return null;
  const you = posts.some((item) => item.check.author === PERSON);
  const agents = new Set(
    posts.map((item) => item.check.author).filter((author) => author !== PERSON),
  ).size;
  const others = agents === 0 ? null : agents === 1 ? 'another agent' : 'other agents';
  if (!you) return others;
  return others ? `you and ${others}` : 'you';
}

/** Return when some findings were tested, as "when another agent tested it" or "when they were tested". */
function whenTested(findings: number, who: string | null): string {
  if (who) return `when ${who} tested ${findings === 1 ? 'it' : 'them'}`;
  return `when ${findings === 1 ? 'it was' : 'they were'} tested`;
}

/** Return the place of the newest test among some, in its thread on the line, or the line without a test. */
function deciding(line: Line, posts: readonly ResultCheck[]): HomeRoute {
  const newest = posts.reduce<ResultCheck | null>(
    (found, item) =>
      found === null || Date.parse(item.check.at) >= Date.parse(found.check.at) ? item : found,
    null,
  );
  return newest ? place(line.to.line, newest.check.thread, newest.check.id) : line.to;
}
