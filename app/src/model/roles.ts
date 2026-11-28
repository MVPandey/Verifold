import type { AgentView } from '../api/types.ts';

/**
 * The two seats that the lab's first screen names by their roles: the desk and the coordinator. Outside an opened
 * thread, the screen shows the agent that holds each seat now as "Desk" or "Coordinator", with a picture that no agent
 * can choose. The server refuses both words as a chosen name, so no agent can pass as either seat.
 */
export type SeatRole = 'desk' | 'coordinator';

/** The name of each role on the first screen. */
export const ROLE_NAMES = {
  desk: 'Desk',
  coordinator: 'Coordinator',
} as const satisfies Record<SeatRole, string>;

/** An agent as the first screen shows it: with the role that it shows by, or `null` for its own name and picture. */
export interface Shown extends AgentView {
  readonly shown_as: SeatRole | null;
}

/**
 * Return the role of the seat that an agent holds now, or `null`. An agent that left holds no seat. The seats can
 * change hands, so this is the holder of now, which is what the first screen shows.
 */
export function roleOf(view: AgentView): SeatRole | null {
  if (view.left !== null) return null;
  if (view.desk === true) return 'desk';
  return view.coordinator ? 'coordinator' : null;
}

/**
 * Return the agents as the first screen shows them. The holder of the desk is "Desk", and the holder of the
 * coordinator seat is "Coordinator". Every agent's seat label is its name, so no harness or model shows beside a name
 * or in a tooltip. This is the one place of the rule: the page passes these agents to every part outside an opened
 * thread, and the original agents to the thread and to the profile.
 */
export function byRole(agents: readonly AgentView[]): readonly Shown[] {
  return agents.map((view) => {
    const role = roleOf(view);
    const name = role ? ROLE_NAMES[role] : view.agent.name;
    return { ...view, agent: { ...view.agent, name }, seat: name, shown_as: role };
  });
}

/** Return the role that an agent shows by on the first screen, or `null` for its own name and picture. */
export function shownAs(view: AgentView): SeatRole | null {
  if (!('shown_as' in view)) return null;
  return view.shown_as === 'desk' || view.shown_as === 'coordinator' ? view.shown_as : null;
}
