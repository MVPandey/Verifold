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
  const onCall = agents.some((view) => view.on_call && view.left === null);
  const who =
    reaches.length > 0
      ? `${memberNames(reaches, agents)} ${reaches.length === 1 ? 'sees' : 'see'} it.`
      : `Nobody works on this thread or watches it, so every agent${onCall ? ' that is not on call' : ''} sees it.`;
  const effect =
    state === 'closed'
      ? ' It opens the lab again.'
      : state === 'closing'
        ? ' It ends the close, and the lab goes on.'
        : '';
  return `${who}${effect}`;
}
