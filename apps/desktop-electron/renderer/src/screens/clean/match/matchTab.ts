/**
 * The Match area's two views, Pick playlists and Past matches, and the one it remembers (D13, F2 B).
 *
 * Two views: the playlists and Past matches (the step bar's button). A review of a run is not a
 * tab: it is a view inside Playlists, shown only on something that was asked for, so only the two tabs are remembered, the
 * way the Clean page remembers its own tab. A stored value that is no longer a tab (the old
 * "review", One at a time, Table) opens Playlists.
 */
export type MatchTab = "playlists" | "past";

/** What the area is showing: a view (the playlists or Past matches), or a review inside Pick playlists. */
export type MatchView = MatchTab | "review";

/** The two tabs the area remembers. */
const REMEMBERED_TABS: ReadonlyArray<MatchTab> = ["playlists", "past"];

export const MATCH_TAB_STORAGE_KEY = "cuepoint-clean-match-tab";

export function loadMatchTab(): MatchTab {
  try {
    const stored = localStorage.getItem(MATCH_TAB_STORAGE_KEY);
    return REMEMBERED_TABS.find((entry) => entry === stored) ?? "playlists";
  } catch {
    return "playlists";
  }
}

export function saveMatchTab(tab: MatchTab): void {
  if (!REMEMBERED_TABS.includes(tab)) return;
  try {
    localStorage.setItem(MATCH_TAB_STORAGE_KEY, tab);
  } catch {
    // Remembering is a convenience; the area works without it.
  }
}
