import { useId, useState } from 'react';
import type { ReactElement } from 'react';

import type { Api } from '../api/client.ts';
import { messageOf } from '../api/client.ts';
import type { HarnessOption, LabView, Offer, OptionValue, Power } from '../api/types.ts';
import { MAX_REVIEWER_SEATS, seatsValue } from '../model/settings.ts';
import { OTHER_MODEL, effortsOf, menuEntries, modeEntries, withModel } from '../model/setup.ts';
import type { MenuEntry, Seat } from '../model/setup.ts';
import { reviewerLine } from '../model/status.ts';
import { PowerChoices } from './PowerChoices.tsx';
import { useReadOnly } from './ReadOnly.tsx';

/** The facts that the person can state about a seat. */
export interface Facts {
  readonly role: string;
  readonly family: string;
  readonly onCall: boolean;
  readonly coordinator: boolean;
  /** The powers that the person switches on for the coordinator from the start. */
  readonly powers?: readonly Power[];
  /** Whether the seat is the lab's desk. Only a seat that Verifold starts can be the desk. */
  readonly desk?: boolean;
  /** Whether the seat is an acting seat. Only a seat that Verifold starts can be one. */
  readonly acting?: boolean;
}

/**
 * The fields of one seat: the model, the effort, and the mode that its harness offers, and then the seat's facts.
 * The setup screen and the form that adds an agent to a lab that runs both show it.
 */
export function SeatFields(props: {
  readonly option: HarnessOption;
  readonly seat: Seat;
  readonly onSeat: (seat: Seat) => void;
  /** The seat is the setup's desk, which holds no other seat, so only its role and family follow the menus. */
  readonly held?: boolean;
}): ReactElement {
  const { option, seat } = props;
  return (
    <>
      {option.probing ? (
        <p>Asking {option.title} what it offers.</p>
      ) : option.offer ? (
        <Offered title={option.title} offer={option.offer} pick={seat} onPick={props.onSeat} />
      ) : (
        <Typed title={option.title} pick={seat} onPick={props.onSeat} />
      )}
      <FactFields
        value={seat}
        family={option.family}
        onChange={props.onSeat}
        desk
        held={props.held ?? false}
      />
    </>
  );
}

/**
 * The fields for a seat's facts: its role, its model family, whether it is on call, whether it is the coordinator's,
 * and, for a seat that Verifold starts, whether it is the desk.
 */
export function FactFields<T extends Facts>(props: {
  readonly value: T;
  /** The family that the seat has when the person states none. */
  readonly family: string;
  readonly onChange: (value: T) => void;
  /** Whether the seat can be the desk. An invited agent cannot. */
  readonly desk?: boolean;
  /** The seat is the desk already, which holds no other seat, so the fields hold only its role and family. */
  readonly held?: boolean;
}): ReactElement {
  const { value } = props;
  const roleId = useId();
  const familyId = useId();
  return (
    <>
      <label htmlFor={roleId}>Role</label>
      <input
        id={roleId}
        maxLength={40}
        placeholder="None. Such as: driver"
        value={value.role}
        onChange={(event) => props.onChange({ ...value, role: event.target.value })}
      />
      <label htmlFor={familyId}>Model family</label>
      <input
        id={familyId}
        maxLength={40}
        placeholder={props.family}
        value={value.family}
        onChange={(event) => props.onChange({ ...value, family: event.target.value })}
      />
      {props.held ? null : (
        <>
          <label className="check">
            <input
              type="checkbox"
              checked={value.onCall}
              onChange={(event) => props.onChange({ ...value, onCall: event.target.checked })}
            />
            On call. Only a post that names it wakes it.
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={value.coordinator}
              onChange={(event) => props.onChange({ ...value, coordinator: event.target.checked })}
            />
            Coordinator. A lab has one.
          </label>
        </>
      )}
      {value.coordinator ? (
        <PowerChoices
          value={value.powers ?? []}
          onChange={(powers) => props.onChange({ ...value, powers })}
        />
      ) : null}
      {props.desk && !props.held ? (
        <label className="check">
          <input
            type="checkbox"
            checked={value.desk ?? false}
            onChange={(event) => props.onChange({ ...value, desk: event.target.checked })}
          />
          Desk. It answers you in the desk chat and acts on your word. A lab has one. The desk takes
          a turn only when you write to it.
        </label>
      ) : null}
      {props.desk && !props.held ? (
        <label className="check">
          <input
            type="checkbox"
            checked={value.acting ?? false}
            onChange={(event) => props.onChange({ ...value, acting: event.target.checked })}
          />
          Acting. It acts in the world with a key of its own, and only it can hold an allowance.
        </label>
      ) : null}
    </>
  );
}

/** The menus for a harness that told Verifold what it offers. Each menu holds only what the harness reported. */
function Offered(props: {
  readonly title: string;
  readonly offer: Offer;
  readonly pick: Seat;
  readonly onPick: (pick: Seat) => void;
}): ReactElement {
  const { offer, pick } = props;
  const typedId = useId();
  const listed = menuEntries(offer.models, offer.model, pick.typed ? '' : pick.model);
  // The harness can accept a model that it does not list, so the last entry lets the person type one.
  const models = listed.length > 0 ? [...listed, { value: OTHER_MODEL, label: 'Other…' }] : [];
  const levels = effortsOf(offer, pick.model);
  const efforts = menuEntries(levels.values, levels.current, pick.effort);
  const modes = modeEntries(offer, pick.mode);
  return (
    <>
      {models.length + efforts.length + modes.length === 0 ? (
        <p>{props.title} offers no model, effort, or mode choices.</p>
      ) : null}
      <Menu
        label="Model"
        entries={models}
        value={pick.typed ? OTHER_MODEL : pick.model}
        onChange={(model) => props.onPick(withModel(pick, offer, model))}
      />
      {pick.typed ? (
        <>
          <label htmlFor={typedId}>Model ID</label>
          <input
            id={typedId}
            maxLength={200}
            placeholder={`As ${props.title} names it`}
            value={pick.model}
            onChange={(event) => props.onPick({ ...pick, model: event.target.value })}
          />
          {pick.model.trim() ? null : <p>Type the model’s ID, or choose a model from the list.</p>}
        </>
      ) : null}
      <Menu
        label="Effort"
        entries={efforts}
        value={pick.effort}
        onChange={(effort) => props.onPick({ ...pick, effort })}
      />
      <Modes
        entries={modes}
        modes={offer.modes}
        value={pick.mode}
        onChange={(mode) => props.onPick({ ...pick, mode })}
      />
    </>
  );
}

/**
 * The harness's modes as a choice of one, each with the harness's own name and its own description, or nothing when
 * the harness offers none. The descriptions are the harness's text, so they show as text.
 */
export function Modes(props: {
  readonly entries: readonly MenuEntry[];
  readonly modes: readonly OptionValue[];
  readonly value: string;
  readonly onChange: (value: string) => void;
  /** The heading of the choice. */
  readonly label?: string;
}): ReactElement | null {
  const name = useId();
  if (props.entries.length === 0) return null;
  return (
    <fieldset className="s-modes">
      <legend>{props.label ?? 'Mode'}</legend>
      {props.entries.map((entry) => {
        const description = props.modes.find((mode) => mode.value === entry.value)?.description;
        return (
          <label key={entry.value} className="s-mode">
            <input
              type="radio"
              name={name}
              value={entry.value}
              checked={props.value === entry.value}
              onChange={() => {
                props.onChange(entry.value);
              }}
            />
            <span>
              <b>{entry.label}</b>
              {description ? <small>{description}</small> : null}
            </span>
          </label>
        );
      })}
    </fieldset>
  );
}

/** One menu of a harness's values, or nothing when the harness offers none. */
function Menu(props: {
  readonly label: string;
  readonly entries: readonly MenuEntry[];
  readonly value: string;
  readonly onChange: (value: string) => void;
}): ReactElement | null {
  const id = useId();
  if (props.entries.length === 0) return null;
  return (
    <>
      <label htmlFor={id}>{props.label}</label>
      <select id={id} value={props.value} onChange={(event) => props.onChange(event.target.value)}>
        {props.entries.map((entry) => (
          <option key={entry.value} value={entry.value}>
            {entry.label}
          </option>
        ))}
      </select>
    </>
  );
}

/** The fields for a harness that didn't tell Verifold what it offers: the person types the model, effort, and mode. */
function Typed(props: {
  readonly title: string;
  readonly pick: Seat;
  readonly onPick: (pick: Seat) => void;
}): ReactElement {
  const { pick } = props;
  const modelId = useId();
  const effortId = useId();
  const modeId = useId();
  return (
    <>
      <label htmlFor={modelId}>Model</label>
      <input
        id={modelId}
        placeholder="Your default"
        value={pick.model}
        onChange={(event) => props.onPick({ ...pick, model: event.target.value })}
      />
      <label htmlFor={effortId}>Effort</label>
      <input
        id={effortId}
        placeholder="Your default"
        value={pick.effort}
        onChange={(event) => props.onPick({ ...pick, effort: event.target.value })}
      />
      <label htmlFor={modeId}>Mode</label>
      <input
        id={modeId}
        placeholder="Your auto mode answer"
        value={pick.mode}
        onChange={(event) => props.onPick({ ...pick, mode: event.target.value })}
      />
      <p>Leave a field blank to keep your own setting for {props.title}.</p>
    </>
  );
}

/**
 * What the member list says when no agent holds the coordinator seat, and the person's switch for it: agents may
 * take the seat, or the person closed it.
 */
export function CoordinatorSeat(props: {
  readonly api: Api;
  readonly open: boolean;
  readonly onChange: () => void;
}): ReactElement {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // A lab that is open to read says how the seat stands, and offers no change.
  const readOnly = useReadOnly();
  const change = (): void => {
    setBusy(true);
    setError(null);
    props.api.setCoordinatorSeat(!props.open).then(
      () => {
        setBusy(false);
        props.onChange();
      },
      (failure: unknown) => {
        setBusy(false);
        setError(messageOf(failure));
      },
    );
  };
  return (
    <p className="f-where">
      {props.open
        ? 'No coordinator. Agents may take the seat.'
        : 'No coordinator. You closed the seat.'}{' '}
      {readOnly ? null : (
        <button className="linkbtn" type="button" disabled={busy} onClick={change}>
          {props.open ? 'Close the seat' : 'Let agents take it'}
        </button>
      )}
      {error ? (
        <span className="error" role="alert">
          {' '}
          {error}
        </span>
      ) : null}
    </p>
  );
}

/**
 * How many reviewer seats the lab has and how many are free, and the person's way to set the number or to let it
 * follow the lab's size again.
 */
export function ReviewerSeats(props: {
  readonly api: Api;
  readonly lab: LabView;
  readonly onChange: () => void;
}): ReactElement {
  const { lab } = props;
  const [text, setText] = useState(String(lab.reviewer_seats));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const id = useId();
  const readOnly = useReadOnly();
  const seats = seatsValue(text);
  const valid = typeof seats === 'number';
  // A lab that is open to read says how many reviewer seats it has, and offers no change.
  if (readOnly) return <p className="f-where">{reviewerLine(lab)}</p>;
  const set = (value: number | null): void => {
    setBusy(true);
    setError(null);
    props.api.setReviewerSeats(value).then(
      () => {
        setBusy(false);
        props.onChange();
      },
      (failure: unknown) => {
        setBusy(false);
        setError(messageOf(failure));
      },
    );
  };
  return (
    <details className="f-each f-reviewers">
      <summary>
        {reviewerLine(lab)} <u>Change</u>
      </summary>
      <div className="f-add">
        <label htmlFor={id}>Reviewer seats</label>
        <input
          id={id}
          type="number"
          min={0}
          max={MAX_REVIEWER_SEATS}
          value={text}
          onChange={(event) => {
            setText(event.target.value);
          }}
        />
        <button
          type="button"
          disabled={busy || !valid || seats === lab.reviewer_seats_set}
          onClick={() => {
            if (valid) set(seats);
          }}
        >
          Set
        </button>
        {lab.reviewer_seats_set === null ? null : (
          <button
            className="linkbtn"
            type="button"
            disabled={busy}
            onClick={() => {
              set(null);
            }}
          >
            Follow the lab’s size
          </button>
        )}
        {error ? (
          <span className="error" role="alert">
            {error}
          </span>
        ) : null}
      </div>
    </details>
  );
}
