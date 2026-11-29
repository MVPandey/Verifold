import { createContext, useContext } from 'react';
import type { ReactElement } from 'react';

import type { OpenToRead } from '../api/types.ts';
import { readLine } from '../model/readonly.ts';

/**
 * Whether the lab is open to read. The app provides it around every page. A control that would send something to
 * the server reads it with `useReadOnly` and is absent while it holds.
 */
export const ReadOnly = createContext<boolean>(false);

/** Return whether the lab is open to read, so that nothing can be sent from the page. */
export function useReadOnly(): boolean {
  return useContext(ReadOnly);
}

/** The line at the top of every page of a lab that is open to read. */
export function ReadOnlyLine(props: {
  readonly open: OpenToRead;
  readonly now: Date;
}): ReactElement {
  return (
    <p className="read-only" role="status">
      {readLine(props.open, props.now)}
    </p>
  );
}
