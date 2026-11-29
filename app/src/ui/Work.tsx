import { useState } from 'react';
import type { ReactElement } from 'react';

import type { AgentView, LabView, ThreadSummary } from '../api/types.ts';
import { count } from '../model/line.ts';
import { href, place } from '../model/route.ts';
import { hasNew } from '../model/seen.ts';
import type { Seen } from '../model/seen.ts';
import { isSide, sideHeading, sideLines } from '../model/side.ts';
import { WORK_WORDS, quietWords, theWork } from '../model/work.ts';
import type { WorkFacts, WorkRow } from '../model/work.ts';
import { New } from './parts.tsx';
import { FaceButton, NameButton } from './Plan.tsx';

/** The most faces that a row shows. A count of the others follows them, such as "+2". */
const MOST_FACES = 5;

/** The two lists of the lab's work that are no line of work: its side threads, and its ruled-out leads. */
export type Listed = 'side' | 'out';

/**
 * "The work": one row for each line of the lab's work, in the order of the lines. Two or more Quiet lines fold into
 * one row, which a press unfolds. Under the rows, one link each opens the side threads and the ruled-out leads beside
 * the page, while the lab has any. In the lab's first half hour, a line says when the lab began and how many of its
 * agents have started. While no agent works, a line says so, with the next alarm and the time left.
 */
export function Work(props: {
  readonly facts: WorkFacts;
  readonly now: Date;
  /** The list that is open beside the page, or `null`. */
  readonly listed?: Listed | null;
  /** Open a list beside the page. */
  readonly onList?: (list: Listed) => void;
}): ReactElement {
  const { facts, onList } = props;
  const work = theWork(facts, props.now);
  const [unfolded, setUnfolded] = useState(false);
  const rows = unfolded ? [...work.rows, ...work.quiet] : work.rows;
  const lists: readonly (readonly [Listed, number, string])[] = [
    ['side', facts.threads.filter(isSide).length, 'side thread'],
    ['out', facts.lab.obstacles.length, 'ruled-out lead'],
  ];
  const shown = lists.filter(([, size]) => size > 0);
  return (
    <section className="h-sec">
      <h2 className="h-label">The work</h2>
      <div className="h-body">
        {rows.length + work.quiet.length === 0 ? (
          <p className="w-none">No line of work yet.</p>
        ) : (
          <ul className="w-list">
            {rows.map((row) => (
              <li key={row.line.key}>
                <Row row={row} agents={facts.lab.agents} />
              </li>
            ))}
            {unfolded || work.quiet.length === 0 ? null : (
              <li>
                <Fold
                  rows={work.quiet}
                  lab={facts.lab}
                  onUnfold={() => {
                    setUnfolded(true);
                  }}
                />
              </li>
            )}
          </ul>
        )}
        {shown.length > 0 && onList ? (
          <p className="w-lists">
            {shown.map(([list, size, noun]) => (
              <button
                key={list}
                type="button"
                className="linkbtn h-link"
                aria-expanded={props.listed === list}
                onClick={() => {
                  onList(list);
                }}
              >
                {count(size, noun)}
              </button>
            ))}
          </p>
        ) : null}
        {work.early ? <p className="w-early">{work.early}</p> : null}
        {work.idle ? <p className="w-early w-idle">{work.idle}</p> : null}
      </div>
    </section>
  );
}

/** The mark and the word of a state. Only the mark has colour, by the state's class on the element around it. */
export function State(props: { readonly word: string }): ReactElement {
  return (
    <span className="w-state">
      <i className="w-mark" aria-hidden="true" />
      {props.word}
    </span>
  );
}

/**
 * One line of work: its state, its name on one line, the faces of the agents on it, and at the right who posted
 * last and when. A dropped line has at the right the words of the reading that dropped it, as its author's. A press
 * on the row opens the line on the same page, or the thread of a line of one thread. A press on a face or a name
 * opens that agent's profile: the line's name is the link, and it covers the row under the faces and names.
 */
function Row(props: {
  readonly row: WorkRow;
  readonly agents: readonly AgentView[];
}): ReactElement {
  const { row, agents } = props;
  const faces = row.on.slice(0, MOST_FACES);
  const more = row.on.length - faces.length;
  return (
    <div className={`w-row w-${row.state}`}>
      <State word={WORK_WORDS[row.state]} />
      <a className="w-name" href={href(row.line.to)}>
        {row.line.name}
      </a>
      <span className="w-faces">
        {faces.map((face) => (
          <FaceButton key={face.view.agent.id} view={face.view} size={24} live={face.live} />
        ))}
        {more > 0 ? <span className="w-more">+{more}</span> : null}
      </span>
      <span className="w-last">
        {row.reason ? (
          <>
            <NameButton agents={agents} id={row.reason.author} />: {row.reason.words}
          </>
        ) : row.last ? (
          <>
            <NameButton agents={agents} id={row.last.author} />, {row.last.ago}
          </>
        ) : null}
      </span>
      <i className="w-go" aria-hidden="true" />
    </div>
  );
}

/** The Quiet lines as one row: their names, and that nobody is on them. A press unfolds them. */
function Fold(props: {
  readonly rows: readonly WorkRow[];
  readonly lab: LabView;
  readonly onUnfold: () => void;
}): ReactElement {
  const words = quietWords(props.rows, props.lab);
  return (
    <button
      type="button"
      className="w-row w-quiet w-fold"
      aria-expanded={false}
      onClick={props.onUnfold}
    >
      <State word={WORK_WORDS.quiet} />
      <span className="w-name">{words.names}</span>
      <span className="w-faces" />
      <span className="w-last">{words.nobody}</span>
      <i className="w-go down" aria-hidden="true" />
    </button>
  );
}

/**
 * The lab's side threads, with the facts of the lab page's group of them: how many there are and between how many
 * agents, then one entry each, the most recent first. An entry has who talks there and how many posts it has, then
 * its title, which opens the thread on this page, what waits in it, and "New" while it holds a post that the person
 * has not seen. `seen` is the last post that the person saw in each thread.
 */
export function SideThreads(props: {
  readonly threads: readonly ThreadSummary[];
  readonly agents: readonly AgentView[];
  readonly seen: Seen;
}): ReactElement | null {
  const side = props.threads.filter(isSide);
  if (side.length === 0) return null;
  const lines = sideLines(side, props.agents);
  return (
    <>
      <p className="h-fact">{sideHeading(side)}</p>
      <ul className="h-list h-side">
        {side.map((summary, index) => {
          const line = lines[index];
          if (line === undefined) return null;
          return (
            <li key={line.id}>
              <p className="h-dim">
                {line.who} · {line.count}
              </p>
              <p>
                <a href={href(place(undefined, line.id))}>{line.title}</a>
                {line.marks.map((mark) => (
                  <span key={mark} className="f-st fs-ask">
                    {mark}
                  </span>
                ))}
                {hasNew(summary, props.seen) ? <New /> : null}
              </p>
            </li>
          );
        })}
      </ul>
    </>
  );
}
