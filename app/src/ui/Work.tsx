import { useState } from 'react';
import type { ReactElement } from 'react';

import type { AgentView } from '../api/types.ts';
import { href } from '../model/route.ts';
import { WORK_WORDS, quietWords, theWork } from '../model/work.ts';
import type { WorkFacts, WorkRow } from '../model/work.ts';
import { FaceButton, NameButton } from './Plan.tsx';

/** The most faces that a row shows. A count of the others follows them, such as "+2". */
const MOST_FACES = 5;

/**
 * "The work": one row for each line of the lab's work, in the order of the lines. Two or more Quiet lines fold into
 * one row, which a press unfolds. In the lab's first half hour, a line under the list says when the lab began and
 * how many of its agents have started.
 */
export function Work(props: { readonly facts: WorkFacts; readonly now: Date }): ReactElement {
  const work = theWork(props.facts, props.now);
  const [unfolded, setUnfolded] = useState(false);
  const rows = unfolded ? [...work.rows, ...work.quiet] : work.rows;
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
                <Row row={row} agents={props.facts.lab.agents} />
              </li>
            ))}
            {unfolded || work.quiet.length === 0 ? null : (
              <li>
                <Fold
                  rows={work.quiet}
                  onUnfold={() => {
                    setUnfolded(true);
                  }}
                />
              </li>
            )}
          </ul>
        )}
        {work.early ? <p className="w-early">{work.early}</p> : null}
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
  readonly onUnfold: () => void;
}): ReactElement {
  const words = quietWords(props.rows);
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
