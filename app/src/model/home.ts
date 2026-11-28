import type { BudgetLine, HeadlineView, LabView, Missed, Post, PostView } from '../api/types.ts';
import { counted } from './agents.ts';
import { shownValue } from './dashboard.ts';
import { ago, duration, minutesBetween, money } from './format.ts';
import { halted } from './limits.ts';
import { orderNeeds } from './needs.ts';
import { harnessRequest } from './posts.ts';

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

/** Return the lab's age for the top, as "16 h 7 min in", or "ended". */
export function ageLine(lab: LabView, now: Date): string {
  return ended(lab) ? 'ended' : `${duration(minutesBetween(lab.opened_at, now))} in`;
}

/** The number line of the top: the newest report of the headline number, and how old it is. */
export interface NumberLine {
  readonly value: string;
  readonly checked: string;
}

/** The age under which a report of the headline number reads "checked just now". */
const JUST_NOW = 30;

/**
 * Return the number line, or `null` for a lab with no headline number or no report of it yet. The age is the time
 * that the newest report holds for.
 */
export function numberLine(
  headline: HeadlineView | null | undefined,
  now: Date,
): NumberLine | null {
  const measure = headline?.measure;
  if (!measure) return null;
  const minutes = minutesBetween(measure.as_of, now);
  return {
    value: shownValue(measure),
    checked: minutes < JUST_NOW ? 'checked just now' : `last checked ${duration(minutes)} ago`,
  };
}

/**
 * Return the sentence of "Nothing needs you now" about the questions that closed without the person's answer, or
 * `null` when none did. The second sentence shows only while the lab runs.
 */
export function closedSentence(count: number, lab: LabView): string | null {
  if (count === 0) return null;
  const first = `${closedHeading(count)}.`;
  if (ended(lab)) return first;
  return `${first} The lab went on without ${count === 1 ? 'it' : 'them'}.`;
}

/** Return the heading of the list of what closed, as "25 questions closed without your answer". */
export function closedHeading(count: number): string {
  return `${count} ${count === 1 ? 'question' : 'questions'} closed without your answer`;
}

/** Return the line under one question that closed without the person's answer. */
export function closedLine(item: Missed, now: Date): string {
  return `Closed ${ago(item.ended_at, now)} with no answer.`;
}

/** Return a count of tokens in words, as "463,210", "74.2 million", or "2.3 billion". */
export function tokenCount(count: number): string {
  if (count < 1_000_000) return count.toLocaleString('en-US');
  const [size, word] = count < 1_000_000_000 ? [1_000_000, 'million'] : [1_000_000_000, 'billion'];
  return `${(count / size).toFixed(1).replace(/\.0$/, '')} ${word}`;
}

/** Return the plan's line of what the lab has used so far, as "16 h 7 min, 12 agents, 2.3 billion tokens." */
export function soFarLine(lab: LabView, now: Date): string {
  // A lab that ran out of time ran until its end time.
  const until = lab.out_of_time && lab.ends_at ? new Date(lab.ends_at) : now;
  const run = duration(minutesBetween(lab.opened_at, until));
  const agents = counted(lab.agents).length;
  const spent = lab.budget.spent_tokens;
  return `${run}, ${agents} ${agents === 1 ? 'agent' : 'agents'}, ${tokenCount(spent)} ${spent === 1 ? 'token' : 'tokens'}.`;
}

/**
 * Return what the lab spent against its budget, as "Spent 2.3 billion of 5 billion tokens and $3.40 of $50.", or
 * `null` when it has no budget and no harness reported a cost. The tokens without a budget are in `soFarLine`.
 */
export function spentWords(budget: BudgetLine): string | null {
  const parts = [
    budget.tokens === null
      ? null
      : `${tokenCount(budget.spent_tokens)} of ${tokenCount(budget.tokens)} tokens`,
    budget.dollars === null
      ? budget.spent_dollars > 0
        ? money(budget.spent_dollars)
        : null
      : `${money(budget.spent_dollars)} of ${money(budget.dollars)}`,
  ].filter((part) => part !== null);
  return parts.length > 0 ? `Spent ${parts.join(' and ')}.` : null;
}
