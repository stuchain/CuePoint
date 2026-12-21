/**
 * A request counter so the newest of several overlapping requests wins (Q3).
 *
 * Every call that replaces the play queue takes a ticket first; a slow one (a whole-view lookup of
 * up to 50,000 rows) checks its ticket once the lookup is done and drops itself when a newer call
 * was made meanwhile, instead of replacing the track the person picked after it.
 */
export function createLatestWins(): { take: () => number; isCurrent: (ticket: number) => boolean } {
  let latest = 0;
  return {
    take: () => ++latest,
    isCurrent: (ticket) => ticket === latest,
  };
}
