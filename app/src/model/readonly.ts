import type { LabView, OpenToRead } from '../api/types.ts';
import { dayClock } from './format.ts';

/**
 * Return how the lab is open to read, or `null` when the server runs it. A lab that is open to read takes nothing from
 * the app: no post, no answer, no decision, and no setting. So a page offers none of them.
 */
export function openToRead(lab: LabView | null): OpenToRead | null {
  return lab?.open_to_read ?? null;
}

/** Return the line at the top of every page of a lab that is open to read. */
export function readLine(open: OpenToRead, now: Date): string {
  return [
    'Open to read. Nothing can be sent from here, and no agent runs from here.',
    `This is the lab’s record as it was at ${dayClock(open.at, now)}, with no live activity.`,
    open.served_elsewhere
      ? 'Another Verifold runs this lab, so its record can have grown since. To see it as it runs, use verifold open in the lab’s folder.'
      : null,
    open.cut > 0 ? 'The record ends inside an event, and this page leaves that event out.' : null,
  ]
    .filter((part) => part !== null)
    .join(' ');
}
