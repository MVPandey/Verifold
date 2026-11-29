/** How the app writes times, durations, money, token counts, amounts, and the article before a number. */

/** Return the local time of day of an ISO time, as `14:04`. */
export function clock(iso: string): string {
  const at = new Date(iso);
  return `${String(at.getHours()).padStart(2, '0')}:${String(at.getMinutes()).padStart(2, '0')}`;
}

/**
 * Return the local time of an ISO time as `14:04`. When the time is not from today, the day comes first, as
 * `Nov 5 14:04`.
 */
export function dayClock(iso: string, now: Date): string {
  const at = new Date(iso);
  if (at.toDateString() === now.toDateString()) return clock(iso);
  return `${at.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })} ${clock(iso)}`;
}

/** Return the whole minutes from `from` to `to`, never less than zero. */
export function minutesBetween(from: string, to: Date): number {
  return Math.max(0, Math.floor((to.getTime() - new Date(from).getTime()) / 60_000));
}

/** Return a duration in minutes as `26 min`, `2 h`, or `1 h 5 min`. */
export function duration(minutes: number): string {
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest ? `${hours} h ${rest} min` : `${hours} h`;
}

/** Return how long ago an ISO time was, as `just now`, `26 min ago`, or `1 h 5 min ago`. */
export function ago(iso: string, now: Date): string {
  const minutes = minutesBetween(iso, now);
  return minutes < 1 ? 'just now' : `${duration(minutes)} ago`;
}

/** Return a token count as `900`, `463k`, or `74M`. */
export function tokens(count: number): string {
  if (count < 1_000) return String(count);
  if (count < 1_000_000) return `${Math.round(count / 1_000)}k`;
  return `${Math.round(count / 1_000_000)}M`;
}

/** Return an amount in US dollars as `$0.37` or `$1,250.00`. */
export function money(usd: number): string {
  return `$${grouped(usd.toFixed(2))}`;
}

/**
 * Return a plain decimal with a comma between each group of three digits before the point, as a person writes it:
 * `10000.5` reads `10,000.5`, and `-1234` reads `-1,234`. The digits stay as they are, so no value changes. A text
 * that is no plain decimal comes back as it is.
 */
export function grouped(value: string): string {
  const match = /^(-?)(\d+)(\.\d+)?$/.exec(value);
  if (!match) return value;
  const [, sign = '', whole = '', part = ''] = match;
  return `${sign}${whole.replace(/\B(?=(\d{3})+$)/g, ',')}${part}`;
}

/**
 * Return the article that English puts before a whole number: `an` before a number that is said with a vowel sound
 * first, such as 8, 11, 18, 80 to 89, and 8,000, and `a` before every other.
 */
export function article(count: number): 'a' | 'an' {
  const digits = String(Math.abs(Math.trunc(count)));
  const lead = digits.slice(0, digits.length % 3 || 3);
  return lead.startsWith('8') || lead === '11' || lead === '18' ? 'an' : 'a';
}

/**
 * Return a plain decimal rounded half away from zero to `places` digits after the point, with no groups: `0.1434` to 2
 * places reads `0.14`, `-2.4` to 2 places reads `-2.40`, and `119.5` to 0 places reads `120`. A text that is no plain
 * decimal comes back as it is.
 */
export function rounded(value: string, places: number): string {
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(value.trim());
  if (!match) return value;
  const [, sign = '', whole = '0', part = ''] = match;
  let digits = BigInt(`${whole}${part}`);
  if (part.length > places) {
    const divisor = 10n ** BigInt(part.length - places);
    const rest = digits % divisor;
    digits = digits / divisor + (rest * 2n >= divisor ? 1n : 0n);
  } else {
    digits *= 10n ** BigInt(places - part.length);
  }
  const text = digits.toString().padStart(places + 1, '0');
  const point = text.length - places;
  const number = places > 0 ? `${text.slice(0, point)}.${text.slice(point)}` : text;
  return digits === 0n ? number : `${sign}${number}`;
}

/** Return how many digits a plain decimal has after its point: 2 for `119.77`, and 0 for `60`. */
export function placesOf(value: string): number {
  return value.split('.')[1]?.length ?? 0;
}

/**
 * Return a decimal as the person reads it on the lab's page, rounded half away from zero. A value of 1 or more has
 * exactly two digits after the point, or none when it is whole: `119.7695` reads `119.77`, `46.6` reads `46.60`, and
 * `60.00` reads `60`. A value below 1 has four significant digits at most, with no zeros at the end: `0.123456` reads
 * `0.1235`. The digits before the point stand in groups of three, as `10,000.50`. A text that is no plain decimal
 * comes back as it is. The record and the thread keep the exact value.
 */
export function readable(value: string): string {
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(value.trim());
  if (!match) return value;
  const [, , whole = '0', part = ''] = match;
  const first = part.search(/[1-9]/);
  if (BigInt(whole) === 0n && first < 0) return '0';
  const cents = BigInt(whole) > 0n;
  const [number = '', fraction = ''] = rounded(value, cents ? 2 : first + 4).split('.');
  const kept = cents ? (/^0+$/.test(fraction) ? '' : fraction) : fraction.replace(/0+$/, '');
  return grouped(kept ? `${number}.${kept}` : number);
}
