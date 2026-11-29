import type { LabView, ThreadSummary } from '../api/types.ts';
import { clock, dayClock, duration, minutesBetween } from './format.ts';
import { limitClock } from './limits.ts';

/** The longest time that the person can give a lab at once, as the server allows: one week. */
export const MAX_MINUTES = 7 * 24 * 60;

/** Return the lab's clock for the top bar, such as "26 min of 1 h", "Running, 26 min", or "Out of time". */
export function clockLine(lab: LabView, now: Date): string {
  if (lab.out_of_time) return 'Out of time';
  if (lab.limit) return limitClock(lab.limit);
  const run = duration(minutesBetween(lab.opened_at, now));
  if (lab.ends_at === null) return `Running, ${run}`;
  return `${run} of ${duration(minutesBetween(lab.opened_at, new Date(lab.ends_at)))}`;
}

/** Return when the lab ends, in one sentence. */
export function endLine(lab: LabView, now: Date): string {
  if (lab.ends_at === null) return 'No time limit.';
  if (lab.out_of_time) return 'Out of time. The agents wait until you give the lab more time.';
  return `Ends at ${clock(lab.ends_at)}, in ${duration(minutesLeft(lab, now))}.`;
}

/**
 * Return what the record of a lab that is open to read covers, for the top bar, such as "Record from Nov 6 14:00 to
 * Nov 7 01:00": from the lab's opening to its newest post, which the newest post of a thread dates. No server runs
 * that lab, so the top bar counts no time.
 */
export function recordLine(lab: LabView, threads: readonly ThreadSummary[], now: Date): string {
  const end = threads.reduce(
    (last, summary) => (Date.parse(summary.last_at) > Date.parse(last) ? summary.last_at : last),
    lab.opened_at,
  );
  return `Record from ${dayClock(lab.opened_at, now)} to ${dayClock(end, now)}`;
}

/**
 * Return when a lab that is open to read ends, in one sentence, such as "In the record, the lab ends at Nov 7 08:57."
 * No server counts down to the end, so the sentence says no time left. A lab with no time limit, and a lab out of
 * time, keep the sentence of `endLine`.
 */
export function readEndLine(lab: LabView, now: Date): string {
  if (lab.ends_at === null || lab.out_of_time) return endLine(lab, now);
  return `In the record, the lab ends at ${dayClock(lab.ends_at, now)}.`;
}

/** Return the minutes to send so that the lab gets `add` more minutes than it has left. */
export function moreTime(lab: LabView, add: number, now: Date): number {
  return Math.min(MAX_MINUTES, minutesLeft(lab, now) + add);
}

/** Return the whole minutes until the lab's time ends, or zero for a lab with no limit or out of time. */
export function minutesLeft(lab: LabView, now: Date): number {
  if (lab.ends_at === null || lab.out_of_time) return 0;
  return Math.max(0, Math.ceil((new Date(lab.ends_at).getTime() - now.getTime()) / 60_000));
}
