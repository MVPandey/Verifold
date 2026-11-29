import { useContext, useEffect, useRef, useState } from 'react';
import type { MouseEvent, ReactElement, ReactNode } from 'react';

import type { Api } from '../api/client.ts';
import type {
  AgentView,
  DeskView,
  Invitation,
  LabView,
  PostView,
  QuestionVersion,
  ThreadSummary,
} from '../api/types.ts';
import { author } from '../model/agents.ts';
import { titlesOf } from '../model/box.ts';
import { coordinatorOf } from '../model/coordinator.ts';
import type { Tab } from '../model/coordinator.ts';
import { hasDashboard, inForce } from '../model/dashboard.ts';
import { deskOf } from '../model/desk.ts';
import { ago, dayClock } from '../model/format.ts';
import { asked, closedLine, firstSentence, soFarLine, toldSince, uncut } from '../model/home.ts';
import type { NextStep } from '../model/home.ts';
import { pictureLook } from '../model/identity.ts';
import { hasMap } from '../model/map.ts';
import { personReply } from '../model/posts.ts';
import { noteLabel, revisedBy } from '../model/question.ts';
import { shownAs } from '../model/roles.ts';
import { href, place } from '../model/route.ts';
import type { PageProps } from './hooks.ts';
import { AllowanceCard } from './Allowances.tsx';
import { CoordinatorSeat } from './Coordinator.tsx';
import { HeadlineChoice } from './Dashboard.tsx';
import { DeliverDoor, Deliverables } from './Deliverables.tsx';
import { QuestionForm, ReadingCard, ReportCard } from './LabPage.tsx';
import { Words } from './Markdown.tsx';
import { Exact } from './parts.tsx';
import { Picture, Profiles, RolePicture } from './Picture.tsx';
import { useReadOnly } from './ReadOnly.tsx';
import { RoundOpener, RoundPanel } from './Rounds.tsx';
import { DeedLine, DeskFace } from './Talk.tsx';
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
 * The plan: what the lab works to, with the person's controls for it. The question in full, with "Edit", which puts
 * the lab page's form in its place, and its earlier versions. How the lab reads the question, as the lab page's card
 * has it, with its reply box in a lab without a desk. The headline number with its milestones, as the Dashboard tab
 * names them, and who named it. What the person told the lab through the desk since. The deliverables, as the lab
 * page's line that opens their panel. The allowances in force, each with its meter and the way to end it. Then what
 * the lab has used so far. When the lab ends and what it spent are in the sheet "Time and agents". A lab that is open
 * to read takes no new question, so the question has no "Edit" there.
 */
export function Plan(props: {
  readonly lab: LabView;
  readonly now: Date;
  readonly api: Api;
  readonly reload: () => void;
  /** The lab's reading of the question, or `null` while no agent posted one. */
  readonly reading?: PostView | null;
  /** The desk chat with the desk's actions, or `null` in a lab without a desk. */
  readonly desk?: DeskView | null;
  /** The lab's threads, for the titles of the threads where the desk acted. */
  readonly threads?: readonly ThreadSummary[];
}): ReactElement {
  const { lab, now, api, reload } = props;
  const [editing, setEditing] = useState(false);
  const [deliverables, setDeliverables] = useState(false);
  // The last version is the question as it is now. The earlier ones show newest first.
  const current = lab.versions.at(-1);
  const earlier = lab.versions.slice(0, -1).reverse();
  const allowances = inForce(lab);
  const told = toldSince(props.desk);
  const readOnly = useReadOnly();
  return (
    <>
      <h3 className="h-kicker">
        Your question
        {editing || readOnly ? null : (
          <button
            type="button"
            className="linkbtn h-edit"
            aria-label="Edit the question"
            onClick={() => {
              setEditing(true);
            }}
          >
            Edit
          </button>
        )}
      </h3>
      {editing ? (
        <QuestionForm
          question={lab.question}
          onSave={async (text, note) => {
            await api.reviseQuestion(text, note);
            reload();
          }}
          onClose={() => {
            setEditing(false);
          }}
        />
      ) : (
        <p className="h-whole">{lab.question}</p>
      )}
      {current && !editing ? <VersionNotes version={current} /> : null}
      <div className="h-part">
        <ReadingCard
          reading={props.reading ?? null}
          agents={lab.agents}
          opened={lab.opened_at}
          now={now}
          // With a desk, the person corrects the reading through the desk, in the box at the foot.
          onReply={
            deskOf(lab.agents)
              ? undefined
              : async (text, to) => {
                  const request = personReply(text, to);
                  if (request) await api.post(request);
                  reload();
                }
          }
        />
      </div>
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
      <div className="h-part">
        <HeadlineChoice api={api} lab={lab} now={now} reload={reload} />
      </div>
      {told.length > 0 ? (
        <>
          <h3 className="h-kicker">What you told the lab since</h3>
          <ol className="h-list h-told">
            {told.map(({ item, actions }) => (
              <li key={item.post.id}>
                <p className="h-said">
                  <b>You</b>
                  <time className="h-dim" dateTime={item.at}>
                    {ago(item.at, now)}
                  </time>
                </p>
                <blockquote className="h-yours">
                  <p>{item.post.text}</p>
                  {item.post.body ? <Words text={item.post.body} /> : null}
                </blockquote>
                {actions.map((action, index) => (
                  <p key={`${item.post.id}-${String(index)}`} className="t-deed">
                    <DeskFace agents={lab.agents} />
                    <DeedLine
                      action={action}
                      agents={lab.agents}
                      titles={titlesOf(props.threads ?? [])}
                    />
                  </p>
                ))}
              </li>
            ))}
          </ol>
        </>
      ) : null}
      <h3 className="h-kicker">Your deliverables</h3>
      <div className="h-part">
        <DeliverDoor
          list={lab.deliverables}
          open={deliverables}
          onToggle={() => {
            setDeliverables(!deliverables);
          }}
        />
        {deliverables ? (
          <Deliverables
            api={api}
            list={lab.deliverables}
            removed={lab.removed_deliverables}
            lab={lab}
            agents={lab.agents}
            now={now}
            reload={reload}
            onClose={() => {
              setDeliverables(false);
            }}
          />
        ) : null}
      </div>
      {allowances.length > 0 ? (
        <>
          <h3 className="h-kicker">Allowances in force</h3>
          <div className="h-part">
            {allowances.map((view) => (
              <AllowanceCard
                key={view.allowance}
                api={api}
                view={view}
                lab={lab}
                now={now}
                reload={reload}
              />
            ))}
          </div>
        </>
      ) : null}
      <h3 className="h-kicker">So far</h3>
      <p className="h-fact">{soFarLine(lab, now, props.threads)}</p>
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
 * The sheet "Time and agents": the controls that run the lab, as the lab page has them. The panels of its top bar: the
 * lab's end with more time and the stop, its budget and its disk limit, and its limits of tokens per hour, then the
 * member list with the seats and the ways to add and to invite an agent, where the person also chooses an agent's seat
 * as the desk. Then the coordinator's seat with its conversation, its log of moves, and its powers, the newest report
 * of where the lab is, as the lab page's card with its author, the control that opens a round with the newest round
 * under it, and the links to the lab's other pages: the wall of all the threads, the map, the dashboard, the norms, and
 * the settings. A press on a member opens its profile.
 *
 * `data` names the agents as the first screen does. `step` is the control that a press elsewhere on the page opened
 * the sheet for: it scrolls into view and takes the focus.
 */
export function Running(
  props: PageProps & {
    readonly invitation: Invitation | null;
    readonly onInvitation: (invitation: Invitation | null) => void;
    readonly step: NextStep | null;
  },
): ReactElement {
  const { api, data, now, step } = props;
  const { lab } = data;
  const onChange = data.reload;
  const [tab, setTab] = useState<Tab | null>(null);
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
        threads={data.threads}
        harnesses={data.setup?.harnesses ?? []}
        now={now}
        invitation={props.invitation}
        onInvitation={props.onInvitation}
      />
      {/* The rail of the lab page styles these parts, so they stand in its class here. The report is no part of it. */}
      {coordinatorOf(lab.agents) ? (
        <div className="f-steer h-steer">
          <h3 className="h-kicker">The coordinator</h3>
          <CoordinatorSeat api={api} data={data} now={now} tab={tab} onTab={setTab} />
        </div>
      ) : null}
      {data.report ? <ReportCard report={data.report} agents={lab.agents} now={now} /> : null}
      <div className="f-steer h-steer">
        <h3 className="h-kicker">Rounds</h3>
        <RoundOpener
          round={lab.round}
          now={now}
          onOpen={async (request) => {
            await api.post(request);
            onChange();
          }}
        />
        <RoundPanel round={lab.round} agents={lab.agents} now={now} />
      </div>
      <h3 className="h-kicker">Other pages</h3>
      <p className="h-pages">
        <a href={href({ page: 'wall' })}>All threads</a>
        {hasMap(data.map) ? <a href={href({ page: 'map' })}>Map</a> : null}
        {hasDashboard(lab) ? <a href={href({ page: 'dashboard' })}>Dashboard</a> : null}
        <a href={href({ page: 'norms' })}>Norms</a>
        <a href={href({ page: 'settings' })}>Settings</a>
      </p>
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
