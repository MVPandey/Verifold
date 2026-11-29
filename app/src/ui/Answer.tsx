import type { ReactElement } from 'react';

import type { AgentView, CandidatesView, LabView, ThreadSummary } from '../api/types.ts';
import { deliverLine } from '../model/deliverables.ts';
import { ago } from '../model/format.ts';
import { firstSentence, othersLine } from '../model/home.ts';
import type { AnswerLines } from '../model/home.ts';
import { href, place } from '../model/route.ts';
import { questionThread } from '../model/turns.ts';
import { Candidates } from './LabPage.tsx';
import { Asker } from './Plan.tsx';

/**
 * The lab's answer on the first screen, while a candidate answer or a close stands: the first line of the candidate
 * that the close names, or else of the newest one, as its author's words after its face and name, then the lab page's
 * close line and how many other candidates stand. A press opens the lab page's full view of the candidates.
 */
export function Answer(props: {
  readonly lines: AnswerLines;
  readonly lab: LabView;
  readonly now: Date;
  readonly onOpen: () => void;
  readonly open: boolean;
}): ReactElement {
  const { lines, lab, now } = props;
  const { shown } = lines;
  const others = othersLine(lines.others);
  return (
    <section className="h-sec h-answer">
      <h2 className="h-label">{lines.label}</h2>
      <div className="h-body">
        {shown ? (
          <p className="h-said-it">
            <Asker agents={lab.agents} id={shown.candidate.post.author} />
            <span className="h-proposed">proposed {ago(shown.candidate.at, now)}:</span>{' '}
            <span className="h-words">{firstSentence(shown.candidate.post.text)}</span>
          </p>
        ) : null}
        <p className="h-answer-more">
          {lines.close && lab.close ? (
            <a href={href(place(undefined, lab.close.thread, lab.close.id))}>{lines.close}</a>
          ) : lines.close ? (
            <span>{lines.close}</span>
          ) : null}
          {others ? <span>{others}</span> : null}
          <button
            type="button"
            className="linkbtn h-link"
            aria-expanded={props.open}
            onClick={props.onOpen}
          >
            {shown === null
              ? 'See the candidates'
              : lines.others > 0
                ? 'See them all'
                : 'Read it in full'}
          </button>
        </p>
      </div>
    </section>
  );
}

/**
 * The full view of the candidates beside the page: the lab page's close line with the count of the deliverables, as
 * a link to the close, and the lab page's candidates with their detail open. Each link to a post opens it on this
 * page.
 */
export function AnswerSheet(props: {
  readonly lines: AnswerLines;
  readonly candidates: CandidatesView;
  readonly lab: LabView;
  readonly threads: readonly ThreadSummary[];
  readonly agents: readonly AgentView[];
  readonly now: Date;
}): ReactElement {
  const { lab, lines } = props;
  const deliver = deliverLine(lab.deliverables);
  return (
    <div className="h-candidates f-answer">
      {lines.close && lab.close ? (
        <a className="f-done" href={href(place(undefined, lab.close.thread, lab.close.id))}>
          {lines.close}
          {deliver ? <span>{deliver}</span> : null}
        </a>
      ) : null}
      <Candidates
        view={props.candidates}
        answered={lines.answered}
        question={questionThread(props.threads)?.thread.id ?? ''}
        open
        threads={props.threads}
        agents={props.agents}
        now={props.now}
      />
    </div>
  );
}
