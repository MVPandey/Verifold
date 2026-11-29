import type {
  AgentView,
  BranchView,
  LabView,
  MapView,
  PostView,
  Retirement,
  ThreadSummary,
} from '../api/types.ts';
import { UNSEEN, authorName, counted, members } from './agents.ts';
import { ago, dayClock, duration, minutesBetween } from './format.ts';
import { ended, uncut } from './home.ts';
import { openToRead } from './readonly.ts';
import { place } from './route.ts';
import type { HomeRoute } from './route.ts';
import { quietBand } from './status.ts';
import { minutesLeft } from './time.ts';
import { questionThread } from './turns.ts';

/** The state of a line of work, as one word on its row. */
export type WorkState = 'needs' | 'dropped' | 'found' | 'working' | 'unfinished' | 'quiet';

/** The word of each state. */
export const WORK_WORDS = {
  needs: 'Needs you',
  dropped: 'Dropped',
  found: 'Found something',
  working: 'Working',
  unfinished: 'Unfinished',
  quiet: 'Quiet',
} as const satisfies Record<WorkState, string>;

/** The name of the row of the threads that belong to no branch. */
export const OTHER_WORK = 'Other work';

/** What "The work" reads from the lab's data. */
export interface WorkFacts {
  readonly lab: LabView;
  readonly threads: readonly ThreadSummary[];
  /** The posts that wait for the person. */
  readonly needs: readonly PostView[];
  readonly map?: MapView | undefined;
}

/** A line of work as the grouping gives it, before a rule gives it a state. */
export interface Line {
  /** The branch's ID, the thread's ID, or `other`. */
  readonly key: string;
  readonly name: string;
  /** Its threads, in the order of their numbers. */
  readonly threads: readonly ThreadSummary[];
  /** The posts that the map puts on the line: the ideas of its branch, and the plans and results that try them. */
  readonly posts: ReadonlySet<string>;
  /** Whether a reading retired the line's branch. */
  readonly retired: boolean;
  /** The reading that retired it, with its author, its time, and its reason, or `null`. */
  readonly retirement: Retirement | null;
  /** Where a press on the row leads: the line opened on the same page, or its thread for a line of one thread. */
  readonly to: HomeRoute;
}

/** Return the number of a thread's ID, such as 12 for `t-12`. */
function threadNumber(summary: ThreadSummary): number {
  return Number(summary.thread.id.slice(2));
}

/**
 * Return the threads of the lab's work, in the order of their numbers: each thread for the whole lab, as the lab
 * page's wall has them. The question's thread, a side thread, the conversation with the coordinator, the desk chat,
 * and a thread of offers for a deliverable are none.
 */
function workThreads(threads: readonly ThreadSummary[]): readonly ThreadSummary[] {
  const question = questionThread(threads);
  return threads
    .filter(
      (summary) =>
        summary !== question &&
        summary.members.length === 0 &&
        summary.thread.conversation !== true &&
        summary.thread.desk !== true &&
        !summary.thread.deliverable,
    )
    .sort((first, second) => threadNumber(first) - threadNumber(second));
}

/**
 * Return the lab's lines of work. This is the grouping, and the rules of the state words do not depend on it.
 *
 * A line of work is one of the lab's branches. A thread belongs to a branch when it holds an idea of the branch, or a
 * plan or a result that tries one. A thread can belong to more than one branch. The branches in force come in the
 * order in which the readings named them, then one line for the threads that belong to no branch, then the retired
 * branches. A lab without a branch has one line for each thread of its work.
 */
export function linesOf(
  threads: readonly ThreadSummary[],
  map: MapView | undefined,
): readonly Line[] {
  const work = workThreads(threads);
  const branches = map?.branches ?? [];
  if (branches.length === 0) return work.map(threadLine);
  const lines = branches.map((branch) => branchLine(branch, work));
  const placed = new Set(lines.flatMap((line) => line.threads.map((summary) => summary.thread.id)));
  const rest = work.filter((summary) => !placed.has(summary.thread.id));
  const other: readonly Line[] =
    rest.length > 0
      ? [
          {
            key: 'other',
            name: OTHER_WORK,
            threads: rest,
            posts: new Set(),
            retired: false,
            retirement: null,
            to: place('other'),
          },
        ]
      : [];
  return [
    ...lines.filter((line) => !line.retired),
    ...other,
    ...lines.filter((line) => line.retired),
  ];
}

/** Return the line of one thread: a row of a lab without a branch, and each thread for the rules of its state. */
export function threadLine(summary: ThreadSummary): Line {
  return {
    key: summary.thread.id,
    name: summary.thread.title,
    threads: [summary],
    posts: new Set(),
    retired: false,
    retirement: null,
    to: place(undefined, summary.thread.id),
  };
}

function branchLine(branch: BranchView, work: readonly ThreadSummary[]): Line {
  const ideas = branch.idea_list ?? [];
  const tries = ideas.flatMap((idea) => idea.tries ?? []);
  const held = new Set([...ideas.map((idea) => idea.thread), ...tries.map((item) => item.thread)]);
  return {
    key: branch.id,
    name: branch.title,
    threads: work.filter((summary) => held.has(summary.thread.id)),
    posts: new Set([...ideas.map((idea) => idea.id), ...tries.map((item) => item.post)]),
    retired: branch.retired === true,
    retirement: branch.retirement ?? null,
    to: place(branch.id),
  };
}

/** The minutes after an agent's last turn ended in which the agent still counts as on its line. */
const RECENT = 30;

/**
 * Return the team of a line: each agent that works in one of its threads now, by the server's rule. That is an agent
 * whose latest plan or result is there, or that opened the thread and has worked nowhere since.
 */
function teamOf(line: Line, agents: readonly AgentView[]): readonly AgentView[] {
  const ids = new Set(line.threads.flatMap((summary) => summary.team));
  return members(agents).filter((view) => ids.has(view.agent.id));
}

/**
 * Return whether the page sees no agent at work: the lab ended, or it is open to read, so its record shows no live
 * activity. A line then holds the team that the record leaves on it.
 */
function still(lab: LabView): boolean {
  return ended(lab) || openToRead(lab) !== null;
}

/** Return whether an agent of a line's team is on the line now: it is in a turn, or its last turn ended lately. */
function onItNow(view: AgentView, now: Date): boolean {
  return (
    view.in_turn ||
    (view.turn_ended_at !== null && minutesBetween(view.turn_ended_at, now) < RECENT)
  );
}

/**
 * Return whether something that waits for the person belongs to a line: it is in one of the line's threads, or it
 * replies to or builds on a post that the map puts on the line.
 */
function waitsOn(line: Line, needs: readonly PostView[]): boolean {
  const threads = new Set(line.threads.map((summary) => summary.thread.id));
  return needs.some(
    ({ post }) =>
      threads.has(post.thread) ||
      (post.reply_to !== null && line.posts.has(post.reply_to)) ||
      post.builds_on.some((id) => line.posts.has(id)),
  );
}

/**
 * Return the state of a line. The rules are tested in this order, and the first that holds wins.
 *
 * 1. Needs you: something that waits for the person belongs to the line.
 * 2. Dropped: a reading retired the line's branch.
 * 3. Found something: a result in one of the line's threads holds under another agent's check, and no check of it
 *    failed and no objection to it stands. A result with a failed check is disputed.
 * 4. Working: an agent of the line's team is in a turn, or its last turn ended less than 30 minutes ago. In a lab
 *    that ended, and in a lab that is open to read, this is Unfinished: an agent's latest plan or result is still on
 *    the line. The record of a lab that is open to read shows nobody at work.
 * 5. Quiet: none of these.
 */
export function stateOf(line: Line, facts: WorkFacts, now: Date): WorkState {
  if (waitsOn(line, facts.needs)) return 'needs';
  if (line.retired) return 'dropped';
  if (line.threads.some((summary) => summary.checked > 0)) return 'found';
  const team = teamOf(line, facts.lab.agents);
  if (still(facts.lab)) return team.length > 0 ? 'unfinished' : 'quiet';
  return team.some((view) => onItNow(view, now)) ? 'working' : 'quiet';
}

/** An agent on a line, and whether it is in a turn: its face then has the green dot. */
export interface OnLine {
  readonly view: AgentView;
  readonly live: boolean;
}

/**
 * Return the agents on a line now, by the rule of Working. In a lab that ended, nobody is in a turn, so they are the
 * line's team as the lab left it, and no face has the dot. In a lab that is open to read, they are the team that the
 * record leaves on the line, also without the dot.
 */
export function onLine(line: Line, lab: LabView, now: Date): readonly OnLine[] {
  const team = teamOf(line, lab.agents);
  if (still(lab)) return team.map((view) => ({ view, live: false }));
  return team.filter((view) => onItNow(view, now)).map((view) => ({ view, live: view.in_turn }));
}

/** Who posted last on a line, and when: the row reads "Finch, 6 min ago". */
export interface LastPost {
  readonly author: string;
  readonly name: string;
  /** Such as "6 min ago". */
  readonly ago: string;
}

/** Return who posted last on a line and when, or `null` for a line without a post. */
export function lastPost(line: Line, agents: readonly AgentView[], now: Date): LastPost | null {
  const newest = line.threads.reduce<ThreadSummary | null>(
    (found, summary) =>
      found === null || Date.parse(summary.last_at) > Date.parse(found.last_at) ? summary : found,
    null,
  );
  if (!newest?.latest) return null;
  const { author } = newest.latest;
  return { author, name: authorName(agents, author), ago: ago(newest.last_at, now) };
}

/** Why a line was dropped: the retiring reading's own words, with its author and its time. */
export interface Reason {
  readonly author: string;
  readonly words: string;
  readonly at: string;
}

/**
 * Return the words of the reading that retired a line's branch: its line of why, or else its headline, with its author
 * and its time. The map gives them with the branch. The board's mark at the end of words that it cut is for agents, so
 * the words end in "…" there.
 */
export function reasonOf(line: Line): Reason | null {
  const reading = line.retirement;
  if (!reading) return null;
  return { author: reading.author, words: uncut(reading.text), at: reading.at };
}

/** One row of "The work". */
export interface WorkRow {
  readonly line: Line;
  readonly state: WorkState;
  readonly on: readonly OnLine[];
  /** Who posted last and when. */
  readonly last: LastPost | null;
  /** For a dropped line: why, in the words of the reading that dropped it. */
  readonly reason: Reason | null;
}

/** What "The work" shows. */
export interface TheWork {
  /**
   * The rows in the order of the lines: each line that is neither Dropped nor Quiet, then the dropped lines, then a
   * Quiet line when it is the only one. A state that changes moves a row only into or out of these groups.
   */
  readonly rows: readonly WorkRow[];
  /** Two or more Quiet lines, which fold into one row. Empty otherwise. */
  readonly quiet: readonly WorkRow[];
  /** In the lab's first half hour: when it began and how many of its agents have started. */
  readonly early: string | null;
  /** While no agent works in a lab that runs: for how long, when the next alarm rings, and the time left. */
  readonly idle: string | null;
}

/** Return the rows of "The work". */
export function theWork(facts: WorkFacts, now: Date): TheWork {
  const rows = linesOf(facts.threads, facts.map).map((line): WorkRow => {
    const state = stateOf(line, facts, now);
    return {
      line,
      state,
      on: onLine(line, facts.lab, now),
      last: lastPost(line, facts.lab.agents, now),
      reason: state === 'dropped' ? reasonOf(line) : null,
    };
  });
  const quiet = rows.filter((row) => row.state === 'quiet');
  const folds = quiet.length > 1;
  return {
    rows: [
      ...rows.filter((row) => row.state !== 'quiet' && row.state !== 'dropped'),
      ...rows.filter((row) => row.state === 'dropped'),
      ...(folds ? [] : quiet),
    ],
    quiet: folds ? quiet : [],
    early: earlyLine(facts.lab, now),
    idle: idleLine(facts.lab, now),
  };
}

/**
 * Return the line under the list while no agent works, with the facts of the lab page's band of a quiet lab: for how
 * long no agent has worked, when the next alarm rings, and how much time the lab has left, as "No agent has worked in
 * the last 40 min. The next alarm rings at 15:30. The lab has 9 h 50 min left." `null` while an agent is in a turn, in
 * a lab without an agent, and in a lab that ended, whose end the top already states.
 *
 * In a lab that is open to read, the line says that no live activity shows, and when the record's last turn ended, as
 * "No live activity shows here. The last turn in the record ended 210 h ago."
 *
 * An alarm for a quiet board has no time of day, so with both kinds the line names both and not which rings first.
 */
export function idleLine(lab: LabView, now: Date): string | null {
  const here = counted(lab.agents);
  if (ended(lab) || here.length === 0) return null;
  if (openToRead(lab) !== null) return unseenLine(here, now);
  if (quietBand(lab, now) === null) return null;
  const byTime = (first: string, second: string): number => Date.parse(first) - Date.parse(second);
  const last = here
    .flatMap((view) => (view.turn_ended_at ? [view.turn_ended_at] : []))
    .sort(byTime)
    .at(-1);
  const minutes = last ? minutesBetween(last, now) : 0;
  const alarms = here.flatMap((view) => (view.alarm ? [view.alarm] : []));
  const timed = alarms
    .flatMap((alarm) => (!alarm.quiet && alarm.rings_at ? [alarm.rings_at] : []))
    .sort(byTime)[0];
  const quiet = alarms
    .flatMap((alarm) => (alarm.quiet ? [Math.round(alarm.minutes)] : []))
    .sort((first, second) => first - second)[0];
  const after = quiet === undefined ? null : `after ${duration(quiet)} with no new post`;
  const at = timed ? `at ${dayClock(timed, now)}` : null;
  return [
    minutes > 0 ? `No agent has worked in the last ${duration(minutes)}.` : 'No agent is working.',
    at && after
      ? `The next alarm rings ${at}, or ${after}.`
      : at
        ? `The next alarm rings ${at}.`
        : after
          ? `An alarm rings ${after}.`
          : 'No agent has an alarm.',
    lab.ends_at === null ? null : `The lab has ${duration(minutesLeft(lab, now))} left.`,
  ]
    .filter((part) => part !== null)
    .join(' ');
}

/**
 * Return the line under the list of a lab that is open to read: that no live activity shows, and when the last turn in
 * the record ended, while a turn ended.
 */
function unseenLine(agents: readonly AgentView[], now: Date): string {
  const last = agents
    .flatMap((view) => (view.turn_ended_at ? [view.turn_ended_at] : []))
    .sort((first, second) => Date.parse(first) - Date.parse(second))
    .at(-1);
  return last ? `${UNSEEN} The last turn in the record ended ${ago(last, now)}.` : UNSEEN;
}

/**
 * Return the words of the row of the Quiet lines: their names, and that nobody is on them. In a lab that is open to
 * read, the record shows no live activity, so the row says that in place of who is on them.
 */
export function quietWords(
  rows: readonly WorkRow[],
  lab: LabView,
): {
  readonly names: string;
  readonly nobody: string;
} {
  return {
    names: rows.map((row) => row.line.name).join(' · '),
    nobody:
      openToRead(lab) !== null
        ? 'no live activity shows here'
        : rows.length === 2
          ? 'nobody on either now'
          : 'nobody on them now',
  };
}

/** The lab's first minutes, in which the line under the list says how many agents have started. */
const EARLY = 30;

/**
 * Return the line under the list in the lab's first half hour, as "The lab began 6 min ago. 11 of 12 agents have
 * started.", or `null` later. An agent has started when a turn of it started or it posted. The desk starts only when
 * the person writes to it, so it is not counted.
 */
export function earlyLine(lab: LabView, now: Date): string | null {
  if (ended(lab) || minutesBetween(lab.opened_at, now) >= EARLY) return null;
  const agents = counted(lab.agents).filter((view) => view.desk !== true);
  const started = agents.filter((view) => view.turns_started > 0 || view.posts > 0).length;
  const total = agents.length;
  return `The lab began ${ago(lab.opened_at, now)}. ${started} of ${total} ${total === 1 ? 'agent' : 'agents'} ${started === 1 ? 'has' : 'have'} started.`;
}
