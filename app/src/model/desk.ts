import type { AgentView, DeskAction, DeskView, Milestones, PostView } from '../api/types.ts';
import { authorName } from './agents.ts';
import { shownValue } from './dashboard.ts';
import { clock } from './format.ts';

export { NO_DESK } from '../api/client.ts';

/** The ID of the box where the person writes to the lab, so that a thread's card can lead to it. */
export const CHAT_BOX = 'chat-box';

/** Return the agent that holds the desk seat and is in the lab, or `null`. */
export function deskOf(agents: readonly AgentView[]): AgentView | null {
  return agents.find((view) => view.desk === true && view.left === null) ?? null;
}

/**
 * Return the agent whose seat is the lab's desk: the one that holds it, or else the last one that left the lab, or
 * `null` in a lab that never had a desk. A seat stays the desk after its agent left.
 */
export function deskSeat(agents: readonly AgentView[]): AgentView | null {
  return deskOf(agents) ?? agents.filter((view) => view.desk === true).at(-1) ?? null;
}

/** Return whether a post is the desk's post for the person: it rests on a post of the person in the desk chat. */
export function byDesk(post: PostView['post']): boolean {
  return post.on !== undefined && post.on !== null;
}

/**
 * Return the one line that the desk chat shows for an action under the person's message that it rests on. The app
 * writes the line, so no text of an agent stands in it: only IDs, names of agents, and a time.
 */
export function actionLine(action: DeskAction, agents: readonly AgentView[]): string {
  switch (action.kind) {
    case 'post':
      return `Posted for you in ${action.thread ?? 'a thread'}`;
    case 'round':
      return `Opened a round for you in ${action.thread ?? 'a thread'}`;
    case 'question':
      return 'Revised the question for you';
    case 'deliverable': {
      const id = action.deliverable ?? 'a deliverable';
      if (action.change === 'added') return `Stated the deliverable ${id} for you`;
      if (action.change === 'removed') return `Removed the deliverable ${id} for you`;
      return `Changed the sentence of the deliverable ${id} for you`;
    }
    case 'time':
      return action.ends_at
        ? `Set the lab to end at ${clock(action.ends_at)}`
        : 'Set the lab’s time';
    case 'budget':
      return `Set the budget to ${budgetWords(action)}`;
    case 'milestones':
      return action.milestones
        ? `Set the milestones of the headline number for you: ${milestoneWords(action.milestones)}`
        : 'Took back the milestones of the headline number for you';
    case 'interrupt':
      return `Ended the turn of ${action.agent ? authorName(agents, action.agent) : 'an agent'}, so it reads its news now`;
    case 'allowance':
      return `Drafted the allowance ${action.allowance ?? ''} for you. It starts when you confirm it.`;
  }
}

/** One action of the desk as the lab's first screen says it after "Desk", with the thread where the desk did it. */
export interface Deed {
  /** Such as "posted it for you in" or "set the budget to $40". */
  readonly words: string;
  /** The thread after the words, by its title, with the post that the action made. `null` for no thread. */
  readonly place: {
    readonly title: string;
    readonly thread: string;
    readonly post: string | null;
  } | null;
}

/**
 * Return what the desk did in one action, as the first screen writes it after "Desk": "Desk posted it for you in The
 * question". The app writes the words, so no text of an agent stands in them: a thread by its title, which its
 * opener wrote, and else names of agents and a time. `title` gives a thread's title, or `null` for a thread that the
 * page does not have.
 */
export function deed(
  action: DeskAction,
  agents: readonly AgentView[],
  title: (thread: string) => string | null,
): Deed {
  const where = (words: string): Deed => {
    const named = action.thread ? title(action.thread) : null;
    return action.thread && named
      ? { words, place: { title: named, thread: action.thread, post: action.post } }
      : { words: `${words} a thread`, place: null };
  };
  switch (action.kind) {
    case 'post':
      return where('posted it for you in');
    case 'round':
      return where('opened a round for you in');
    case 'question':
      return { words: 'revised the question for you', place: null };
    case 'deliverable': {
      const done =
        action.change === 'added'
          ? 'stated a deliverable'
          : action.change === 'removed'
            ? 'removed a deliverable'
            : 'changed the sentence of a deliverable';
      return { words: `${done} for you`, place: null };
    }
    case 'time':
      return {
        words: action.ends_at
          ? `set the lab to end at ${clock(action.ends_at)}`
          : 'set the lab’s time',
        place: null,
      };
    case 'budget':
      return { words: `set the budget to ${budgetWords(action)}`, place: null };
    case 'milestones':
      return {
        words: action.milestones
          ? `set the milestones of the headline number for you: ${milestoneWords(action.milestones)}`
          : 'took back the milestones of the headline number for you',
        place: null,
      };
    case 'interrupt':
      return {
        words: `ended the turn of ${action.agent ? authorName(agents, action.agent) : 'an agent'}, so it reads its news now`,
        place: null,
      };
    case 'allowance':
      return { words: 'drafted an allowance for you. It starts when you confirm it.', place: null };
  }
}

function milestoneWords(milestones: Milestones): string {
  return milestones.values.map((value) => shownValue({ value, unit: milestones.unit })).join(', ');
}

function budgetWords(action: DeskAction): string {
  const kinds = [
    action.tokens ? `${action.tokens.toLocaleString('en-US')} tokens` : null,
    action.dollars ? `$${String(action.dollars)}` : null,
  ].filter((kind) => kind !== null);
  return kinds.length > 0 ? kinds.join(' and ') : 'none';
}

/** Return the actions of the desk that rest on one post of the person, oldest first. */
export function actionsOn(view: DeskView, postId: string): readonly DeskAction[] {
  return view.actions.filter((action) => action.on === postId);
}
