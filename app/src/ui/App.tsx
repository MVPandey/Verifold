import { useMemo, useState } from 'react';
import type { ReactElement } from 'react';

import type { Api } from '../api/client.ts';
import { openToRead } from '../model/readonly.ts';
import { href } from '../model/route.ts';
import type { Route } from '../model/route.ts';
import { useLab, useNow, useRoute } from './hooks.ts';
import type { PageProps } from './hooks.ts';
import { FilePage } from './FilePage.tsx';
import { HomePage } from './Home.tsx';
import { LabPage } from './LabPage.tsx';
import { Manifold } from './Manifold.tsx';
import { NeedsPage } from './NeedsPage.tsx';
import { NormsPage } from './NormsPage.tsx';
import { Profiles } from './Picture.tsx';
import { ReadOnly, ReadOnlyLine } from './ReadOnly.tsx';
import { SettingsPage } from './SettingsPage.tsx';
import { SetupPage } from './SetupPage.tsx';
import { Top } from './Top.tsx';

/** The app: the setup screen until the folder has a lab, and the lab's pages after that. */
export function App(props: { readonly api: Api; readonly token: string }): ReactElement {
  const data = useLab(props.api, props.token);
  const route = useRoute();
  const now = useNow();
  // The agent whose profile shows over the page, or `null`. A press on any name or picture sets it.
  const [shown, show] = useState<string | null>(null);
  const profiles = useMemo(() => ({ shown, show }), [shown]);

  if (data.setup === null) {
    return <Message text={data.error ?? 'Loading the lab.'} />;
  }
  if (data.lab === null) {
    return (
      <>
        <Top folder={data.setup.folder} route={route} open={null} />
        <main className="page">
          {route.page === 'settings' ? (
            <SettingsPage
              api={props.api}
              labOpen={false}
              harnesses={data.setup.harnesses}
              onChanged={data.reload}
            />
          ) : route.page === 'norms' ? (
            <NormsPage api={props.api} labOpen={false} />
          ) : (
            <SetupPage
              api={props.api}
              setup={data.setup}
              onStarted={() => {
                openLab(window.location);
                data.reload();
              }}
              onRefresh={data.reload}
            />
          )}
        </main>
      </>
    );
  }
  return (
    <Profiles value={profiles}>
      <LabPages api={props.api} data={{ ...data, lab: data.lab }} now={now} route={route} />
    </Profiles>
  );
}

/** Set the address to the lab's page. A lab that starts opens there, whatever page the address named before. */
export function openLab(location: Pick<Location, 'hash'>): void {
  location.hash = href({ page: 'home' });
}

/**
 * The page of a lab that started, by its route. The lab's page has its own top and frame. Every other page has the top
 * bar: the wall of all the threads with its tabs, a thread on the wall, Needs you, a file, the norms, and the settings.
 */
export function LabPages(props: PageProps & { readonly route: Route }): ReactElement {
  const { api, data, now, route } = props;
  const { lab } = data;
  // A lab that is open to read says so at the top of every page, and its pages offer nothing to send.
  const open = openToRead(lab);
  const line = open ? <ReadOnlyLine open={open} now={now} /> : null;
  const error = data.error ? (
    <p className="banner" role="alert">
      {data.error}
    </p>
  ) : null;
  if (route.page === 'home') {
    // The lab's page fills the screen under the line of a lab that is open to read and under an error.
    return (
      <ReadOnly.Provider value={open !== null}>
        <div className="h-page">
          {line}
          {error}
          <HomePage api={api} data={data} now={now} place={route} />
        </div>
      </ReadOnly.Provider>
    );
  }
  const onWall =
    route.page === 'wall' ||
    route.page === 'thread' ||
    route.page === 'dashboard' ||
    route.page === 'map';
  return (
    <ReadOnly.Provider value={open !== null}>
      {onWall ? <Manifold /> : null}
      {line}
      <Top
        folder={data.setup?.folder ?? ''}
        route={route}
        open={{
          lab,
          threads: data.threads,
          harnesses: data.setup?.harnesses ?? [],
          needs: data.needs.length,
          now,
          api,
          onChange: data.reload,
        }}
      />
      {error}
      <main className={onWall ? 'wall' : 'page'}>
        {route.page === 'needs' ? (
          <NeedsPage api={api} data={data} now={now} />
        ) : route.page === 'file' ? (
          <FilePage api={api} post={route.post} path={route.path} />
        ) : route.page === 'norms' ? (
          <NormsPage api={api} labOpen />
        ) : route.page === 'settings' ? (
          <SettingsPage
            api={api}
            labOpen
            harnesses={data.setup?.harnesses ?? []}
            onChanged={data.reload}
          />
        ) : (
          <LabPage
            api={api}
            data={data}
            now={now}
            open={route.page === 'thread' ? route.id : null}
            post={route.page === 'thread' ? route.post : null}
            tab={route.page === 'dashboard' || route.page === 'map' ? route.page : 'wall'}
          />
        )}
      </main>
    </ReadOnly.Provider>
  );
}

/** A page with one message, such as the one for a link without the person's token. */
export function Message(props: { readonly text: string }): ReactElement {
  return (
    <main className="page">
      <p className="lone" role="status">
        {props.text}
      </p>
    </main>
  );
}

/** What the app shows in place of a page that failed to render: what happened, and the way to load the page again. */
export function Failed(): ReactElement {
  return (
    <main className="page">
      <p className="lone" role="alert">
        Verifold could not show this page. This changes nothing in the lab, and its record is safe.{' '}
        <a
          href="."
          onClick={(event) => {
            event.preventDefault();
            window.location.reload();
          }}
        >
          Load the page again
        </a>
      </p>
    </main>
  );
}
