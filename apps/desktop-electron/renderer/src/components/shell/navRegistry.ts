/**
 * The one place a navigation destination is declared.
 *
 * Routes, the last-visited fallback rule, and (from SHELL-02) the sidebar all
 * read this list, so adding or enabling a destination is a one-line change
 * rather than an edit in three files that can drift apart.
 *
 * Per DEC-020 the whole target information architecture is declared here, and
 * a destination that has not been built yet carries `enabled: false`. Nothing
 * renders it and nothing routes to it until the phase that builds it flips one
 * flag — which is the property this file exists to buy, so enabling a page is
 * never a hunt through the sidebar, the router and the fallback rule.
 *
 * The Tools group that held the pre-v1 screens is gone (DEC-021, DEC-100):
 * Phase 7 retired inKey and Results into Clean (DEC-071), and Phase 9 inCrate
 * into Discover. Their ids and paths live on in `RETIRED_DESTINATIONS`, so a
 * remembered id or an old link still lands on the page that does the work.
 *
 * This is data, deliberately. It holds no elements and no callbacks: `App.tsx`
 * maps an id to the element to render, because that is where the props and
 * dialog callbacks those screens need already live.
 */
import type { PixelIconName } from "../pixelIcons";

/**
 * Groups are rendered in this order (F1 B). The two page groups carry a small label in the open
 * rail and a thin rule between them in the closed one; `system` (Settings) is unlabelled and
 * pinned at the foot. The order of `NAV_DESTINATIONS` follows it.
 */
export const NAV_GROUPS = ["library", "sets", "system"] as const;
type NavGroup = (typeof NAV_GROUPS)[number];

const NAV_GROUP_LABELS: Record<NavGroup, string | null> = {
  library: "Your library",
  sets: "Sets and new music",
  system: null,
};

interface NavDestinationBase {
  /** Stable across path changes; this is what gets persisted. */
  id: string;
  label: string;
  /**
   * One line on what the page is for (NAV-1): the sidebar's tooltip, with the label in
   * front of it when the rail is collapsed (K7). Never a second line in the entry.
   */
  hint: string;
  path: string;
  group: NavGroup;
  /** False for a destination declared but not yet built. */
  enabled: boolean;
  /**
   * True when routes under this path are pages of this destination rather than
   * destinations of their own: Discover's Artist and Label pages and Similar
   * tracks (DEC-094). The sidebar keeps the destination lit on them, and
   * launch memory remembers the destination, never the page — a page is
   * reached from a track, not reopened on a week later.
   */
  nested?: boolean;
  /**
   * The key that opens this page, written once with the platform-neutral names (`Mod+1`): the
   * menu's Go items (`CmdOrCtrl+1`), the sidebar's faint hint and the shortcuts list read it (E3).
   */
  shortcut?: string;
}

/**
 * Exactly one of icon and glyph, so the sidebar can hand either straight
 * through.
 */
export type NavDestination = NavDestinationBase &
  ({ icon: PixelIconName; glyph?: never } | { glyph: string; icon?: never });

/**
 * Where the app falls back to when a stored destination cannot be honored:
 * the Library, since Tools and its landing page retired (DEC-100).
 */
export const HOME_DESTINATION_ID = "library";

export const NAV_DESTINATIONS: readonly NavDestination[] = [
  // The sidebar's order (F1 B): Your library, then Sets and new music, then Settings at the foot.
  // The numbers follow it (E3): Mod+1 is the first page. The Library is home (DEC-100).
  { id: "library", label: "Library", hint: "Your Rekordbox tracks", path: "/library", group: "library", icon: "library", enabled: true, shortcut: "Mod+1" },
  { id: "clean", label: "Clean", hint: "Match on Beatport, find missing files and duplicates", path: "/clean", group: "library", icon: "clean", enabled: true, shortcut: "Mod+2" },
  // A page of its own, not a part of the Library's tree (DEC-200): it follows Clean, at the top
  // level (C26, DEC-271).
  { id: "keys", label: "Keys", hint: "The keys in your playlists, Collections and Sets", path: "/keys", group: "library", icon: "keys", enabled: true, shortcut: "Mod+3" },
  // Statistics follows Keys (F1 B; DEC-138, STATS-04): its own page, no nested routes.
  { id: "statistics", label: "Statistics", hint: "See what you play most and how your library is made up", path: "/statistics", group: "library", icon: "statistics", enabled: true, shortcut: "Mod+4" },
  // Its Sets are its pages (`/prepare/:setId`), PREP-10, DEC-104.
  { id: "prepare", label: "Prepare", hint: "Plan a Set", path: "/prepare", group: "sets", icon: "prepare", enabled: true, nested: true, shortcut: "Mod+5" },
  { id: "discover", label: "Discover", hint: "Find new music", path: "/discover", group: "sets", icon: "discover", enabled: true, nested: true, shortcut: "Mod+6" },

  { id: "settings", label: "Settings", hint: "Look, sound, accounts", path: "/settings", group: "system", icon: "settings", enabled: true, shortcut: "Mod+," },
];

/**
 * A destination that no longer exists, and the one that replaced it.
 *
 * DEC-027 remembers the last page by id, and people keep links. Removing a
 * page outright would send both to home, which says nothing about where the
 * work went. A retired entry keeps its id and path so the launch memory and
 * the router can each send them to the page that does that work now.
 */
export interface RetiredDestination {
  id: string;
  path: string;
  /** The id of the destination that does this page's work now. */
  replacedBy: string;
}

/**
 * inKey and Results became Clean in Phase 7 (DEC-071). In Phase 9 inCrate
 * became Discover, and Tools — whose landing page was `/` — gave way to the
 * Library as home (DEC-100). Collections left the sidebar for the Library's left pane
 * (DEC-244).
 */
export const RETIRED_DESTINATIONS: readonly RetiredDestination[] = [
  { id: "match", path: "/match", replacedBy: "clean" },
  { id: "results", path: "/results", replacedBy: "clean" },
  { id: "incrate", path: "/incrate", replacedBy: "discover" },
  { id: "tools", path: "/", replacedBy: "library" },
  // Collections left the sidebar (DEC-244); the tree is the Library's left pane.
  { id: "collections", path: "/collections", replacedBy: "library" },
];

/**
 * The page a retired id now leads to, or null for an id that was never
 * retired or whose replacement is not an enabled page.
 */
export function replacementFor(
  id: string | null | undefined,
  destinations: readonly NavDestination[] = NAV_DESTINATIONS,
  retired: readonly RetiredDestination[] = RETIRED_DESTINATIONS,
): NavDestination | null {
  const entry = retired.find((candidate) => candidate.id === id);
  if (!entry) return null;
  const replacement = findDestinationById(entry.replacedBy, destinations);
  return replacement?.enabled ? replacement : null;
}

/** Each retired path and the path it redirects to, for the router. */
export function retiredRedirects(
  destinations: readonly NavDestination[] = NAV_DESTINATIONS,
  retired: readonly RetiredDestination[] = RETIRED_DESTINATIONS,
): Array<{ id: string; from: string; to: string }> {
  return retired.flatMap((entry) => {
    const replacement = replacementFor(entry.id, destinations, retired);
    return replacement ? [{ id: entry.id, from: entry.path, to: replacement.path }] : [];
  });
}

/**
 * Every lookup takes the destination list as an optional argument.
 *
 * It defaults to the real registry, so callers read normally, but it means the
 * rules can be tested against a list containing a disabled destination without
 * mocking a module — and today's registry has nothing disabled to test with.
 * SHELL-02 gets the same seam when it adds the not-yet-built destinations.
 */
export function enabledDestinations(
  destinations: readonly NavDestination[] = NAV_DESTINATIONS,
): NavDestination[] {
  return destinations.filter((destination) => destination.enabled);
}

export function findDestinationById(
  id: string | null | undefined,
  destinations: readonly NavDestination[] = NAV_DESTINATIONS,
): NavDestination | null {
  if (!id) return null;
  return destinations.find((destination) => destination.id === id) ?? null;
}

/**
 * Exact-path lookup. Query strings are not part of a destination's identity —
 * `/results?filter=needs_review` is still Results — so callers pass a pathname.
 */
export function findDestinationByPath(
  pathname: string,
  destinations: readonly NavDestination[] = NAV_DESTINATIONS,
): NavDestination | null {
  return destinations.find((destination) => destination.path === pathname) ?? null;
}

/**
 * The destination a path belongs to: its own, or the `nested` destination it
 * is a page of (DISCOVER-11's `/discover/artist/…` is Discover's).
 */
export function findOwningDestination(
  pathname: string,
  destinations: readonly NavDestination[] = NAV_DESTINATIONS,
): NavDestination | null {
  return (
    findDestinationByPath(pathname, destinations) ??
    destinations.find(
      (destination) => destination.nested && pathname.startsWith(`${destination.path}/`),
    ) ??
    null
  );
}

interface NavGroupEntry {
  group: NavGroup;
  label: string | null;
  destinations: NavDestination[];
}

/**
 * Enabled destinations, in group order, with empty groups dropped.
 *
 * Dropping empty groups is what keeps the sidebar honest while the target IA
 * is mostly disabled: a group with nothing enabled renders nothing at all
 * rather than an empty heading with a divider under it.
 */
export function groupedDestinations(
  destinations: readonly NavDestination[] = NAV_DESTINATIONS,
): NavGroupEntry[] {
  return NAV_GROUPS.map((group) => ({
    group,
    label: NAV_GROUP_LABELS[group],
    destinations: enabledDestinations(destinations).filter((d) => d.group === group),
  })).filter((entry) => entry.destinations.length > 0);
}

/**
 * The destination the sidebar lights for a page (C221): the page's own, or, for a sub-page that
 * belongs to another destination (an Artist or Similar page under Discover), the destination it
 * was opened from, named in the route state as `{ from: "<destination id>" }`. A page opened from
 * the Library therefore keeps the Library lit; one with no known origin stays with its owner.
 */
export function litDestination(
  pathname: string,
  state: unknown,
  destinations: readonly NavDestination[] = NAV_DESTINATIONS,
): NavDestination | null {
  const owner = findOwningDestination(pathname, destinations);
  if (!owner || findDestinationByPath(pathname, destinations)) return owner;
  const from =
    typeof state === "object" && state !== null && "from" in state ? (state as { from?: unknown }).from : null;
  if (typeof from !== "string") return owner;
  const origin = findDestinationById(from, destinations);
  return origin?.enabled ? origin : owner;
}

export function homeDestination(
  destinations: readonly NavDestination[] = NAV_DESTINATIONS,
): NavDestination {
  const home = findDestinationById(HOME_DESTINATION_ID, destinations);
  if (!home) {
    // Unreachable with the real registry, but a shell that cannot find its home
    // destination would render nothing at all, which is the failure DEC-027's
    // fallback exists to prevent. Fail loudly instead.
    throw new Error(`Home destination "${HOME_DESTINATION_ID}" is not declared`);
  }
  return home;
}
