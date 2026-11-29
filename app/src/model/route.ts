/**
 * The lab's page, which a person lands on. `line` is the key of the line of work that is open in its middle: a
 * branch's ID, `other`, or the ID of a thread that is a line by itself. `thread` is the thread that is open, and `post`
 * is the post to scroll to in it. A thread without a line opens in the first line that holds it, or by itself.
 */
export interface HomeRoute {
  readonly page: 'home';
  readonly line?: string;
  readonly thread?: string;
  readonly post?: string;
}

/** The pages of the app, as the URL fragment names them. */
export type Route =
  | HomeRoute
  /** `LabPage`: all the threads as a wall of cards, with the tabs Wall, Map, and Dashboard. It was the lab's page before. */
  | { readonly page: 'wall' }
  /** The wall with its Dashboard tab: the agents' page in a sealed frame. */
  | { readonly page: 'dashboard' }
  /** The wall on its Map tab: the branches of the question and their ideas. */
  | { readonly page: 'map' }
  | { readonly page: 'needs' }
  | { readonly page: 'settings' }
  /** The lab's norms: the two files that the agents read, to read and to edit. */
  | { readonly page: 'norms' }
  /** One file that backs a post, as a page. */
  | { readonly page: 'file'; readonly post: string; readonly path: string }
  /** The wall with one thread open. `post` is the post to scroll to, or `null` for the thread's top. */
  | { readonly page: 'thread'; readonly id: string; readonly post: string | null };

/** A line's key: a branch, the threads on no branch, or a thread. */
const LINE = '(b-[1-9][0-9]*|other|t-[1-9][0-9]*)';
const THREAD = '(t-[1-9][0-9]*)';
const POST = '(p-[1-9][0-9]*)';

/**
 * Return the place on the lab's page that a path under `home` names: the first screen, a line of work, a thread in a
 * line, or a thread by itself, each thread with an optional post. A path that names none of them is the first screen.
 */
function homeRoute(path: string): HomeRoute {
  const [, line, inLine, linePost] =
    new RegExp(`^line/${LINE}(?:/${THREAD}(?:/${POST})?)?$`).exec(path) ?? [];
  if (line) return place(line, inLine, linePost);
  const [, thread, post] = new RegExp(`^thread/${THREAD}(?:/${POST})?$`).exec(path) ?? [];
  return place(undefined, thread, post);
}

/** Return a place on the lab's page. A field that holds nothing is left out. */
export function place(line: string | undefined, thread?: string, post?: string): HomeRoute {
  return {
    page: 'home',
    ...(line ? { line } : {}),
    ...(thread ? { thread } : {}),
    ...(thread && post ? { post } : {}),
  };
}

/**
 * Return the page that a URL fragment names. Anything else is the lab's page, and so is `#/home`, its address while
 * it stood beside the wall.
 */
export function parseRoute(hash: string): Route {
  const path = hash.replace(/^#\/?/, '');
  if (path.startsWith('home/')) return homeRoute(path.slice('home/'.length));
  if (path === 'threads') return { page: 'wall' };
  if (path === 'needs') return { page: 'needs' };
  if (path === 'map') return { page: 'map' };
  if (path === 'settings') return { page: 'settings' };
  if (path === 'norms') return { page: 'norms' };
  if (path === 'dashboard') return { page: 'dashboard' };
  const [, filePost, filePath] = /^file\/(p-[1-9][0-9]*)\/(.+)$/.exec(path) ?? [];
  if (filePost && filePath) return { page: 'file', post: filePost, path: decode(filePath) };
  const [, id, post] = /^thread\/(t-[1-9][0-9]*)(?:\/(p-[1-9][0-9]*))?$/.exec(path) ?? [];
  return id ? { page: 'thread', id, post: post ?? null } : { page: 'home' };
}

/** Return the URL fragment of a page. */
export function href(route: Route): string {
  switch (route.page) {
    case 'home': {
      const thread = route.thread ? `/${route.thread}${route.post ? `/${route.post}` : ''}` : '';
      if (route.line) return `#/home/line/${route.line}${thread}`;
      return thread ? `#/home/thread${thread}` : '#/';
    }
    case 'wall':
      return '#/threads';
    case 'map':
      return '#/map';
    case 'needs':
      return '#/needs';
    case 'settings':
      return '#/settings';
    case 'norms':
      return '#/norms';
    case 'dashboard':
      return '#/dashboard';
    case 'file':
      return `#/file/${route.post}/${encodeURIComponent(route.path)}`;
    case 'thread':
      return route.post ? `#/thread/${route.id}/${route.post}` : `#/thread/${route.id}`;
  }
}

function decode(text: string): string {
  try {
    return decodeURIComponent(text);
  } catch {
    return text;
  }
}
