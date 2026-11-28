import { PERSON } from '../api/types.ts';
import type {
  AgentView,
  DeskAction,
  DeskView,
  LabView,
  Post,
  PostRequest,
  PostView,
  ThreadSummary,
  ThreadView,
} from '../api/types.ts';
import { authorName } from './agents.ts';
import { later } from './deliverables.ts';
import { actionsOn, deskOf, deskSeat } from './desk.ts';
import { ago, dayClock, duration, minutesBetween } from './format.ts';
import { personAnswer, personMessage, split } from './posts.ts';
import { commentHint, labHint } from './reach.ts';

/**
 * Where the person's words go from the one box at the foot of the lab's first screen.
 *
 * - `desk`: the desk chat. The desk answers there and passes the person's word on to the lab. `about` is the thread
 *   that the person has open, which the message names.
 * - `lab`: a new thread for every agent, in a lab without a desk, as the lab page's box "Steer the lab" sends it.
 * - `thread`: a comment in the thread that the person has open.
 * - `answer`: an answer in the person's words to an agent's own ask.
 */
export type Target =
  | { readonly kind: 'desk'; readonly chat: string; readonly about: string | null }
  | { readonly kind: 'lab' }
  | { readonly kind: 'thread'; readonly view: ThreadView }
  | { readonly kind: 'answer'; readonly ask: Post };

/**
 * Return where the box sends the person's words while nothing else sets it: the desk chat while a desk holds its
 * seat, or else the whole lab. `open` is the thread that the person has open, which a message to the desk names.
 */
export function restTarget(
  lab: LabView,
  desk: DeskView | null | undefined,
  open: ThreadView | null,
): Target {
  const chat = desk?.thread?.thread.id;
  return deskOf(lab.agents) && chat
    ? { kind: 'desk', chat, about: open?.thread.id ?? null }
    : { kind: 'lab' };
}

/**
 * Return whether the person can comment in a thread from the box. The server lists who hears such a comment for a
 * thread for the whole lab, and lists nobody for a side thread, the conversation, and the desk chat, which keep their
 * own rules.
 */
export function commentable(view: ThreadView): boolean {
  return view.person_reaches !== null;
}

/** Return a key for a target, so that the box keeps one draft for each place. */
export function targetKey(target: Target): string {
  switch (target.kind) {
    case 'desk':
    case 'lab':
      return target.kind;
    case 'thread':
      return `thread:${target.view.thread.id}`;
    case 'answer':
      return `answer:${target.ask.id}`;
  }
}

/** The words of the box for one target: in the box, on its button, and in the line under it. */
export interface BoxWords {
  readonly placeholder: string;
  readonly button: string;
  /** Where the words go and who hears them. */
  readonly hint: string;
}

/**
 * Return the words of the box for a target. The button's word and the line under the box change with the target, so
 * that the person sees where the words go before sending them.
 *
 * While the lab is out of time or at a limit, the line adds when the agents get the post. The desk takes turns then
 * too, so it answers.
 */
export function boxWords(target: Target, lab: LabView): BoxWords {
  const after = later(lab);
  switch (target.kind) {
    case 'desk':
      return { placeholder: 'Tell the desk what you want', button: 'Send', hint: deskHint(lab) };
    case 'lab': {
      const left = deskSeat(lab.agents)?.left ? 'Desk left the lab. ' : '';
      return {
        placeholder: 'Tell the lab what you want',
        button: 'Send to the lab',
        hint: `${left}${labHint(lab.agents, lab.state)}${after}`,
      };
    }
    case 'thread':
      return {
        placeholder: 'Say something in this thread',
        button: 'Post',
        hint: `${commentHint(target.view.person_reaches ?? [], lab.agents, lab.state)}${after}`,
      };
    case 'answer':
      return {
        placeholder: 'Your answer',
        button: 'Answer',
        hint: `It goes to ${authorName(lab.agents, target.ask.author)}.${after}`,
      };
  }
}

/**
 * Return the line under the box that writes to the desk. A desk that is stopped hears nothing, so the line says so.
 * The words of a stopped harness can name the harness, so they stay out. "Needs you" holds the way to start it again.
 */
function deskHint(lab: LabView): string {
  const holder = deskOf(lab.agents);
  if (holder?.stopped) {
    return 'Verifold stopped Desk, because its harness failed too often. You can start it again under Needs you.';
  }
  if (holder?.activity.state === 'stopped') return 'Desk is stopped, so no message wakes it.';
  return `Desk answers here and passes your word on to the lab.${later(lab)}`;
}

/**
 * Return the post that sends the person's words to a target, or `null` for empty words. A message to the desk is
 * the one that the desk chat's box sends, a message to the lab and a comment are the ones of the lab page's boxes,
 * and an answer in words is the one that the answer card sent.
 */
export function boxPost(target: Target, text: string): PostRequest | null {
  switch (target.kind) {
    case 'desk': {
      const { headline, body } = split(text);
      if (!headline) return null;
      return {
        kind: 'message',
        text: headline,
        ...(body ? { body } : {}),
        thread: target.chat,
        ...(target.about ? { about: target.about } : {}),
      };
    }
    case 'lab':
      return personMessage(text);
    case 'thread':
      return personMessage(text, target.view.thread.id);
    case 'answer':
      return personAnswer(target.ask, null, text);
  }
}

/** Return a function that gives a thread's title by its ID, or `null` for a thread that the list does not hold. */
export function titlesOf(threads: readonly ThreadSummary[]): (thread: string) => string | null {
  const titles = new Map(threads.map((summary) => [summary.thread.id, summary.thread.title]));
  return (thread) => titles.get(thread) ?? null;
}

/** How long the band above the box shows the person's newest message to the desk once the desk replied, in minutes. */
export const BAND_MINUTES = 30;

/** How long the band waits for the desk's reply before it says that none came, in minutes. */
export const SILENT_MINUTES = 15;

/** The band above the box: the person's newest message to the desk, what the desk did on it, and its reply. */
export interface Band {
  readonly mine: PostView;
  /** The desk's actions that rest on the message, oldest first. */
  readonly deeds: readonly DeskAction[];
  /** The desk's newest message after the person's, or `null` while it wrote none. */
  readonly reply: PostView | null;
  /** While no reply came for `SILENT_MINUTES`: how long, and what the desk does, in facts. */
  readonly silence: string | null;
}

/**
 * Return the band, or `null` when the person wrote nothing to the desk, or when the desk replied and the person's
 * newest message is `BAND_MINUTES` old or older. A message without a reply keeps the band, which then says how long
 * the desk has not answered.
 */
export function deskBand(
  desk: DeskView | null | undefined,
  agents: readonly AgentView[],
  now: Date,
): Band | null {
  const posts = desk?.thread?.posts ?? [];
  const mine = posts.filter((item) => item.post.author === PERSON).at(-1);
  if (!desk || !mine) return null;
  const minutes = minutesBetween(mine.at, now);
  const reply =
    posts.filter((item) => item.seq > mine.seq && item.post.author !== PERSON).at(-1) ?? null;
  if (reply !== null && minutes >= BAND_MINUTES) return null;
  const seat = deskSeat(agents);
  return {
    mine,
    deeds: actionsOn(desk, mine.post.id),
    reply,
    silence:
      reply === null && minutes >= SILENT_MINUTES
        ? `Desk has not answered for ${duration(minutes)}.${seat ? ` ${deskState(seat, mine.at, now)}` : ''}`
        : null,
  };
}

/**
 * Return what the desk does since the person's message at `since`, in facts of its seat: it left, it is stopped,
 * it is in a turn, its harness waits to start again, a turn of it ended after the message, or no turn of it started
 * after the message. A turn that ended after the message may have started before it.
 */
function deskState(desk: AgentView, since: string, now: Date): string {
  if (desk.left) return 'It left the lab.';
  if (desk.stopped || desk.activity.state === 'stopped') return 'It is stopped.';
  if (desk.in_turn) return 'It is in a turn.';
  const retry = desk.activity.waits_for === 'retry' ? desk.activity.retry : null;
  if (retry) {
    const why = retry.provider_limit ? 'Its provider’s limit stopped it' : 'Its harness failed';
    return `${why}. Verifold starts it again at ${dayClock(retry.at, now)}.`;
  }
  const ended = desk.turn_ended_at;
  if (ended && Date.parse(ended) >= Date.parse(since))
    return `Its last turn ended ${ago(ended, now)}.`;
  return desk.turns_started === 0 ? 'It has not started a turn yet.' : 'It has not started since.';
}
