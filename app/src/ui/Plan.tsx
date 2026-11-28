import { useContext, useEffect, useRef } from 'react';
import type { MouseEvent, ReactElement, ReactNode } from 'react';

import type { Api } from '../api/client.ts';
import type {
  AgentView,
  HarnessOption,
  Invitation,
  LabView,
  QuestionVersion,
  ThreadSummary,
} from '../api/types.ts';
import { author } from '../model/agents.ts';
import { allowanceHeading, usedLine } from '../model/allowances.ts';
import { inForce } from '../model/dashboard.ts';
import { stateLine } from '../model/deliverables.ts';
import { dayClock } from '../model/format.ts';
import { asked, closedLine, firstSentence, soFarLine, uncut } from '../model/home.ts';
import type { NextStep } from '../model/home.ts';
import { pictureLook } from '../model/identity.ts';
import { noteLabel, revisedBy } from '../model/question.ts';
import { shownAs } from '../model/roles.ts';
import { href, place } from '../model/route.ts';
import { Exact } from './parts.tsx';
import { Picture, Profiles, RolePicture } from './Picture.tsx';
import { Members, TimePanel } from './Top.tsx';

/**
 * A member's face: the picture of its role on this page, the picture that it chose or that Verifold gave it, or a
 * dashed square with the number of its ID. It has no tooltip, because the tooltip of `Mark` holds the label of the
 * agent's seat, which names its harness and model. `live` puts a green dot at its foot.
 */
export function Face(props: {
  readonly view: AgentView;
  readonly size: number;
  readonly live?: boolean;
}): ReactElement {
  const look = pictureLook(props.view);
  const role = shownAs(props.view);
  const { size } = props;
  return (
    <span className="h-face">
      {role ? (
        <RolePicture role={role} size={size} />
      ) : look.picture ? (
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

/** Return a press that opens an agent's profile over the page, and goes no further, so no row around it opens. */
function useOpen(agentId: string): (event: MouseEvent) => void {
  const { show } = useContext(Profiles);
  return (event) => {
    event.stopPropagation();
    show(agentId);
  };
}

/**
 * An agent's face and its name, as one button that opens its profile. An author that is no member, such as the
 * person or a blind rerun, shows its name alone.
 */
export function Asker(props: {
  readonly agents: readonly AgentView[];
  readonly id: string;
  readonly live?: boolean;
}): ReactElement {
  const who = author(props.agents, props.id);
  const open = useOpen(props.id);
  if (who.kind !== 'member') {
    return (
      <span className="h-asker">
        <b>{who.name}</b>
      </span>
    );
  }
  return (
    <button type="button" className="h-asker h-open" onClick={open}>
      <Face view={who.view} size={20} live={props.live === true} />
      <b>{who.name}</b>
    </button>
  );
}

/** A member's face alone, as a button that opens its profile. The button's name is the agent's. */
export function FaceButton(props: {
  readonly view: AgentView;
  readonly size: number;
  readonly live?: boolean;
}): ReactElement {
  const open = useOpen(props.view.agent.id);
  return (
    <button type="button" className="h-open" aria-label={props.view.agent.name} onClick={open}>
      <Face view={props.view} size={props.size} live={props.live === true} />
    </button>
  );
}

/** An author's name alone: for a member, a button that opens its profile. */
export function NameButton(props: {
  readonly agents: readonly AgentView[];
  readonly id: string;
}): ReactElement {
  const who = author(props.agents, props.id);
  const open = useOpen(props.id);
  if (who.kind !== 'member') return <b>{who.name}</b>;
  return (
    <button type="button" className="h-open h-name" onClick={open}>
      {who.name}
    </button>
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
      // While a profile is open over the page, Escape closes the profile and leaves the sheet.
      if (event.key === 'Escape' && !document.querySelector('.i-over')) onClose();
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
 * what the lab has used so far. The lab has no milestones yet, so the plan has none. What the lab spent and when it
 * ends are in the controls under the plan.
 */
export function Plan(props: { readonly lab: LabView; readonly now: Date }): ReactElement {
  const { lab, now } = props;
  // The last version is the question as it is now. The earlier ones show newest first.
  const current = lab.versions.at(-1);
  const earlier = lab.versions.slice(0, -1).reverse();
  const allowances = inForce(lab);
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
    </>
  );
}

/** Where each control that a lab that ended needs is in the panels of the lab page, which this page reuses as they are. */
const STEP_CONTROLS: Readonly<Record<NextStep, string>> = {
  time: '.timeacts button',
  budget: '.limits input',
  disk: '.limits input[id$="-disk"]',
};

/**
 * The controls that run the lab, under the plan. They are the panels of the lab page's top bar, as they are there:
 * the lab's end with more time and the stop, its budget and its disk limit, and its limits of tokens per hour, then the
 * member list with the seats and the ways to add and to invite an agent. A press on a member opens its profile.
 *
 * `lab` names the agents as the first screen does. `step` is the control that a press elsewhere on the page opened
 * the plan for: it scrolls into view and takes the focus.
 */
export function Running(props: {
  readonly lab: LabView;
  readonly threads: readonly ThreadSummary[];
  readonly harnesses: readonly HarnessOption[];
  readonly now: Date;
  readonly api: Api;
  readonly onChange: () => void;
  readonly invitation: Invitation | null;
  readonly onInvitation: (invitation: Invitation | null) => void;
  readonly step: NextStep | null;
}): ReactElement {
  const { lab, api, onChange, now, step } = props;
  const part = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // On the lab page the member list is a fold of the top bar. Here it is open, one press from the first screen.
    part.current?.querySelector('details.f-members')?.setAttribute('open', '');
  }, []);
  useEffect(() => {
    if (step === null) return;
    const control = part.current?.querySelector<HTMLElement>(STEP_CONTROLS[step]);
    control?.scrollIntoView({ block: 'center' });
    control?.focus();
  }, [step]);
  return (
    <div ref={part} className="h-run">
      <h3 className="h-kicker">Time and limits</h3>
      <TimePanel lab={lab} now={now} api={api} onChange={onChange} />
      <h3 className="h-kicker">Agents</h3>
      <Members
        api={api}
        onChange={onChange}
        lab={lab}
        threads={props.threads}
        harnesses={props.harnesses}
        now={now}
        invitation={props.invitation}
        onInvitation={props.onInvitation}
      />
    </div>
  );
}

/**
 * What closed without the person's answer, newest first: who asked and when, the first sentence, and when it closed
 * with the asker's closing words as the asker's own. The first sentence opens the item in its thread on the same page,
 * and the closing words open their post.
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
            <a href={href(place(undefined, item.thread, item.post))}>{firstSentence(item.what)}</a>
          </p>
          <p className="h-dim">
            {closedLine(item, now)}
            {item.closing ? (
              <>
                {' '}
                <NameButton agents={lab.agents} id={item.closing.author} />:{' '}
                <a
                  className="h-closing"
                  href={href(place(undefined, item.closing.thread, item.closing.id))}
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
