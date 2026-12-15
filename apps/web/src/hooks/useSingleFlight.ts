import { useCallback, useRef, useState } from 'react';

export interface SingleFlight {
  /** True while a task runs; for rendering (disabled controls, labels). */
  busy: boolean;
  /** Synchronous check for event handlers: clicks can arrive before a re-render. */
  isBusy: () => boolean;
  /**
   * Run ``task`` unless another one is still running; a dropped call resolves
   * to undefined without calling it. Errors from ``task`` are passed on.
   */
  run: <T>(task: () => Promise<T>) => Promise<T | undefined>;
}

/**
 * Lets only one task run at a time. Plate uses it so a follow-up job is not
 * sent while the previous one is still being created: both would replace the
 * same job, and Records would end up with two selections for the region.
 */
export function useSingleFlight(): SingleFlight {
  const inFlight = useRef(false);
  const [busy, setBusy] = useState(false);

  const isBusy = useCallback(() => inFlight.current, []);

  const run = useCallback(async <T,>(task: () => Promise<T>): Promise<T | undefined> => {
    if (inFlight.current) return undefined;
    inFlight.current = true;
    setBusy(true);
    try {
      return await task();
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }, []);

  return { busy, isBusy, run };
}
