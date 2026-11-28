import type { AgentView, LabView } from '../api/types.ts';
import { memberNames } from './side.ts';

/**
 * Return the hint under the box of a thread for the whole lab: who sees the person's comment, and what it does to
 * a lab that its agents call done.
 *
 * `reaches` is the thread view's `person_reaches`, where the server lists the agents on the thread by the board's
 * rule. The hint names them. An empty list means that nobody is on the thread, so the comment goes to every agent
 * that is not on call. A comment ends a close, so it opens a closed lab again.
 */
export function commentHint(
  reaches: readonly string[],
  agents: readonly AgentView[],
  state: LabView['state'],
): string {
  const who =
    reaches.length > 0
      ? `${memberNames(reaches, agents)} ${reaches.length === 1 ? 'sees' : 'see'} it.`
      : `Nobody works on this thread or watches it, so every agent${notOnCall(agents)} sees it.`;
  return `${who}${onClose(state)}`;
}

/**
 * Return the hint under a box that writes to the whole lab in a lab without a desk. The person's message opens a
 * new thread and names nobody, so it goes to every agent that is not on call. Like a comment, it ends a close, so it
 * opens a closed lab again.
 */
export function labHint(agents: readonly AgentView[], state: LabView['state']): string {
  return `Your message opens a new thread, and every agent${notOnCall(agents)} sees it.${onClose(state)}`;
}

/** Return what a hint adds after "every agent" while an agent in the lab is on call, which such a post does not reach. */
function notOnCall(agents: readonly AgentView[]): string {
  return agents.some((view) => view.on_call && view.left === null) ? ' that is not on call' : '';
}

/** Return what the person's words to the lab do to a close: they end it, and they open a closed lab again. */
function onClose(state: LabView['state']): string {
  if (state === 'closed') return ' It opens the lab again.';
  return state === 'closing' ? ' It ends the close, and the lab goes on.' : '';
}
