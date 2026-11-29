import { useId, useState } from 'react';
import type { ReactElement } from 'react';

import type { Api } from '../api/client.ts';
import { messageOf } from '../api/client.ts';
import type { AllowanceView, LabView, PostView } from '../api/types.ts';
import {
  NOTHING_DONE,
  actionAmount,
  actionMark,
  actionWordsNote,
  allowanceHeading,
  allowanceKicker,
  allowanceOf,
  closingLine,
  draftFacts,
  holderName,
  isAction,
  meterPercent,
  missedHeading,
  missedRow,
  recordedNote,
  requestWords,
  shownAllowances,
  stoppedLine,
  usedLine,
  usedShort,
} from '../model/allowances.ts';
import { inForce } from '../model/dashboard.ts';
import { deskOf } from '../model/desk.ts';
import type { ActionPost } from '../model/allowances.ts';
import { clock } from '../model/format.ts';
import { href } from '../model/route.ts';
import { useReadOnly } from './ReadOnly.tsx';

/**
 * Runs one press of the person, shows that it runs, and shows why the server refused it.
 *
 * In a lab that is open to read, no press can do anything: `busy` holds for good and `run` runs nothing, so every
 * control that waits while a press runs is off.
 */
export function usePress(): {
  /** Whether a press runs now, or the lab is open to read. A control is off while it holds. */
  readonly busy: boolean;
  readonly error: string | null;
  readonly run: (press: () => Promise<unknown>) => void;
} {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const readOnly = useReadOnly();
  const run = (press: () => Promise<unknown>): void => {
    if (readOnly) return;
    setBusy(true);
    setError(null);
    press().then(
      () => {
        setBusy(false);
      },
      (failure: unknown) => {
        setBusy(false);
        setError(messageOf(failure));
      },
    );
  };
  return { busy: busy || readOnly, error, run };
}

/** Why the server refused the person's press, while it did. */
export function Refusal(props: { readonly error: string | null }): ReactElement | null {
  return props.error ? (
    <p className="error" role="alert">
      {props.error}
    </p>
  ) : null;
}

/** The note that says what the board does about an allowance, and what it does not do. */
export function RecordedNote(props: { readonly name: string }): ReactElement {
  return (
    <p className="a-note">
      <b>Recorded, not enforced.</b> {recordedNote(props.name)}
    </p>
  );
}

/**
 * One allowance. A draft shows its terms and the person's press that starts it. An allowance that the person started
 * is one line with its meter, which opens to what it allowed, its actions, and the presses that end it and, while the
 * status line has none, pause every action.
 */
export function AllowanceCard(props: {
  readonly api: Api;
  readonly view: AllowanceView;
  readonly lab: LabView;
  readonly now: Date;
  readonly reload: () => void;
  /** Lets the person tell the desk what to change in a draft. Without it, the draft has no such control. */
  readonly onChange?: () => void;
  /** Whether an allowance that the person started shows opened. Without it, only a stopped one does. */
  readonly open?: boolean;
}): ReactElement {
  const { api, view, lab, now } = props;
  const press = usePress();
  // A lab that is open to read takes no press, so the card shows its facts and none of its buttons.
  const readOnly = useReadOnly();
  const name = holderName(lab.agents, view.terms.holder);
  const heading = allowanceHeading(view.terms, lab.agents);
  const done = (call: () => Promise<unknown>): void => {
    press.run(() => call().then(props.reload));
  };
  if (view.state === 'draft') {
    return (
      <section className="a-card a-draft" aria-label={`Draft allowance: ${heading}`}>
        <p className="a-kicker">{allowanceKicker(view)}</p>
        <h3>{heading}</h3>
        <ul className="a-facts">
          {draftFacts(view.terms, now).map((fact) => (
            <li key={fact}>{fact}</li>
          ))}
        </ul>
        <div className="a-row">
          {readOnly ? null : (
            <button
              type="button"
              className="btn primary"
              disabled={press.busy}
              onClick={() => {
                done(() => api.startAllowance(view.allowance));
              }}
            >
              Confirm allowance
            </button>
          )}
          {props.onChange && !readOnly ? (
            <button type="button" className="btn" onClick={props.onChange}>
              Change
            </button>
          ) : null}
        </div>
        <Refusal error={press.error} />
        <RecordedNote name={name} />
      </section>
    );
  }
  const live = view.state === 'in_force' || view.stopped;
  const paused = lab.actions_paused ?? null;
  // The status line has the press that pauses every action while an allowance is in force. Otherwise it is here.
  const pause = live && inForce(lab).length === 0 && !readOnly;
  return (
    <details
      className={`a-card a-live${view.stopped ? ' a-stopped' : ''}`}
      aria-label={`Allowance: ${heading}`}
      open={props.open ?? view.stopped}
    >
      <summary>
        <span className="a-line">
          <b>{heading}</b>
          <span className="a-used">{usedShort(view)}</span>
        </span>
        <span
          className="a-meter"
          role="meter"
          aria-label="Used of the allowance"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(meterPercent(view))}
        >
          <i style={{ width: `${String(meterPercent(view))}%` }} />
        </span>
      </summary>
      <p className="a-kicker">{allowanceKicker(view)}</p>
      <p className="a-used">{usedLine(view, now)}</p>
      {view.stopped ? <p className="a-stop">{stoppedLine(name)}</p> : null}
      {view.actions.length > 0 ? (
        <ul className="a-list">
          {view.actions.map((action) => {
            const mark = actionMark(action);
            return (
              <li key={action.post}>
                <time dateTime={action.at}>{clock(action.at)}</time>
                <span>
                  <a href={href({ page: 'thread', id: action.thread, post: action.post })}>
                    {action.what}
                  </a>{' '}
                  <span className={`a-mark ${mark.tone}`}>{mark.text}</span>
                </span>
                <span className="a-amt">{actionAmount(action, view.terms.unit)}</span>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="a-none">No action yet.</p>
      )}
      {live ? (
        <>
          <div className="a-row">
            {pause ? (
              <button
                type="button"
                className={paused === null ? 'btn a-pause' : 'btn'}
                disabled={press.busy}
                onClick={() => {
                  done(() => api.pauseActions(paused === null));
                }}
              >
                {paused === null ? 'Pause all actions' : 'Let actions go on'}
              </button>
            ) : null}
            {readOnly ? null : (
              <button
                type="button"
                className="btn"
                disabled={press.busy}
                onClick={() => {
                  done(() => api.endAllowance(view.allowance));
                }}
              >
                End allowance
              </button>
            )}
          </div>
          <p className="a-undo">
            {paused === null ? '' : `You paused every action at ${clock(paused)}. `}An action
            already taken cannot be undone here.
          </p>
        </>
      ) : null}
      <Refusal error={press.error} />
      <RecordedNote name={name} />
    </details>
  );
}

/**
 * The allowances that the lab page shows beside the wall: each one in force or stopped, and the drafts that wait in
 * a lab without a desk. With a desk, a draft shows in the desk's chat, under the person's words that it rests on.
 */
export function Allowances(props: {
  readonly api: Api;
  readonly lab: LabView;
  readonly now: Date;
  readonly reload: () => void;
  readonly onChange?: () => void;
}): ReactElement | null {
  const desk = deskOf(props.lab.agents) !== null;
  const shown = shownAllowances(props.lab).filter((view) => !(desk && view.state === 'draft'));
  if (shown.length === 0) return null;
  return (
    <div className="a-stack">
      {shown.map((view) => (
        <AllowanceCard
          key={view.allowance}
          api={props.api}
          view={view}
          lab={props.lab}
          now={props.now}
          reload={props.reload}
          {...(props.onChange ? { onChange: props.onChange } : {})}
        />
      ))}
    </div>
  );
}

/**
 * One action that waits for the person: what, what it can lose, why it needs the person, and when its offer ends,
 * with the answers and the person's own words. A press on an answer only picks it, and "Send answer" sends it with
 * the words, because an action can spend money. Words without a pick are not a yes.
 */
export function ActionRequest(props: {
  readonly api: Api;
  readonly item: PostView & { readonly post: ActionPost };
  readonly lab: LabView;
  readonly now: Date;
  readonly reload: () => void;
}): ReactElement {
  const { item, lab, now } = props;
  const press = usePress();
  const [pick, setPick] = useState<boolean | null>(null);
  const [said, setSaid] = useState('');
  const saidId = useId();
  const readOnly = useReadOnly();
  const words = requestWords(item, allowanceOf(lab, item.post), lab.agents, now);
  const facts = (
    <ul className="a-facts">
      <li>{words.wants}</li>
      <li>{words.loses}</li>
      <li className="a-ends">{words.ends}</li>
    </ul>
  );
  const thread = (
    <a href={href({ page: 'thread', id: item.post.thread, post: item.post.id })}>See the thread</a>
  );
  // A lab that is open to read takes no answer, so the card shows what waits and no way to answer it.
  if (readOnly) {
    return (
      <section className="a-card a-need" aria-label={words.heading}>
        <h3>{words.heading}</h3>
        {facts}
        <div className="a-row">{thread}</div>
      </section>
    );
  }
  const ready = pick !== null || said.trim() !== '';
  const send = (): void => {
    if (ready) press.run(() => props.api.decideAction(item.post.id, pick, said).then(props.reload));
  };
  const choice = (yes: boolean, label: string): ReactElement => (
    <button
      type="button"
      className="btn"
      aria-pressed={pick === yes}
      disabled={press.busy}
      onClick={() => {
        setPick(pick === yes ? null : yes);
      }}
    >
      {label}
    </button>
  );
  return (
    <section className="a-card a-need" aria-label={words.heading}>
      <h3>{words.heading}</h3>
      {facts}
      <div className="a-row">
        {choice(true, 'Allow this action')}
        {choice(false, 'No')}
      </div>
      <div className="own">
        <label htmlFor={saidId}>Answer in your own words</label>
        <textarea
          id={saidId}
          value={said}
          placeholder="Your answer"
          onChange={(event) => {
            setSaid(event.target.value);
          }}
        />
        <p className="note">{actionWordsNote(holderName(lab.agents, item.post.author))}</p>
      </div>
      <div className="a-row">
        <button
          type="button"
          className="btn primary"
          disabled={press.busy || !ready}
          onClick={send}
        >
          {press.busy ? 'Sending' : 'Send answer'}
        </button>
        {thread}
      </div>
      <Refusal error={press.error} />
    </section>
  );
}

/**
 * The fold of the asks and actions that stopped waiting before the person answered. Nothing was done for them. Each
 * one shows its asker's own words after the end, when the asker wrote any.
 */
export function MissedFold(props: {
  readonly lab: LabView;
  readonly now: Date;
}): ReactElement | null {
  const missed = props.lab.missed ?? [];
  if (missed.length === 0) return null;
  return (
    <details className="a-fold">
      <summary>
        <u>{missedHeading(missed, props.lab.person_wrote_at, props.now)}</u>
      </summary>
      <p className="a-fold-note">{NOTHING_DONE}</p>
      <ul>
        {missed.map((item) => (
          <li key={item.post}>
            <a href={href({ page: 'thread', id: item.thread, post: item.post })}>
              {missedRow(item, props.lab.agents, props.now)}
            </a>
            {item.closing ? (
              <p className="a-fold-closing">
                <a href={href({ page: 'thread', id: item.closing.thread, post: item.closing.id })}>
                  {closingLine(item.closing, props.lab.agents)}
                </a>
              </p>
            ) : null}
          </li>
        ))}
      </ul>
    </details>
  );
}

/**
 * The actions that wait for the person, as cards beside the wall, and the fold of what the person missed. The other
 * things that wait for the person stay rows that lead to the page of what needs them.
 */
export function ActionNeeds(props: {
  readonly api: Api;
  readonly needs: readonly PostView[];
  readonly lab: LabView;
  readonly now: Date;
  readonly reload: () => void;
}): ReactElement | null {
  const actions = props.needs.filter(isAction);
  if (actions.length === 0 && (props.lab.missed ?? []).length === 0) return null;
  return (
    <div className="a-stack">
      {actions.length > 0 ? (
        <p className="a-kicker">Actions wait for you · {actions.length}</p>
      ) : null}
      {actions.map((item) => (
        <ActionRequest
          key={item.post.id}
          api={props.api}
          item={item}
          lab={props.lab}
          now={props.now}
          reload={props.reload}
        />
      ))}
      <MissedFold lab={props.lab} now={props.now} />
    </div>
  );
}
