/**
 * Wraps an async action so a call made while one is still running is ignored (Y4): the recovery
 * page's Reload pressed twice must open one window, not two. The ignored call answers `ignored`.
 */
export function singleFlight<A extends unknown[], R, I>(
  action: (...args: A) => Promise<R>,
  ignored: I,
): (...args: A) => Promise<R | I> {
  let running = false;
  return async (...args) => {
    if (running) return ignored;
    running = true;
    try {
      return await action(...args);
    } finally {
      running = false;
    }
  };
}
