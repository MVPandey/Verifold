import { useState } from 'react';
import type { ReactElement } from 'react';

import type { Api } from '../api/client.ts';
import type { AgentView, Invitation, LabView } from '../api/types.ts';
import { authorName } from '../model/agents.ts';
import { isAction, stoppedAllowances } from '../model/allowances.ts';
import { titlesOf } from '../model/box.ts';
import { inForce } from '../model/dashboard.ts';
import { deskOf } from '../model/desk.ts';
import {
  NEXT_WORDS,
  ageLine,
  answerLines,
  closedHeading,
  closedSentence,
  closing,
  ended,
  endedLine,
  filesWord,
  firstSentence,
  hasMore,
  heldClosing,
  heldItems,
  needItems,
  needKind,
  nextSteps,
  numberLine,
  stoppedAgents,
} from '../model/home.ts';
import type { Answered, Closing, Held, NeedItem, NextStep } from '../model/home.ts';
import { middleOf, missingThread } from '../model/line.ts';
import type { Middle } from '../model/line.ts';
import { pauses } from '../model/needs.ts';
import { personAnswer } from '../model/posts.ts';
import { byRole } from '../model/roles.ts';
import { href, place } from '../model/route.ts';
import type { HomeRoute } from '../model/route.ts';
import { readSeen } from '../model/seen.ts';
import { waitingProposal } from '../model/votes.ts';
import { linesOf } from '../model/work.ts';
import type { Line } from '../model/work.ts';
import { browserStore, useThread } from './hooks.ts';
import type { PageProps, ThreadRead } from './hooks.ts';
import { ActionRequest, AllowanceCard, Refusal, usePress } from './Allowances.tsx';
import { Answer, AnswerSheet } from './Answer.tsx';
import { BOX, Box } from './Box.tsx';
import { RequestNeed } from './Coordinator.tsx';
import { OfferBlock } from './Deliverables.tsx';
import { Obstacles } from './LabPage.tsx';
import { LineView, ThreadPane, stayOnPage } from './Line.tsx';
import { Words } from './Markdown.tsx';
import { NeedCard } from './NeedsPage.tsx';
import { Asker, NameButton, Plan, Running, Sheet, WhatClosed } from './Plan.tsx';
import { ShownProfile, StartAgain } from './Profile.tsx';
import { useReadOnly } from './ReadOnly.tsx';
import { Talk } from './Talk.tsx';
import { Today } from './Today.tsx';
import { Proposal } from './Votes.tsx';
import type { MarkActions } from './Votes.tsx';
import { SideThreads, Work } from './Work.tsx';
import type { Listed } from './Work.tsx';

/**
 * A sheet beside the page: the plan, the controls that run the lab, the candidate answers, what closed without the
 * person's answer, the talk with the desk, the side threads, or the ruled-out leads.
 */
type SheetName = 'plan' | 'run' | 'answer' | 'closed' | 'talk' | Listed;

/** A sheet that is open, the address where it opened, and for "Time and agents", the control that it opened for. */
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

/**
 * The lab's page, where a person lands, at `#/` and at its older address `#/home`. It reads the thread that its place
 * opens, again at each full load of the lab.
 */
export function HomePage(props: PageProps & { readonly place: HomeRoute }): ReactElement {
  const { api, data } = props;
  const middle = middleAt(props.place, data);
  const read = useThread(api, middle.kind === 'first' ? null : middle.thread, data.version);
  return <Home {...props} read={read} />;
}

/**
 * The lab's first screen: the top with the question, the lab's age, "The plan", "Time and agents", the headline
 * number with its label, its milestone, and whether another agent reran it, and "Pause all actions" while an allowance
 * is in force, then the middle, and at the foot the one box where the person writes. The top and the foot stay in
 * view, the middle scrolls, and a sheet opens over its right side. The middle is the first screen, with what needs the
 * person, the lab's answer while one stands, what changed today, and the lab's lines of work with the links to its
 * side threads and its ruled-out leads, or a line of work with its threads and the thread that is open beside them, or
 * a thread by itself.
 * While a thread is open, the box can comment in it. The plan holds what the lab works to, with the controls that
 * change it, how the lab reads the question, and what the person told the lab through the desk. "Time and agents"
 * holds the controls that run the lab: its time, its stop, its budget and limits, its agents, the coordinator with the
 * newest report, its rounds, and the links to the other pages, the wall of all the threads among them. A press on a
 * face or a name opens that agent's profile over the page. An address that names a thread that the lab does not have
 * shows the first screen, or the line that it names, with a notice that says so.
 *
 * In a lab that is open to read, the page offers nothing to send: no box, no answer to an ask, no "Pause all
 * actions", and no step for a lab that ended. The top says what the record covers.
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
  const number = numberLine(lab.headline_number, data.lab.agents, now);
  const over = endedLine(lab, now);
  const answer = answerLines(data.candidates, data.lab);
  // An allowance lets an agent act in the world with the person's money, so its stop stays on the first screen. A lab
  // that is open to read takes no press, so the page offers none.
  const pause = inForce(lab).length > 0;
  const readOnly = useReadOnly();
  const missing = missingThread(place, data.threads);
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
            <span className="h-ran">{ageLine(lab, now, data.threads)}</span>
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
            <button
              type="button"
              className="linkbtn h-link"
              aria-expanded={sheet === 'run'}
              onClick={() => {
                toggle('run');
              }}
            >
              Time and agents
            </button>
            {pause && !readOnly ? <PauseActions api={api} lab={lab} reload={data.reload} /> : null}
          </div>
          {number ? (
            <p className="h-number">
              <b>{number.value}</b>
              <span className="h-what">{number.label}</span>
              {number.change ? (
                <span className={`h-change ${number.change.way}`}>{number.change.text}</span>
              ) : null}
              {number.start ? <span className="h-start">{number.start}</span> : null}
              {number.milestone ? <span className="h-start h-mile">{number.milestone}</span> : null}
              <span className="h-checked">
                {number.checked}
                {'. '}
                <span className={`h-rerun ${number.rerun.tone}`}>{number.rerun.text}</span>
              </span>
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
          <LineView
            facts={data}
            now={now}
            line={middle.line}
            open={middle.thread}
            missing={missing}
          >
            {pane(middle.line, true)}
          </LineView>
        ) : middle.kind === 'thread' ? (
          <div className="l-page l-alone">{pane(null, middle.work)}</div>
        ) : (
          // The cards of the lab page that stand here link to a thread on the lab page. It opens on this page instead.
          <main className="h-scroll" onClickCapture={stayOnPage(undefined)}>
            <div className="h-in">
              {missing ? (
                <p className="h-missing" role="alert">
                  {missing}
                </p>
              ) : null}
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
                  setSheet({ name: 'run', at: here, step });
                }}
              />
              {answer ? (
                <Answer
                  lines={answer}
                  lab={data.lab}
                  now={now}
                  open={sheet === 'answer'}
                  onOpen={() => {
                    toggle('answer');
                  }}
                />
              ) : null}
              <Today facts={data} now={now} />
              <Work
                facts={data}
                now={now}
                listed={sheet === 'side' || sheet === 'out' ? sheet : null}
                onList={toggle}
              />
            </div>
          </main>
        )}
        {/* A link in a sheet to a thread on the lab page opens the thread on this page. */}
        <div className="h-beside" onClickCapture={stayOnPage(undefined)}>
          {sheet === 'plan' ? (
            <Sheet title="The plan" onClose={close}>
              <Plan
                lab={data.lab}
                now={now}
                api={api}
                reload={data.reload}
                reading={data.reading ?? null}
                desk={data.desk ?? null}
                threads={data.threads}
              />
            </Sheet>
          ) : sheet === 'run' ? (
            <Sheet title="Time and agents" onClose={close}>
              <Running
                api={api}
                data={data}
                now={now}
                invitation={invitation}
                onInvitation={setInvitation}
                step={shown?.step ?? null}
              />
            </Sheet>
          ) : sheet === 'answer' && answer ? (
            <Sheet title={answer.label} onClose={close}>
              <AnswerSheet
                lines={answer}
                candidates={data.candidates}
                lab={data.lab}
                threads={data.threads}
                agents={data.lab.agents}
                now={now}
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
          ) : sheet === 'side' ? (
            <Sheet title="Side threads" onClose={close}>
              <SideThreads
                threads={data.threads}
                agents={data.lab.agents}
                seen={readSeen(browserStore, lab.opened_at)}
              />
            </Sheet>
          ) : sheet === 'out' ? (
            <Sheet title="Ruled-out leads" onClose={close}>
              <Obstacles
                obstacles={lab.obstacles}
                threads={data.threads}
                agents={data.lab.agents}
                now={now}
              />
            </Sheet>
          ) : null}
        </div>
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
 * place of the one that was open. After the asks, the requests, and the actions come a draft of an allowance, an offer
 * for a deliverable, and a Breakthrough badge that waits for a second, each with the lab page's card and its own
 * confirm step. With nothing open, it says so and counts the questions that closed without the person's answer.
 *
 * In a lab that ended, a button opens the control that the lab needs before its agents go on: more time, the budget,
 * or the disk limit, in "Time and agents".
 */
export function NeedsYou(
  props: Answering & {
    readonly onClosed: () => void;
    /** Open "Time and agents" at the control that a lab that ended needs. */
    readonly onStep: (step: NextStep) => void;
  },
): ReactElement {
  const { api, data, now } = props;
  const { lab } = data;
  const [chosen, choose] = useState<string | null>(null);
  // Any answer of the person ends an ask's wait, so an answered ask leaves the list before the lab loads again.
  const done = new Set(props.answered.map((answer) => answer.post));
  const items = needItems(data.needs, lab).filter((need) => !done.has(need.item.post.id));
  // Each thing that waits, as one entry: its key, who it is from, when it closes, its line, and its card in full.
  const entries: readonly Entry[] = [
    ...items.map((need): Entry => ({
      key: need.item.post.id,
      who: need.item.post.author,
      closing: closing(need.ends, need.item.at, now),
      line: need.line,
      full: () => <Full key={need.item.post.id} {...props} need={need} />,
    })),
    ...heldItems(lab).map((item): Entry => ({
      key: item.key,
      who: item.who,
      closing: heldClosing(item, now),
      line: item.line,
      full: () => <HeldCard key={item.key} api={api} data={data} now={now} item={item} />,
    })),
  ];
  // An allowance whose actions passed its total stopped its holder, and only the person lets it go on.
  const stopped = stoppedAllowances(lab);
  const faults = stoppedAgents(lab.agents);
  const open = entries.find((entry) => entry.key === chosen) ?? entries[0] ?? null;
  const waiting = entries.length + stopped.length + faults.length > 0;
  const sentence = closedSentence(lab, now);
  // A lab that is open to read takes no more time and no new limit, so the page offers no step.
  const readOnly = useReadOnly();
  const steps = readOnly ? [] : nextSteps(lab);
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
        {entries.map((entry) =>
          entry === open ? (
            entry.full()
          ) : (
            <Row
              key={entry.key}
              entry={entry}
              agents={lab.agents}
              onOpen={() => {
                choose(entry.key);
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

/** One thing that waits for the person, as "Needs you" lists it. */
interface Entry {
  readonly key: string;
  /** Who asks: the agent, or the person for a draft of their own. */
  readonly who: string;
  readonly closing: Closing;
  readonly line: string;
  /** The card that shows it in full. */
  readonly full: () => ReactElement | null;
}

/**
 * One item in one line: who asks, when it closes, and its first sentence. A press on the row opens it in full, and a
 * press on who asks opens the asker's profile. The sentence is the button that opens the item, and it covers the row
 * under who asks.
 */
function Row(props: {
  readonly entry: Entry;
  readonly agents: readonly AgentView[];
  readonly onOpen: () => void;
}): ReactElement {
  const { entry } = props;
  return (
    <div className="h-row">
      <Asker agents={props.agents} id={entry.who} />
      <When closing={entry.closing} />
      <button type="button" className="h-line" onClick={props.onOpen}>
        {entry.line}
      </button>
    </div>
  );
}

/**
 * A draft of an allowance, an offer for a deliverable, or a Breakthrough badge that waits for a second, in full: who
 * it is from, what it is, and when it came, then the lab page's own card, with its confirm step. `read` is the thread
 * of a proposal's post, when the caller has it.
 */
export function HeldCard(
  props: PageProps & { readonly item: Held; readonly read?: ThreadRead },
): ReactElement {
  const { api, data, now, item } = props;
  const { lab } = data;
  const head = (what: string): ReactElement => (
    <div className="h-head">
      <Asker agents={lab.agents} id={item.who} />
      <span className="h-asks">{what}</span>
      <span className="grow" />
      <When closing={heldClosing(item, now)} />
    </div>
  );
  switch (item.kind) {
    case 'draft':
      return (
        <article
          className="h-ask h-held"
          aria-label={`${authorName(lab.agents, item.who)} drafted an allowance`}
        >
          {head('drafted an allowance')}
          <AllowanceCard
            api={api}
            view={item.view}
            lab={lab}
            now={now}
            reload={data.reload}
            // With a desk, the person tells the desk what to change in its draft, in the box at the foot.
            {...(deskOf(lab.agents)
              ? { onChange: () => document.getElementById(BOX)?.focus() }
              : {})}
          />
        </article>
      );
    case 'offer':
      return <OfferNeed {...props} item={item} head={head} />;
    case 'proposal':
      return <ProposalNeed {...props} item={item} head={head} />;
  }
}

/** An offer for a deliverable in full: the person's sentence of the deliverable, then the lab page's offer. */
function OfferNeed(
  props: PageProps & {
    readonly item: Extract<Held, { kind: 'offer' }>;
    readonly head: (what: string) => ReactElement;
  },
): ReactElement {
  const { api, data, now, item } = props;
  const [error, setError] = useState<string | null>(null);
  const files = filesWord(item.offer.files.length);
  return (
    <article
      className="h-ask h-held"
      aria-label={`${authorName(data.lab.agents, item.who)} offers ${files} for a deliverable`}
    >
      {props.head(`offers ${files} for your deliverable`)}
      <p className="h-q">{item.deliverable.text}</p>
      <div className="d-panel h-offer">
        <OfferBlock
          api={api}
          agents={data.lab.agents}
          lab={data.lab}
          now={now}
          reload={data.reload}
          item={item.deliverable}
          offer={item.offer}
          onError={setError}
        />
      </div>
      <Refusal error={error} />
    </article>
  );
}

/**
 * A Breakthrough badge that waits for a second, in full. The page reads the thread of the post that it is for, for
 * the post's badges, unless the caller gives that thread as `read`.
 */
function ProposalNeed(
  props: PageProps & {
    readonly item: Extract<Held, { kind: 'proposal' }>;
    readonly head: (what: string) => ReactElement;
    readonly read?: ThreadRead | undefined;
  },
): ReactElement {
  const { proposal } = props.item;
  const fetched = useThread(props.api, props.read ? null : proposal.thread, props.data.version);
  return <ProposalCard {...props} read={props.read ?? fetched} />;
}

/**
 * The card of a Breakthrough badge that waits for a second: the post that it is for, by its author, with the link to
 * it in its thread, and the form of the post's votes that seconds the badge or declines it.
 */
function ProposalCard(
  props: PageProps & {
    readonly item: Extract<Held, { kind: 'proposal' }>;
    readonly head: (what: string) => ReactElement;
    readonly read: ThreadRead;
  },
): ReactElement {
  const { api, data, item, read } = props;
  const press = usePress();
  const post = read.view?.posts.find((one) => one.post.id === item.proposal.post) ?? null;
  const line = post ? waitingProposal(post) : null;
  const actions: MarkActions = {
    onVote: (id, direction, reason) => api.vote(id, direction, reason).then(data.reload),
    onBadge: (change) => api.badge(change).then(data.reload),
  };
  return (
    <article
      className="h-ask h-held"
      aria-label={`${authorName(data.lab.agents, item.who)} proposes a Breakthrough badge`}
    >
      {props.head('proposes a Breakthrough badge')}
      {post ? (
        <>
          <p className="h-q">
            <NameButton agents={data.lab.agents} id={post.post.author} />:{' '}
            {firstSentence(post.post.text)}{' '}
            <a href={href(place(undefined, post.post.thread, post.post.id))}>
              See it in its thread
            </a>
          </p>
          {line ? (
            <Proposal
              item={post}
              line={line}
              agents={data.lab.agents}
              actions={actions}
              run={(move) => {
                press.run(() => move);
              }}
            />
          ) : null}
        </>
      ) : (
        <p className="h-dim" role="status">
          {read.error ?? 'Loading the post.'}
        </p>
      )}
      <Refusal error={press.error} />
    </article>
  );
}

/**
 * The lab page's press that pauses every action, in the top while an allowance is in force. A second press lets the
 * actions go on. It has the words and the call of the press in the lab page's status line.
 */
export function PauseActions(props: {
  readonly api: Api;
  readonly lab: LabView;
  readonly reload: () => void;
}): ReactElement {
  const press = usePress();
  const paused = props.lab.actions_paused ?? null;
  return (
    <div className="h-pause">
      <button
        type="button"
        className={paused === null ? 'btn a-pause' : 'btn'}
        disabled={press.busy}
        onClick={() => {
          press.run(() => props.api.pauseActions(paused === null).then(props.reload));
        }}
      >
        {paused === null ? 'Pause all actions' : 'Let actions go on'}
      </button>
      <Refusal error={press.error} />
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
  // A lab that is open to read takes no answer, so the card shows the ask and nothing to answer it with.
  const readOnly = useReadOnly();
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
        {choices.length > 0 && !writing && !readOnly ? (
          <button type="button" className="linkbtn h-link" onClick={onWrite}>
            Answer in your own words
          </button>
        ) : null}
        <When closing={closing(props.need.ends, at, props.now)} />
      </div>
      <p className={`h-q${cut ? ' cut' : ''}`}>{whole ? post.text : firstSentence(post.text)}</p>
      {whole && post.body ? <Words text={post.body} /> : null}
      {readOnly ? null : choices.length > 0 ? (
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
