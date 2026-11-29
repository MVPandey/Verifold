import { PERSON } from '../api/types.ts';
import type {
  AgentView,
  AllowanceView,
  CandidatesView,
  CandidateView,
  Deliverable,
  DeliverableOffer,
  DeskAction,
  DeskView,
  HeadlineView,
  LabView,
  MeasureView,
  Missed,
  Post,
  PostView,
  ProposalLine,
  ThreadSummary,
} from '../api/types.ts';
import { counted } from './agents.ts';
import { allowanceHeading, amount } from './allowances.ts';
import { names, rerunMark, shownValue } from './dashboard.ts';
import type { Mark } from './dashboard.ts';
import { actionsOn } from './desk.ts';
import {
  ago,
  dayClock,
  duration,
  grouped,
  minutesBetween,
  placesOf,
  readable,
  rounded,
} from './format.ts';
import { LIMIT_NAMES, halted } from './limits.ts';
import { orderNeeds } from './needs.ts';
import { harnessRequest } from './posts.ts';
import { openToRead } from './readonly.ts';
import { doneLine } from './turns.ts';

/**
 * The kinds of what waits for the person on the first screen: an agent's own ask, a request of an agent's harness,
 * the coordinator's request for a move, and an action that waits.
 */
export type NeedKind = 'ask' | 'harness' | 'request' | 'action';

/** One thing that waits for the person, as "Needs you" shows it. */
export interface NeedItem {
  readonly item: PostView;
  readonly kind: NeedKind;
  /** When it stops waiting, or `null` for one that waits until the person answers. */
  readonly ends: string | null;
  /** Its one line: the first sentence of an agent's ask, or Verifold's own words for every other kind. */
  readonly line: string;
}

/** An answer that the person gave on the first screen. Its line stays until the person leaves the page. */
export interface Answered {
  readonly post: string;
  /** The asker's name. */
  readonly name: string;
  /** The choice that the person pressed, or the first line of the person's words. */
  readonly text: string;
}

/** Return the kind of a post that waits for the person, or `null` for a post of another kind. */
export function needKind(post: Post): NeedKind | null {
  if (post.kind === 'action') return 'action';
  if (post.kind === 'request') return 'request';
  if (post.kind !== 'ask') return null;
  return harnessRequest(post) === null ? 'ask' : 'harness';
}

function endOf(post: Post): string | null {
  if (post.kind === 'action') return post.offer_ends;
  return post.kind === 'ask' ? (post.ends_at ?? null) : null;
}

/**
 * Return what waits for the person in the order of "Needs you": the soonest end first, then the ones without an
 * end. Among those, a request that pauses an agent comes first, then the order in which they came.
 *
 * The line of a harness's request, of a request for a move, and of an action is Verifold's own words from the lab's
 * waits, so no text of a harness stands on the row.
 */
export function needItems(needs: readonly PostView[], lab: LabView): readonly NeedItem[] {
  const words = new Map(lab.waits.map((wait) => [wait.post, wait.what]));
  const items = orderNeeds(needs, lab).flatMap((item): readonly NeedItem[] => {
    const kind = needKind(item.post);
    if (kind === null) return [];
    const text = kind === 'ask' ? item.post.text : (words.get(item.post.id) ?? item.post.text);
    return [{ item, kind, ends: endOf(item.post), line: firstSentence(text) }];
  });
  const at = (ends: string | null): number =>
    ends === null ? Number.POSITIVE_INFINITY : new Date(ends).getTime();
  return [...items].sort((first, second) => {
    const [one, two] = [at(first.ends), at(second.ends)];
    return one === two ? 0 : one < two ? -1 : 1;
  });
}

/**
 * Something else that waits for the person, which is no post among the asks to the person: a draft of an allowance
 * that waits for the person's confirmation, an agent's offer for a deliverable that waits for the person's decision,
 * or a Breakthrough badge that an agent proposed and that waits for the person's second. None of them has an end.
 */
export type Held =
  | (HeldFacts & { readonly kind: 'draft'; readonly view: AllowanceView })
  | (HeldFacts & {
      readonly kind: 'offer';
      readonly deliverable: Deliverable;
      readonly offer: DeliverableOffer;
    })
  | (HeldFacts & { readonly kind: 'proposal'; readonly proposal: ProposalLine });

/** What every item of `Held` has: its key in the list, who it is from, when it came, and its one line. */
interface HeldFacts {
  readonly key: string;
  /** The agent that drafted, offered, or proposed it, or the person for a draft of the person's own. */
  readonly who: string;
  readonly at: string;
  /** What the item's age says it is, as "offered" in "offered 3 h ago". */
  readonly verb: string;
  /** Its one line, in Verifold's words with the person's or the agent's words after a colon. */
  readonly line: string;
}

/**
 * Return the other things that wait for the person in the order that they came: the drafts of allowances, the offers
 * for a deliverable that the person did not accept yet, and the Breakthrough badges that wait for a second. An offer
 * for a deliverable with an accepted offer waits for nothing: the person has what they wanted.
 */
export function heldItems(lab: LabView): readonly Held[] {
  const drafts = (lab.allowances ?? [])
    .filter((view) => view.state === 'draft')
    .map((view): Held => ({
      kind: 'draft',
      key: `allowance ${view.allowance}`,
      who: view.by,
      at: view.drafted_at,
      verb: 'drafted',
      line: allowanceHeading(view.terms, lab.agents),
      view,
    }));
  const offers = lab.deliverables
    .filter((deliverable) => deliverable.state !== 'accepted')
    .flatMap((deliverable) =>
      deliverable.offers
        .filter((offer) => offer.state === 'waiting')
        .map((offer): Held => ({
          kind: 'offer',
          key: `offer ${offer.post}`,
          who: offer.by,
          at: offer.at,
          verb: 'offered',
          line: `Offers ${filesWord(offer.files.length)} for: ${deliverable.text}`,
          deliverable,
          offer,
        })),
    );
  const proposals = lab.proposals.map((proposal): Held => ({
    kind: 'proposal',
    key: `proposal ${proposal.post}`,
    who: proposal.by,
    at: proposal.at,
    verb: 'proposed',
    line: proposal.reason
      ? `Proposes a Breakthrough badge: ${proposal.reason}`
      : 'Proposes a Breakthrough badge',
    proposal,
  }));
  return [...drafts, ...offers, ...proposals].sort(
    (first, second) => Date.parse(first.at) - Date.parse(second.at),
  );
}

/** Return "a file" or "3 files". */
export function filesWord(count: number): string {
  return count === 1 ? 'a file' : `${String(count)} files`;
}

/** Return when an item of `Held` closes: never, so it waits until the person answers, with its age. */
export function heldClosing(item: Held, now: Date): Closing {
  return {
    text: 'waits until you answer',
    ends: false,
    asked: `${item.verb} ${ago(item.at, now)}`,
  };
}

/**
 * What the first screen says about the lab's answer: the candidate whose first line it shows, how many other
 * candidates stand, and the line about the close. The close names the candidate that it shows. Without a close, it
 * shows the newest candidate.
 */
export interface AnswerLines {
  /** "Candidate answers", or "The lab’s answer" while the lab is closed on a candidate. */
  readonly label: string;
  /** Whether the lab is closed on a candidate, so that the full view shows that candidate alone. */
  readonly answered: boolean;
  readonly shown: CandidateView | null;
  readonly others: number;
  /** The close line of the lab page, or `null` while no agent says that the lab is done. */
  readonly close: string | null;
}

/** Return what the first screen says about the lab's answer, or `null` while no candidate and no close stand. */
export function answerLines(candidates: CandidatesView, lab: LabView): AnswerLines | null {
  const close = doneLine(lab);
  if (candidates.standing.length === 0 && close === null) return null;
  const answered = lab.state === 'closed' && candidates.closes_on !== null;
  const shown = candidates.closes_on ?? candidates.standing.at(-1) ?? null;
  const others = candidates.standing.filter(
    (item) => item.candidate.post.id !== shown?.candidate.post.id,
  ).length;
  return {
    label: answered ? 'The lab’s answer' : 'Candidate answers',
    answered,
    shown,
    others,
    close,
  };
}

/** Return the count of the other candidates, as "2 more candidate answers.", or `null` for none. */
export function othersLine(others: number): string | null {
  if (others === 0) return null;
  return `${String(others)} more ${others === 1 ? 'candidate answer' : 'candidate answers'}.`;
}

/**
 * Return the first sentence of a text: its first line up to the first `.`, `?`, or `!` that a space and a capital
 * letter follow. So "U.S. 30-year" and "7.28%" do not end it.
 */
export function firstSentence(text: string): string {
  const line = text.trim().split('\n')[0]?.trim() ?? '';
  const end = /[.!?](?=\s+[A-Z“"(])/.exec(line);
  return end ? line.slice(0, end.index + 1) : line;
}

/** Return whether an ask holds more than its first sentence: more text or a body. "read it all" shows it. */
export function hasMore(post: Post): boolean {
  return firstSentence(post.text) !== post.text.trim() || post.body.trim() !== '';
}

/** When something that waits for the person closes, in words. */
export interface Closing {
  /** "closes in 13 min", or "waits until you answer". */
  readonly text: string;
  /** Whether it has an end. */
  readonly ends: boolean;
  /** For one without an end, its age, as "asked 2 h ago". */
  readonly asked: string | null;
}

/** Return when something that waits for the person closes. `at` is when it came. */
export function closing(ends: string | null, at: string, now: Date): Closing {
  if (ends === null) return { text: 'waits until you answer', ends: false, asked: asked(at, now) };
  const left = Math.max(0, Math.ceil((new Date(ends).getTime() - now.getTime()) / 60_000));
  return { text: `closes in ${duration(left)}`, ends: true, asked: null };
}

/** Return the age of a question to the person, as "asked 3 h ago". */
export function asked(at: string, now: Date): string {
  return `asked ${ago(at, now)}`;
}

/** Return whether the lab has ended: it is closed, out of time, or at its budget or its disk limit. */
export function ended(lab: LabView): boolean {
  return lab.state === 'closed' || halted(lab);
}

/**
 * Return what follows "The lab has ended." under the number line, or `null` while the lab runs: why it ended, in the
 * product's terms, and how long it ran. Each reason that holds is said, in this order: the agents closed it, it is out
 * of time, it reached its budget or its disk limit.
 *
 * A stop of the person sets the lab's time to end at once, so a lab that the person stopped is out of time too. The
 * lab view does not say who set the end, so the line does not say that the person stopped it. Only a lab that is out
 * of time has an end time, so only its line says how long it ran. Any other says when it began.
 */
export function endedLine(lab: LabView, now: Date): string | null {
  if (!ended(lab)) return null;
  const why = [
    lab.state === 'closed' ? 'The agents closed it.' : null,
    lab.out_of_time ? 'It is out of time.' : null,
    lab.limit ? `It reached its ${LIMIT_NAMES[lab.limit]}.` : null,
  ].filter((part) => part !== null);
  const ran =
    lab.out_of_time && lab.ends_at
      ? `It ran for ${duration(minutesBetween(lab.opened_at, new Date(lab.ends_at)))}.`
      : `It began ${ago(lab.opened_at, now)}.`;
  return [...why, ran].join(' ');
}

/** A control that a lab that ended needs before its agents go on: more time, a higher budget, or a higher disk limit. */
export type NextStep = 'time' | 'budget' | 'disk';

/** The words of the button that opens each control. */
export const NEXT_WORDS = {
  time: 'Give it more time',
  budget: 'Raise the budget',
  disk: 'Raise the disk limit',
} as const satisfies Record<NextStep, string>;

/**
 * Return the controls that a lab that ended needs before its agents go on, or none while it runs. A lab that its
 * agents closed needs none: a message of the person to the lab opens it again, and the box at the foot says so.
 */
export function nextSteps(lab: LabView): readonly NextStep[] {
  const steps: readonly (NextStep | null)[] = [
    lab.out_of_time ? 'time' : null,
    lab.limit === 'tokens' || lab.limit === 'dollars' ? 'budget' : null,
    lab.limit === 'disk' ? 'disk' : null,
  ];
  return steps.filter((step) => step !== null);
}

/**
 * Return the agents that Verifold stopped because their harnesses failed too often, and that have not started since.
 * The person can start each one again. An agent that left is none of them.
 *
 * The view does not say when Verifold stopped an agent: the time of its activity is the server's start after a
 * restart. So "Needs you" says no time for them.
 */
export function stoppedAgents<T extends AgentView>(agents: readonly T[]): readonly T[] {
  return agents.filter((view) => view.stopped && view.left === null);
}

/**
 * Return when the lab's record ends: the time of its newest post, which the newest post of a thread dates, or the lab's
 * opening while it has none. The person's threads are all the lab's threads.
 */
export function recordEnd(lab: LabView, threads: readonly ThreadSummary[]): string {
  return threads.reduce(
    (end, summary) => (Date.parse(summary.last_at) > Date.parse(end) ? summary.last_at : end),
    lab.opened_at,
  );
}

/**
 * Return when the lab ends, for the panel of its time in a lab that is open to read, as "In the record, the lab ends at
 * Nov 7 08:57." The record holds the end, and no server counts down to it, so the line says no time left.
 */
export function readEndLine(lab: LabView, now: Date): string | null {
  if (lab.ends_at === null || lab.out_of_time) return null;
  return `In the record, the lab ends at ${dayClock(lab.ends_at, now)}.`;
}

/**
 * Return the lab's age for the top, as "16 h 7 min in", or "ended". A lab that is open to read runs nowhere from here,
 * so the top says what its record covers instead, as "record from Nov 6 14:00 to Nov 15 08:12".
 */
export function ageLine(lab: LabView, now: Date, threads: readonly ThreadSummary[] = []): string {
  if (openToRead(lab) !== null) {
    return `record from ${dayClock(lab.opened_at, now)} to ${dayClock(recordEnd(lab, threads), now)}`;
  }
  return ended(lab) ? 'ended' : `${duration(minutesBetween(lab.opened_at, now))} in`;
}

/** Which way the headline number moved since its first report. */
export type Way = 'up' | 'down' | 'none';

/** How the headline number moved since its first report, as "down $2.40 since the first report". */
export interface Change {
  readonly text: string;
  readonly way: Way;
}

/**
 * The number line of the top: the newest report of the headline number with its label, its change since the first
 * report, the first report, how old the newest report is, and whether another agent reran it. The first report is the
 * first one under the label in force, which can come after the number began.
 */
export interface NumberLine {
  readonly value: string;
  /** The headline number's label, as "Account value". */
  readonly label: string;
  /** `null` when the two reports have different units, and from an older server. */
  readonly change: Change | null;
  /** "The first report was $400.", or `null` from an older server. */
  readonly start: string | null;
  /** "First milestone $1000.", or `null` while the person stated none or nothing is counted. */
  readonly milestone: string | null;
  readonly checked: string;
  /** Whether another agent reran the newest report, and what the rerun found. */
  readonly rerun: Mark;
}

/** The age under which a report of the headline number reads "checked just now". */
const JUST_NOW = 30;

/**
 * Return the number line, or `null` for a lab with no headline number or no report of it yet. The age is the time
 * that the newest report holds for. While the first report is the newest one, the line says so in place of the age.
 * `agents` names who reran the number.
 */
export function numberLine(
  headline: HeadlineView | null | undefined,
  agents: readonly AgentView[],
  now: Date,
): NumberLine | null {
  if (!headline?.measure) return null;
  const { measure } = headline;
  const first = headline.first ?? null;
  const minutes = minutesBetween(measure.as_of, now);
  // The change shows no more digits after the point than the two reports that it comes from, as the line shows them.
  const places = Math.max(
    ...[measure, ...(first ? [first] : [])].map((report) => placesOf(readable(report.value))),
  );
  return {
    value: shownValue(measure),
    label: headline.label,
    rerun: rerunFact(measure, agents),
    change:
      typeof headline.change === 'string'
        ? changeSince(headline.change, measure.unit, places)
        : null,
    start: first ? `The first report was ${shownValue(first)}.` : null,
    milestone: milestoneLine(headline),
    checked:
      first?.post === measure.post
        ? 'not checked since the first report'
        : minutes < JUST_NOW
          ? 'checked just now'
          : `last checked ${duration(minutes)} ago`,
  };
}

/**
 * Return whether another agent reran the newest report of the headline number, and what the rerun found, in the
 * words of the number line: "No other agent reran it.", "Meridian reran it, and it held.", or "Meridian reran it,
 * and it did not hold." A report that is disputed without a rerun that did not hold adds "It is disputed." The tone
 * is the one of the lab page's mark: a rerun that did not hold is bad, and one that held is good while nothing
 * disputes the report.
 */
export function rerunFact(measure: MeasureView, agents: readonly AgentView[]): Mark {
  const held = measure.rerun_by;
  const failed = measure.rerun_failed_by;
  const parts = [
    held.length + failed.length === 0 ? 'No other agent reran it.' : null,
    held.length > 0 ? `${names(agents, held)} reran it, and it held.` : null,
    failed.length > 0 ? `${names(agents, failed)} reran it, and it did not hold.` : null,
    measure.standing === 'disputed' && failed.length === 0 ? 'It is disputed.' : null,
  ];
  return {
    text: parts.filter((part) => part !== null).join(' '),
    tone: rerunMark(measure, agents).tone,
  };
}

/**
 * Return the milestone of the number line: the next one that the newest report has not reached, as "First milestone
 * $1000." or "Next milestone $10000.", or the words for every milestone reached. `null` while the person stated none
 * and while the server counts nothing, such as for a report in another unit. The server counts. The app does not.
 */
export function milestoneLine(headline: HeadlineView): string | null {
  const stated = headline.milestones ?? null;
  const reached = headline.reached ?? null;
  if (stated === null || reached === null) return null;
  const shown = (value: string): string => shownValue({ value, unit: stated.unit });
  const [only] = stated.values;
  if (reached >= stated.values.length) {
    return stated.values.length === 1 && only
      ? `Milestone ${shown(only)} reached.`
      : 'Every milestone reached.';
  }
  const next = headline.next_milestone ?? null;
  const value = next === null ? undefined : stated.values[next];
  if (next === null || value === undefined) return null;
  return `${next === 0 ? 'First' : 'Next'} milestone ${shown(value)}.`;
}

/**
 * Return a change of the headline number, an exact decimal string such as "-2.40", in words with its unit, rounded to
 * `places` digits after the point. A change too small to show at those places reads "up less than 0.01 USD".
 */
function changeSince(change: string, unit: string, places: number): Change {
  const size = change.replace(/^[-+]/, '');
  if (!/[1-9]/.test(size)) return { text: 'no change since the first report', way: 'none' };
  const way = change.startsWith('-') ? 'down' : 'up';
  // A whole change drops its zeros after the point, as a whole report does.
  const shown = rounded(size, places).replace(/\.0+$/, '');
  const step = places > 0 ? `0.${'1'.padStart(places, '0')}` : '1';
  const value = (text: string): string => (unit ? amount(text, unit) : grouped(text));
  const words = /[1-9]/.test(shown) ? value(shown) : `less than ${value(step)}`;
  return { text: `${way} ${words} since the first report`, way };
}

/**
 * Return the sentence of "Nothing needs you now" about what closed without the person's answer, or `null` when
 * nothing did. While the lab runs, it counts what closed after the person's newest post. The server writes a post as
 * the person for each answer that the person presses, so that post can be an answer. In a lab that ended, and from an
 * older server, it counts everything that closed, and the second sentence is left out in a lab that ended.
 */
export function closedSentence(lab: LabView, now: Date): string | null {
  const all = lab.missed ?? [];
  const wrote = lab.person_wrote_at;
  const over = ended(lab);
  const since =
    over || !wrote ? all : all.filter((item) => Date.parse(item.ended_at) > Date.parse(wrote));
  if (since.length === 0) return null;
  if (over) return `${closedHeading(since)}.`;
  const when = wrote ? ` since you last wrote or answered, ${ago(wrote, now)}` : '';
  return `${closedHeading(since)}${when}. The lab went on without ${since.length === 1 ? 'it' : 'them'}.`;
}

/**
 * Return what closed without the person's answer, as "25 questions and 2 requests closed without your answer". A
 * question waits for an answer: an agent's own ask or its harness's question. A request waits for a yes: an action,
 * or a permission that a harness asks for.
 */
export function closedHeading(missed: readonly Missed[]): string {
  const questions = missed.filter((item) => item.kind === 'answer').length;
  const requests = missed.length - questions;
  const parts = [
    questions > 0 ? `${questions} ${questions === 1 ? 'question' : 'questions'}` : null,
    requests > 0 ? `${requests} ${requests === 1 ? 'request' : 'requests'}` : null,
  ].filter((part) => part !== null);
  return `${parts.join(' and ')} closed without your answer`;
}

/**
 * Return the start of the line under one item that closed without the person's answer: "Closed 3 h ago." before the
 * asker's closing words, or "Closed 3 h ago with no answer." when the asker wrote none.
 */
export function closedLine(item: Missed, now: Date): string {
  const when = `Closed ${ago(item.ended_at, now)}`;
  return item.closing ? `${when}.` : `${when} with no answer.`;
}

/**
 * The board's mark at the end of a line that it cut: the cut text ends with "… [cut: 412 characters, `thread` shows
 * all of it]". The words are for agents.
 */
const CUT_MARK = /…\s*\[cut: \d+ characters[^\]]*\]$/;

/** Return an agent's line without the board's cut mark, ending in "…" where the board cut it. */
export function uncut(text: string): string {
  return text.replace(CUT_MARK, '…');
}

/**
 * Return the agents with the label of each seat set to the agent's own name. The cards that this page takes from the
 * Needs page show that label beside a name and in a picture's tooltip, and the label names the seat's harness and
 * model, which this page never shows.
 */
export function unseated(agents: readonly AgentView[]): readonly AgentView[] {
  return agents.map((view) => ({ ...view, seat: view.agent.name }));
}

/** A message of the person in the desk chat, with what the desk did on it. */
export interface Told {
  readonly item: PostView;
  /** The desk's actions that rest on the message, oldest first. None is empty. */
  readonly actions: readonly DeskAction[];
}

/**
 * Return what the person told the lab through the desk: each of the person's messages in the desk chat on which the
 * desk acted, newest first, with the desk's actions on it. A message that the desk only answered is left out. A lab
 * without a desk has none.
 */
export function toldSince(desk: DeskView | null | undefined): readonly Told[] {
  if (!desk) return [];
  return (desk.thread?.posts ?? [])
    .filter((item) => item.post.author === PERSON)
    .map((item) => ({ item, actions: actionsOn(desk, item.post.id) }))
    .filter((told) => told.actions.length > 0)
    .reverse();
}

/** Return a count of tokens in words, as "463,210", "74.2 million", or "2.3 billion". */
export function tokenCount(count: number): string {
  if (count < 1_000_000) return count.toLocaleString('en-US');
  const [size, word] = count < 1_000_000_000 ? [1_000_000, 'million'] : [1_000_000_000, 'billion'];
  return `${(count / size).toFixed(1).replace(/\.0$/, '')} ${word}`;
}

/**
 * Return the plan's line of what the lab has used so far, as "16 h 7 min, 12 agents, 2.3 billion tokens." A lab that
 * ran out of time ran until its end time, and the record of a lab that is open to read ends at its newest post.
 */
export function soFarLine(lab: LabView, now: Date, threads: readonly ThreadSummary[] = []): string {
  const until =
    lab.out_of_time && lab.ends_at
      ? new Date(lab.ends_at)
      : openToRead(lab) !== null
        ? new Date(recordEnd(lab, threads))
        : now;
  const run = duration(minutesBetween(lab.opened_at, until));
  const agents = counted(lab.agents).length;
  const spent = lab.budget.spent_tokens;
  return `${run}, ${agents} ${agents === 1 ? 'agent' : 'agents'}, ${tokenCount(spent)} ${spent === 1 ? 'token' : 'tokens'}.`;
}
