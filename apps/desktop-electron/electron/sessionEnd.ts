/**
 * Windows shutting down or logging off with CuePoint open (L2).
 *
 * Windows does not run Electron's `will-quit` or the quit cleanup then; it sends the window a
 * `session-end` and ends the process soon after. Without this the session marker stays, so the
 * next start says CuePoint "did not close properly" and runs the library check, and the last
 * local-storage write can be lost.
 *
 * The order matters and every step is synchronous as far as it can be: the engine and the player
 * are told to stop first (their kill is the first thing each does), the page's storage is flushed,
 * and only then the marker is released. Releasing it alone would skip the library check even when
 * Windows killed an engine in the middle of a write.
 */
export interface SessionEndSteps {
  stopEngine: () => unknown;
  stopPlayer: () => unknown;
  flushStorage: () => void;
  releaseMarker: () => void;
}

/** The handler for a window's `session-end`; the second call does nothing. */
export function createSessionEnd(steps: SessionEndSteps): () => void {
  let done = false;
  return () => {
    if (done) return;
    done = true;
    for (const step of [steps.stopEngine, steps.stopPlayer, steps.flushStorage]) {
      try {
        // A promise that rejects later must not become an unhandled rejection in a dying process.
        const result = step();
        if (result instanceof Promise) result.catch(() => undefined);
      } catch {
        // The next step still runs: a failed stop must not keep the marker or the flush from happening.
      }
    }
    try {
      steps.releaseMarker();
    } catch {
      // Nothing more can be done.
    }
  };
}
