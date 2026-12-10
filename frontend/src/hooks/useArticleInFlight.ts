"use client";

import { useCallback, useState } from "react";

/**
 * Tracks requests sent for one article. `inFlight` is true while any promise passed to
 * `run` is pending. The mutations settle only after they have written the returned
 * article into the cache and the article list has refetched, so by the time `inFlight`
 * clears, both the article screen and the Home rows show the new state.
 */
export function useArticleInFlight(id: string): {
  inFlight: boolean;
  run<T>(p: Promise<T>): Promise<T>;
} {
  // Pending count per article id, so a changed id starts again at zero.
  const [state, setState] = useState<{ id: string; n: number }>({ id, n: 0 });
  const count = state.id === id ? state.n : 0;

  const run = useCallback(
    async <T,>(p: Promise<T>): Promise<T> => {
      setState((s) => ({ id, n: (s.id === id ? s.n : 0) + 1 }));
      try {
        return await p;
      } finally {
        setState((s) => (s.id === id ? { id, n: Math.max(0, s.n - 1) } : s));
      }
    },
    [id],
  );

  return { inFlight: count > 0, run };
}
