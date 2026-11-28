import { Fragment, useContext, useEffect } from 'react';
import type { ReactElement } from 'react';

import { PERSON } from '../api/types.ts';
import type { AgentView, DeskAction, DeskView, PostView } from '../api/types.ts';
import { actionsOn, deed, deskSeat } from '../model/desk.ts';
import { dayClock } from '../model/format.ts';
import { ROLE_NAMES } from '../model/roles.ts';
import { href, place } from '../model/route.ts';
import { Words } from './Markdown.tsx';
import { Profiles, RolePicture } from './Picture.tsx';

/** A thread's title by its ID, or `null` for a thread that the page does not have. */
export type Titles = (thread: string) => string | null;

/**
 * The desk's face: the picture of the desk's role, whoever wrote the message, as the talk names every message of the
 * desk "Desk". A press opens the profile of the agent in the desk seat. Nothing shows in a lab that never had a desk.
 */
export function DeskFace(props: { readonly agents: readonly AgentView[] }): ReactElement | null {
  const { show } = useContext(Profiles);
  const view = deskSeat(props.agents);
  if (!view) return null;
  return (
    <button
      type="button"
      className="h-open"
      aria-label={ROLE_NAMES.desk}
      onClick={() => {
        show(view.agent.id);
      }}
    >
      <span className="h-face">
        <RolePicture role="desk" size={20} />
      </span>
    </button>
  );
}

/**
 * One action of the desk: "Desk posted it for you in The question", with the thread's title as the link that opens the
 * post in its thread on the same page.
 */
export function DeedLine(props: {
  readonly action: DeskAction;
  readonly agents: readonly AgentView[];
  readonly titles: Titles;
}): ReactElement {
  const said = deed(props.action, props.agents, props.titles);
  return (
    <span className="b-said">
      Desk {said.words}
      {said.place ? (
        <>
          {' '}
          <a href={href(place(undefined, said.place.thread, said.place.post ?? undefined))}>
            {said.place.title}
          </a>
        </>
      ) : null}
    </span>
  );
}

/**
 * The person's whole talk with the desk, oldest first: the person's messages at the right, the desk's at the left,
 * and under each message of the person the desk's actions that rest on it. The desk shows as "Desk", whatever the
 * agent in its seat is called. The talk opens at its newest message. The person writes in the box at the foot.
 */
export function Talk(props: {
  readonly desk: DeskView;
  readonly agents: readonly AgentView[];
  readonly titles: Titles;
  readonly now: Date;
}): ReactElement {
  const { desk, agents, titles } = props;
  const posts = desk.thread?.posts ?? [];
  const last = posts.at(-1)?.post.id;
  useEffect(() => {
    if (last) document.getElementById(`talk-${last}`)?.scrollIntoView({ block: 'end' });
  }, [last]);
  return (
    <ol className="t-talk">
      {posts.map((item) => (
        <Fragment key={item.post.id}>
          <Say item={item} agents={agents} titles={titles} now={props.now} />
          {actionsOn(desk, item.post.id).map((action, index) => (
            <li key={`${item.post.id}-${String(index)}`} className="t-deed">
              <DeskFace agents={agents} />
              <DeedLine action={action} agents={agents} titles={titles} />
            </li>
          ))}
        </Fragment>
      ))}
    </ol>
  );
}

/** One message of the talk: who wrote it, when, the thread that a message of the person names, and the words. */
function Say(props: {
  readonly item: PostView;
  readonly agents: readonly AgentView[];
  readonly titles: Titles;
  readonly now: Date;
}): ReactElement {
  const { post, at } = props.item;
  const mine = post.author === PERSON;
  const about = post.about ? props.titles(post.about) : null;
  return (
    <li id={`talk-${post.id}`} className={`t-say${mine ? ' me' : ''}`}>
      <p className="t-who">
        {mine ? null : <DeskFace agents={props.agents} />}
        <b>{mine ? 'You' : ROLE_NAMES.desk}</b>
        <time dateTime={at}>{dayClock(at, props.now)}</time>
      </p>
      {post.about && about ? (
        <p className="t-about">
          About <a href={href(place(undefined, post.about))}>{about}</a>
        </p>
      ) : null}
      <p className="t-text">{post.text}</p>
      {post.body ? <Words text={post.body} /> : null}
    </li>
  );
}
