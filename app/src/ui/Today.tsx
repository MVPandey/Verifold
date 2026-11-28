import { Fragment, useState } from 'react';
import type { ReactElement } from 'react';

import { ago } from '../model/format.ts';
import { href } from '../model/route.ts';
import { MOST_LINES, todayOf } from '../model/today.ts';
import type { Piece, TodayLine } from '../model/today.ts';
import type { WorkFacts } from '../model/work.ts';
import { Asker } from './Plan.tsx';

/**
 * "Today": what changed on each line of work in the lab's last 24 hours, counted from the record. It shows three
 * lines, then "and N more", which a press unfolds. On a narrow screen it shows one line before "and N more". The
 * line under the section says from when the lines are counted.
 */
export function Today(props: { readonly facts: WorkFacts; readonly now: Date }): ReactElement {
  const { facts, now } = props;
  const today = todayOf(facts, now);
  const [unfolded, setUnfolded] = useState(false);
  const shown = unfolded ? today.lines : today.lines.slice(0, MOST_LINES);
  // Wide, the lines after the third wait for a press. Narrow, every line after the first does.
  const wide = today.lines.length - shown.length;
  const narrow = unfolded ? 0 : today.lines.length - 1;
  const unfold = (): void => {
    setUnfolded(true);
  };
  return (
    <section className="h-sec">
      <h2 className="h-label">Today</h2>
      <div className="h-body">
        {today.lines.length === 0 ? (
          <p className="t-none">Nothing to report yet.</p>
        ) : (
          <ul className="t-list">
            {shown.map((item, index) => (
              <li key={item.line.key} className={narrow > 0 && index > 0 ? 't-later' : undefined}>
                <Said item={item} facts={facts} now={now} />
              </li>
            ))}
          </ul>
        )}
        {wide > 0 ? <More count={wide} narrow={false} onUnfold={unfold} /> : null}
        {narrow > 0 ? <More count={narrow} narrow onUnfold={unfold} /> : null}
        {today.from ? <p className="t-from">{today.from}</p> : null}
      </div>
    </section>
  );
}

/** "and N more": a press shows every line. One of these is for a wide screen, and the other for a narrow one. */
function More(props: {
  readonly count: number;
  readonly narrow: boolean;
  readonly onUnfold: () => void;
}): ReactElement {
  return (
    <button
      type="button"
      className={`linkbtn h-link t-more ${props.narrow ? 't-narrow' : 't-wide'}`}
      aria-expanded={false}
      onClick={props.onUnfold}
    >
      and {props.count} more
    </button>
  );
}

/**
 * One line of "Today": the line's name, which leads to the line, then the counted words. For a line of work that a
 * reading dropped in the period, who dropped it and when follow, with the reading's own words last, under its
 * author's face and name.
 */
function Said(props: {
  readonly item: TodayLine;
  readonly facts: WorkFacts;
  readonly now: Date;
}): ReactElement {
  const { item, now } = props;
  const { line, said, dropped } = item;
  return (
    <p className="t-line">
      <a href={href(line.to)}>{line.name}</a>:{' '}
      {said.map((piece, index) => (
        <Fragment key={index}>{part(piece)}</Fragment>
      ))}
      {dropped ? (
        <>
          {said.length > 0 ? ' ' : null}
          <Asker agents={props.facts.lab.agents} id={dropped.author} /> dropped{' '}
          {said.length > 0 ? line.name : 'it'} {ago(dropped.at, now)}: {dropped.words}
        </>
      ) : null}
    </p>
  );
}

function part(piece: Piece): ReactElement | string {
  return typeof piece === 'string' ? piece : <a href={href(piece.to)}>{piece.text}</a>;
}
