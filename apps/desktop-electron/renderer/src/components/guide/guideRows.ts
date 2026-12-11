/**
 * What the guide reads from Clean's playlist rows (pure): which playlist its steps are about, and
 * whether any playlist has been written to the files.
 */
import type { CleanPlaylistStatus } from "../../api/cuepointBridge.types";

export type GuideRow = Pick<
  CleanPlaylistStatus,
  "id" | "name" | "track_count" | "not_matched" | "accepted" | "waiting" | "rejected" | "no_match" | "synced"
>;

/** Tracks Beatport was asked about: Confirmed, To check, Rejected, and those it had no match for. */
export function matchedIn(row: GuideRow): number {
  return row.accepted + row.waiting + row.rejected + row.no_match;
}

/**
 * The playlist steps 3 to 5 are about. The one chosen in the guide, once it has been matched; if it
 * has not and another playlist was matched (in Clean, say), that one, since the step is done by it;
 * else the one chosen; else none, and the suggestion is used.
 */
export function pickChosenRow<Row extends GuideRow>(rows: readonly Row[], chosenId: number | null): Row | null {
  const chosen = rows.find((row) => row.id === chosenId) ?? null;
  if (chosen && matchedIn(chosen) > 0) return chosen;
  return rows.find((row) => matchedIn(row) > 0) ?? chosen;
}

/** Some playlist's tracks have been written to the files (Clean's own "Synced" column). */
export function anyPlaylistSynced(rows: readonly GuideRow[]): boolean {
  return rows.some((row) => row.synced === true);
}
