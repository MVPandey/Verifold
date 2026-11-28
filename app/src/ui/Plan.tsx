import { useEffect } from 'react';
import type { ReactElement, ReactNode } from 'react';

import type { AgentView, LabView, QuestionVersion } from '../api/types.ts';
import { author, authorName } from '../model/agents.ts';
import { allowanceHeading, usedLine } from '../model/allowances.ts';
import { inForce } from '../model/dashboard.ts';
import { stateLine } from '../model/deliverables.ts';
import { dayClock } from '../model/format.ts';
import { asked, closedLine, firstSentence, soFarLine, spentWords, uncut } from '../model/home.ts';
import { pictureLook } from '../model/identity.ts';
import { noteLabel, revisedBy } from '../model/question.ts';
import { href } from '../model/route.ts';
import { endLine } from '../model/time.ts';
import { Exact } from './parts.tsx';
import { Picture } from './Picture.tsx';

/**
 * A member's face: the picture that it chose, or a dashed square with the number of its ID. It has no tooltip,
 * because the tooltip of `Mark` holds the label of the agent's seat, which names its harness and model. `live` puts
 * a green dot at its foot.
 */
export function Face(props: {
  readonly view: AgentView;
  readonly size: number;
  readonly live?: boolean;
}): ReactElement {
  const look = pictureLook(props.view);
  const { size } = props;
  return (
    <span className="h-face">
      {look.picture ? (
        <Picture picture={look.picture} size={size} hollow={look.hollow} faded={look.gone} />
      ) : (
        <svg
          className="i-pic none"
          width={size}
          height={size}
          viewBox="0 0 24 24"
          aria-hidden="true"
        >
          <rect x="2" y="2" width="20" height="20" rx="4" />
          <text x="12" y="16" textAnchor="middle">
            {look.number}
          </text>
        </svg>
      )}
      {props.live ? <i className="h-live" /> : null}
    </span>
  );
}

/** Who asks: the agent's face and its name. An author that is no member shows its name alone. */
export function Asker(props: {
  readonly agents: readonly AgentView[];
  readonly id: string;
}): ReactElement {
  const who = author(props.agents, props.id);
  return (
    <span className="h-asker">
      {who.kind === 'member' ? <Face view={who.view} size={20} /> : null}
      <b>{who.name}</b>
    </span>
  );
}

/** Who changed a version of the question, and why, when the version says so. */
function VersionNotes(props: { readonly version: QuestionVersion }): ReactElement {
  const { version } = props;
  return (
    <>
      {revisedBy(version) ? <p className="h-dim">{revisedBy(version)}</p> : null}
      {version.note && noteLabel(version) !== 'Why' ? (
        <Exact label={noteLabel(version)} text={version.note} />
      ) : version.note ? (
        <p className="h-dim">Why: {version.note}</p>
      ) : null}
    </>
  );
}

/**
 * A sheet beside the page, over its right side under the top. "Close" and the Escape key close it. On a narrow
 * screen it takes the whole width.
 */
export function Sheet(props: {
  readonly title: string;
  readonly onClose: () => void;
  readonly children: ReactNode;
}): ReactElement {
  const { onClose } = props;
  useEffect(() => {
    const close = (event: KeyboardEvent): void => {
      if (event.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', close);
    return () => {
      document.removeEventListener('keydown', close);
    };
  }, [onClose]);
  return (
    <aside className="h-sheet" aria-label={props.title}>
      <div className="h-sheet-head">
        <h2>{props.title}</h2>
        <button type="button" className="linkbtn" onClick={onClose}>
          Close
        </button>
      </div>
      {props.children}
    </aside>
  );
}

/**
 * The plan: the person's question in full with its earlier versions, the deliverables, the allowances in force, and
 * what the lab has used so far. The lab has no milestones yet, so the plan has none.
 */
export function Plan(props: { readonly lab: LabView; readonly now: Date }): ReactElement {
  const { lab, now } = props;
  // The last version is the question as it is now. The earlier ones show newest first.
  const current = lab.versions.at(-1);
  const earlier = lab.versions.slice(0, -1).reverse();
  const allowances = inForce(lab);
  const spent = spentWords(lab.budget);
  return (
    <>
      <h3 className="h-kicker">Your question</h3>
      <p className="h-whole">{lab.question}</p>
      {current ? <VersionNotes version={current} /> : null}
      {earlier.length > 0 ? (
        <>
          <h3 className="h-kicker">Earlier versions</h3>
          <ol className="h-list">
            {earlier.map((version) => (
              <li key={version.post ?? 'first'}>
                <time className="h-dim" dateTime={version.at}>
                  {dayClock(version.at, now)}
                </time>
                <p>{version.question}</p>
                <VersionNotes version={version} />
              </li>
            ))}
          </ol>
        </>
      ) : null}
      {lab.deliverables.length > 0 ? (
        <>
          <h3 className="h-kicker">Your deliverables</h3>
          <ul className="h-list">
            {lab.deliverables.map((item) => (
              <li key={item.id}>
                <p>{item.text}</p>
                <p className="h-dim">{stateLine(item, now)}</p>
              </li>
            ))}
          </ul>
        </>
      ) : null}
      {allowances.length > 0 ? (
        <>
          <h3 className="h-kicker">Allowances in force</h3>
          <ul className="h-list">
            {allowances.map((view) => (
              <li key={view.allowance}>
                <p>{allowanceHeading(view.terms, lab.agents)}</p>
                <p className="h-dim">{usedLine(view, now)}</p>
              </li>
            ))}
          </ul>
        </>
      ) : null}
      <h3 className="h-kicker">So far</h3>
      <p className="h-fact">{soFarLine(lab, now)}</p>
      {spent ? <p className="h-fact">{spent}</p> : null}
      <p className="h-fact">{endLine(lab, now)}</p>
    </>
  );
}

/**
 * What closed without the person's answer, newest first: who asked and when, the first sentence, and when it closed
 * with the asker's closing words as the asker's own. The first sentence leads to the item in its thread, and the
 * closing words lead to their post.
 */
export function WhatClosed(props: { readonly lab: LabView; readonly now: Date }): ReactElement {
  const { lab, now } = props;
  return (
    <ul className="h-list h-closed">
      {(lab.missed ?? []).map((item) => (
        <li key={item.post}>
          <p className="h-said">
            <Asker agents={lab.agents} id={item.agent} />
            <span className="h-dim">{asked(item.since, now)}</span>
          </p>
          <p>
            <a href={href({ page: 'thread', id: item.thread, post: item.post })}>
              {firstSentence(item.what)}
            </a>
          </p>
          <p className="h-dim">
            {closedLine(item, now)}
            {item.closing ? (
              <>
                {' '}
                <b>{authorName(lab.agents, item.closing.author)}</b>:{' '}
                <a
                  className="h-closing"
                  href={href({ page: 'thread', id: item.closing.thread, post: item.closing.id })}
                >
                  {uncut(item.closing.text)}
                </a>
              </>
            ) : null}
          </p>
        </li>
      ))}
    </ul>
  );
}
