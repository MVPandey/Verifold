import type { AgentView, LabView, Need, RerunLine, Wait } from '../api/types.ts';
import { counted, leftLine, memberLine, members, ownName } from './agents.ts';
import { ago, dayClock, duration, minutesBetween } from './format.ts';
import { LIMIT_NAMES, halted } from './limits.ts';
import { minutesLeft } from './time.ts';

/** The statuses in their order: who needs the person comes first. */
export const NEEDS: readonly Need[] = [
  'approval',
  'answer',
  'working',
  'waiting',
  'idle',
  'stopped',
  'left',
];

/** The words for each status. */
export const NEED_WORDS: Readonly<Record<Need, string>> = {
  approval: 'Needs your approval',
  answer: 'Needs your answer',
  working: 'Working',
  waiting: 'Waiting on others',
  idle: 'Idle',
  stopped: 'Stopped',
  left: 'Left',
};

/** The ID of the seat's list of what waits for the person. The top bar's count goes to it. */
export const WAITS_ID = 'waits';

/** What an on-call member's row says in place of what wakes it. */
export const ON_CALL = 'On call. An ask or a call that names it wakes it.';

/** Return the heading of a group of `count` agents or asks with one status, such as "Working (6)". */
export function needHeading(need: Need, count: number): string {
  return `${NEED_WORDS[need]} (${count})`;
}

/** The top bar's line about turns, and whether its dot is live. */
export interface TurnLine {
  readonly text: string;
  readonly live: boolean;
}

/**
 * Return how many members are in a turn, such as "3 of 7 agents in a turn", or "No agent in a turn, 7 in the
 * lab". A member that left does not count, and an invited agent counts from its first post. A turn in which the
 * harness waits for the person's answer still runs, so its agent counts as in a turn.
 */
export function turnLine(agents: readonly AgentView[]): TurnLine {
  const all = counted(agents);
  // In a lab that is open to read, the page knows nothing that the agents do now.
  if (all.some((view) => view.activity.state === 'unknown')) {
    return {
      text: `${all.length} ${all.length === 1 ? 'agent' : 'agents'}, no live activity`,
      live: false,
    };
  }
  const busy = all.filter((view) => view.in_turn).length;
  const text =
    busy > 0
      ? `${busy} of ${all.length} ${all.length === 1 ? 'agent' : 'agents'} in a turn`
      : `No agent in a turn, ${all.length} in the lab`;
  return { text, live: busy > 0 };
}

/** The most independent reruns of one post that get a check. The server's `MAX_RERUNS` is the same number. */
export const MAX_RERUNS = 2;

/** What a wanted rerun's line says about who can take it now, when no agent has taken it. */
function takers(line: RerunLine, seats: number): string {
  if (line.open_to === 'none') return 'No agent of this lab can take it.';
  if (line.open_to === 'reviewer') return 'An agent in a reviewer seat can take it.';
  return seats === 0
    ? 'Any agent but the author can take it.'
    : 'Any agent but the author can take it, because no agent in a reviewer seat can.';
}

/**
 * Return the leases that stand on a wanted rerun at `now`, such as "Ada until 14:22", or `null` when none does.
 * A lease ends at its time without a new read of the lab, so the app leaves out a lease whose time has passed.
 */
export function heldUntil(line: RerunLine, agents: readonly AgentView[], now: Date): string | null {
  const held = line.held_by.filter((lease) => new Date(lease.until).getTime() > now.getTime());
  if (held.length === 0) return null;
  return held
    .map((lease) => `${ownName(agents, lease.agent)} until ${dayClock(lease.until, now)}`)
    .join(' and ');
}

/**
 * Return the line of the reruns that are wanted for one post or in one thread, such as "A rerun is wanted, asked
 * 12 min ago. No agent has taken it. An agent in a reviewer seat can take it.", or `null` when none is wanted.
 * Nothing ends a wanted rerun but its check, so the line says how long the oldest has waited and who can take it.
 * A taker holds the rerun for a while, and no other agent can take it then, so the line says who and until when.
 */
export function wantedLine(
  wanted: readonly RerunLine[],
  lab: Pick<LabView, 'agents' | 'reviewer_seats'>,
  now: Date,
): string | null {
  const [first, ...more] = wanted;
  if (first === undefined) return null;
  const minutes = minutesBetween(first.asked_at, now);
  const asked = minutes > 0 ? `asked ${duration(minutes)} ago` : 'asked just now';
  if (more.length === 0) {
    const names = first.taken_by.map((id) => ownName(lab.agents, id)).join(', ');
    const held = heldUntil(first, lab.agents, now);
    const taken = names
      ? `Taken by ${names}.${held ? ` Held by ${held}.` : ''}`
      : `No agent has taken it. ${takers(first, lab.reviewer_seats)}`;
    return `A rerun is wanted, ${asked}. ${taken}`;
  }
  const taken = wanted.filter((line) => line.taken_by.length > 0).length;
  const held = wanted.filter((line) => heldUntil(line, lab.agents, now) !== null).length;
  const stuck = wanted.filter((line) => line.open_to === 'none' && line.taken_by.length === 0);
  const count = `${wanted.length} reruns are wanted, the first ${asked}.`;
  const took = taken > 0 ? `Agents have taken ${taken} of them.` : 'No agent has taken one.';
  const holds = held > 0 ? ` Agents hold ${held} of them now.` : '';
  return stuck.length > 0
    ? `${count} ${took}${holds} No agent of this lab can take ${stuck.length} of them.`
    : `${count} ${took}${holds}`;
}

/** Return the top bar's count of what waits for the person, or `null` when nothing waits. */
export function waitsLine(count: number): string | null {
  if (count === 0) return null;
  return count === 1 ? '1 thing waits for you' : `${count} things wait for you`;
}

/** The members with one status, under their heading. */
export interface NeedGroup {
  readonly need: Need;
  readonly heading: string;
  readonly rows: readonly AgentView[];
}

/** Return the lab's members in groups by status, in the order of who needs the person. An empty group is left out. */
export function needGroups(agents: readonly AgentView[]): readonly NeedGroup[] {
  const all = members(agents);
  return NEEDS.map((need) => {
    const rows = all.filter((view) => view.need === need);
    return { need, heading: needHeading(need, rows.length), rows };
  }).filter((group) => group.rows.length > 0);
}

/**
 * Return the line of a member's row that says what the member does now and, with `title`, the thread where it
 * works. A member that waits for the person says for how long. An on-call member in no turn says what wakes it.
 */
export function whereLine(view: AgentView, lab: LabView, now: Date, title: string | null): string {
  const resting = halted(lab) || lab.state === 'closed';
  const wait = lab.waits.find((one) => one.agent === view.agent.id && one.kind === view.need);
  let text: string;
  if (view.left) text = leftLine(view.left).text;
  else if (wait) {
    const minutes = minutesBetween(wait.since, now);
    text = `Waits for your ${wait.kind}${minutes > 0 ? `, ${duration(minutes)}` : ''}`;
  } else if (view.on_call && view.activity.state === 'idle' && !resting)
    return works(ON_CALL, title);
  else text = memberLine(view, resting, now).text;
  return works(`${text.replace(/\.$/, '')}.`, view.left ? null : title);
}

function works(line: string, title: string | null): string {
  return title ? `${line} Works in “${title}”.` : line;
}

/** One row of the seat's list of what waits for the person. */
export interface WaitRow {
  readonly wait: Wait;
  /** The agent's own name. */
  readonly name: string;
  /** How long it has waited, such as "12 min". */
  readonly waited: string;
}

/** The waits of one kind, under their heading, with the word on each row's button. */
export interface WaitGroup {
  readonly kind: Wait['kind'];
  readonly heading: string;
  readonly word: 'Decide' | 'Answer';
  readonly rows: readonly WaitRow[];
}

/** Return what waits for the person: the approvals and then the answers, each in the server's order. */
export function waitGroups(lab: LabView, now: Date): readonly WaitGroup[] {
  return (['approval', 'answer'] as const)
    .map((kind) => {
      const rows = lab.waits
        .filter((wait) => wait.kind === kind)
        .map((wait) => ({
          wait,
          name: ownName(lab.agents, wait.agent),
          waited: duration(minutesBetween(wait.since, now)),
        }));
      const word = kind === 'approval' ? ('Decide' as const) : ('Answer' as const);
      return { kind, heading: needHeading(kind, rows.length), word, rows };
    })
    .filter((group) => group.rows.length > 0);
}

/** The band above the wall of a lab where no agent is in a turn. */
export interface Quiet {
  readonly title: string;
  readonly text: string;
  /** How many things wait for the person. */
  readonly waits: number;
  /** How many members have an alarm set. */
  readonly alarms: number;
  /** When the next alarm rings, or what starts a turn without one. */
  readonly next: string;
  /** The time that the lab has left. */
  readonly left: string;
}

/**
 * Return the band of a quiet lab, or `null` while an agent is in a turn, or while no member is in the lab.
 *
 * In a lab that is out of time or that its agents call done, no alarm rings, so the band says what the person can
 * do and names no time of an alarm.
 */
export function quietBand(lab: LabView, now: Date): Quiet | null {
  const here = counted(lab.agents);
  if (here.length === 0 || lab.agents.some((view) => view.in_turn)) return null;
  const ended = here
    .map((view) => view.turn_ended_at)
    .filter((at) => at !== null)
    .sort((first, second) => new Date(second).getTime() - new Date(first).getTime())[0];
  const minutes = ended ? minutesBetween(ended, now) : 0;
  const since =
    minutes > 0
      ? `No agent has been in a turn for ${duration(minutes)}.`
      : 'No agent is in a turn.';
  const alarms = here.map((view) => view.alarm).filter((alarm) => alarm !== null);
  const counts = { waits: lab.waits.length, alarms: alarms.length };
  if (lab.open_to_read) {
    const last = ended
      ? `The last turn in the record ended ${ago(ended, now)}.`
      : 'The record holds no turn.';
    return {
      title: 'The lab is open to read',
      text: `${last} The record keeps no live activity, and nothing here starts a turn.`,
      ...counts,
      next: 'No alarm rings from here',
      left: lab.ends_at === null ? 'No limit' : duration(minutesLeft(lab, now)),
    };
  }
  if (lab.out_of_time) {
    return {
      title: 'The lab is out of time',
      text: `${since} No agent starts a turn until you give the lab more time.`,
      ...counts,
      next:
        alarms.length > 0 ? 'No alarm rings while the lab is out of time' : 'No turn starts now',
      left: 'None',
    };
  }
  if (lab.limit) {
    return {
      title: `The lab reached its ${LIMIT_NAMES[lab.limit]}`,
      text: `${since} No agent starts a turn until you raise it.`,
      ...counts,
      next: alarms.length > 0 ? 'No alarm rings at a limit' : 'No turn starts now',
      left: lab.ends_at === null ? 'No limit' : duration(minutesLeft(lab, now)),
    };
  }
  const left = lab.ends_at === null ? 'No limit' : duration(minutesLeft(lab, now));
  if (lab.state === 'closed') {
    return {
      title: 'The lab is quiet',
      text: `${since} The agents say that the lab is done. Your post to the lab opens it again.`,
      ...counts,
      next: alarms.length > 0 ? 'No alarm rings while the lab is done' : 'No alarm is set',
      left,
    };
  }
  const timed = alarms
    .filter((alarm) => !alarm.quiet)
    .map((alarm) => alarm.rings_at)
    .filter((at) => at !== null)
    .sort((first, second) => new Date(first).getTime() - new Date(second).getTime())[0];
  const quiet = alarms
    .filter((alarm) => alarm.quiet)
    .map((alarm) => Math.round(alarm.minutes))
    .sort((first, second) => first - second)[0];
  const after = quiet === undefined ? null : `after ${duration(quiet)} with no new post`;
  const at = timed ? `at ${dayClock(timed, now)}` : null;
  return {
    title: 'The lab is quiet',
    text: `${since} An agent starts a turn when a post is for it, or when its alarm rings.`,
    ...counts,
    // An alarm for a quiet board has no time of day, so the band cannot say which of the two kinds rings first.
    next:
      at && after
        ? `One rings ${at}. One rings ${after}.`
        : at || after
          ? `The next rings ${at ?? after}`
          : 'Only a post starts a turn now',
    left,
  };
}

/** Return how many reviewer seats the lab has and how many of them no agent holds, such as "2 reviewer seats, 1 free." */
export function reviewerLine(lab: LabView): string {
  const seats = lab.reviewer_seats;
  const held = members(lab.agents).filter((view) => view.reviewer && view.left === null).length;
  const follows = lab.reviewer_seats_set === null ? ' The number follows the lab’s size.' : '';
  const count =
    seats === 0
      ? 'No reviewer seats.'
      : `${seats} reviewer ${seats === 1 ? 'seat' : 'seats'}, ${Math.max(0, seats - held)} free.`;
  return `${count}${follows}`;
}
