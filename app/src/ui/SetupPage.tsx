import { useEffect, useId, useState } from 'react';
import type { FormEvent, ReactElement } from 'react';

import type { Api } from '../api/client.ts';
import type { HarnessOption, SetupView, StartChoices } from '../api/types.ts';
import { duration } from '../model/format.ts';
import {
  MAX_AGENTS,
  addSeat,
  agentCount,
  allOnCall,
  changeSeat,
  chosenGrant,
  firstSeats,
  initials,
  kindsLine,
  modelSummary,
  needsModel,
  newSeat,
  oneFamily,
  removeSeat,
  setupChoices,
  startLine,
  startRequest,
  step,
  tooLong,
  workCount,
} from '../model/setup.ts';
import type { Budget, Seat } from '../model/setup.ts';
import { messageOf } from '../api/client.ts';
import { BudgetFields, budgetOf, budgetText } from './Limits.tsx';
import type { BudgetText } from './Limits.tsx';
import { SeatFields } from './SeatForm.tsx';

interface TimeChoice {
  readonly minutes: number | null;
  readonly label: string;
}

const TIMES: readonly TimeChoice[] = [
  { minutes: null, label: 'No limit' },
  { minutes: 30, label: '30 min' },
  { minutes: 60, label: '1 hour' },
  { minutes: 120, label: '2 hours' },
  { minutes: 240, label: '4 hours' },
];

/** Milliseconds between reads of the setup while Verifold asks the harnesses what they offer. */
const PROBE_POLL = 1000;

/** What a new lab starts with when the server sends no choices: nothing, until the setup is read again. */
const NO_CHOICES: StartChoices = {
  agents: [],
  spare_seats: { seats: 0, choices: [] },
  auto_mode: true,
  minutes: null,
  budget_tokens: null,
  budget_dollars: null,
  notes: [],
};

/**
 * The start of a lab: one box for the question, the Start button, and one line that says what starts. "Change" opens
 * the choices behind the line: the agents, the desk, auto mode, the time, the spend, and saving them.
 */
export function SetupPage(props: {
  readonly api: Api;
  readonly setup: SetupView;
  readonly onStarted: () => void;
  /** Read the setup again. */
  readonly onRefresh: () => void;
}): ReactElement {
  const choices = props.setup.choices ?? NO_CHOICES;
  const [question, setQuestion] = useState('');
  const [open, setOpen] = useState(false);
  const [picks, setPicks] = useState(() => firstSeats(props.setup.harnesses, choices));
  const [spare, setSpare] = useState(choices.spare_seats.seats);
  const [autoMode, setAutoMode] = useState(choices.auto_mode);
  const [minutes, setMinutes] = useState<number | null>(choices.minutes);
  const [budget, setBudget] = useState(() =>
    budgetText({ tokens: choices.budget_tokens, dollars: choices.budget_dollars }),
  );
  const [starting, setStarting] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const chosenBudget = budgetOf(budget);
  const grant = chosenGrant(picks, spare, choices.spare_seats.choices);
  const long = tooLong(question);
  const ready = props.setup.harnesses.some((option) => option.available);
  const probing = props.setup.harnesses.some((option) => option.probing);
  const { onRefresh } = props;

  useEffect(() => {
    if (!probing) return undefined;
    const timer = setTimeout(onRefresh, PROBE_POLL);
    return () => clearTimeout(timer);
  }, [probing, props.setup, onRefresh]);

  const blocked =
    starting ||
    workCount(picks) === 0 ||
    !question.trim() ||
    long !== null ||
    picks.some(needsModel) ||
    chosenBudget === null;

  const start = (event: FormEvent): void => {
    event.preventDefault();
    if (blocked) return;
    setStarting(true);
    setError(null);
    props.api
      .start(startRequest(question, picks, autoMode, minutes, chosenBudget, grant))
      .then(props.onStarted, (failure: unknown) => {
        setError(messageOf(failure));
        setStarting(false);
      });
  };

  const save = (): void => {
    setSaved(null);
    setSaveError(null);
    props.api
      .settings()
      .then((view) =>
        props.api.changeSetting({
          // Only the file for all projects holds a grant of spare seats, and a start takes all of it.
          level: 'all',
          key: 'setup',
          // The setup does not show the record of findings, so the save keeps the saved choice of it.
          value: setupChoices(
            picks,
            autoMode,
            minutes,
            chosenBudget ?? undefined,
            view.all_projects.defaults.findings_record,
            grant,
          ),
          revisions: { project: view.project.revision, all_projects: view.all_projects.revision },
        }),
      )
      .then(
        () => {
          setSaved('Saved. New labs start with these choices.');
          // The app reads the setup again, so the next visit to this screen starts with the saved choices.
          props.onRefresh();
        },
        (failure: unknown) => setSaveError(messageOf(failure)),
      );
  };

  const line = startLine({
    seats: picks,
    harnesses: props.setup.harnesses,
    folder: props.setup.folder,
    grant,
    autoMode,
    minutes,
    budget: chosenBudget ?? { tokens: null, dollars: null },
  });
  return (
    <div className="narrow setup">
      <form className="startbox" onSubmit={start}>
        <textarea
          aria-label="The lab's question"
          placeholder="What should the lab work on?"
          // The box is all that the screen asks for, so it takes the keys at once.
          autoFocus
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) start(event);
          }}
        />
        <button
          className="btn primary"
          type="submit"
          disabled={blocked}
          aria-keyshortcuts="Meta+Enter Control+Enter"
        >
          {starting ? 'Starting' : 'Start'}
        </button>
      </form>
      {long ? (
        <p className="error" role="alert">
          {long}
        </p>
      ) : null}
      <p className="startline">
        {line}
        {ready ? (
          <>
            {' '}
            <button
              className="linkbtn"
              type="button"
              aria-expanded={open}
              onClick={() => setOpen((was) => !was)}
            >
              Change
            </button>
          </>
        ) : null}
      </p>
      {error ? (
        <p className="error" role="alert">
          {error}
        </p>
      ) : null}
      {open ? (
        <Choices
          api={props.api}
          setup={props.setup}
          notes={choices.notes}
          picks={picks}
          onPicks={setPicks}
          spare={{
            count: spare,
            kinds: kindsLine(choices.spare_seats.choices, props.setup.harnesses),
            onCount: setSpare,
          }}
          grant={grant}
          autoMode={autoMode}
          onAutoMode={setAutoMode}
          minutes={minutes}
          onMinutes={setMinutes}
          budget={budget}
          chosenBudget={chosenBudget}
          onBudget={setBudget}
          onSave={save}
          saved={saved}
          saveError={saveError}
        />
      ) : null}
    </div>
  );
}

/** The choices behind the line under the box, as the setup had them, and the way to save them for new labs. */
function Choices(props: {
  readonly api: Api;
  readonly setup: SetupView;
  readonly notes: readonly string[];
  readonly picks: readonly Seat[];
  readonly onPicks: (change: (old: readonly Seat[]) => readonly Seat[]) => void;
  readonly spare: SpareChoice;
  readonly grant: ReturnType<typeof chosenGrant>;
  readonly autoMode: boolean;
  readonly onAutoMode: (on: boolean) => void;
  readonly minutes: number | null;
  readonly onMinutes: (minutes: number | null) => void;
  readonly budget: BudgetText;
  readonly chosenBudget: Budget | null;
  readonly onBudget: (budget: BudgetText) => void;
  readonly onSave: () => void;
  /** What the last save did, or `null`. */
  readonly saved: string | null;
  readonly saveError: string | null;
}): ReactElement {
  const { picks, onPicks } = props;
  const total = agentCount(picks);
  const working = workCount(picks);
  const desk = picks.findIndex((seat) => seat.desk);
  const deskSeat = picks[desk];
  const family = oneFamily(picks, props.setup.harnesses);
  // A saved time limit that isn't one of the usual ones gets a button of its own.
  const [times] = useState<readonly TimeChoice[]>(() =>
    TIMES.some((time) => time.minutes === props.minutes)
      ? TIMES
      : [...TIMES, { minutes: props.minutes, label: duration(props.minutes ?? 0) }],
  );

  return (
    <div className="choices">
      {props.setup.defaults_from ? (
        <p className="quiet">
          These choices come from <code>{props.setup.defaults_from}</code>.
        </p>
      ) : null}
      {props.notes.map((note) => (
        <p className="quiet" key={note}>
          {note}
        </p>
      ))}
      <section className="section">
        <h2>Agents</h2>
        <p className="sub">
          Each agent uses your own sign-in and settings for its harness. A seat is one model of a
          harness, with a role if you give it one.
        </p>
        <div className="rows harnesses">
          {props.setup.harnesses.map((option) => (
            <HarnessSeats
              key={option.name}
              option={option}
              // The desk has a section of its own.
              seats={picks.flatMap((seat, index) =>
                seat.harness === option.name && !seat.desk ? [[seat, index] as const] : [],
              )}
              full={total >= MAX_AGENTS}
              spare={props.spare}
              onStep={(index, change) => onPicks((old) => step(old, index, change))}
              onSeat={(index, changed) => onPicks((old) => changeSeat(old, index, changed))}
              onAdd={() => onPicks((old) => addSeat(old, option.name))}
              onRemove={(index) => onPicks((old) => removeSeat(old, index))}
            />
          ))}
        </div>
      </section>

      {deskSeat ? (
        <section className="section">
          <h2>The desk</h2>
          <p className="sub">
            The desk is the agent that you talk to. It answers you in the desk chat and acts on your
            word, and it does none of the lab’s work. It is one more agent, and it takes a turn only
            when you write to it.
          </p>
          <DeskRow
            harnesses={props.setup.harnesses}
            seat={deskSeat}
            onSeat={(changed) => onPicks((old) => changeSeat(old, desk, changed))}
          />
        </section>
      ) : null}

      <section className="section">
        <h3>Can your agents run in auto mode?</h3>
        <p className="sub">
          In auto mode each harness decides its own requests, with its own protections. If not, the
          requests that a harness sends come to you.
        </p>
        <div className="choice">
          <button
            type="button"
            aria-pressed={props.autoMode}
            onClick={() => props.onAutoMode(true)}
          >
            <b>Yes, use auto mode</b>
            <span>Requests that auto mode does not cover still come to you.</span>
          </button>
          <button
            type="button"
            aria-pressed={!props.autoMode}
            onClick={() => props.onAutoMode(false)}
          >
            <b>No, ask me</b>
            <span>Agents keep your usual mode and wait for your answer.</span>
          </button>
        </div>
      </section>

      <section className="section">
        <h3>How long may the agents work?</h3>
        <p className="sub">You can give the lab more time while it runs.</p>
        <div className="filters">
          {times.map((time) => (
            <button
              key={time.label}
              type="button"
              aria-pressed={props.minutes === time.minutes}
              onClick={() => props.onMinutes(time.minutes)}
            >
              {time.label}
            </button>
          ))}
        </div>
      </section>

      <section className="section">
        <h3>How much may the agents spend?</h3>
        <p className="sub">
          Optional. At a budget the agents stop, as at the time limit, until you raise it. You can
          change it while the lab runs.
        </p>
        <BudgetFields value={props.budget} onChange={props.onBudget} />
      </section>

      {picks.some(needsModel) ? (
        <p className="quiet">A seat with “Other…” needs a model ID before the lab starts.</p>
      ) : null}
      {allOnCall(picks) ? (
        <p className="quiet">
          Every seat is on call, so no agent starts until a post names one. Your first post in the
          lab can do that.
        </p>
      ) : null}
      {family ? (
        <p className="quiet">
          Every seat is of one model family, {family}. An independent check is a check by an agent
          of another family, and without one no result can stand as held up.
        </p>
      ) : null}
      <p className="savechoices">
        <button className="linkbtn" type="button" disabled={working === 0} onClick={props.onSave}>
          Save these choices for new labs
        </button>
      </p>
      {props.saved ? (
        <p className="quiet" role="status">
          {props.saved}
        </p>
      ) : null}
      {props.saveError ? (
        <p className="error" role="alert">
          {props.saveError}
        </p>
      ) : null}
    </div>
  );
}

/**
 * The setup's desk: its harness and the seat form, with the harness's own default until the person changes it. The
 * form has no way to remove the desk or to give it another seat. Another seat becomes the desk from its own menu.
 */
function DeskRow(props: {
  readonly harnesses: readonly HarnessOption[];
  readonly seat: Seat;
  readonly onSeat: (seat: Seat) => void;
}): ReactElement | null {
  const { seat } = props;
  const harnessId = useId();
  const ready = props.harnesses.filter((option) => option.available);
  const option = ready.find((harness) => harness.name === seat.harness);
  if (!option) return null;
  return (
    <div className="rows harnesses">
      <div className="hrow">
        <span className="f-face plain" aria-hidden="true">
          {initials(option.title)}
        </span>
        <div>
          <span className="hn">{option.title}</span>
        </div>
        <details className="modelpick">
          {/* The section says that this seat is the desk, so its summary needs no mark. */}
          <summary>{modelSummary({ ...seat, desk: false }, option.offer, option.family)}</summary>
          <div className="menu">
            <label htmlFor={harnessId}>Harness</label>
            <select
              id={harnessId}
              value={seat.harness}
              onChange={(event) => props.onSeat({ ...newSeat(event.target.value), desk: true })}
            >
              {ready.map((harness) => (
                <option key={harness.name} value={harness.name}>
                  {harness.title}
                </option>
              ))}
            </select>
            <SeatFields option={option} seat={seat} onSeat={props.onSeat} held />
          </div>
        </details>
      </div>
    </div>
  );
}

/** One harness on the setup screen: its seats, and the way to add another seat with another model. */
function HarnessSeats(props: {
  readonly option: HarnessOption;
  /** The harness's seats, each with its place among all the seats. */
  readonly seats: readonly (readonly [Seat, number])[];
  /** The lab has as many agents as it can start. */
  readonly full: boolean;
  /** The grant of spare seats, which the coordinator's seat shows. */
  readonly spare: SpareChoice;
  readonly onStep: (index: number, change: number) => void;
  readonly onSeat: (index: number, seat: Seat) => void;
  readonly onAdd: () => void;
  readonly onRemove: (index: number) => void;
}): ReactElement {
  const { option } = props;
  return (
    <>
      {props.seats.map(([seat, index], place) => (
        <div className={place === 0 ? 'hrow' : 'hrow more'} key={index}>
          {place === 0 ? (
            <span className="f-face plain" aria-hidden="true">
              {initials(option.title)}
            </span>
          ) : (
            <span />
          )}
          <div>
            {place === 0 ? (
              <span className="hn">{option.title}</span>
            ) : (
              <span className="quiet">Seat {place + 1}</span>
            )}
            {option.available ? null : <span className="missing">Not found on this computer</span>}
            {props.seats.length > 1 ? (
              <button
                className="linkbtn missing"
                type="button"
                onClick={() => props.onRemove(index)}
              >
                Remove seat
              </button>
            ) : null}
          </div>
          <div className="stepper">
            <button
              type="button"
              aria-label={`One fewer ${option.title} agent`}
              disabled={seat.count === 0}
              onClick={() => props.onStep(index, -1)}
            >
              −
            </button>
            <output aria-live="polite" aria-label={`${option.title} agents`}>
              {seat.count}
            </output>
            <button
              type="button"
              aria-label={`One more ${option.title} agent`}
              disabled={!option.available || props.full || (seat.coordinator && seat.count > 0)}
              onClick={() => props.onStep(index, 1)}
            >
              +
            </button>
          </div>
          {option.available ? (
            <details className="modelpick">
              <summary>{modelSummary(seat, option.offer, option.family)}</summary>
              <div className="menu">
                <SeatFields
                  option={option}
                  seat={seat}
                  onSeat={(changed) => props.onSeat(index, changed)}
                />
              </div>
            </details>
          ) : null}
          {option.available && seat.coordinator && seat.count > 0 ? (
            <SpareRow {...props.spare} />
          ) : null}
          {option.available && place === props.seats.length - 1 ? (
            <button className="linkbtn addseat" type="button" onClick={props.onAdd}>
              Add a seat with another model
            </button>
          ) : null}
        </div>
      ))}
    </>
  );
}

/** How many agents the coordinator may add by itself, and the kinds of seat that it may add, in words. */
interface SpareChoice {
  readonly count: number;
  readonly kinds: string;
  readonly onCount: (count: number) => void;
}

/** The number of agents that the coordinator may add by itself, on the row of the coordinator's seat. */
function SpareRow(props: SpareChoice): ReactElement {
  const id = useId();
  return (
    <div className="spare">
      <label htmlFor={id}>Agents that it may add by itself</label>
      <input
        id={id}
        type="number"
        min={0}
        max={MAX_AGENTS}
        value={props.count}
        onChange={(event) => {
          const count = Math.trunc(Number(event.target.value));
          props.onCount(Number.isFinite(count) ? Math.max(0, Math.min(MAX_AGENTS, count)) : 0);
        }}
      />
      {props.count > 0 && props.kinds ? <span>Each one runs {props.kinds}.</span> : null}
    </div>
  );
}
