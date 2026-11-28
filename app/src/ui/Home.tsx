import { useId, useState } from 'react';
import type { FormEvent, ReactElement } from 'react';

import type { Api } from '../api/client.ts';
import type { AgentView, LabView } from '../api/types.ts';
import { authorName } from '../model/agents.ts';
import { isAction, stoppedAllowances } from '../model/allowances.ts';
import {
  ageLine,
  closedHeading,
  closedSentence,
  closing,
  firstSentence,
  hasMore,
  needItems,
  numberLine,
} from '../model/home.ts';
import type { Closing, NeedItem } from '../model/home.ts';
import { pauses } from '../model/needs.ts';
import { choiceGroups, harnessRequest, personAnswer } from '../model/posts.ts';
import { href } from '../model/route.ts';
import type { PageProps } from './hooks.ts';
import { ActionRequest, AllowanceCard, Refusal, usePress } from './Allowances.tsx';
import { RequestNeed } from './Coordinator.tsx';
import { Words } from './Markdown.tsx';
import { HarnessAsk } from './parts.tsx';
import { Asker, Plan, Sheet, WhatClosed } from './Plan.tsx';

/** An answer that the person gave on this page. Its line stays until the person leaves the page. */
export interface Answered {
  readonly post: string;
  /** The asker's name. */
  readonly name: string;
  /** The choice that the person pressed, or the first line of the person's words. */
  readonly text: string;
}

/**
 * The lab's first screen: the top with the question, the lab's age, "The plan", and the headline number, then what
 * needs the person. The rest of the lab is on the lab page for now.
 */
export function Home(props: PageProps): ReactElement {
  const { data, now } = props;
  const { lab } = data;
  const [sheet, setSheet] = useState<'plan' | 'closed' | null>(null);
  const [answered, setAnswered] = useState<readonly Answered[]>([]);
  const number = numberLine(lab.headline_number, now);
  const close = (): void => {
    setSheet(null);
  };
  return (
    <div className="h-frame">
      <header className="h-top">
        <div className="h-in">
          <div className="h-bar">
            <h1 className="h-question">{lab.question}</h1>
            <span className="h-ran">{ageLine(lab, now)}</span>
            <button
              type="button"
              className="linkbtn h-link"
              aria-expanded={sheet === 'plan'}
              onClick={() => {
                setSheet(sheet === 'plan' ? null : 'plan');
              }}
            >
              The plan
            </button>
          </div>
          {number ? (
            <p className="h-number">
              <b>{number.value}</b>
              <span>{number.checked}</span>
            </p>
          ) : null}
        </div>
        {sheet === 'plan' ? (
          <Sheet title="The plan" onClose={close}>
            <Plan lab={lab} now={now} />
          </Sheet>
        ) : sheet === 'closed' ? (
          <Sheet title={closedHeading((lab.missed ?? []).length)} onClose={close}>
            <WhatClosed lab={lab} now={now} />
          </Sheet>
        ) : null}
      </header>
      <main className="h-in h-main">
        <NeedsYou
          {...props}
          answered={answered}
          onAnswered={(answer) => {
            setAnswered((old) => [...old, answer]);
            data.reload();
          }}
          onClosed={() => {
            setSheet('closed');
          }}
        />
        <p className="h-more">
          <a href={href({ page: 'lab' })}>Go to the lab page</a>
        </p>
      </main>
    </div>
  );
}

/**
 * Everything that waits for the person. The item that closes first stands in full, and each other one takes one
 * line, which a press opens in place of the one that was open. With nothing open, it says so and counts the
 * questions that closed without the person's answer.
 */
export function NeedsYou(
  props: PageProps & {
    readonly answered: readonly Answered[];
    readonly onAnswered: (answer: Answered) => void;
    readonly onClosed: () => void;
  },
): ReactElement {
  const { api, data, now } = props;
  const { lab } = data;
  const [chosen, choose] = useState<string | null>(null);
  // Any answer of the person ends an ask's wait, so an answered ask leaves the list before the lab loads again.
  const done = new Set(props.answered.map((answer) => answer.post));
  const items = needItems(data.needs, lab).filter((need) => !done.has(need.item.post.id));
  // An allowance whose actions passed its total stopped its holder, and only the person lets it go on.
  const stopped = stoppedAllowances(lab);
  const open = items.find((need) => need.item.post.id === chosen) ?? items[0] ?? null;
  const waiting = items.length + stopped.length > 0;
  const sentence = closedSentence((lab.missed ?? []).length, lab);
  return (
    <section className="h-sec">
      <h2 className={`h-label${waiting ? ' waits' : ''}`}>Needs you</h2>
      <div className="h-body">
        {props.answered.map((answer) => (
          <p key={answer.post} className="h-answered">
            <b>You answered {answer.name}:</b> {answer.text}
          </p>
        ))}
        {stopped.map((view) => (
          <AllowanceCard
            key={view.allowance}
            api={api}
            view={view}
            lab={lab}
            now={now}
            reload={data.reload}
          />
        ))}
        {items.map((need) =>
          need === open ? (
            <Full key={need.item.post.id} {...props} need={need} />
          ) : (
            <Row
              key={need.item.post.id}
              need={need}
              agents={lab.agents}
              now={now}
              onOpen={() => {
                choose(need.item.post.id);
              }}
            />
          ),
        )}
        {waiting ? null : (
          <div className="h-nothing">
            <p className="h-lead">Nothing needs you now.</p>
            {sentence ? (
              <>
                <p>{sentence}</p>
                <button type="button" className="linkbtn h-link" onClick={props.onClosed}>
                  See what closed
                </button>
              </>
            ) : null}
          </div>
        )}
      </div>
    </section>
  );
}

/**
 * One item in full. An agent's own ask is the new card, which one press answers. A request of a harness, a request
 * for a move, and an action keep the step where the person reads it all and confirms: a permission can be broad,
 * and an action can spend money.
 */
function Full(
  props: PageProps & { readonly need: NeedItem; readonly onAnswered: (answer: Answered) => void },
): ReactElement | null {
  const { api, data, now, need } = props;
  const { item } = need;
  switch (need.kind) {
    case 'ask':
      return (
        <AskCard
          need={need}
          api={api}
          agents={data.lab.agents}
          now={now}
          onAnswered={props.onAnswered}
        />
      );
    case 'harness':
      return (
        <HarnessCard need={need} api={api} lab={data.lab} now={now} onAnswered={props.onAnswered} />
      );
    case 'request':
      return <RequestNeed api={api} data={data} now={now} item={item} />;
    case 'action':
      return isAction(item) ? (
        <ActionRequest api={api} item={item} lab={data.lab} now={now} reload={data.reload} />
      ) : null;
  }
}

/** When an item closes: "closes in 13 min" on yellow, or its age and "waits until you answer". */
function When(props: { readonly closing: Closing }): ReactElement {
  const { closing: when } = props;
  return (
    <span className="h-when">
      {when.asked ? <span className="h-since">{when.asked}</span> : null}
      <span className={`h-pill${when.ends ? ' ends' : ''}`}>{when.text}</span>
    </span>
  );
}

/** One item in one line: who asks, when it closes, and its first sentence. A press opens it in full. */
function Row(props: {
  readonly need: NeedItem;
  readonly agents: readonly AgentView[];
  readonly now: Date;
  readonly onOpen: () => void;
}): ReactElement {
  const { post, at } = props.need.item;
  return (
    <button type="button" className="h-row" onClick={props.onOpen}>
      <Asker agents={props.agents} id={post.author} />
      <When closing={closing(props.need.ends, at, props.now)} />
      <span className="h-line">{props.need.line}</span>
    </button>
  );
}

/**
 * An agent's own ask in full: who asks, its first sentence, and one button for each of its choices, which answers
 * at once. "Answer in your own words", or "Answer" for an ask without choices, opens a box for the person's words.
 * "read it all" shows the whole ask.
 */
export function AskCard(props: {
  readonly need: NeedItem;
  readonly api: Api;
  readonly agents: readonly AgentView[];
  readonly now: Date;
  readonly onAnswered: (answer: Answered) => void;
}): ReactElement {
  const { post, at } = props.need.item;
  const [whole, setWhole] = useState(false);
  const [writing, setWriting] = useState(false);
  const [words, setWords] = useState('');
  const press = usePress();
  const wordsId = useId();
  const name = authorName(props.agents, post.author);
  const choices = post.kind === 'ask' ? post.choices : [];
  const cut = hasMore(post) && !whole;
  const answer = (choice: string | null, text: string): void => {
    const request = personAnswer(post, choice, text);
    if (request === null) return;
    press.run(async () => {
      await props.api.post(request);
      props.onAnswered({ post: post.id, name, text: request.text });
    });
  };
  const send = (event: FormEvent): void => {
    event.preventDefault();
    if (!press.busy) answer(null, words);
  };
  return (
    <article className="h-ask" aria-label={`${name} asks`}>
      <div className="h-head">
        <Asker agents={props.agents} id={post.author} />
        <span className="h-asks">asks</span>
        {cut ? (
          <button
            type="button"
            className="linkbtn h-link"
            onClick={() => {
              setWhole(true);
            }}
          >
            read it all
          </button>
        ) : null}
        <span className="grow" />
        {choices.length > 0 && !writing ? (
          <button
            type="button"
            className="linkbtn h-link"
            onClick={() => {
              setWriting(true);
            }}
          >
            Answer in your own words
          </button>
        ) : null}
        <When closing={closing(props.need.ends, at, props.now)} />
      </div>
      <p className={`h-q${cut ? ' cut' : ''}`}>{whole ? post.text : firstSentence(post.text)}</p>
      {whole && post.body ? <Words text={post.body} /> : null}
      {choices.length > 0 ? (
        <div className="h-choices">
          {choices.map((choice, index) => (
            <button
              key={`${String(index)}:${choice}`}
              type="button"
              className="h-choice"
              disabled={press.busy}
              onClick={() => {
                answer(choice, '');
              }}
            >
              {choice}
            </button>
          ))}
        </div>
      ) : writing ? null : (
        <div className="h-choices">
          <button
            type="button"
            className="h-choice plain"
            onClick={() => {
              setWriting(true);
            }}
          >
            Answer
          </button>
        </div>
      )}
      {writing ? (
        <form className="h-write" onSubmit={send}>
          <p className="h-to">
            <label htmlFor={wordsId}>
              Your answer to {name}: <b>{firstSentence(post.text)}</b>
            </label>
            <button
              type="button"
              className="linkbtn h-link"
              onClick={() => {
                setWriting(false);
              }}
            >
              Cancel
            </button>
          </p>
          <textarea
            id={wordsId}
            value={words}
            placeholder="Your answer"
            rows={2}
            onChange={(event) => {
              setWords(event.target.value);
            }}
          />
          <div className="h-write-row">
            <span>It goes to {name}.</span>
            <button type="submit" className="btn primary" disabled={press.busy || !words.trim()}>
              Answer
            </button>
          </div>
        </form>
      ) : null}
      <Refusal error={press.error} />
    </article>
  );
}

/**
 * A request of an agent's harness in full: what the harness asks, in the boxes of `HarnessAsk`, and its answers.
 * A press on an answer only picks it, and "Send answer" sends it, because a permission can be broad.
 */
function HarnessCard(props: {
  readonly need: NeedItem;
  readonly api: Api;
  readonly lab: LabView;
  readonly now: Date;
  readonly onAnswered: (answer: Answered) => void;
}): ReactElement {
  const { item } = props.need;
  const { post, at } = item;
  const [choice, setChoice] = useState<string | null>(null);
  const [words, setWords] = useState('');
  const press = usePress();
  const wordsId = useId();
  const name = authorName(props.lab.agents, post.author);
  const permission = harnessRequest(post) === 'permission';
  const choices = post.kind === 'ask' ? post.choices : [];
  // A request of a harness shows from its recorded data, never from the body's text.
  const shown = post.kind === 'ask' ? (post.shown ?? null) : null;
  const send = (): void => {
    const request = personAnswer(post, choice, words);
    if (request === null) return;
    press.run(async () => {
      await props.api.post(request);
      props.onAnswered({ post: post.id, name, text: request.text });
    });
  };
  return (
    <section className="nitem open h-harness" aria-label={`${name}: ${post.text}`}>
      <div className="nh">
        <Asker agents={props.lab.agents} id={post.author} />
        <span className="kind">
          {permission ? 'Permission request' : 'Question from its harness'}
        </span>
        <span className="grow" />
        <When closing={closing(props.need.ends, at, props.now)} />
      </div>
      <div className="nbody">
        <p className="nq">
          {permission ? post.text.replace(/^Permission needed:\s*/, '') : post.text}
        </p>
        {shown ? (
          <HarnessAsk shown={shown} name={name} />
        ) : post.body ? (
          <Words text={post.body} />
        ) : null}
        {pauses(item, props.lab) ? (
          <p className="blocking">
            <span className="dot wait" /> {name} is paused until you answer.
          </p>
        ) : null}
        {choiceGroups(choices, shown).map((group) => (
          <div key={group.label ?? 'choices'}>
            {group.label ? <p className="says">{group.label}</p> : null}
            <div className="opts">
              {group.options.map((option) => (
                <button
                  key={option.key}
                  type="button"
                  aria-pressed={choice === option.label}
                  onClick={() => {
                    setChoice(choice === option.label ? null : option.label);
                  }}
                >
                  {option.label}
                </button>
              ))}
            </div>
          </div>
        ))}
        <div className="own">
          <label htmlFor={wordsId}>
            {choices.length > 0 ? 'Or answer in your own words' : 'Your answer'}
          </label>
          <textarea
            id={wordsId}
            value={words}
            placeholder="Your answer"
            onChange={(event) => {
              setWords(event.target.value);
            }}
          />
          {permission ? (
            <p className="note">
              Your words go to {name} with the option you pick. Without an option, Verifold reads
              your words: the name of an option picks it, a plain “yes” allows once, and a “no”
              rejects. Any other answer leaves the request open.
            </p>
          ) : null}
        </div>
        <div className="nactions">
          <button
            className="btn primary"
            type="button"
            disabled={press.busy || (choice === null && !words.trim())}
            onClick={send}
          >
            {press.busy ? 'Sending' : 'Send answer'}
          </button>
          <a href={href({ page: 'thread', id: post.thread, post: post.id })}>See the thread</a>
        </div>
        <Refusal error={press.error} />
      </div>
    </section>
  );
}
