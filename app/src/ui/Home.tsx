import { useState } from 'react';
import type { ReactElement } from 'react';

import type { Api } from '../api/client.ts';
import type { AgentView, Invitation } from '../api/types.ts';
import { authorName } from '../model/agents.ts';
import { isAction, stoppedAllowances } from '../model/allowances.ts';
import { titlesOf } from '../model/box.ts';
import {
  NEXT_WORDS,
  ageLine,
  closedHeading,
  closedSentence,
  closing,
  ended,
  endedLine,
  firstSentence,
  hasMore,
  needItems,
  needKind,
  nextSteps,
  numberLine,
  stoppedAgents,
} from '../model/home.ts';
import type { Answered, Closing, NeedItem, NextStep } from '../model/home.ts';
import { middleOf } from '../model/line.ts';
import type { Middle } from '../model/line.ts';
import { pauses } from '../model/needs.ts';
import { personAnswer } from '../model/posts.ts';
import { byRole } from '../model/roles.ts';
import { href } from '../model/route.ts';
import type { HomeRoute } from '../model/route.ts';
import { linesOf } from '../model/work.ts';
import type { Line } from '../model/work.ts';
import { useThread } from './hooks.ts';
import type { PageProps, ThreadRead } from './hooks.ts';
import { ActionRequest, AllowanceCard, Refusal, usePress } from './Allowances.tsx';
import { Box } from './Box.tsx';
import { RequestNeed } from './Coordinator.tsx';
import { LineView, ThreadPane, stayOnPage } from './Line.tsx';
import { Words } from './Markdown.tsx';
import { NeedCard } from './NeedsPage.tsx';
import { Asker, Plan, Running, Sheet, WhatClosed } from './Plan.tsx';
import { ShownProfile, StartAgain } from './Profile.tsx';
import { Talk } from './Talk.tsx';
import { Today } from './Today.tsx';
import { Work } from './Work.tsx';

/** A sheet beside the page: the plan, what closed without the person's answer, or the talk with the desk. */
type SheetName = 'plan' | 'closed' | 'talk';

/** A sheet that is open, the address where it opened, and for the plan, the control that it opened for. */
interface OpenSheet {
  readonly name: SheetName;
  readonly at: string;
  readonly step: NextStep | null;
}

/** The place of the first screen itself, with no line and no thread open. */
const FIRST: HomeRoute = { page: 'home' };

/** No thread read yet. */
const UNREAD: ThreadRead = { view: null, error: null };

/** Return what the middle of the page shows at a place on it. */
function middleAt(place: HomeRoute, data: PageProps['data']): Middle {
  return middleOf(place, linesOf(data.threads, data.map), data.threads);
}

/** The page at #/home: it reads the thread that its place opens, again at each full load of the lab. */
export function HomePage(props: PageProps & { readonly place: HomeRoute }): ReactElement {
  const { api, data } = props;
  const middle = middleAt(props.place, data);
  const read = useThread(api, middle.kind === 'first' ? null : middle.thread, data.version);
  return <Home {...props} read={read} />;
}

/**
 * The lab's first screen: the top with the question, the lab's age, "The plan", and the headline number, then the
 * middle, and at the foot the one box where the person writes. The top and the foot stay in view, the middle scrolls,
 * and a sheet opens over its right side. The middle is the first screen, with what needs the person, what changed
 * today, and the lab's lines of work, or a line of work with its threads and the thread that is open beside them, or
 * a thread by itself.
 * While a thread is open, the box can comment in it. The plan holds the controls that run the lab: its time, its
 * stop, its budget and limits, and its agents. A press on a face or a name opens that agent's profile over the page.
 *
 * Outside an opened thread, the page names the holder of the desk "Desk" and the holder of the coordinator seat
 * "Coordinator", each with the picture of its role. Inside an opened thread, and on the profile, every agent keeps
 * its own name and picture.
 *
 * `place` is the line or the thread that the address opens, and without it the page is the first screen. `read` is
 * the open thread as the server has it.
 */
export function Home(
  props: PageProps & { readonly place?: HomeRoute; readonly read?: ThreadRead },
): ReactElement {
  const { api, now } = props;
  const { lab } = props.data;
  // The lab as this page shows it outside an opened thread: the two seats by their roles. `props.data` keeps the
  // agents' own names for the thread and the profile.
  const data = { ...props.data, lab: { ...lab, agents: byRole(lab.agents) } };
  const place = props.place ?? FIRST;
  const read = props.read ?? UNREAD;
  const middle = middleAt(place, data);
  // A sheet belongs to the address where it opened. A link that leads elsewhere on the page closes it.
  const [sheetAt, setSheet] = useState<OpenSheet | null>(null);
  const here = href(place);
  const shown = sheetAt?.at === here ? sheetAt : null;
  const sheet = shown?.name ?? null;
  const [answered, setAnswered] = useState<readonly Answered[]>([]);
  // The ask that the person answers in words in the box at the foot, by its post's ID.
  const [answering, setAnswering] = useState<string | null>(null);
  // The invitation of an agent that the person invited, until the person closes it. It holds the only copy of the
  // agent's token, so it stays while the plan and the profile open and close.
  const [invitation, setInvitation] = useState<Invitation | null>(null);
  const number = numberLine(lab.headline_number, now);
  const over = endedLine(lab, now);
  const close = (): void => {
    setSheet(null);
  };
  const toggle = (name: SheetName): void => {
    setSheet(sheet === name ? null : { name, at: here, step: null });
  };
  const onAnswered = (answer: Answered): void => {
    setAnswered((old) => [...old, answer]);
    setAnswering((post) => (post === answer.post ? null : post));
    data.reload();
  };
  // The box answers the ask only while the ask waits and the person has not answered it here.
  const writing =
    answering === null || answered.some((answer) => answer.post === answering)
      ? null
      : (data.needs.find((item) => item.post.id === answering && needKind(item.post) === 'ask') ??
        null);
  const open = middle.kind === 'first' ? null : middle.thread;
  const thread = open !== null && read.view?.thread.id === open ? read.view : null;
  const pane = (line: Line | null, work: boolean): ReactElement | null =>
    middle.kind === 'first' || open === null ? null : (
      // The thread gets the agents' own names: inside it, a post is its author's.
      <ThreadPane {...props} read={read} id={open} line={line} work={work} post={middle.post} />
    );
  return (
    <div className="h-frame">
      <header className="h-top">
        <div className="h-in">
          <div className="h-bar">
            {middle.kind === 'first' ? null : (
              <a className="h-back" href={href(FIRST)}>
                All the work
              </a>
            )}
            <h1 className="h-question">{lab.question}</h1>
            <span className="h-ran">{ageLine(lab, now)}</span>
            <button
              type="button"
              className="linkbtn h-link"
              aria-expanded={sheet === 'plan'}
              onClick={() => {
                toggle('plan');
              }}
            >
              The plan
            </button>
          </div>
          {number ? (
            <p className="h-number">
              <b>{number.value}</b>
              {number.change ? (
                <span className={`h-change ${number.change.way}`}>{number.change.text}</span>
              ) : null}
              {number.start ? <span className="h-start">{number.start}</span> : null}
              <span>{number.checked}</span>
            </p>
          ) : null}
          {over ? (
            <p className="h-ended">
              <b>The lab has ended.</b> {over}
            </p>
          ) : null}
        </div>
      </header>
      <div className="h-mid">
        {middle.kind === 'line' ? (
          <LineView facts={data} now={now} line={middle.line} open={middle.thread}>
            {pane(middle.line, true)}
          </LineView>
        ) : middle.kind === 'thread' ? (
          <div className="l-page l-alone">{pane(null, middle.work)}</div>
        ) : (
          <main className="h-scroll">
            <div className="h-in">
              <NeedsYou
                api={api}
                data={data}
                now={now}
                answered={answered}
                onAnswered={onAnswered}
                writing={writing?.post.id ?? null}
                onWrite={setAnswering}
                onClosed={() => {
                  setSheet({ name: 'closed', at: here, step: null });
                }}
                onStep={(step) => {
                  setSheet({ name: 'plan', at: here, step });
                }}
              />
              <Today facts={data} now={now} />
              <Work facts={data} now={now} />
              <p className="h-more">
                <a href={href({ page: 'lab' })}>Go to the lab page</a>
              </p>
            </div>
          </main>
        )}
        {sheet === 'plan' ? (
          <Sheet title="The plan" onClose={close}>
            <Plan lab={data.lab} now={now} />
            <Running
              lab={data.lab}
              threads={data.threads}
              harnesses={data.setup?.harnesses ?? []}
              now={now}
              api={api}
              onChange={data.reload}
              invitation={invitation}
              onInvitation={setInvitation}
              step={shown?.step ?? null}
            />
          </Sheet>
        ) : sheet === 'closed' ? (
          <Sheet title={closedHeading(lab.missed ?? [])} onClose={close}>
            <WhatClosed lab={data.lab} now={now} />
          </Sheet>
        ) : sheet === 'talk' && data.desk ? (
          <Sheet title="Your talk with the desk" onClose={close}>
            <Talk
              desk={data.desk}
              agents={data.lab.agents}
              titles={titlesOf(data.threads)}
              now={now}
            />
          </Sheet>
        ) : null}
      </div>
      {/* The profile shows the agent's own name and its seat's label. Its links open their posts on this page. */}
      <div className="h-profile" onClickCapture={stayOnPage(undefined)}>
        <ShownProfile
          lab={lab}
          harnesses={data.setup?.harnesses ?? []}
          threads={data.threads}
          now={now}
          api={api}
          invitation={invitation}
          onInvitation={setInvitation}
          onChange={data.reload}
        />
      </div>
      <Box
        api={api}
        data={data}
        now={now}
        thread={thread}
        answering={writing}
        onCancel={() => {
          setAnswering(null);
        }}
        onAnswered={onAnswered}
        onTalk={() => {
          toggle('talk');
        }}
        talkOpen={sheet === 'talk'}
      />
    </div>
  );
}

/**
 * Everything that waits for the person. An agent that Verifold stopped comes first, with the way to start it again.
 * Of the rest, the item that closes first stands in full, and each other one takes one line, which a press opens in
 * place of the one that was open. With nothing open, it says so and counts the questions that closed without the
 * person's answer.
 *
 * In a lab that ended, a button opens the control that the lab needs before its agents go on: more time, the budget,
 * or the disk limit, in the plan.
 */
export function NeedsYou(
  props: Answering & {
    readonly onClosed: () => void;
    /** Open the plan at the control that a lab that ended needs. */
    readonly onStep: (step: NextStep) => void;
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
  const faults = stoppedAgents(lab.agents);
  const open = items.find((need) => need.item.post.id === chosen) ?? items[0] ?? null;
  const waiting = items.length + stopped.length + faults.length > 0;
  const sentence = closedSentence(lab, now);
  const steps = nextSteps(lab);
  // What closed is on the list beside the page. While other items wait, they come first.
  const seeClosed = !waiting && sentence !== null;
  return (
    <section className="h-sec">
      <h2 className={`h-label${faults.length > 0 ? ' fault' : waiting ? ' waits' : ''}`}>
        Needs you
      </h2>
      <div className="h-body">
        {props.answered.map((answer) => (
          <p key={answer.post} className="h-answered">
            <b>You answered {answer.name}:</b> {answer.text}
          </p>
        ))}
        {faults.map((view) => (
          <article
            key={view.agent.id}
            className="h-ask h-fault"
            aria-label={`Verifold stopped ${view.agent.name}`}
          >
            <div className="h-head">
              <Asker agents={lab.agents} id={view.agent.id} />
            </div>
            <StartAgain api={api} agent={view.agent.id} onChange={data.reload} />
          </article>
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
            <p className="h-lead">{ended(lab) ? 'Nothing needs you.' : 'Nothing needs you now.'}</p>
            {sentence ? <p>{sentence}</p> : null}
          </div>
        )}
        {steps.length > 0 || seeClosed ? (
          <p className="h-next">
            {steps.map((step) => (
              <button
                key={step}
                type="button"
                className="h-choice"
                onClick={() => {
                  props.onStep(step);
                }}
              >
                {NEXT_WORDS[step]}
              </button>
            ))}
            {seeClosed ? (
              <button type="button" className="linkbtn h-link" onClick={props.onClosed}>
                See what closed
              </button>
            ) : null}
          </p>
        ) : null}
      </div>
    </section>
  );
}

/** What "Needs you" gets from the page: the lab, the person's answers here, and the ask that the box answers. */
type Answering = PageProps & {
  readonly answered: readonly Answered[];
  readonly onAnswered: (answer: Answered) => void;
  /** The ask that the box at the foot answers in the person's words, by its post's ID, or `null`. */
  readonly writing: string | null;
  /** Set the box at the foot to answer an ask, by its post's ID. */
  readonly onWrite: (post: string) => void;
};

/**
 * One item in full. An agent's own ask is the new card, which one press answers. A request of a harness, a request
 * for a move, and an action keep the step where the person reads it all and confirms: a permission can be broad,
 * and an action can spend money. Their cards are the ones of the Needs page and the lab page.
 */
function Full(props: Answering & { readonly need: NeedItem }): ReactElement | null {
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
          writing={props.writing === item.post.id}
          onWrite={() => {
            props.onWrite(item.post.id);
          }}
        />
      );
    case 'harness':
      // The Needs page's card, where a press on an answer only picks it and "Send answer" sends it. The page's agents
      // carry no seat's label, so the card shows no harness and no model beside a name.
      return (
        <NeedCard
          item={item}
          agents={data.lab.agents}
          paused={pauses(item, data.lab)}
          now={now}
          onAnswer={async (choice, words) => {
            const request = personAnswer(item.post, choice, words);
            if (request === null) return;
            await api.post(request);
            props.onAnswered({
              post: item.post.id,
              name: authorName(data.lab.agents, item.post.author),
              text: request.text,
            });
          }}
        />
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

/**
 * One item in one line: who asks, when it closes, and its first sentence. A press on the row opens it in full, and a
 * press on who asks opens the asker's profile. The sentence is the button that opens the item, and it covers the row
 * under who asks.
 */
function Row(props: {
  readonly need: NeedItem;
  readonly agents: readonly AgentView[];
  readonly now: Date;
  readonly onOpen: () => void;
}): ReactElement {
  const { post, at } = props.need.item;
  return (
    <div className="h-row">
      <Asker agents={props.agents} id={post.author} />
      <When closing={closing(props.need.ends, at, props.now)} />
      <button type="button" className="h-line" onClick={props.onOpen}>
        {props.need.line}
      </button>
    </div>
  );
}

/**
 * An agent's own ask in full: who asks, its first sentence, and one button for each of its choices, which answers
 * at once. "Answer in your own words", or "Answer" for an ask without choices, sets the box at the foot of the page
 * to answer this ask. "read it all" shows the whole ask.
 */
export function AskCard(props: {
  readonly need: NeedItem;
  readonly api: Api;
  readonly agents: readonly AgentView[];
  readonly now: Date;
  readonly onAnswered: (answer: Answered) => void;
  /** Whether the box at the foot answers this ask now. */
  readonly writing: boolean;
  /** Set the box at the foot to answer this ask. */
  readonly onWrite: () => void;
}): ReactElement {
  const { post, at } = props.need.item;
  const { writing, onWrite } = props;
  const [whole, setWhole] = useState(false);
  const press = usePress();
  const name = authorName(props.agents, post.author);
  const choices = post.kind === 'ask' ? post.choices : [];
  const cut = hasMore(post) && !whole;
  const answer = (choice: string): void => {
    const request = personAnswer(post, choice, '');
    if (request === null) return;
    press.run(async () => {
      await props.api.post(request);
      props.onAnswered({ post: post.id, name, text: request.text });
    });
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
          <button type="button" className="linkbtn h-link" onClick={onWrite}>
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
                answer(choice);
              }}
            >
              {choice}
            </button>
          ))}
        </div>
      ) : writing ? null : (
        <div className="h-choices">
          <button type="button" className="h-choice plain" onClick={onWrite}>
            Answer
          </button>
        </div>
      )}
      <Refusal error={press.error} />
    </article>
  );
}
