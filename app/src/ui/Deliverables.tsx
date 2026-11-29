import { useId, useState } from 'react';
import type { FormEvent, ReactElement } from 'react';

import { messageOf } from '../api/client.ts';
import type { Api } from '../api/client.ts';
import type {
  AgentView,
  Deliverable,
  DeliverableDecision,
  DeliverableOffer,
  RemovedDeliverable,
} from '../api/types.ts';
import { authorName } from '../model/agents.ts';
import {
  MAX_DELIVERABLES,
  MAX_SENTENCE,
  addHint,
  askHint,
  authorLeft,
  changeHint,
  deliverCounts,
  isNewSentence,
  offerLine,
  offerState,
  removeQuestion,
  removedHeading,
  rerunFact,
  stateLine,
  threadFacts,
} from '../model/deliverables.ts';
import type { LabNow } from '../model/deliverables.ts';
import { dayClock } from '../model/format.ts';
import { href } from '../model/route.ts';
import { Detail } from './Markdown.tsx';
import { Who } from './Picture.tsx';
import { useReadOnly } from './ReadOnly.tsx';

/**
 * The line under the answer that counts the deliverables by state. A press opens the panel beside the wall, and
 * another press closes it.
 */
export function DeliverDoor(props: {
  readonly list: readonly Deliverable[];
  readonly open: boolean;
  readonly onToggle: () => void;
}): ReactElement {
  // A lab that is open to read takes no deliverable, so the door offers none to add.
  const readOnly = useReadOnly();
  return (
    <button
      type="button"
      className={`d-door${props.open ? ' on' : ''}`}
      aria-expanded={props.open}
      onClick={props.onToggle}
    >
      <span className="f-label">Deliverables</span>
      {props.list.length === 0 ? (
        <span className="d-sum">You stated none</span>
      ) : (
        <span className="d-sum">
          {deliverCounts(props.list).map((item) => (
            <span key={item.label}>
              <b>{item.count}</b> {item.label}
            </span>
          ))}
        </span>
      )}
      <u>{props.open ? 'Close' : props.list.length === 0 && !readOnly ? 'Add' : 'Open'}</u>
    </button>
  );
}

/** What the panel needs: the API, the lab's agents and state, the time, and the way to read the lab again. */
interface Shared {
  readonly api: Api;
  readonly agents: readonly AgentView[];
  /** Whether a close stands, and when the agents were last told of a change to the list. */
  readonly lab: LabNow;
  readonly now: Date;
  readonly reload: () => void;
}

/**
 * The panel for the deliverables, in the place where the panel for the coordinator docks. Each deliverable shows
 * the person's sentence, its one state, and the offers for it, each with what the person decided about it.
 * Verifold judges no file: the person accepts an offer, asks for changes, or takes an acceptance back. The foot
 * adds a deliverable. The page that docks the panel makes the room for it.
 */
export function Deliverables(
  props: Shared & {
    readonly list: readonly Deliverable[];
    /** The deliverables that the person removed after agents offered files for them. */
    readonly removed?: readonly RemovedDeliverable[];
    readonly onClose: () => void;
  },
): ReactElement {
  const removed = props.removed ?? [];
  const { api, list, reload } = props;
  const [adding, setAdding] = useState(false);
  // A lab that is open to read takes no deliverable, so the panel lists them and offers no change.
  const readOnly = useReadOnly();
  const full = list.length >= MAX_DELIVERABLES;
  return (
    <aside className="k-panel d-panel" aria-label="Deliverables">
      <header>
        <div>
          <h2 className="d-title">Deliverables</h2>
          <p className="k-prov">
            What you want at the end of the lab. Every agent can read this list.
          </p>
        </div>
        <button type="button" className="linkbtn" onClick={props.onClose}>
          Close
        </button>
      </header>
      <ol className="d-list">
        {list.length === 0 ? (
          <li className="d-empty">
            {readOnly
              ? 'You stated no deliverable.'
              : 'You stated no deliverable. Say what you want to hold at the end, such as a one-page answer or a script that runs the result again. An agent can offer files for it, and you accept an offer or ask for changes.'}
          </li>
        ) : null}
        {list.map((item) => (
          <Item key={item.id} item={item} {...props} />
        ))}
        {removed.length > 0 ? (
          <li className="d-gone">
            <details>
              <summary>
                {removedHeading(removed.length)} <u className="closed">Show</u>
                <u className="opened">Hide</u>
              </summary>
              <ul>
                {removed.map((item) => (
                  <li key={item.id}>
                    <p className="d-note">{item.text}</p>
                    <p className="d-more">
                      Removed at {dayClock(item.removed_at, props.now)}.{' '}
                      <a href={href({ page: 'thread', id: item.thread, post: null })}>
                        Open the thread with its offers
                      </a>
                    </p>
                  </li>
                ))}
              </ul>
            </details>
          </li>
        ) : null}
      </ol>
      <div className="d-foot">
        {readOnly ? null : adding ? (
          <LineForm
            label="A new deliverable"
            placeholder="Say what you want at the end, in one sentence"
            hint={addHint(props.lab)}
            button="Add"
            ready={(text) => isNewSentence(text)}
            onSave={async (text) => {
              await api.addDeliverable(text);
              reload();
            }}
            onClose={() => {
              setAdding(false);
            }}
          />
        ) : (
          <button
            type="button"
            className="d-add"
            disabled={full}
            onClick={() => {
              setAdding(true);
            }}
          >
            {full ? `A lab has ${MAX_DELIVERABLES} deliverables at most` : 'Add a deliverable'}
          </button>
        )}
      </div>
    </aside>
  );
}

/** One deliverable: the sentence with the way to edit it, the state, and each offer with its own state and buttons. */
function Item(props: Shared & { readonly item: Deliverable }): ReactElement {
  const { api, item, reload } = props;
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const readOnly = useReadOnly();
  if (editing) {
    return (
      <li className={`d-${item.state}`}>
        <LineForm
          label="The deliverable"
          start={item.text}
          hint={changeHint(props.lab, props.now)}
          removeQuestion={removeQuestion(item)}
          button="Save"
          ready={(text) => isNewSentence(text, item.text)}
          onSave={async (text) => {
            await api.changeDeliverable(item.id, text);
            reload();
          }}
          onRemove={async () => {
            await api.removeDeliverable(item.id);
            reload();
          }}
          onClose={() => {
            setEditing(false);
          }}
        />
      </li>
    );
  }
  return (
    <li className={`d-${item.state}`}>
      <div className="d-head">
        <p className="d-text">{item.text}</p>
        {readOnly ? null : (
          <button
            type="button"
            className="linkbtn"
            aria-label="Edit this deliverable"
            onClick={() => {
              setEditing(true);
            }}
          >
            Edit
          </button>
        )}
      </div>
      <p className="d-state">
        <i />
        {stateLine(item, props.now)}
      </p>
      {item.offers.map((offer) => (
        <OfferBlock key={offer.post} {...props} offer={offer} onError={setError} />
      ))}
      {item.thread ? (
        <ul className="d-work">
          {threadFacts(item, props.lab.reruns_wanted ?? [], props.agents, props.now).map((fact) => (
            <li key={`${fact.post} ${fact.text}`}>
              {fact.text}{' '}
              <a href={href({ page: 'thread', id: item.thread ?? '', post: fact.post })}>Read it</a>
            </li>
          ))}
        </ul>
      ) : null}
      {item.thread ? (
        <p className="d-more">
          <a href={href({ page: 'thread', id: item.thread, post: null })}>
            Open the thread with every offer
          </a>
        </p>
      ) : null}
      {error ? (
        <p className="error" role="alert">
          {error}
        </p>
      ) : null}
    </li>
  );
}

/**
 * One agent's offer: its files, each of which opens as a page at the version that the agent offered, the agent's
 * note, the detail behind "Read the detail", what the person decided about it, and the person's buttons. A button names the offer by its author. No
 * text of an agent stands inside a sentence of the app or inside a control's name.
 */
function OfferBlock(
  props: Shared & {
    readonly item: Deliverable;
    readonly offer: DeliverableOffer;
    readonly onError: (error: string | null) => void;
  },
): ReactElement {
  const { api, item, offer, reload } = props;
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const id = useId();
  const readOnly = useReadOnly();
  const line = offerLine(offer, props.agents, props.now);
  const by = `the offer by ${authorName(props.agents, offer.by)}`;
  const left = authorLeft(offer, props.agents);
  const rerun = rerunFact(offer, props.lab.reruns_wanted ?? [], props.agents, props.now);
  const doubted = offer.standing === 'disputed' || offer.standing === 'conceded';
  const decide = (decision: DeliverableDecision): void => {
    setBusy(true);
    props.onError(null);
    api
      .decideDeliverable(item.id, decision, offer.post)
      .then(reload, (failure: unknown) => {
        // The server refuses a decision about an offer that its author replaced. The page reads the newer one.
        props.onError(messageOf(failure));
        reload();
      })
      .finally(() => {
        setBusy(false);
      });
  };
  return (
    <div className={`d-offer d-o-${offer.state}`}>
      {offer.files.map((path, index) => (
        <div key={path} className="d-file">
          <Who agents={props.agents} id={offer.by} size={22} dot={false} />
          <span>
            <code id={`${id}-path-${index}`}>{path}</code>
            <small>{line}</small>
          </span>
          <a
            id={`${id}-read-${index}`}
            href={href({ page: 'file', post: offer.post, path })}
            aria-labelledby={`${id}-read-${index} ${id}-path-${index}`}
          >
            Read
          </a>
        </div>
      ))}
      <p className="d-note">{offer.note}</p>
      {/* The detail of the offer, where the person decides about it. The files are in the rows above. */}
      <Detail post={offer.post} body={offer.body ?? ''} files={[]} />
      <p className="d-facts">
        <span className="d-ostate">{offerState(offer, props.now)}</span>
        {left ? <span>Its author left the lab</span> : null}
        {rerun ? <span>{rerun}</span> : null}
        {offer.standing === 'disputed' ? (
          <span className="d-disputed">
            Disputed by an agent
            {item.thread && offer.disputed_by ? (
              <>
                {' '}
                <a href={href({ page: 'thread', id: item.thread, post: offer.disputed_by })}>
                  Read why
                </a>
              </>
            ) : null}
          </span>
        ) : null}
        {offer.standing === 'conceded' ? (
          <span className="d-disputed">
            Its author accepted an objection to it
            {item.thread && offer.conceded_to ? (
              <>
                {' '}
                <a href={href({ page: 'thread', id: item.thread, post: offer.conceded_to })}>
                  Read why
                </a>
              </>
            ) : null}
          </span>
        ) : null}
      </p>
      {asking ? (
        <LineForm
          label="What to change"
          placeholder="Say what you want changed"
          hint={askHint(props.lab)}
          button="Ask for changes"
          most={1000}
          ready={(text) => isNewSentence(text)}
          onSave={async (text) => {
            // The server refuses a request about an offer that its author replaced, or whose author left. The
            // page reads the lab again either way, as after the other decisions.
            await api.decideDeliverable(item.id, 'ask_changes', offer.post, text).finally(reload);
          }}
          onClose={() => {
            setAsking(false);
          }}
        />
      ) : readOnly ? null : (
        <p className="k-buttons">
          {offer.state === 'accepted' ? (
            <button
              type="button"
              disabled={busy}
              aria-label={`Take the acceptance back from ${by}`}
              onClick={() => {
                decide('take_back');
              }}
            >
              Take the acceptance back
            </button>
          ) : (
            <>
              <button
                type="button"
                // An offer that stands disputed or conceded is no primary action.
                className={item.state === 'accepted' || doubted ? undefined : 'go'}
                disabled={busy}
                aria-label={
                  item.state === 'accepted' ? `Accept this one instead, ${by}` : `Accept ${by}`
                }
                onClick={() => {
                  decide('accept');
                }}
              >
                {item.state === 'accepted' ? 'Accept this one instead' : 'Accept'}
              </button>
              {left ? null : (
                <button
                  type="button"
                  disabled={busy}
                  aria-label={`Ask for changes to ${by}`}
                  onClick={() => {
                    setAsking(true);
                  }}
                >
                  Ask for changes
                </button>
              )}
            </>
          )}
        </p>
      )}
    </div>
  );
}

/**
 * A form of one text box: a new deliverable, a new sentence for one, or what to change in an offer. The button
 * is off until `ready` says that the text can go. `onClose` runs after a save and on Cancel. With `onRemove`, the
 * form also removes the deliverable, after the person said so a second time.
 */
function LineForm(props: {
  readonly label: string;
  readonly start?: string;
  readonly placeholder?: string;
  readonly hint: string;
  readonly button: string;
  /** The most characters that the box takes. A deliverable's sentence has the default. */
  readonly most?: number;
  readonly ready: (text: string) => boolean;
  readonly onSave: (text: string) => Promise<void>;
  readonly onRemove?: () => Promise<void>;
  /** What the form asks before it removes the deliverable. */
  readonly removeQuestion?: string;
  readonly onClose: () => void;
}): ReactElement {
  const [text, setText] = useState(props.start ?? '');
  const [busy, setBusy] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const id = useId();
  const ready = props.ready(text) && !busy;
  const run = (work: Promise<void>): void => {
    setBusy(true);
    setError(null);
    work.then(props.onClose, (failure: unknown) => {
      setError(messageOf(failure));
      setBusy(false);
    });
  };
  const save = (event: FormEvent): void => {
    event.preventDefault();
    if (ready) run(props.onSave(text.trim()));
  };
  const { onRemove } = props;
  if (removing && onRemove) {
    return (
      <div className="d-form" role="group" aria-label="Remove the deliverable">
        <p className="d-ask">{props.removeQuestion}</p>
        <div>
          <span className={error ? 'error' : undefined} role={error ? 'alert' : undefined}>
            {error ?? props.hint}
          </span>
          <button
            type="button"
            className="linkbtn"
            onClick={() => {
              setRemoving(false);
            }}
          >
            Keep it
          </button>
          <button
            type="button"
            className="d-go"
            disabled={busy}
            onClick={() => {
              run(onRemove());
            }}
          >
            {busy ? 'Removing' : 'Remove it'}
          </button>
        </div>
      </div>
    );
  }
  return (
    <form className="d-form" onSubmit={save}>
      <label htmlFor={id}>{props.label}</label>
      <textarea
        id={id}
        rows={2}
        value={text}
        maxLength={props.most ?? MAX_SENTENCE}
        placeholder={props.placeholder}
        // The form opens on the person's press, so the box takes the keyboard.
        autoFocus
        onChange={(event) => {
          // A deliverable is one line. A pasted line break becomes a space.
          setText(event.target.value.replace(/\s*\n\s*/g, ' '));
        }}
      />
      <div>
        <span className={error ? 'error' : undefined} role={error ? 'alert' : undefined}>
          {error ?? props.hint}
        </span>
        {onRemove ? (
          <button
            type="button"
            className="linkbtn"
            disabled={busy}
            onClick={() => {
              setRemoving(true);
            }}
          >
            Remove
          </button>
        ) : null}
        <button type="button" className="linkbtn" onClick={props.onClose}>
          Cancel
        </button>
        <button type="submit" className="d-go" disabled={!ready}>
          {busy ? 'Saving' : props.button}
        </button>
      </div>
    </form>
  );
}
