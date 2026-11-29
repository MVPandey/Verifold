import { useEffect, useState } from 'react';
import type { FormEvent, ReactElement } from 'react';

import type { AgentView, PostView, ThreadView } from '../api/types.ts';
import { authorName } from '../model/agents.ts';
import {
  boxPost,
  boxWords,
  commentable,
  deskBand,
  restTarget,
  targetKey,
  titlesOf,
} from '../model/box.ts';
import type { Band as BandFacts, Target } from '../model/box.ts';
import { ago } from '../model/format.ts';
import { firstSentence } from '../model/home.ts';
import type { Answered } from '../model/home.ts';
import { Refusal, usePress } from './Allowances.tsx';
import type { PageProps } from './hooks.ts';
import { useReadOnly } from './ReadOnly.tsx';
import { DeedLine, DeskFace } from './Talk.tsx';
import type { Titles } from './Talk.tsx';

/** The ID of the box's text area, so that a press elsewhere on the page can put the cursor in it. */
export const BOX = 'h-box';

/**
 * The foot of the lab's first screen: the band with the person's newest exchange with the desk while it is fresh,
 * and the one box where the person writes, with its target.
 *
 * The box writes to the desk, or to the whole lab in a lab without a desk. With a thread open, two choices above it
 * pick a comment in that thread or the desk, and the thread is chosen when it opens. An ask that the person answers
 * in words sets the box to the answer until the person sends it or presses "Cancel". The button's word and the line
 * under the box change with the target, and the box keeps a draft for each target, so words written for one place do
 * not go to another. "Your talk with the desk" under the box opens the whole talk beside the page.
 *
 * A lab that is open to read takes no words, so its foot has no box, no target, and no band, which holds the person's
 * newest message only while it is fresh. "Your talk with the desk" stays, to read the whole talk.
 */
export function Box(
  props: PageProps & {
    /** The thread that the person has open on the page, or `null`. */
    readonly thread: ThreadView | null;
    /** The agent's ask that the person answers in words, or `null`. */
    readonly answering: PostView | null;
    readonly onCancel: () => void;
    readonly onAnswered: (answer: Answered) => void;
    /** Open or close the whole talk with the desk beside the page. */
    readonly onTalk: () => void;
    readonly talkOpen: boolean;
  },
): ReactElement {
  const { api, data, now, answering } = props;
  const { lab } = data;
  const [drafts, setDrafts] = useState<ReadonlyMap<string, string>>(() => new Map());
  // The thread where the person chose the desk over a comment. A thread that opens takes a comment first.
  const [away, setAway] = useState<string | null>(null);
  const press = usePress();
  const readOnly = useReadOnly();
  const open = props.thread && commentable(props.thread) ? props.thread : null;
  const rest = restTarget(lab, data.desk, open);
  const target: Target = answering
    ? { kind: 'answer', ask: answering.post }
    : open && away !== open.thread.id
      ? { kind: 'thread', view: open }
      : rest;
  const key = targetKey(target);
  const text = drafts.get(key) ?? '';
  const words = boxWords(target, lab);
  const titles = titlesOf(data.threads);
  const band = deskBand(data.desk, lab.agents, now);
  // Every message between the person and the desk.
  const talk = data.desk?.thread?.posts.length ?? 0;
  const answerId = answering?.post.id ?? null;
  useEffect(() => {
    // A press on "Answer" or "Answer in your own words" puts the cursor in the box.
    if (answerId) document.getElementById(BOX)?.focus();
  }, [answerId]);
  const talkLink =
    talk > 0 ? (
      <button
        type="button"
        className="linkbtn h-link b-talk"
        aria-expanded={props.talkOpen}
        onClick={props.onTalk}
      >
        Your talk with the desk ({talk})
      </button>
    ) : null;
  if (readOnly) {
    return (
      <footer className="h-foot">
        <div className="h-in b-read">{talkLink}</div>
      </footer>
    );
  }

  const keep = (value: string | null): void => {
    setDrafts((before) => {
      const after = new Map(before);
      if (value === null) after.delete(key);
      else after.set(key, value);
      return after;
    });
  };
  const send = (event: FormEvent): void => {
    event.preventDefault();
    const request = boxPost(target, text);
    if (request === null || press.busy) return;
    press.run(async () => {
      await api.post(request);
      keep(null);
      if (target.kind === 'answer') {
        props.onAnswered({
          post: target.ask.id,
          name: authorName(lab.agents, target.ask.author),
          text: request.text,
        });
      } else {
        data.reload();
      }
    });
  };

  return (
    <footer className="h-foot">
      <div className="h-in">
        {band ? <Band band={band} agents={lab.agents} titles={titles} now={now} /> : null}
        {target.kind === 'answer' ? (
          <p className="b-to">
            <span>
              Your answer to {authorName(lab.agents, target.ask.author)}:{' '}
              <b>{firstSentence(target.ask.text)}</b>
            </span>
            <button
              type="button"
              className="linkbtn h-link"
              onClick={() => {
                keep(null);
                props.onCancel();
              }}
            >
              Cancel
            </button>
          </p>
        ) : open ? (
          <div className="b-choose" role="group" aria-label="Where your words go">
            <button
              type="button"
              aria-pressed={target.kind === 'thread'}
              onClick={() => {
                setAway(null);
              }}
            >
              Comment in this thread: <b>{open.thread.title}</b>
            </button>
            <button
              type="button"
              aria-pressed={target.kind !== 'thread'}
              onClick={() => {
                setAway(open.thread.id);
              }}
            >
              {rest.kind === 'desk' ? 'Tell the desk' : 'Tell the lab'}
            </button>
          </div>
        ) : null}
        <form className="b-box" onSubmit={send}>
          <textarea
            id={BOX}
            rows={1}
            aria-label={words.placeholder}
            placeholder={words.placeholder}
            value={text}
            onChange={(event) => {
              keep(event.target.value);
            }}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) send(event);
            }}
          />
          <button type="submit" className="btn primary" disabled={press.busy || !text.trim()}>
            {words.button}
          </button>
          <p className="b-hint">{words.hint}</p>
          {talkLink}
        </form>
        <Refusal error={press.error} />
      </div>
    </footer>
  );
}

/**
 * The band above the box: the person's newest message to the desk with its age, one line for each action of the
 * desk on it, and the desk's reply, or after a while without one, how long and what the desk does. On a narrow
 * screen only its newest line shows.
 */
function Band(props: {
  readonly band: BandFacts;
  readonly agents: readonly AgentView[];
  readonly titles: Titles;
  readonly now: Date;
}): ReactElement {
  const { band, agents, now } = props;
  return (
    <ol className="b-band" aria-label="Your newest message to the desk">
      <li>
        <b className="b-you">You</b>
        <span className="b-said">{band.mine.post.text}</span>
        <time dateTime={band.mine.at}>{ago(band.mine.at, now)}</time>
      </li>
      {band.deeds.map((action, index) => (
        <li key={String(index)}>
          <DeskFace agents={agents} />
          <DeedLine action={action} agents={agents} titles={props.titles} />
        </li>
      ))}
      {band.reply ? (
        <li>
          <DeskFace agents={agents} />
          <b>Desk</b>
          <span className="b-said b-reply">{band.reply.post.text}</span>
          <time dateTime={band.reply.at}>{ago(band.reply.at, now)}</time>
        </li>
      ) : null}
      {band.silence ? (
        <li>
          <DeskFace agents={agents} />
          <span className="b-said">{band.silence}</span>
        </li>
      ) : null}
    </ol>
  );
}
